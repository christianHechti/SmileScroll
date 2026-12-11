"""Import eines fertigen Skripts -- der Weg ohne API.

Der Import darf nicht nachlaessiger pruefen als die API-Antwort. Deshalb geht
er durch dasselbe Pydantic-Schema, und diese Tests halten fest, dass die
Struktur-Invarianten auch hier greifen.
"""

from __future__ import annotations

import json

import pytest

from goodnews_shorts import handbetrieb
from goodnews_shorts.errors import ShortsError

GUELTIG = {
    "slug": "saiga-antilope-rote-liste",
    "title": "Die Rückkehr der Saiga-Antilope",
    "description": "Wie eine fast ausgestorbene Art zurückkam.",
    "hashtags": ["artenschutz", "gutenachrichten"],
    "segments": [
        {
            "index": 1,
            "role": "hook",
            "text": "Eine Art kehrt zurück, und niemand hat es gemerkt.",
            "image_prompt": "a single antelope standing in profile on sunlit grassland",
            "punchline": False,
        },
        {
            "index": 2,
            "role": "turn",
            "text": "Von 39.000 Tieren auf über 1,9 Millionen.",
            "image_prompt": "a large herd of antelope walking across open grassland",
            "punchline": False,
        },
        {
            "index": 3,
            "role": "punchline",
            "text": "Ein Problem, das man erst haben muss.",
            "image_prompt": "a single antelope grazing in warm evening light",
            "punchline": True,
        },
    ],
    "quelle": {
        "url": "https://example.org/saiga",
        "title": "Saiga-Antilope nicht mehr vom Aussterben bedroht",
        "author": "FZS",
        "published": "2023-12-11",
        "sitename": "fzs.org",
    },
}


def test_gueltiges_json_wird_zu_skript_und_artikel():
    skript, artikel = handbetrieb.aus_text(json.dumps(GUELTIG))

    assert skript.slug == "saiga-antilope-rote-liste"
    assert skript.punchline_index == 3
    assert artikel.url == "https://example.org/saiga"
    assert artikel.published.isoformat() == "2023-12-11"
    # Die Quelle landet auch im Skript -- Stufe 6 baut daraus die Uploadfelder.
    assert skript.source_title.startswith("Saiga-Antilope")


def test_zaun_um_das_json_stoert_nicht():
    """Die meisten Oberflaechen setzen ihn von sich aus."""
    umzaeunt = "```json\n" + json.dumps(GUELTIG) + "\n```"
    skript, _ = handbetrieb.aus_text(umzaeunt)
    assert skript.slug == "saiga-antilope-rote-liste"


def test_ohne_quelle_geht_es_auch():
    daten = {k: v for k, v in GUELTIG.items() if k != "quelle"}
    skript, artikel = handbetrieb.aus_text(json.dumps(daten))
    assert artikel.url == ""
    # Ohne Quellentitel tritt der Skripttitel ein, damit kein leeres Feld bleibt.
    assert artikel.title == skript.title


def test_kaputtes_json_nennt_zeile_und_spalte():
    with pytest.raises(ShortsError) as exc:
        handbetrieb.aus_text('{"slug": "abc",}')
    assert "kein gueltiges JSON" in exc.value.message


def test_pointe_nicht_am_ende_wird_abgelehnt():
    """Dieselbe Invariante wie bei einem erzeugten Skript."""
    daten = json.loads(json.dumps(GUELTIG))
    daten["segments"][0]["punchline"] = True
    daten["segments"][2]["punchline"] = False
    daten["segments"][2]["role"] = "context"
    daten["segments"][0]["role"] = "hook"

    with pytest.raises(ShortsError) as exc:
        handbetrieb.aus_daten(daten)
    assert "Datenmodell" in exc.value.message


def test_luecke_in_den_indizes_wird_abgelehnt():
    daten = json.loads(json.dumps(GUELTIG))
    daten["segments"][1]["index"] = 4
    with pytest.raises(ShortsError):
        handbetrieb.aus_daten(daten)


def test_warnungen_sind_redaktionell_und_blockieren_nicht(style):
    """Zu lang, Ersatzschreibung, zu langer Hook -- alles Warnung, kein Fehler."""
    daten = json.loads(json.dumps(GUELTIG))
    daten["segments"][0]["text"] = "Eine Art kehrt zurueck, " + " ".join(["Wort"] * 20)

    skript, _ = handbetrieb.aus_daten(daten)  # geht durch
    meldungen = handbetrieb.warnungen(skript, style.structure.word_budget)

    text = " ".join(meldungen)
    assert "Hook" in text
    assert "zurueck" in text


def test_anlegen_setzt_freigabe_und_vermerkt_den_handbetrieb(tmp_path, style):
    skript, artikel = handbetrieb.aus_daten(json.loads(json.dumps(GUELTIG)))
    projekt = handbetrieb.anlegen(skript, artikel, tmp_path)

    zustand = projekt.read_state()
    assert zustand.approved, "ohne Freigabe koennte render nicht starten"
    assert zustand.done("script")
    assert zustand.notes["handbetrieb"] is True
    assert projekt.script_md.exists(), "das Manuskript zum Nachlesen fehlt"
    assert projekt.read_script().slug == skript.slug


def test_anlegen_vermerkt_die_prompt_fassung(tmp_path):
    skript, artikel = handbetrieb.aus_daten(json.loads(json.dumps(GUELTIG)))
    projekt = handbetrieb.anlegen(skript, artikel, tmp_path, prompt_fassung=21)

    assert projekt.read_script().prompt_fassung == 21


def test_ohne_schluessel_kein_kuerzungsdurchlauf(style, tmp_path, monkeypatch):
    """Im Handbetrieb darf 'zu lang' nicht als API-Fehler enden.

    Gefunden an einem echten Fall: 74 Woerter lagen im Budget, ergaben aber
    32,6 s. Stufe 4 startete den Kuerzungsdurchlauf, der verlangt einen
    Schluessel -- und der Nutzer bekam 'Kein ANTHROPIC_API_KEY gefunden' zu
    sehen, obwohl er die API bewusst umgehen wollte.
    """
    import json as _json

    from goodnews_shorts import llm
    from goodnews_shorts.errors import TooLongError
    from goodnews_shorts.ffmpeg_utils import run as ff_run
    from goodnews_shorts.stages import script as s_script
    from goodnews_shorts.stages import voice as s_voice

    # Festnageln: Dieser Test prueft den Zweig ohne Schluessel, nicht den fuer
    # eigene Aufnahmen. Welche Stimme in style.yaml steht, darf ihn nicht
    # umlenken -- sie wird im Betrieb ueber die Oberflaeche umgestellt. Eine
    # Ersatzstimme, deren Laenge am Text haengt wie bei jeder Synthese: Der
    # Klon braucht 8 GB und ein eigenes Python, das hat ein Test nicht.
    class Ersatzstimme:
        name = "test/ersatz"
        text_bestimmt_laenge = True

        def synthesize(self, text, out_path):
            out_path.parent.mkdir(parents=True, exist_ok=True)
            dauer = 0.4 * len(text.split())
            ff_run(
                ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                 "-i", "anullsrc=r=22050:cl=mono", "-t", f"{dauer:.2f}", str(out_path)],
                what="ffmpeg",
            )
            return out_path

    monkeypatch.setattr(s_voice, "get_engine", lambda style: Ersatzstimme())

    monkeypatch.setattr(llm, "hat_schluessel", lambda *a, **k: False)

    def nicht_aufrufen(*a, **k):  # pragma: no cover -- soll nie passieren
        raise AssertionError("ohne Schluessel darf nicht gekuerzt werden")

    monkeypatch.setattr(s_script, "shorten", nicht_aufrufen)

    daten = _json.loads(_json.dumps(GUELTIG))
    daten["segments"][1]["text"] = " ".join(["Wort"] * 200)  # sicher zu lang
    skript, artikel = handbetrieb.aus_daten(daten)
    projekt = handbetrieb.anlegen(skript, artikel, tmp_path)

    with pytest.raises(TooLongError) as exc:
        s_voice.run(skript, projekt, style)

    assert "Segment" in (exc.value.hint or ""), "welches Segment gekuerzt gehoert"
    assert "Woerter" in (exc.value.hint or ""), "um wie viel, sonst raet man"
    assert "API" not in exc.value.message and "SCHLUESSEL" not in exc.value.message.upper()


# ---------------------------------------------------------------------------
# Einzelne Bilder in der Oberflaeche
# ---------------------------------------------------------------------------


def _projekt_mit_skript(tmp_path):
    import json as _json

    daten = _json.loads(_json.dumps(GUELTIG))
    daten["thumbnail_prompt"] = "one big tree crown close up"
    skript, artikel = handbetrieb.aus_daten(daten)
    return handbetrieb.anlegen(skript, artikel, tmp_path)


def test_prompt_setzen_aendert_nur_das_eine_bild(tmp_path):
    from goodnews_shorts.web import arbeit

    projekt = _projekt_mit_skript(tmp_path)
    vorher = projekt.read_script()

    assert arbeit.prompt_setzen(projekt, 2, "a brand new motif with a subject") is True

    nachher = projekt.read_script()
    assert nachher.segments[1].image_prompt == "a brand new motif with a subject"
    # Sprechtexte, Rollen und die anderen Bildprompts bleiben.
    assert [s.text for s in nachher.segments] == [s.text for s in vorher.segments]
    assert nachher.segments[0].image_prompt == vorher.segments[0].image_prompt


def test_prompt_setzen_trifft_auch_das_vorschaubild(tmp_path):
    from goodnews_shorts.web import arbeit

    projekt = _projekt_mit_skript(tmp_path)
    assert arbeit.prompt_setzen(projekt, arbeit.VORSCHAU, "a wide green canopy") is True
    assert projekt.read_script().thumbnail_prompt == "a wide green canopy"


def test_unveraenderter_prompt_schreibt_nichts(tmp_path):
    """Sonst zaehlt jeder Klick auf 'Neu bauen' als Skriptaenderung."""
    from goodnews_shorts.web import arbeit

    projekt = _projekt_mit_skript(tmp_path)
    alt = projekt.read_script().segments[1].image_prompt
    assert arbeit.prompt_setzen(projekt, 2, f"  {alt}  ") is False
    assert arbeit.prompt_setzen(projekt, 2, "   ") is False


def test_geloeschtes_bild_ist_nicht_weg_sondern_beiseite(tmp_path):
    """Ein Bild kostet Minuten Rechenzeit -- ein Fehlklick darf es nicht
    vernichten."""
    from goodnews_shorts.web import arbeit

    projekt = _projekt_mit_skript(tmp_path)
    projekt.segment_image(2).parent.mkdir(parents=True, exist_ok=True)
    projekt.segment_image(2).write_bytes(b"bildbytes")
    zustand = projekt.read_state()
    zustand.mark("images")
    zustand.mark("render")
    projekt.write_state(zustand)

    assert arbeit.bild_loeschen(projekt, 2) is True

    assert not projekt.segment_image(2).exists()
    beiseite = list((projekt.work_dir / "geloescht").glob("*02.png"))
    assert len(beiseite) == 1 and beiseite[0].read_bytes() == b"bildbytes"
    # Ohne vollstaendige Bilder kann Stufe 6 nicht montieren.
    zustand = projekt.read_state()
    assert not zustand.done("images") and not zustand.done("render")


def test_geloeschtes_vorschaubild_laesst_die_bilder_stehen(tmp_path):
    """Es geht in die Montage nicht ein -- 'images' bleibt gueltig."""
    from goodnews_shorts.web import arbeit

    projekt = _projekt_mit_skript(tmp_path)
    projekt.thumbnail.write_bytes(b"x")
    zustand = projekt.read_state()
    zustand.mark("images")
    projekt.write_state(zustand)

    assert arbeit.bild_loeschen(projekt, arbeit.VORSCHAU) is True
    assert projekt.read_state().done("images")


def test_loeschen_ohne_datei_meldet_es(tmp_path):
    from goodnews_shorts.web import arbeit

    projekt = _projekt_mit_skript(tmp_path)
    assert arbeit.bild_loeschen(projekt, 3) is False


def test_naechste_variante_zaehlt_hoch(tmp_path, style):
    """Aus dem aufgezeichneten Seed zurueckgerechnet -- ohne eigenen Zaehler."""
    from goodnews_shorts.models import RenderedImage
    from goodnews_shorts.web import arbeit

    projekt = _projekt_mit_skript(tmp_path)

    # Noch nichts aufgezeichnet: Variante 0 ist das, was schon dasteht.
    assert arbeit.naechste_variante(projekt, style, 2) == 1

    projekt.write_images([
        RenderedImage(segment_index=2, path="images/02.png", prompt="x",
                      seed=style.visual.seed_for(2), model="m", backend="b"),
    ])
    assert arbeit.naechste_variante(projekt, style, 2) == 1

    projekt.write_images([
        RenderedImage(segment_index=2, path="images/02.png", prompt="x",
                      seed=style.visual.seed_for(2, 3), model="m", backend="b"),
    ])
    assert arbeit.naechste_variante(projekt, style, 2) == 4


def test_wiederholungs_seed_verwirrt_den_variantenzaehler_nicht(tmp_path, style):
    """Fehlschlaege verschieben den Seed um 1000 -- das darf nicht als
    Variante durchgehen."""
    from goodnews_shorts.models import RenderedImage
    from goodnews_shorts.web import arbeit

    projekt = _projekt_mit_skript(tmp_path)
    projekt.write_images([
        RenderedImage(segment_index=2, path="images/02.png", prompt="x",
                      seed=style.visual.seed_for(2) + 2000, model="m", backend="b", attempts=3),
    ])
    assert arbeit.naechste_variante(projekt, style, 2) == 1


def test_satz_auf_dem_vorschaubild_laesst_sich_setzen_und_leeren(tmp_path):
    """Leer heisst nicht 'kein Text', sondern 'wieder der Titel'."""
    from goodnews_shorts.web import arbeit

    projekt = _projekt_mit_skript(tmp_path)

    assert arbeit.thumbnail_text_setzen(projekt, "  Abholzung  halbiert ") is True
    assert projekt.read_script().thumbnail_text == "Abholzung halbiert"

    # Zweimal derselbe Wert schreibt nichts.
    assert arbeit.thumbnail_text_setzen(projekt, "Abholzung halbiert") is False

    assert arbeit.thumbnail_text_setzen(projekt, "   ") is True
    assert projekt.read_script().thumbnail_text is None


def test_neu_beschriften_kommt_ohne_bildmodell_aus(tmp_path, style):
    """Der Kern der Sache: Nur den Satz zu aendern darf keine Minuten kosten."""
    from PIL import Image

    from goodnews_shorts.web import arbeit

    projekt = _projekt_mit_skript(tmp_path)
    style.branding.logo = ""
    style.typography.overlay_color = "#FFFFFF"
    style.branding.thumbnail_text_box_deckkraft = 0.0

    projekt.thumbnail_roh.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1080, 1920), (0, 0, 0)).save(projekt.thumbnail_roh)

    arbeit.thumbnail_text_setzen(projekt, "Abholzung halbiert")
    assert arbeit.thumbnail_neu_beschriften(projekt, style) is True

    bild = Image.open(projekt.thumbnail).convert("RGB")
    oben = bild.crop((0, 0, 1080, 700))
    assert any(sum(p) > 600 for p in oben.get_flattened_data()), "der Satz fehlt"


def test_ohne_rohbild_wird_nicht_beschriftet(tmp_path, style):
    """Sonst entstuende ein Vorschaubild ohne Motiv."""
    from goodnews_shorts.web import arbeit

    projekt = _projekt_mit_skript(tmp_path)
    assert arbeit.thumbnail_neu_beschriften(projekt, style) is False
    assert not projekt.thumbnail.exists()


def _rendern_mit_attrappen(projekt, style, monkeypatch):
    """rendern() aufrufen, aber nur die Bildentscheidung echt lassen."""
    from goodnews_shorts import export
    from goodnews_shorts.stages import images as s_images
    from goodnews_shorts.stages import metadata as s_metadata
    from goodnews_shorts.stages import render as s_render
    from goodnews_shorts.web import arbeit
    from goodnews_shorts.web.jobs import Job

    gerufen = []
    monkeypatch.setattr(s_images, "run", lambda *a, **k: gerufen.append(k) or [])
    monkeypatch.setattr(s_render, "run_stage", lambda *a, **k: projekt.mp4)
    monkeypatch.setattr(export, "write_all", lambda *a, **k: None)
    monkeypatch.setattr(s_metadata, "build", lambda *a, **k: None)
    monkeypatch.setattr(s_metadata, "write", lambda *a, **k: None)

    arbeit.rendern(Job(projekt=projekt.path.name, was="render"), projekt, style, False)
    return gerufen


def _timeline_ablegen(projekt):
    from datetime import datetime

    from goodnews_shorts.models import TimedSegment, Timeline

    skript = projekt.read_script()
    segmente, cursor = [], 0.0
    for seg in skript.segments:
        segmente.append(TimedSegment(
            index=seg.index, role=seg.role, text=seg.text, punchline=seg.punchline,
            audio_path=f"audio/segment_{seg.index:02d}.wav",
            audio_duration_s=2.0, pause_after_s=0.25, start_s=cursor))
        cursor += 2.25
    projekt.write_timeline(Timeline(segments=segmente, voiceover_path="audio/voiceover.wav",
                                    endcard_duration_s=2.0, measured_at=datetime.now()))
    zustand = projekt.read_state()
    zustand.mark("voice")
    projekt.write_state(zustand)


def test_vorhandene_bilder_werden_nicht_neu_gerechnet(tmp_path, style, monkeypatch):
    """Der Fall aus dem Betrieb: Alle Bilder lagen da, das Zustandsflag fehlte,
    und 'Video bauen' rechnete eine Viertelstunde fuer byteweise dieselben
    Bilder -- der Seed ist deterministisch. Die Dateien entscheiden."""
    projekt = _projekt_mit_skript(tmp_path)
    _timeline_ablegen(projekt)
    for seg in projekt.read_script().segments:
        projekt.segment_image(seg.index).parent.mkdir(parents=True, exist_ok=True)
        projekt.segment_image(seg.index).write_bytes(b"bild")
    projekt.thumbnail.write_bytes(b"vorschau")

    assert not projekt.read_state().done("images"), "Vorbedingung: Flag fehlt"

    gerufen = _rendern_mit_attrappen(projekt, style, monkeypatch)

    assert gerufen == [], "Stufe 5 darf nicht laufen, die Bilder liegen vor"
    # Und das Flag wird nachgezogen, damit der naechste Lauf es gleich sieht.
    assert projekt.read_state().done("images")


def test_fehlende_bilder_werden_gezielt_nachgeholt(tmp_path, style, monkeypatch):
    """Nicht alle neu: Ein abgebrochener Lauf laesst einzelne liegen."""
    projekt = _projekt_mit_skript(tmp_path)
    _timeline_ablegen(projekt)
    segmente = projekt.read_script().segments
    for seg in segmente[:2]:
        projekt.segment_image(seg.index).parent.mkdir(parents=True, exist_ok=True)
        projekt.segment_image(seg.index).write_bytes(b"bild")

    (aufruf,) = _rendern_mit_attrappen(projekt, style, monkeypatch)

    assert aufruf["only"] == [s.index for s in segmente[2:]]
    assert aufruf["mit_thumbnail"] is True, "das Vorschaubild fehlt auch"


def test_nur_die_fehlenden_bilder_werden_nachgeholt(tmp_path):
    """Ein abgebrochener Lauf laesst einzelne liegen -- dann nur diese."""
    from goodnews_shorts.web import arbeit

    projekt = _projekt_mit_skript(tmp_path)
    skript = projekt.read_script()
    for seg in skript.segments[:2]:
        projekt.segment_image(seg.index).parent.mkdir(parents=True, exist_ok=True)
        projekt.segment_image(seg.index).write_bytes(b"bild")

    assert arbeit.fehlende_bilder(projekt, skript) == [
        s.index for s in skript.segments[2:]
    ]


def test_mehrere_varianten_je_bild_eigene_nummer(tmp_path, style, monkeypatch):
    """Die Bilder stehen selten auf demselben Variantenstand -- wer eins
    oefter nachgezogen hat, darf beim Sammellauf nicht zurueckfallen."""
    from goodnews_shorts.models import RenderedImage
    from goodnews_shorts.stages import images as s_images
    from goodnews_shorts.web import arbeit
    from goodnews_shorts.web.jobs import Job

    projekt = _projekt_mit_skript(tmp_path)
    # Bild 2 steht schon auf Variante 3, Bild 3 auf 0.
    projekt.write_images([
        RenderedImage(segment_index=2, path="images/02.png", prompt="x",
                      seed=style.visual.seed_for(2, 3), model="m", backend="b"),
        RenderedImage(segment_index=3, path="images/03.png", prompt="x",
                      seed=style.visual.seed_for(3), model="m", backend="b"),
    ])

    auftraege = []
    monkeypatch.setattr(s_images, "run", lambda *a, **k: auftraege.append(k) or [])
    monkeypatch.setattr(s_images, "thumbnail", lambda *a, **k: auftraege.append(k))

    arbeit.mehrere_varianten(
        Job(projekt=projekt.path.name, was="render"), projekt, style, [2, 3], False
    )

    assert [a["only"] for a in auftraege] == [[2], [3]]
    assert [a["variante"] for a in auftraege] == [4, 1]


def test_sammellauf_nimmt_auch_das_vorschaubild(tmp_path, style, monkeypatch):
    from goodnews_shorts.stages import images as s_images
    from goodnews_shorts.web import arbeit
    from goodnews_shorts.web.jobs import Job

    projekt = _projekt_mit_skript(tmp_path)
    auftraege = []
    monkeypatch.setattr(s_images, "run", lambda *a, **k: auftraege.append(("segment", k)) or [])
    monkeypatch.setattr(s_images, "thumbnail", lambda *a, **k: auftraege.append(("vorschau", k)))

    arbeit.mehrere_varianten(
        Job(projekt=projekt.path.name, was="render"), projekt, style, [0, 2], False
    )

    assert [a[0] for a in auftraege] == ["vorschau", "segment"]


def test_unbekannte_nummern_und_doppelte_fallen_weg(tmp_path, style, monkeypatch):
    """Aus dem Formular kann alles Moegliche kommen."""
    from goodnews_shorts.stages import images as s_images
    from goodnews_shorts.web import arbeit
    from goodnews_shorts.web.jobs import Job

    projekt = _projekt_mit_skript(tmp_path)
    auftraege = []
    monkeypatch.setattr(s_images, "run", lambda *a, **k: auftraege.append(k) or [])

    ergebnis = arbeit.mehrere_varianten(
        Job(projekt=projekt.path.name, was="render"), projekt, style, [2, 2, 99, -1], False
    )

    assert [a["only"] for a in auftraege] == [[2]], "doppelte und unbekannte raus"
    assert "1" in ergebnis


def test_leere_auswahl_rechnet_nichts(tmp_path, style, monkeypatch):
    from goodnews_shorts.stages import images as s_images
    from goodnews_shorts.web import arbeit
    from goodnews_shorts.web.jobs import Job

    projekt = _projekt_mit_skript(tmp_path)
    monkeypatch.setattr(s_images, "run", lambda *a, **k: pytest.fail("darf nicht laufen"))

    assert arbeit.mehrere_varianten(
        Job(projekt=projekt.path.name, was="render"), projekt, style, [], False
    ) == "nichts ausgewaehlt"


def test_veralteter_serverprozess_wird_gemeldet(tmp_path, style):
    """Dreimal hat ein zwei Tage alter Prozess mit altem Code gebaut, ohne
    dass es jemand sehen konnte."""
    from goodnews_shorts.web.app import _veraltet_seit

    # Prozess angeblich vor langer Zeit gestartet -- alles ist neuer.
    assert "Änderungen nicht" in _veraltet_seit(0.0, style)
    assert "launchctl kickstart" in _veraltet_seit(0.0, style)
    assert "shorts web" in _veraltet_seit(0.0, style)

    # Prozess gerade eben gestartet -- nichts ist neuer.
    import time

    assert _veraltet_seit(time.time() + 60, style) == ""


def test_promptseite_zeigt_den_kopierbaren_teil(style):
    """Menuepunkt Prompt: genau der Teil ab 'Ab hier kopieren', nicht die Hinweise davor."""
    import html

    from fastapi.testclient import TestClient

    from goodnews_shorts.web.app import PROMPT_MARKE, erstelle_app

    datei = (style.root / "prompts" / "manuell.md").read_text(encoding="utf-8")
    assert PROMPT_MARKE in datei, "Marke umbenannt? Dann kopiert die Seite die Hinweise mit."
    seite = html.unescape(TestClient(erstelle_app(style)).get("/prompt").text)
    teil = datei.split(PROMPT_MARKE, 1)[1].strip()
    assert teil in seite
    assert "Diesen Text zusammen mit dem Artikel" not in seite, "Hinweis fuer Menschen"
    assert 'id="prompt-kopieren"' in seite


def test_promptseite_haengt_den_artikel_an_und_das_einlesen_nimmt_ihn_mit(
    style, tmp_path, monkeypatch
):
    """Ohne Text schrieb die KI Allgemeines -- der Artikel muss mit in den Prompt."""
    import html
    import shutil
    from datetime import date, datetime

    from fastapi.testclient import TestClient

    from goodnews_shorts.models import Article
    from goodnews_shorts.project import Project
    from goodnews_shorts.stages import extract
    from goodnews_shorts.web.app import erstelle_app

    shutil.copytree(style.root / "prompts", tmp_path / "prompts")
    object.__setattr__(style, "root", tmp_path)
    url = "https://example.org/ungarn"
    artikel = Article(url=url, title="Ungarn streicht Passagen", sitename="DW",
                      text="Die Tisza-Fraktion stimmte mit Zwei-Drittel-Mehrheit.",
                      published=date(2026, 10, 14), fetched_at=datetime.now())
    monkeypatch.setattr(extract, "extract", lambda u, **_: artikel)
    client = TestClient(erstelle_app(style), follow_redirects=False)

    seite = html.unescape(client.get("/prompt", params={"url": url}).text)
    assert "Die Tisza-Fraktion stimmte mit Zwei-Drittel-Mehrheit." in seite
    assert "Quelle: DW -- https://example.org/ungarn" in seite

    # Die KI schreibt den Link gern als Markdown zurueck.
    daten = json.loads(json.dumps(GUELTIG))
    daten["quelle"]["url"] = f"[{url}]({url})"
    antwort = client.post("/import", data={"eingefuegt": json.dumps(daten)})
    name = antwort.headers["location"].split("/")[-1]
    gespeichert = Project(tmp_path / "output" / name).read_article()
    assert gespeichert.text == artikel.text


@pytest.mark.parametrize("datei", ["manuell.md", "script_system.md"])
def test_nummerierte_listen_im_prompt_zaehlen_lueckenlos(datei):
    """Zweimal "17." in der Pruefliste fiel am 29.10.2026 erst beim Lesen auf."""
    import re
    from pathlib import Path

    text = (Path(__file__).parent.parent / "prompts" / datei).read_text(encoding="utf-8")
    vorher = 0
    for zeile in text.splitlines():
        if m := re.match(r"(\d+)\. ", zeile):
            nummer = int(m.group(1))
            if nummer != 1:
                assert nummer == vorher + 1, f"{datei}: {nummer}. folgt auf {vorher}."
            vorher = nummer
