"""Die Struktur-Invarianten. Wenn diese Tests fallen, ist die Dramaturgie kaputt."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from goodnews_shorts.models import Script, Segment, SegmentRole, TimedSegment, Timeline
from goodnews_shorts.umlaute import ersatzschreibungen

from .conftest import make_script


def test_gueltiges_skript(script):
    assert script.punchline_index == 5
    assert script.word_count > 0
    assert script.segments[0].role is SegmentRole.HOOK


def test_pointe_muss_letztes_segment_sein():
    s = make_script()
    # Pointe auf das vorletzte Segment schieben
    s.segments[4].punchline = False
    s.segments[3].punchline = True
    with pytest.raises(ValidationError, match="Pointe muss das letzte Segment sein"):
        Script(**s.model_dump())


def test_genau_eine_pointe():
    s = make_script()
    s.segments[0].punchline = True
    with pytest.raises(ValidationError, match="Genau ein Segment"):
        Script(**s.model_dump())


def test_keine_pointe_ist_ungueltig():
    s = make_script()
    s.segments[4].punchline = False
    with pytest.raises(ValidationError, match="Genau ein Segment"):
        Script(**s.model_dump())


def test_erstes_segment_muss_hook_sein():
    s = make_script()
    s.segments[0].role = SegmentRole.SITUATION
    with pytest.raises(ValidationError, match="Rolle 'hook'"):
        Script(**s.model_dump())


def test_indizes_muessen_lueckenlos_sein():
    s = make_script()
    s.segments[2].index = 9
    with pytest.raises(ValidationError, match="lueckenlos"):
        Script(**s.model_dump())


def test_segment_kennt_keine_timecodes():
    """Die zentrale Designentscheidung: erfundene Zeiten sind strukturell unmoeglich."""
    felder = set(Segment.model_fields)
    for verboten in ("start", "start_s", "end", "end_s", "duration", "duration_s", "timecode"):
        assert verboten not in felder, f"Segment darf kein Feld {verboten!r} haben"


def test_timeline_rechnet_pausen_in_die_bilddauer():
    """Der Untertitel endet mit dem Sprechen, das Bild laeuft durch die Pause."""
    seg = TimedSegment(
        index=1,
        role=SegmentRole.HOOK,
        text="Test",
        punchline=False,
        audio_path="a.wav",
        audio_duration_s=2.0,
        pause_after_s=0.7,
        start_s=0.0,
    )
    assert seg.speech_end_s == pytest.approx(2.0)
    assert seg.end_s == pytest.approx(2.7)

    tl = Timeline(segments=[seg], voiceover_path="v.wav", endcard_duration_s=2.0)
    assert tl.speech_end_s == pytest.approx(2.0)
    assert tl.video_duration_s == pytest.approx(4.7)


def test_testdaten_benutzen_echte_umlaute(script, article):
    """Die Vorlage muss deutsch sein, nicht ASCII-Ersatz.

    Ausgeloest durch einen echten Fehler: die Vorlage schrieb durchgehend 'ue'
    statt 'ü'. Piper spricht das brav als 'u-e' -- aus 'zurueck' wird
    'zu-ru-eck'. Die Stimme war unschuldig, die Testdaten waren es nicht.

    Geprueft wird auf eindeutige Ersatzschreibungen, nicht auf die blossen
    Buchstabenfolgen: 'Bauern' enthaelt voellig zu Recht ein 'ue', 'muss' ein
    'ss'. Die Liste steht in goodnews_shorts.umlaute -- dieselbe, mit der
    Stufe 4 zur Laufzeit warnt.
    """
    texte = [s.text for s in script.segments] + [script.title, script.description]
    for text in texte:
        assert not ersatzschreibungen(text), (
            f"{ersatzschreibungen(text)} in {text!r} -- echte Umlaute verwenden, "
            "sonst liest die Stimme den Ersatz vor"
        )

    assert any(u in " ".join(texte) for u in "äöüß"), "ein deutsches Skript ohne Umlaute?"
    assert any(u in article.text for u in "äöüß"), "Artikeltext ohne Umlaute ist unrealistisch"


def test_ersatzschreibungen_treffen_nur_echte_faelle():
    """Die Erkennung darf nicht an gueltigem Deutsch anschlagen.

    Sonst gewoehnt man sich die Warnung ab -- und dann faellt der echte Fall
    wieder erst beim Anhoeren auf.
    """
    assert ersatzschreibungen("Eine Art kehrt zurueck.") == ["zurueck"]
    assert ersatzschreibungen("Von 39.000 auf ueber 1,9 Millionen.") == ["ueber"]

    # Gueltiges Deutsch mit denselben Buchstabenfolgen.
    for sauber in (
        "Kasachstans Bauern klagen jetzt.",
        "Ein Problem, das man erst haben muss.",
        "Die neue Steuer trifft die Feuerwehr.",
        "Eine Art kehrt zurück, und niemand hat es gemerkt.",
    ):
        assert ersatzschreibungen(sauber) == [], sauber


def test_ersatzschreibungen_aus_dem_e_auto_skript():
    """Am 07.10.2026 rutschten 'guenstiger' und 'endgueltig' durch die Warnung."""
    from goodnews_shorts.umlaute import ersatzschreibungen

    assert ersatzschreibungen("in der Anschaffung guenstiger") == ["guenstig"]
    assert ersatzschreibungen("seine Mehrheit endgueltig") == ["gueltig"]
    assert ersatzschreibungen("Die Bauern schützen das Feuer vor Steuern") == []
