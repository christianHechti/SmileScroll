"""Bilder gross ansehen, ohne die Seite zu verlassen.

Frueher oeffnete jede Bildkachel einen neuen Tab. Beim Durchsehen von neun
Bildern waren das neun Tabs.
"""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from goodnews_shorts.project import Project
from goodnews_shorts.web.app import erstelle_app

from .conftest import make_script


def test_bildkacheln_oeffnen_den_lichtkasten_statt_eines_tabs(style, tmp_path, article):
    object.__setattr__(style, "root", tmp_path)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = Project.create(ausgabe, slug="saiga", url=article.url)
    p.write_article(article)
    skript = make_script()
    p.write_script(skript)
    for seg in skript.segments[:2]:
        p.segment_image(seg.index).write_bytes(b"\x89PNG")
    zustand = p.read_state()
    zustand.mark("extract")
    zustand.mark("script")
    zustand.approved = True
    p.write_state(zustand)

    seite = TestClient(erstelle_app(style)).get(f"/projekt/{p.path.name}").text

    kacheln = re.findall(r"<a [^>]*class=\"bildkachel\"[^>]*>", seite)
    assert len(kacheln) == 2
    for k in kacheln:
        assert "data-lichtkasten" in k
        assert "target=" not in k, "kein neuer Tab"
        assert 'href="/projekt/' in k, "bleibt ein Link -- Befehl-Klick geht weiter"
    # Der Sprechtext steht an der Kachel, damit der Lichtkasten ihn zeigen kann.
    assert f'data-text="{skript.segments[0].text}"' in seite
    assert '<dialog id="lichtkasten"' in seite
