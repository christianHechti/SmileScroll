"""Stufe 2 mit gemockten API-Antworten."""

from __future__ import annotations

import pytest

from goodnews_shorts.errors import AbgeschnittenError, ScriptError, UngueltigeAntwortError
from goodnews_shorts.models import SegmentRole
from goodnews_shorts.stages import script as s_script
from goodnews_shorts.stages.script import ScriptDraft, SegmentDraft

from .conftest import make_script


def _draft_from(script) -> ScriptDraft:
    return ScriptDraft(
        slug=script.slug,
        title=script.title,
        description=script.description,
        hashtags=script.hashtags,
        segments=[
            SegmentDraft(
                role=s.role, text=s.text, image_prompt=s.image_prompt, punchline=s.punchline
            )
            for s in script.segments
        ],
        thumbnail_text=script.thumbnail_text or "Saiga gerettet",
        ranking_titel=script.ranking_titel or "Saiga wieder da",
    )


def _mock(monkeypatch, *drafts):
    """Liefert die Entwuerfe der Reihe nach und protokolliert die Anfragen."""
    calls = []

    def fake(**kwargs):
        calls.append(kwargs)
        return drafts[min(len(calls) - 1, len(drafts) - 1)]

    monkeypatch.setattr(s_script, "structured", fake)
    return calls


@pytest.fixture(autouse=True)
def _spanne_zum_testskript(style):
    """Die Segmentspanne an make_script koppeln, nicht an den Kanal.

    Diese Tests pruefen die Beanstandungs- und Wiederholungslogik, nicht die
    Redaktionsvorgabe. Ohne diese Klammer schlagen sie fehl, sobald jemand
    structure.segments in style.yaml aendert -- so geschehen beim Wechsel von
    fuenf auf neun Bilder. Dasselbe gilt fuer das Wortbudget (Wechsel auf
    die kurze Fassung, 13.10.2026).
    """
    muster = make_script()
    n = len(muster.segments)
    style.structure.segments = (n, n + 2)
    style.structure.word_budget = (muster.word_count - 5, muster.word_count + 5)


def test_erfolgreicher_durchlauf(monkeypatch, article, style):
    gut = make_script()
    calls = _mock(monkeypatch, _draft_from(gut))

    result = s_script.generate(article, style)

    assert len(calls) == 1
    assert result.punchline_index == len(result.segments)
    assert result.source_url == article.url
    assert result.slug == gut.slug


def test_leere_antwort_wird_neu_versucht(monkeypatch, article, style):
    """sw-coder-medium lieferte 2 von 8 Mal leeren Inhalt (23.11.2026)."""
    gut = _draft_from(make_script())
    calls = []

    def fake(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise UngueltigeAntwortError("Das Modell hat keine schema-konforme Antwort geliefert.")
        return gut

    monkeypatch.setattr(s_script, "structured", fake)
    result = s_script.generate(article, style)
    assert len(calls) == 2
    assert result.slug == gut.slug


def test_abgeschnittene_antwort_wird_neu_versucht(monkeypatch, article, style):
    """Bis zur Token-Grenze gedacht (11.12.2026): beim zweiten Anlauf meist gut."""
    gut = _draft_from(make_script())
    calls = []

    def fake(**kwargs):
        calls.append(kwargs)
        if len(calls) < 3:
            raise AbgeschnittenError("Die Antwort wurde bei 32000 Tokens abgeschnitten.")
        return gut

    monkeypatch.setattr(s_script, "structured", fake)
    assert s_script.generate(article, style).slug == gut.slug
    assert len(calls) == 3


def test_skript_nimmt_das_eigene_modell(monkeypatch, article, style):
    calls = _mock(monkeypatch, _draft_from(make_script()))
    style.llm.skript_modell = "skript-modell"
    style.llm.skript_max_tokens = 32000
    s_script.generate(article, style)
    assert calls[0]["model"] == "skript-modell"
    assert calls[0]["max_tokens"] == 32000


def test_ohne_skriptmodell_gilt_model(style):
    style.llm.skript_modell = ""
    style.llm.skript_max_tokens = 0
    assert style.llm.skript_model == style.llm.model
    assert style.llm.skript_tokens == style.llm.max_tokens


def test_wortbudget_wird_beanstandet_und_neu_versucht(monkeypatch, article, style):
    """Erster Entwurf zu lang, zweiter passt -- das Modell bekommt die Ruege zu sehen."""
    zu_lang = make_script()
    zu_lang.segments[1].text = " ".join(["Wort"] * 200)
    calls = _mock(monkeypatch, _draft_from(zu_lang), _draft_from(make_script()))

    result = s_script.generate(article, style)

    assert len(calls) == 2, "nach einer Beanstandung muss erneut angefragt werden"
    assert "beanstandet" in calls[1]["user"]
    assert "Wortbudget" in calls[1]["user"]
    lo, hi = style.structure.word_budget
    assert lo <= result.word_count <= hi


def test_hook_zu_lang_wird_beanstandet(monkeypatch, article, style):
    zu_lang = make_script()
    zu_lang.segments[0].text = " ".join(["Wort"] * 20)
    calls = _mock(monkeypatch, _draft_from(zu_lang), _draft_from(make_script()))

    s_script.generate(article, style)

    assert "Hook" in calls[1]["user"]


def test_aufgabe_nach_drei_fehlversuchen(monkeypatch, article, style):
    kaputt = make_script()
    kaputt.segments[1].text = " ".join(["Wort"] * 200)
    calls = _mock(monkeypatch, _draft_from(kaputt))

    with pytest.raises(ScriptError, match="Nach 3 Versuchen"):
        s_script.generate(article, style)
    assert len(calls) == 3


def test_strukturfehler_wird_zurueckgemeldet(monkeypatch, article, style):
    """Ein Entwurf ohne Pointe darf nicht durchrutschen."""
    ohne_pointe = _draft_from(make_script())
    ohne_pointe.segments[-1].punchline = False
    ohne_pointe.segments[-1].role = SegmentRole.TURN
    calls = _mock(monkeypatch, ohne_pointe, _draft_from(make_script()))

    s_script.generate(article, style)

    assert len(calls) == 2
    assert "punchline" in calls[1]["user"].lower()


def test_vergessene_pointenmarkierung_wird_ergaenzt(monkeypatch, article, style):
    """Rolle punchline ohne Haken: eindeutig, kein neuer Versuch (sw-gemma)."""
    ohne_haken = _draft_from(make_script())
    ohne_haken.segments[-1].punchline = False
    calls = _mock(monkeypatch, ohne_haken)

    skript = s_script.generate(article, style)

    assert len(calls) == 1
    assert skript.segments[-1].punchline is True


def test_zu_kurz_nennt_die_fehlenden_woerter(monkeypatch, article, style):
    kurz = make_script()
    for seg in kurz.segments[1:]:
        seg.text = "Kurz."
    calls = _mock(monkeypatch, _draft_from(kurz), _draft_from(make_script()))

    s_script.generate(article, style)

    assert len(calls) == 2
    assert "Es fehlen mindestens" in calls[1]["user"]
    assert "Ziel: rund" in calls[0]["user"]


def test_kuerzungsdurchlauf(monkeypatch, style):
    lang = make_script()
    kurz = make_script()
    kurz.segments[1].text = "Wilderei dezimierte die Art auf sechs Prozent."
    kurz.segments[3].text = "Die IUCN nennt es eine Rekord-Erholung."
    _mock(monkeypatch, _draft_from(kurz))

    result = s_script.shorten(lang, style, overshoot_s=2.5)

    assert result.word_count < lang.word_count
    assert result.revision == lang.revision + 1
    # Bilder bleiben, sie sind schon erzeugt und bezahlt.
    assert [s.image_prompt for s in result.segments] == [s.image_prompt for s in lang.segments]
    # Die Pointe bleibt unangetastet.
    assert result.segments[-1].punchline is True


def test_kuerzung_ohne_wirkung_ist_ein_fehler(monkeypatch, style):
    lang = make_script()
    _mock(monkeypatch, _draft_from(lang))
    with pytest.raises(ScriptError, match="nichts gekuerzt"):
        s_script.shorten(lang, style, overshoot_s=2.0)


def test_freigabefassung_und_rueckuebernahme(tmp_path, script):
    """Der Zwischenstopp taugt nur, wenn Aenderungen an script.md ankommen."""
    md = tmp_path / "script.md"
    s_script.write_markdown(script, md)
    text = md.read_text(encoding="utf-8")
    assert script.segments[0].text in text
    assert "POINTE" in text

    md.write_text(
        text.replace(script.segments[2].text, "Von 39.000 auf 1,9 Millionen Tiere."),
        encoding="utf-8",
    )
    updated, changed = s_script.read_markdown_edits(md, script)

    assert changed == [3]
    assert updated.segments[2].text == "Von 39.000 auf 1,9 Millionen Tiere."
    assert updated.revision == script.revision + 1
    # Alles andere bleibt unangetastet.
    assert updated.segments[2].image_prompt == script.segments[2].image_prompt
    assert updated.segments[0].text == script.segments[0].text


def test_unveraenderte_freigabefassung_aendert_nichts(tmp_path, script):
    md = tmp_path / "script.md"
    s_script.write_markdown(script, md)
    updated, changed = s_script.read_markdown_edits(md, script)
    assert changed == []
    assert updated is script


def test_api_weg_traegt_die_vorschaubild_felder_durch():
    """Frueher kannte ScriptDraft sie nicht -- ueber einen hochgeladenen
    Artikel entstand deshalb nie ein Vorschaubild."""
    from datetime import datetime

    from goodnews_shorts.models import Article
    from goodnews_shorts.stages.script import ScriptDraft, SegmentDraft, _to_script

    entwurf = ScriptDraft(
        slug="amazonas-abholzung",
        title="Amazonas: Abholzung auf neuem Tiefstand",
        description="Zwei Sätze fürs Uploadfeld.",
        hashtags=["amazonas"],
        thumbnail_prompt="one enormous rainforest tree crown close up",
        thumbnail_text="Abholzung so niedrig wie seit 10 Jahren nicht",
        segments=[
            SegmentDraft(role="hook", text="Die Abholzung fällt auf ein neues Tief.",
                         image_prompt="a ranger inspecting dense green foliage"),
            SegmentDraft(role="punchline", text="Naturschutz kehrt den Trend um.",
                         image_prompt="a volunteer planting a seedling in dark soil",
                         punchline=True),
        ],
    )
    artikel = Article(url="https://example.org/a", title="A", text="x",
                      fetched_at=datetime.now())

    skript = _to_script(entwurf, artikel, revision=0)

    assert skript.thumbnail_prompt == "one enormous rainforest tree crown close up"
    assert skript.thumbnail_text == "Abholzung so niedrig wie seit 10 Jahren nicht"


def test_leere_vorschaubild_felder_werden_zu_none():
    """Ein Modell, das die Felder als leeren String liefert, darf Stufe 5
    nicht dazu bringen, ein Bild aus dem Nichts zu rechnen."""
    from datetime import datetime

    from goodnews_shorts.models import Article
    from goodnews_shorts.stages.script import ScriptDraft, SegmentDraft, _to_script

    entwurf = ScriptDraft(
        slug="x-y", title="T", description="D", hashtags=[],
        thumbnail_prompt="   ", thumbnail_text="",
        segments=[
            SegmentDraft(role="hook", text="Eins.", image_prompt="a tap on a post"),
            SegmentDraft(role="punchline", text="Zwei.", image_prompt="a woman with a pot",
                         punchline=True),
        ],
    )
    skript = _to_script(entwurf, Article(url="u", title="A", text="x",
                                         fetched_at=datetime.now()), revision=0)

    assert skript.thumbnail_prompt is None
    assert skript.thumbnail_text is None


def test_ohne_artikeltext_kein_skript(monkeypatch, article, style):
    """Sonst erfindet das Modell den Inhalt aus der Ueberschrift."""
    calls = _mock(monkeypatch, _draft_from(make_script()))
    leer = article.model_copy(update={"text": ""})
    with pytest.raises(ScriptError, match="Artikeltext"):
        s_script.generate(leer, style)
    assert calls == []


def test_skript_vermerkt_die_prompt_fassung(monkeypatch, article, style):
    """Ohne die Fassung laesst sich keine Plattformzahl einem Prompt zuordnen."""
    _mock(monkeypatch, _draft_from(make_script()))

    result = s_script.generate(article, style)

    erwartet = s_script.prompt_fassung(
        style.asset(s_script.PROMPT_FILE).read_text(encoding="utf-8")
    )
    assert erwartet is not None, "script_system.md hat keinen Kopf 'Version N'"
    assert result.prompt_fassung == erwartet


def test_beide_prompts_tragen_dieselbe_fassung(style):
    """API-Weg und Handbetrieb sollen denselben Text tragen -- und dieselbe Nummer,
    sonst liefert der Vergleich je Fassung zwei Reihen fuer einen Prompt."""
    system = style.asset(s_script.PROMPT_FILE).read_text(encoding="utf-8")
    manuell = style.asset("prompts/manuell.md").read_text(encoding="utf-8")
    assert s_script.prompt_fassung(manuell) == s_script.prompt_fassung(system)


def test_fassung_aus_dem_kopfkommentar():
    assert s_script.prompt_fassung("# Titel\n\n<!-- Version 7. Text -->") == 7
    assert s_script.prompt_fassung("# Titel ohne Angabe") is None


def test_rueckuebernahme_behaelt_vorschaubild_und_fassung(tmp_path):
    script = make_script(
        thumbnail_prompt="a steppe", thumbnail_text="Saiga gerettet", prompt_fassung=21
    )
    md = tmp_path / "script.md"
    s_script.write_markdown(script, md)
    md.write_text(
        md.read_text(encoding="utf-8").replace(script.segments[2].text, "Ganz neuer Satz."),
        encoding="utf-8",
    )

    updated, changed = s_script.read_markdown_edits(md, script)

    assert changed == [3]
    assert updated.thumbnail_prompt == "a steppe"
    assert updated.thumbnail_text == "Saiga gerettet"
    assert updated.prompt_fassung == 21


def test_fehlender_tafelsatz_wird_neu_versucht(monkeypatch, article, style):
    gut = _draft_from(make_script())
    ohne = gut.model_copy(update={"thumbnail_text": None})
    calls = _mock(monkeypatch, ohne, gut)

    skript = s_script.generate(article, style)

    assert len(calls) == 2
    assert "thumbnail_text" in calls[1]["user"]
    assert skript.thumbnail_text == "Saiga gerettet"


def test_ohne_tafelsatz_bleibt_das_skript_brauchbar(monkeypatch, article, style):
    """Laesst das Modell das Feld dreimal weg, gibt es trotzdem ein Skript."""
    ohne = _draft_from(make_script()).model_copy(update={"ranking_titel": ""})
    calls = _mock(monkeypatch, ohne)

    skript = s_script.generate(article, style)

    assert len(calls) == s_script.MAX_ATTEMPTS
    assert skript.ranking_titel is None


def test_ersatzschreibung_des_modells_bekommt_umlaute(monkeypatch, article, style):
    """Ruanda-Skript, 11.12.2026: "fuer", "waehrend", "zurueck"."""
    entwurf = _draft_from(make_script()).model_copy(
        update={"title": "Medikament fuer sechs Monate", "thumbnail_text": "Zurueck im Leben"}
    )
    _mock(monkeypatch, entwurf)

    skript = s_script.generate(article, style)

    assert skript.title == "Medikament für sechs Monate"
    assert skript.thumbnail_text == "Zurück im Leben"


def test_eigennamen_bleiben_ohne_ersatzschreibung(monkeypatch, article, style):
    entwurf = _draft_from(make_script()).model_copy(update={"title": "Venezuela pflanzt Bäume"})
    _mock(monkeypatch, entwurf)

    assert s_script.generate(article, style).title == "Venezuela pflanzt Bäume"
