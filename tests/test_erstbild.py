"""Die erste Sekunde: Satz statt Logo.

Gemessen in YouTube Studio (28 Tage bis 21.09.2026): 74 Prozent wischten weg,
wer blieb, sah 91 Prozent des Videos. Auf TikTok hoerten die meisten bei 0:01
auf. Entschieden wird also im ersten Bild -- dort steht jetzt der Satz vom
Vorschaubild, und das Logo kommt erst danach.
"""

from __future__ import annotations

import pytest

from goodnews_shorts.config import BrandingCfg
from goodnews_shorts.project import Project
from goodnews_shorts.stages import render
from tests.test_render_chain import _clips_aus, _timeline


def test_satz_steht_hoechstens_bis_zum_ersten_bildwechsel(style):
    """Liefe er ins zweite Bild, stuende er ueber dem falschen Motiv."""
    tl = _timeline(style)  # erstes Segment: 3,0 s Ton + 0,25 s Pause
    style.branding.erstbild_text_s = 10.0
    assert render.erstbild_dauer(tl, style) == pytest.approx(3.25)

    style.branding.erstbild_text_s = 2.0
    assert render.erstbild_dauer(tl, style) == pytest.approx(2.0)


def test_null_schaltet_den_satz_ab(style):
    style.branding.erstbild_text_s = 0
    assert render.erstbild_dauer(_timeline(style), style) == 0.0


def test_logo_muss_vor_seinem_ende_beginnen():
    with pytest.raises(ValueError, match="logo_start_s"):
        BrandingCfg(logo_start_s=4.0, logo_intro_s=4.0)
    # Ohne Logo am Anfang ist der Start gleichgueltig.
    BrandingCfg(logo_start_s=4.0, logo_intro_s=0)


def test_ebene_traegt_den_satz_oben_und_ist_sonst_durchsichtig(style, tmp_path):
    from PIL import Image

    ebene = Image.open(
        render.render_erstbild_ebene("Die Wüste wird kleiner", style, tmp_path / "e.png")
    )
    w, h = style.visual.width, style.visual.height
    assert ebene.size == (w, h)
    assert ebene.mode == "RGBA"

    alpha = ebene.getchannel("A")
    oben = alpha.crop((0, 0, w, h // 2)).getextrema()[1]
    unten = alpha.crop((0, round(h * 0.6), w, h)).getextrema()[1]
    assert oben > 0, "der Satz steht in der oberen Haelfte"
    assert unten == 0, "unten liegen die Untertitel -- dort bleibt die Ebene leer"


def _graph(style, tmp_path, monkeypatch, erstbild_text: str) -> str:
    """compose() ohne ffmpeg: nur den Filtergraphen abgreifen."""
    from PIL import Image

    logo = tmp_path / "logo.png"
    Image.new("RGBA", (600, 400), (255, 0, 255, 255)).save(logo)
    style.branding.logo = str(logo)
    style.audio.music_bed = ""
    style.branding.intro_sting = ""
    style.branding.endcard_stimme = ""

    projekt = Project(tmp_path / "projekt")
    projekt.ensure_dirs()
    tl = _timeline(style)
    erfasst: dict = {}
    monkeypatch.setattr(render, "run", lambda args, **_: erfasst.setdefault("args", args))

    render.compose(
        tl, _clips_aus(tl, style), [], [], projekt, style,
        out_path=tmp_path / "x.mp4", erstbild_text=erstbild_text,
    )
    args = erfasst["args"]
    return args[args.index("-filter_complex") + 1]


def test_logo_blendet_im_fenster_ein_statt_ab_dem_ersten_bild(style, tmp_path, monkeypatch):
    style.branding.logo_start_s = 1.0
    style.branding.logo_intro_s = 4.0
    graph = _graph(style, tmp_path, monkeypatch, "")

    assert "fade=t=in:st=1.000" in graph, "das Logo blendet ein, statt aufzuspringen"
    assert "between(t,1.000,4.000)" in graph
    assert "erstbild" not in graph, "ohne Satz keine Ebene"


def test_logo_ab_null_verhaelt_sich_wie_vorher(style, tmp_path, monkeypatch):
    style.branding.logo_start_s = 0.0
    style.branding.logo_intro_s = 3.0
    graph = _graph(style, tmp_path, monkeypatch, "")

    assert "fade=t=in" not in graph
    assert "between(t,0.000,3.000)" in graph


def test_satz_liegt_ab_dem_allerersten_bild_ueber_dem_video(style, tmp_path, monkeypatch):
    style.branding.erstbild_text_s = 4.0
    graph = _graph(style, tmp_path, monkeypatch, "Die Wüste wird kleiner")

    # Keine Einblende: Im ersten Bild muss er schon stehen.
    teil = next(t for t in graph.split(";") if t.endswith("[erstbild]"))
    assert "fade=t=in" not in teil
    assert "fade=t=out" in teil
    # Bis zum Ende des ersten Segments (3,25 s), nicht die gewuenschten 4 s.
    assert "lt(t,3.250)" in graph
    assert (tmp_path / "projekt" / ".work" / "erstbild_text.png").exists()
