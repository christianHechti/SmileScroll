"""Wischer statt Kreuzblende -- und das Geraeusch dazu.

Der Zoom selbst war nicht das Problem: Gemessen an einem Testmuster liegt die
Schrittweite innerhalb eines Bildes bei 0,00153 bis 0,00224 (Soll 0,00187) und
damit gleichauf mit einer exakt gerechneten Referenz. Auffaellig war die
Kreuzblende: Jedes Bild faehrt von 1.0 auf 1.20 und das naechste beginnt wieder
vorn -- waehrend der Blende liegen beide Groessen uebereinander. Der Wischer
legt nichts uebereinander.
"""

from __future__ import annotations

import pytest

from goodnews_shorts.project import Project
from goodnews_shorts.stages import render
from goodnews_shorts.stages.render import uebergangszeiten, wischzeiten
from tests.test_render_chain import _clips_aus, _timeline


def test_harter_schnitt_hat_keine_dauer(style):
    style.render.uebergang = "hart"
    assert style.render.transition_s == 0.0
    style.render.uebergang = "wisch"
    style.render.transition_ms = 180
    assert style.render.transition_s == pytest.approx(0.18)


def test_filtername_folgt_der_einstellung(style):
    style.render.uebergang = "blende"
    assert style.render.xfade_name == "fade"
    style.render.uebergang = "wisch"
    style.render.wisch_art = "slideright"
    assert style.render.xfade_name == "slideright"


def test_wischer_landet_in_der_filterkette(style):
    style.render.uebergang = "wisch"
    style.render.wisch_art = "slideleft"
    tl = _timeline(style)
    teile, _ = render._chain_video(_clips_aus(tl, style), style)
    graph = ";".join(teile)

    assert "xfade=transition=slideleft" in graph
    assert "transition=fade" not in graph


def test_uebergangszeiten_folgen_der_verkuerzung(style):
    """Jeder Uebergang verkuerzt das Video um seine Dauer -- der naechste
    Wechsel rueckt mit. Sonst laegen die Geraeusche zunehmend daneben."""
    tl = _timeline(style)
    clips = _clips_aus(tl, style)
    zeiten = uebergangszeiten(clips)

    assert len(zeiten) == len(clips) - 1
    # Erster Wechsel: Clip 1 ist 3,25 s lang, die Blende beginnt 0,18 s davor.
    assert zeiten[0][0] == pytest.approx(clips[0].length_s - clips[0].transition_s)
    assert [z for z, _ in zeiten] == sorted(z for z, _ in zeiten), "die Zeiten laufen vorwaerts"
    # Der letzte Wechsel liegt vor dem Ende des Videos.
    gesamt = sum(c.length_s for c in clips) - sum(c.transition_s for c in clips[:-1])
    assert zeiten[-1][0] < gesamt


def test_harte_schnitte_bekommen_kein_geraeusch(style):
    """Gemeldet: 'Bei Sekunde 22 ein Zoom in ein Bild, wo auch ein
    Wischgeraeusch ist. Das ist falsch.' Dort lag ein harter Schnitt zwischen
    zwei Einstellungen desselben Bildes -- gewischt wird da nichts."""
    style.render.uebergang = "wisch"
    tl = _timeline(style)
    clips = _clips_aus(tl, style)

    alle = uebergangszeiten(clips)
    harte = [zeit for zeit, dauer in alle if dauer == 0]
    assert harte, "vor der Pointe wird hart geschnitten -- sonst prueft der Test nichts"

    fuer_ton = wischzeiten(clips)
    assert len(fuer_ton) == len(alle) - len(harte)
    for zeit in harte:
        assert zeit not in fuer_ton


def _graph(style, tmp_path, monkeypatch, *, mit_musik: bool) -> str:
    from PIL import Image

    logo = tmp_path / "logo.png"
    Image.new("RGBA", (600, 400), (255, 0, 255, 255)).save(logo)
    style.branding.logo = str(logo)
    style.branding.intro_sting = ""
    style.branding.endcard_stimme = ""
    if mit_musik:
        # Eigene Datei statt der aus style.yaml -- das oeffentliche Repo hat keine Musik.
        musik = tmp_path / "musik.wav"
        musik.write_bytes(b"RIFF")
        style.audio.music_bed = str(musik)
    else:
        style.audio.music_bed = ""

    projekt = Project(tmp_path / "projekt")
    projekt.ensure_dirs()
    tl = _timeline(style)
    erfasst: dict = {}
    monkeypatch.setattr(render, "run", lambda args, **_: erfasst.setdefault("args", args))
    monkeypatch.setattr(render, "measure_loudness", lambda _p: {"input_i": -16.0})

    render.compose(
        tl, _clips_aus(tl, style), [], [], projekt, style, out_path=tmp_path / "x.mp4"
    )
    args = erfasst["args"]
    return args[args.index("-filter_complex") + 1]


def test_geraeusch_sitzt_auf_jedem_wischer(style, tmp_path, monkeypatch):
    style.render.uebergang = "wisch"
    wisch = tmp_path / "wisch.wav"  # eigene Datei: das oeffentliche Repo hat keine
    wisch.write_bytes(b"RIFF")
    style.audio.wisch_sound = str(wisch)
    tl = _timeline(style)
    zeiten = wischzeiten(_clips_aus(tl, style))

    graph = _graph(style, tmp_path, monkeypatch, mit_musik=False)

    for zeit in zeiten:
        assert f"adelay={round(zeit * 1000)}|" in graph, f"kein Geraeusch bei {zeit:.2f}s"
    assert f"volume={style.audio.wisch_gain_db}dB" in graph
    # Je Bildwechsel eine eigene Eingabe. Mit asplit aus einer Eingabe
    # verklemmte sich der Graph: Gemessen blieb die Montage bei 23,4 von
    # 31,6 Sekunden stehen und lief endlos weiter.
    assert "asplit" not in graph.split("[music_raw]")[0], "asplit verklemmt die Wischspur"
    assert graph.count("[wischzeit_") == 2 * len(zeiten), "je Wechsel eine eigene Spur"


def test_geraeusch_wird_nicht_vom_ducking_abgesenkt(style, tmp_path, monkeypatch):
    """0,2 s Rauschen sollen die Musik nicht wegdruecken -- sonst atmet das
    Bett bei jedem Schnitt hoerbar."""
    style.render.uebergang = "wisch"
    wisch = tmp_path / "wisch.wav"  # eigene Datei: das oeffentliche Repo hat keine
    wisch.write_bytes(b"RIFF")
    style.audio.wisch_sound = str(wisch)
    style.audio.ducking = True

    graph = _graph(style, tmp_path, monkeypatch, mit_musik=True)

    # Der Sidechain hoert nur auf die Stimme, nicht auf die Wischer.
    assert "[music_raw][voice_sc]sidechaincompress" in graph
    # Und die Wischspur kommt erst in der Endmischung dazu.
    assert "[voice_out][music][wischspur]amix=inputs=3" in graph


def test_ohne_datei_bleiben_die_schnitte_stumm(style, tmp_path, monkeypatch):
    style.render.uebergang = "wisch"
    style.audio.wisch_sound = "assets/gibtsnicht.wav"

    graph = _graph(style, tmp_path, monkeypatch, mit_musik=True)

    assert "wischspur" not in graph
    assert "xfade=transition=slideleft" in graph, "der Wischer bleibt trotzdem"
