"""Untertitel: Umbruch, Aufteilung, Zeiten.

Der Fehler, der diese Tests ausgeloest hat: 57 Zeichen passen rechnerisch in
zwei Zeilen zu 30, brauchen nach dem Umbruch an Wortgrenzen aber drei.
Geprueft wird deshalb das Umbruchergebnis, nicht die Zeichenzahl.
"""

from __future__ import annotations

import pytest

from goodnews_shorts.models import SegmentRole, TimedSegment, Timeline
from goodnews_shorts.render_text import pixel_measure
from goodnews_shorts.subtitles import (
    build_cues,
    fits,
    split_for_display,
    wrap,
    write_ass,
    write_srt,
)

# Zeichenbasiertes Mass fuer die reinen Umbruchtests.
Z = len


def test_kurzer_text_bleibt_einzeilig():
    assert wrap("Kurz und knapp.", Z, 30, 2) == ["Kurz und knapp."]


def test_umbruch_haelt_zeilenlaenge_ein():
    text = "In den fruehen Neunzigern lebte noch eine Million Saigas."
    for line in wrap(text, Z, 30, 2):
        assert len(line) <= 30


def test_zeilen_werden_ausbalanciert():
    lines = wrap("Dann kam der Schutz und alles wurde besser", Z, 30, 2)
    assert len(lines) == 2
    assert abs(len(lines[0]) - len(lines[1])) <= 8


def test_fits_misst_den_umbruch_nicht_die_zeichenzahl():
    text = "In den fruehen Neunzigern lebte noch eine Million Saigas."
    assert len(text) <= 60, "Vorbedingung: rechnerisch passt es in zwei Zeilen zu 30"
    assert not fits(text, Z, 30, 2), "nach dem Umbruch braucht es aber drei Zeilen"


def test_langer_text_wird_aufgeteilt():
    text = (
        "Die Weltnaturschutzunion nennt es eine der erfolgreichsten Erholungen "
        "eines Landsaeugetiers ueberhaupt. Zwei Jahrzehnte Arbeit."
    )
    pieces = split_for_display(text, Z, 30, 2)
    assert len(pieces) > 1
    for piece in pieces:
        assert fits(piece, Z, 30, 2)


def test_jede_einblendung_haelt_das_limit_ein(style):
    """Der eigentliche Vertrag: keine Einblendung ueberschreitet max_lines."""
    typo = style.typography
    texte = [
        "Eine Art kehrt zurueck, und niemand hat es gemerkt.",
        "In den fruehen Neunzigern lebte noch eine Million Saigas. "
        "Nach der Sowjetunion dezimierte Wilderei sie auf sechs Prozent.",
        "Die Rettung hat so gut funktioniert, dass Kasachstans Bauern jetzt "
        "ueber die Herden klagen. Ein Problem, das man erst haben muss.",
    ]
    for text in texte:
        for piece in split_for_display(text, Z, typo.max_chars_per_line, typo.max_lines):
            lines = wrap(piece, Z, typo.max_chars_per_line, typo.max_lines)
            assert len(lines) <= typo.max_lines, f"{lines} hat zu viele Zeilen"
            for line in lines:
                assert len(line) <= typo.max_chars_per_line


def _timeline() -> Timeline:
    segs = [
        TimedSegment(
            index=1,
            role=SegmentRole.HOOK,
            text="Eine Art kehrt zurueck, und niemand hat es gemerkt.",
            punchline=False,
            audio_path="audio/segment_01.wav",
            audio_duration_s=3.0,
            pause_after_s=0.25,
            start_s=0.0,
        ),
        TimedSegment(
            index=2,
            role=SegmentRole.PUNCHLINE,
            text=(
                "Die Rettung hat so gut funktioniert, dass Kasachstans Bauern jetzt "
                "ueber die Herden klagen."
            ),
            punchline=True,
            audio_path="audio/segment_02.wav",
            audio_duration_s=6.0,
            pause_after_s=0.0,
            start_s=3.25,
        ),
    ]
    return Timeline(segments=segs, voiceover_path="audio/voiceover.wav")


def test_einblendungen_bleiben_in_den_segmentgrenzen(style):
    """Die Aufteilung innerhalb eines Segments darf dessen Grenzen nicht verlassen."""
    tl = _timeline()
    cues = build_cues(tl, style)

    for seg in tl.segments:
        eigene = [c for c in cues if c.segment_index == seg.index]
        assert eigene, f"Segment {seg.index} ohne Untertitel"
        assert eigene[0].start_s == pytest.approx(seg.start_s)
        # Der Untertitel endet mit dem Sprechen, nicht mit dem Bild.
        assert eigene[-1].end_s == pytest.approx(seg.speech_end_s)
        for a, b in zip(eigene, eigene[1:], strict=False):
            assert a.end_s <= b.start_s + 1e-6


def test_einblendungen_ueberlappen_nicht(style):
    cues = build_cues(_timeline(), style)
    for a, b in zip(cues, cues[1:], strict=False):
        assert a.end_s <= b.start_s + 1e-6


def test_pointe_bleibt_markiert(style):
    cues = build_cues(_timeline(), style)
    assert any(c.punchline for c in cues)


def test_srt_format(tmp_path, style):
    path = write_srt(build_cues(_timeline(), style), tmp_path / "subtitles.srt")
    text = path.read_text(encoding="utf-8")
    assert text.startswith("1\n")
    assert "00:00:00,000 --> " in text
    assert "-->" in text


def test_ass_enthaelt_kanalschrift_und_sicherheitszonen(tmp_path, style):
    path = write_ass(build_cues(_timeline(), style), tmp_path / "subtitles.ass", style)
    text = path.read_text(encoding="utf-8")

    assert style.typography.font_name in text
    assert f"PlayResX: {style.visual.width}" in text
    assert f"PlayResY: {style.visual.height}" in text

    # Der untere Rand muss die untere Sicherheitszone freihalten.
    x0, y0, x1, y1 = style.safe_zones.box_px(style.visual.width, style.visual.height)
    style_line = next(z for z in text.splitlines() if z.startswith("Style: Kanal"))
    margin_v = int(style_line.split(",")[-2])
    assert margin_v == style.visual.height - y1
    assert margin_v > 0, "ohne unteren Rand liegt der Text auf der Bedienleiste"


def test_pixelumbruch_bleibt_in_der_sicherheitszone(style):
    """Der Vertrag von M6a: kein Text laeuft aus dem erlaubten Band heraus."""
    breite, limit = pixel_measure(style)
    cues = build_cues(_timeline(), style, breite, limit)

    x0, _, x1, _ = style.safe_zones.box_px(style.visual.width, style.visual.height)
    assert limit <= x1 - x0, "die Grenze darf die Zone nicht ueberschreiten"

    for cue in cues:
        assert len(cue.lines) <= style.typography.max_lines
        for line in cue.lines:
            assert breite(line) <= limit, f"{line!r} ist zu breit fuer die Sicherheitszone"


# ---------------------------------------------------------------------------
# Wort-fuer-Wort-Hervorhebung
# ---------------------------------------------------------------------------


def _cue(text: str, start=0.0, ende=4.0):
    from goodnews_shorts.subtitles import Cue

    return Cue(start_s=start, end_s=ende, lines=text.split(" | "), segment_index=1)


def test_wort_cues_decken_dieselbe_zeit_ab():
    """Die Summe der Wortzeiten muss die Einblendung genau ausfuellen --
    sonst blitzt zwischendurch nichts oder es ueberlappt."""
    from goodnews_shorts.subtitles import wort_cues

    original = _cue("Solarzellen über | Parkplätzen", 2.0, 6.0)
    fein = wort_cues([original])

    assert len(fein) == 3
    assert fein[0].start_s == pytest.approx(2.0)
    assert fein[-1].end_s == pytest.approx(6.0)
    for a, b in zip(fein, fein[1:], strict=False):
        assert a.end_s == pytest.approx(b.start_s), "keine Luecke, keine Ueberlappung"


def test_jedes_wort_wird_genau_einmal_betont():
    from goodnews_shorts.subtitles import wort_cues

    fein = wort_cues([_cue("eins zwei | drei vier")])
    assert [c.betont for c in fein] == [0, 1, 2, 3]
    # Der angezeigte Text bleibt derselbe, nur die Betonung wandert.
    assert all(c.lines == ["eins zwei", "drei vier"] for c in fein)


def test_einzelnes_wort_bleibt_unveraendert():
    """Ohne zweites Wort gibt es nichts hervorzuheben."""
    from goodnews_shorts.subtitles import wort_cues

    original = _cue("Hallo")
    (fein,) = wort_cues([original])
    assert fein is original
    assert fein.betont is None


def test_laengere_woerter_bekommen_mehr_zeit():
    """Dieselbe Naeherung, die build_cues schon fuer Segmentteile benutzt."""
    from goodnews_shorts.subtitles import wort_cues

    kurz, lang = wort_cues([_cue("ab abcdefgh", 0.0, 10.0)])
    assert (kurz.end_s - kurz.start_s) < (lang.end_s - lang.start_s)


def test_srt_bleibt_grob(tmp_path, style):
    """66 Eintraege je Video waeren im Uploadfeld unsinnig."""
    from goodnews_shorts.subtitles import wort_cues, write_srt

    grob = [_cue("Solarzellen über | Parkplätzen", 0.0, 4.0)]
    fein = wort_cues(grob)
    assert len(fein) > len(grob)

    pfad = write_srt(grob, tmp_path / "u.srt")
    assert pfad.read_text(encoding="utf-8").count("-->") == 1
