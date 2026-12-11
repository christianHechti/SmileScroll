"""Wo die Untertitel im Bild stehen -- gemessen, nicht angenommen.

Ausgeloest durch einen echten Fehler: Zentriert wurde in der Mitte der
*Sicherheitszone*. Die ist wegen der TikTok-Buttonleiste (right 0.82) nach
links versetzt, also stand der Text 70 px zu weit links -- sichtbar, aber von
keinem Test bemerkt, weil keiner die Position geprueft hat.

Gemessen wird an den erzeugten Pixeln, nicht an Zwischenwerten: Die Ebene ist
bildschirmfuellend und transparent, die belegten Spalten verraten die Lage.
"""

from __future__ import annotations

import pytest

from goodnews_shorts.render_text import render_cue
from goodnews_shorts.subtitles import Cue

PIL = pytest.importorskip("PIL")


def _belegte_spalten(pfad) -> tuple[int, int]:
    """(erste, letzte) Spalte, in der ueberhaupt etwas sichtbar ist."""
    from PIL import Image

    with Image.open(pfad) as img:
        alpha = img.convert("RGBA").getchannel("A")
        kasten = alpha.getbbox()
    assert kasten is not None, "die Ebene ist vollstaendig leer"
    return kasten[0], kasten[2]


def _mitte(pfad) -> float:
    links, rechts = _belegte_spalten(pfad)
    return (links + rechts) / 2


def test_untertitel_stehen_in_der_bildmitte(style, tmp_path):
    cue = Cue(start_s=0.0, end_s=1.0, lines=["Kühlschränken", "und Spraydosen."], segment_index=2)
    pfad = render_cue(cue, style, tmp_path / "cue.png")

    mitte = _mitte(pfad)
    bild_mitte = style.visual.width / 2

    # Ein paar Pixel Toleranz: Schattenversatz und Kontur sind nicht symmetrisch.
    assert abs(mitte - bild_mitte) <= 8, (
        f"Untertitel bei {mitte:.0f} statt {bild_mitte:.0f} -- "
        "vermutlich wieder in der Sicherheitszone statt im Bild zentriert"
    )


def test_kurze_und_lange_zeile_stehen_gleich_mittig(style, tmp_path):
    """Die Breite darf die Mitte nicht verschieben."""
    kurz = Cue(start_s=0.0, end_s=1.0, lines=["Ja."], segment_index=1)
    lang = Cue(start_s=0.0, end_s=1.0, lines=["Zwei Jahrzehnte"], segment_index=1)

    m_kurz = _mitte(render_cue(kurz, style, tmp_path / "kurz.png"))
    m_lang = _mitte(render_cue(lang, style, tmp_path / "lang.png"))

    assert abs(m_kurz - m_lang) <= 8, f"kurz bei {m_kurz:.0f}, lang bei {m_lang:.0f}"


def test_untertitel_bleiben_in_der_sicherheitszone(style, tmp_path):
    """Die Buttonleiste rechts darf nichts verdecken -- auch bei langem Text."""
    cue = Cue(
        start_s=0.0,
        end_s=1.0,
        lines=["Eine ziemlich lange Zeile", "die fast das Band fuellt"],
        segment_index=3,
    )
    pfad = render_cue(cue, style, tmp_path / "lang.png")

    links, rechts = _belegte_spalten(pfad)
    x0, _, x1, _ = style.safe_zones.box_px(style.visual.width, style.visual.height)

    # Der Schatten sitzt 3 px versetzt, die Kontur ist 3 px breit.
    assert links >= x0 - 8, f"ragt links heraus: {links} < {x0}"
    assert rechts <= x1 + 8, f"ragt unter die Buttonleiste: {rechts} > {x1}"


def test_betontes_wort_bekommt_die_akzentfarbe(style, tmp_path):
    """Der eigentliche Zweck: Ein Wort hebt sich farblich ab."""
    from PIL import Image

    from goodnews_shorts.render_text import render_cue
    from goodnews_shorts.subtitles import Cue

    style.typography.akzent_color = "#FF0000"
    style.typography.overlay_color = "#FFFFFF"
    style.typography.box_opacity = 0.0
    style.typography.shadow = False

    def farben(betont):
        cue = Cue(start_s=0, end_s=2, lines=["eins zwei drei"],
                  segment_index=1, betont=betont)
        pfad = render_cue(cue, style, tmp_path / f"c{betont}.png")
        im = Image.open(pfad).convert("RGB")
        return {p for p in im.get_flattened_data() if p[0] > 200 and p[1] < 60 and p[2] < 60}

    # Mit Betonung muss Rot vorkommen, ohne nicht.
    assert farben(1), "das betonte Wort fehlt in Akzentfarbe"
    ohne = Cue(start_s=0, end_s=2, lines=["eins zwei drei"], segment_index=1)
    im = Image.open(render_cue(ohne, style, tmp_path / "ohne.png")).convert("RGB")
    rot = {p for p in im.get_flattened_data() if p[0] > 200 and p[1] < 60 and p[2] < 60}
    assert not rot, "ohne Betonung darf keine Akzentfarbe auftauchen"


def test_wandernde_betonung_ergibt_verschiedene_bilder(style, tmp_path):
    """Sonst waere die Animation ein Standbild."""
    from PIL import Image, ImageChops

    from goodnews_shorts.render_text import render_cue
    from goodnews_shorts.subtitles import Cue

    style.typography.akzent_color = "#FF0000"
    style.typography.box_opacity = 0.0

    bilder = []
    for i in range(3):
        cue = Cue(start_s=0, end_s=2, lines=["eins zwei drei"],
                  segment_index=1, betont=i)
        bilder.append(Image.open(render_cue(cue, style, tmp_path / f"w{i}.png")).convert("RGB"))

    for a, b in zip(bilder, bilder[1:], strict=False):
        diff = ImageChops.difference(a, b)
        assert diff.getbbox() is not None, "zwei Zustaende sehen gleich aus"
