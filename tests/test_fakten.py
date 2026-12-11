"""Faktenpruefung: Zahlenabgleich, Bericht, Projektseite. Ohne Netz."""

from datetime import datetime

from fastapi.testclient import TestClient

from goodnews_shorts.errors import ShortsError
from goodnews_shorts.project import Project
from goodnews_shorts.stages import fakten
from goodnews_shorts.web.app import erstelle_app

from .conftest import make_script


def _mit_text(skript, index, text):
    skript.segments[index - 1].text = text
    return skript


def test_zahlen_aus_dem_artikel_bestehen(article, script):
    # 39.000, 2005, 1,9 Millionen stehen im Artikel -- auch englisch geschrieben.
    assert fakten.zahlen_pruefen(article, script) == []
    article.text = article.text.replace("39.000", "39,000").replace("1,9 Millionen", "1.9 million")
    assert fakten.zahlen_pruefen(article, script) == []


def test_fremde_zahl_wird_markiert(article, script):
    _mit_text(script, 3, "Von 49.000 Tieren 2005 auf über 1,9 Millionen heute.")
    befunde = fakten.zahlen_pruefen(article, script)
    assert [(b.segment_index, b.claim) for b in befunde] == [(3, "49.000")]
    assert befunde[0].severity is fakten.Schwere.WARNING


def _antwort(*befunde):
    return fakten._Antwort(issues=[fakten.Befund(**b) for b in befunde])


def test_bericht_verwirft_unbekannte_segmente_und_merkt_sich_den_text(
    article, script, style, monkeypatch
):
    monkeypatch.setattr(
        fakten,
        "structured",
        lambda **kw: _antwort(
            dict(segment_index=4, claim="erfolgreichsten", severity="blocker", reason="x"),
            dict(segment_index=2, claim="Million", severity="note", reason="korrekt"),
            dict(segment_index=9, claim="?", severity="warning", reason="y"),
        ),
    )
    bericht = fakten.pruefen(article, script, style)
    assert [b.segment_index for b in bericht.befunde] == [4, 2]
    # Hinweise ('note') zeigt die Oberflaeche nicht.
    assert list(bericht.je_segment()) == [4]
    assert bericht.blocker == 1
    assert bericht.aktuell(script)
    assert not bericht.aktuell(_mit_text(make_script(), 1, "Anders."))


def _projekt(ausgabe, article, script):
    p = Project.create(ausgabe, slug="saiga", url=article.url)
    p.write_article(article)
    p.write_script(script)
    zustand = p.read_state()
    zustand.mark("extract")
    zustand.mark("script")
    p.write_state(zustand)
    return p


def test_ohne_antwort_haelt_die_pruefung_nichts_an(article, script, style, tmp_path, monkeypatch):
    def kaputt(**kw):
        raise ShortsError("Server weg")

    monkeypatch.setattr(fakten, "structured", kaputt)
    p = _projekt(tmp_path, article, script)
    assert fakten.fuer_projekt(p, style) is None
    assert fakten.lesen(p) is None


def test_projektseite_zeigt_befunde_am_segment(article, script, style, tmp_path, monkeypatch):
    prompt = style.asset(fakten.PROMPT_DATEI)
    object.__setattr__(style, "root", tmp_path)
    (tmp_path / "prompts").mkdir()
    (tmp_path / fakten.PROMPT_DATEI).write_text(prompt.read_text(encoding="utf-8"))
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _projekt(ausgabe, article, script)
    monkeypatch.setattr(
        fakten,
        "structured",
        lambda **kw: _antwort(
            dict(
                segment_index=4,
                claim="eine der erfolgreichsten Erholungen überhaupt",
                severity="blocker",
                reason="Der Artikel schränkt auf Landsäugetiere ein.",
                source_quote="eines Landsäugetiers",
            )
        ),
    )
    client = TestClient(erstelle_app(style), follow_redirects=False)

    seite = client.get(f"/projekt/{p.path.name}").text
    assert "Noch nicht gegen den Artikel geprüft" in seite

    antwort = client.post(f"/projekt/{p.path.name}/fakten")
    assert antwort.status_code == 303 and "1%20Stellen" in antwort.headers["location"]

    seite = client.get(f"/projekt/{p.path.name}").text
    assert "Der Artikel schränkt auf Landsäugetiere ein." in seite
    assert "eines Landsäugetiers" in seite
    assert "ungedeckt" in seite

    # Text geaendert: Der Bericht gilt der alten Fassung.
    p.write_script(_mit_text(make_script(), 1, "Ganz neuer Einstieg."))
    seite = client.get(f"/projekt/{p.path.name}").text
    assert "seit der Prüfung geändert" in seite


# ------------------------------------------------- Vorschlaege einsetzen


def _befund(seg, sev, vorschlag, grund="g"):
    return dict(segment_index=seg, claim="x", severity=sev, reason=grund, suggestion=vorschlag)


def _bericht(script, *befunde):
    return fakten.Bericht(
        modell="m", geprueft=datetime.now(), texte=[s.text for s in script.segments],
        befunde=[fakten.Befund(**b) for b in befunde],
    )


def test_einsetzen_je_segment_einer_der_schwerste_zuerst(script, style):
    bericht = _bericht(
        script,
        _befund(2, "warning", "Zweiter Vorschlag für zwei."),
        _befund(2, "blocker", "„Erster Vorschlag für zwei.“"),
        _befund(4, "note", "Hinweise setzt er nicht ein."),
        _befund(5, "warning", None),
    )
    neu, aend, aus = fakten.vorschlaege_einbauen(script, bericht, style)
    assert [(a.segment_index, a.nachher) for a in aend] == [(2, "Erster Vorschlag für zwei.")]
    assert aend[0].vorher == script.segments[1].text
    assert neu.segments[1].text == "Erster Vorschlag für zwei."
    assert [s.text for i, s in enumerate(neu.segments) if i != 1] == [
        s.text for i, s in enumerate(script.segments) if i != 1
    ]
    assert neu.revision == script.revision + 1
    assert aus == []


def test_einsetzen_haelt_das_wortbudget_und_die_schweren(script, style):
    style.structure.word_budget = (10, sum(len(s.text.split()) for s in script.segments) + 2)
    lang = " ".join(["Wort"] * 30)
    bericht = _bericht(script, _befund(1, "blocker", lang), _befund(3, "warning", "Kurz und gut."))
    neu, aend, aus = fakten.vorschlaege_einbauen(script, bericht, style)
    assert [a.segment_index for a in aend] == [3]
    assert "Wortbudget" in aus[0]

    style.fakten.schweren = ["blocker"]
    _, aend, _ = fakten.vorschlaege_einbauen(script, bericht, style)
    assert aend == []


def _antworten(*listen):
    reihe = iter(listen)
    return lambda **kw: _antwort(*next(reihe))


def test_projekt_bekommt_vorschlaege_und_eine_zweite_pruefung(
    article, script, style, tmp_path, monkeypatch
):
    style.fakten.vorschlaege_uebernehmen = True
    p = _projekt(tmp_path, article, script)
    monkeypatch.setattr(fakten, "structured", _antworten(
        [_befund(1, "blocker", "Eine Art kehrt zurück.", grund="Niemand ist übertrieben.")],
        [],
    ))
    bericht = fakten.fuer_projekt(p, style)

    assert p.read_script().segments[0].text == "Eine Art kehrt zurück."
    assert [a.grund for a in bericht.uebernommen] == ["Niemand ist übertrieben."]
    assert bericht.befunde == [] and bericht.aktuell(p.read_script())
    assert "Eine Art kehrt zurück." in p.script_md.read_text(encoding="utf-8")

    # Zuruecknehmen: der alte Text ist wieder da.
    assert fakten.zuruecknehmen(p, 1)
    assert p.read_script().segments[0].text == script.segments[0].text
    assert fakten.lesen(p).uebernommen == []


def test_nach_der_freigabe_setzt_die_pruefung_nichts_ein(
    article, script, style, tmp_path, monkeypatch
):
    style.fakten.vorschlaege_uebernehmen = True
    p = _projekt(tmp_path, article, script)
    z = p.read_state()
    z.approved = True
    p.write_state(z)
    monkeypatch.setattr(fakten, "structured", _antworten(
        [_befund(1, "blocker", "Eine Art kehrt zurück.")]
    ))
    fakten.fuer_projekt(p, style)
    assert p.read_script().segments[0].text == script.segments[0].text


def test_zuruecknehmen_nicht_ueber_eigene_aenderungen(
    article, script, style, tmp_path, monkeypatch
):
    style.fakten.vorschlaege_uebernehmen = True
    p = _projekt(tmp_path, article, script)
    monkeypatch.setattr(fakten, "structured", _antworten(
        [_befund(1, "blocker", "Eine Art kehrt zurück.")], []
    ))
    fakten.fuer_projekt(p, style)
    p.write_script(_mit_text(p.read_script(), 1, "Selbst geschrieben."))
    assert not fakten.zuruecknehmen(p, 1)
    assert p.read_script().segments[0].text == "Selbst geschrieben."


def test_von_hand_uebernehmen_nach_freigabe_setzt_ton_zurueck(
    article, script, style, tmp_path, monkeypatch
):
    p = _projekt(tmp_path, article, script)
    monkeypatch.setattr(fakten, "structured", _antworten([
        _befund(3, "warning", "Von 39.000 auf 1,9 Millionen."),
        _befund(5, "warning", "Heute nicht mehr."),
    ]))
    fakten.fuer_projekt(p, style, einbauen=False)
    z = p.read_state()
    z.approved = True
    z.mark("voice")
    z.mark("render")
    p.write_state(z)

    assert fakten.uebernehmen(p, style, 3) is None
    assert p.read_script().segments[2].text == "Von 39.000 auf 1,9 Millionen."
    z = p.read_state()
    assert not z.done("voice") and not z.done("render")
    # Der Befund zu Segment 5 gilt weiter, der Bericht passt zum neuen Text.
    bericht = fakten.lesen(p)
    assert list(bericht.je_segment()) == [5] and bericht.aktuell(p.read_script())
    assert fakten.uebernehmen(p, style, 3) == "Kein Vorschlag für dieses Segment."


def test_projektseite_zeigt_aenderung_mit_zuruecknehmen(
    article, script, style, tmp_path, monkeypatch
):
    prompt = style.asset(fakten.PROMPT_DATEI).read_text(encoding="utf-8")
    object.__setattr__(style, "root", tmp_path)
    (tmp_path / "prompts").mkdir()
    (tmp_path / fakten.PROMPT_DATEI).write_text(prompt)
    style.fakten.vorschlaege_uebernehmen = True
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _projekt(ausgabe, article, script)
    monkeypatch.setattr(fakten, "structured", _antworten(
        [_befund(1, "blocker", "Eine Art kehrt zurück.", grund="Übertrieben.")], []
    ))
    fakten.fuer_projekt(p, style)
    client = TestClient(erstelle_app(style), follow_redirects=False)

    seite = client.get(f"/projekt/{p.path.name}").text
    assert "nach seinen Vorschlägen umgeschrieben" in seite
    assert f"Vorher: {script.segments[0].text}" in seite
    assert f"/projekt/{p.path.name}/fakten/zuruecknehmen/1" in seite

    antwort = client.post(f"/projekt/{p.path.name}/fakten/zuruecknehmen/1")
    assert antwort.status_code == 303 and "hinweis" in antwort.headers["location"]
    assert p.read_script().segments[0].text == script.segments[0].text
