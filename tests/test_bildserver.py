"""Stufe 5 ueber den eigenen Modellserver (OpenAI-Bildschnittstelle).

Kein Netz: httpx ist ersetzt.
"""

from __future__ import annotations

import base64
import io

import httpx
from PIL import Image

from goodnews_shorts import llm
from goodnews_shorts.project import Project
from goodnews_shorts.stages import images as s_images

from .conftest import make_script


def _png(breite: int, hoehe: int) -> str:
    puffer = io.BytesIO()
    Image.new("RGB", (breite, hoehe), (40, 120, 60)).save(puffer, format="PNG")
    return base64.b64encode(puffer.getvalue()).decode()


def test_server_bilder_landen_im_kanalformat_mit_modellvermerk(style, tmp_path, monkeypatch):
    monkeypatch.setenv(llm.OPENAI_SCHLUESSEL, "k")
    style.visual.server_modell = "openai/sw-flux3-klein"
    gesendet = []

    def post(url, headers=None, json=None, timeout=None):
        gesendet.append(json)
        return httpx.Response(200, json={"data": [{"b64_json": _png(1024, 1792)}]})

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(
        httpx, "get",
        lambda url, **kw: httpx.Response(200, json={"data": [{"id": "openai/sw-flux3-klein"}]}),
    )
    s_images._SERVERSTAND.clear()
    monkeypatch.setattr(s_images, "vorschaubild_bauen", lambda roh, ziel, st, text: ziel)

    projekt = Project.create(tmp_path, slug="probe", url="https://x.test/")
    skript = make_script()
    backend = s_images.get_backend(style, quelle="server")
    s_images.run(skript, projekt, style, backend=backend)

    assert len(gesendet) == len(skript.segments) + 1  # plus Vorschaubild
    assert gesendet[0]["model"] == "openai/sw-flux3-klein"
    assert gesendet[0]["size"] == style.visual.server_groesse
    bild = Image.open(projekt.segment_image(1))
    assert bild.size == (style.visual.width, style.visual.height)
    # Der Nachtlauf vergleicht das Modell -- es muss das des Servers sein.
    assert {b.model for b in projekt.read_images()} == {"openai/sw-flux3-klein"}
    assert {b.backend for b in projekt.read_images()} == {"server"}


def test_kanaleinstellung_ist_wieder_lokal(style):
    """Seit 13.11.2026 rechnet ComfyUI; der Server bleibt eingetragen."""
    assert style.visual.quelle == "comfyui"
    assert style.visual.server_modell


def test_rueckfall_auf_comfyui_wenn_der_server_fehlt(style, monkeypatch):
    s_images._SERVERSTAND.clear()
    monkeypatch.delenv(llm.OPENAI_SCHLUESSEL, raising=False)
    style.visual.quelle = "server"
    style.visual.server_modell = "openai/sw-flux3-klein"
    assert s_images.get_backend(style).name == "comfyui"
    # Ausdruecklich verlangt: kein stiller Rueckfall.
    import pytest

    from goodnews_shorts.errors import ImageError

    with pytest.raises(ImageError):
        s_images.get_backend(style, quelle="server")


def test_server_wird_genommen_wenn_er_antwortet(style, monkeypatch):
    s_images._SERVERSTAND.clear()
    monkeypatch.setenv(llm.OPENAI_SCHLUESSEL, "k")
    style.visual.quelle = "server"
    style.visual.server_modell = "openai/sw-flux3-klein"
    monkeypatch.setattr(
        httpx, "get",
        lambda url, **kw: httpx.Response(200, json={"data": [{"id": "openai/sw-flux3-klein"}]}),
    )
    assert s_images.get_backend(style).name == "server"
    assert s_images.aktuelle_modelle(style) == {style.visual.model, "openai/sw-flux3-klein"}


def test_nachtlauf_haelt_serverbilder_fuer_aktuell(style, tmp_path, monkeypatch):
    from goodnews_shorts import nachtlauf
    from goodnews_shorts.models import RenderedImage

    style.visual.quelle = "server"
    style.visual.server_modell = "openai/sw-flux3-klein"
    p = Project.create(tmp_path, slug="x", url="https://x.test/")

    def bilder(*modelle):
        p.write_images([
            RenderedImage(segment_index=i, path=f"images/{i:02d}.png", prompt="p", seed=1,
                          model=m, backend="b")
            for i, m in enumerate(modelle, start=1)
        ])

    bilder("openai/sw-flux3-klein", "openai/sw-flux3-klein")
    assert nachtlauf.passt(p, style)
    bilder(style.visual.model, "openai/sw-flux3-klein")
    assert not nachtlauf.passt(p, style), "gemischte Modelle fasst er nicht an"
