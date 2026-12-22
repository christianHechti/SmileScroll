"""Der Zwischenstopp ohne Faktenpruefung.

Die Faktenpruefung (frueher Stufe 3) ist am 29.09.2026 entfallen. Bis dahin
hing die Freigabe in der Oberflaeche am Pruefbericht: Ohne ihn gab es keinen
Freigabeknopf. Diese Tests halten fest, dass der Zwischenstopp trotzdem
greift -- ein erzeugtes Skript braucht weiter eine Freigabe.
"""

from __future__ import annotations

import json
import re

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from goodnews_shorts.cli import app as cli
from goodnews_shorts.project import STAGES, Project
from goodnews_shorts.stages import script as s_script
from goodnews_shorts.web.app import erstelle_app

from .conftest import make_script


@pytest.fixture
def erzeugt(style, tmp_path, article) -> Project:
    """Ein Projekt, wie es Stufe 2 hinterlaesst: Skript da, nicht freigegeben."""
    object.__setattr__(style, "root", tmp_path)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = Project.create(ausgabe, slug="saiga", url=article.url)
    p.write_article(article)
    skript = make_script()
    p.write_script(skript)
    s_script.write_markdown(skript, p.script_md, article)
    zustand = p.read_state()
    zustand.mark("extract")
    zustand.mark("script")
    p.write_state(zustand)
    return p


def test_die_stufe_gibt_es_nicht_mehr():
    assert "factcheck" not in STAGES
    assert STAGES == ("extract", "script", "voice", "images", "render")


def test_alte_projekte_mit_faktenpruefung_bleiben_lesbar(erzeugt):
    daten = json.loads(erzeugt.state_file.read_text(encoding="utf-8"))
    daten["completed"] = ["extract", "script", "factcheck", "voice"]
    erzeugt.state_file.write_text(json.dumps(daten), encoding="utf-8")

    zustand = erzeugt.read_state()

    assert zustand.completed == ["extract", "script", "voice"]
    assert zustand.done("voice")


def test_erzeugtes_skript_braucht_die_freigabe(erzeugt, style):
    client = TestClient(erstelle_app(style), follow_redirects=False)

    seite = client.get(f"/projekt/{erzeugt.path.name}").text

    assert "Freigeben und Video bauen" in seite
    assert "Faktenprüfung" not in seite


def test_freigeben_geht_ohne_pruefbericht(erzeugt, style):
    client = TestClient(erstelle_app(style), follow_redirects=False)

    antwort = client.post(f"/projekt/{erzeugt.path.name}/freigeben", data={})

    assert antwort.status_code == 303
    assert "fehler" not in antwort.headers["location"]
    assert erzeugt.read_state().approved


def test_textaenderung_beim_freigeben_behaelt_die_tafel(erzeugt, style):
    """Bis 22.12.2026 baute die Oberflaeche das Skript neu und verlor dabei
    Tafelsatz, Vorschaubild, Rangtitel und Prompt-Fassung."""
    felder = {
        "thumbnail_prompt": "a steppe",
        "thumbnail_text": "Saiga gerettet",
        "ranking_titel": "Saiga wieder da",
        "prompt_fassung": 24,
    }
    erzeugt.write_script(make_script(**felder))
    client = TestClient(erstelle_app(style), follow_redirects=False)

    client.post(
        f"/projekt/{erzeugt.path.name}/freigeben", data={"segment_3": "Ein ganz neuer Satz."}
    )

    skript = erzeugt.read_script()
    assert skript.segments[2].text == "Ein ganz neuer Satz."
    assert skript.revision == 1
    assert {k: getattr(skript, k) for k in felder} == felder


def test_freigegebenes_skript_zeigt_keinen_freigabeknopf(erzeugt, style):
    zustand = erzeugt.read_state()
    zustand.approved = True
    erzeugt.write_state(zustand)
    client = TestClient(erstelle_app(style), follow_redirects=False)

    seite = client.get(f"/projekt/{erzeugt.path.name}").text

    assert "Freigeben und Video bauen" not in seite
    assert "Text speichern" in seite


def test_approve_auf_der_kommandozeile_ohne_pruefbericht(erzeugt):
    ergebnis = CliRunner().invoke(cli, ["approve", str(erzeugt.path)])

    assert ergebnis.exit_code == 0, ergebnis.output
    assert erzeugt.read_state().approved


def test_recheck_gibt_es_nicht_mehr():
    ergebnis = CliRunner().invoke(cli, ["recheck", "latest"])
    assert ergebnis.exit_code != 0


# ------------------------------------------- Projektseite nach Stand (18.11.)


def _reihe(seite: str, *koepfe: str) -> list[int]:
    return [seite.index(k) for k in koepfe]


def test_wartet_auf_freigabe_zeigt_nur_den_text(erzeugt, style):
    style.voice.engine = "klon"
    seite = TestClient(erstelle_app(style)).get(f"/projekt/{erzeugt.path.name}").text

    # "Freigeben" ist der Hauptknopf, bauen macht die Nacht.
    assert re.search(r'class="haupt"[^>]*>\s*Freigeben\s*</button>', seite)
    for kopf in ("Die Bilder</h2>", "Die Stimme</h2>", "Das fertige Video</h2>"):
        assert kopf not in seite


def test_freigegeben_ohne_video_sagt_was_die_nacht_tut(erzeugt, style):
    style.voice.engine = "klon"
    zustand = erzeugt.read_state()
    zustand.approved = True
    erzeugt.write_state(zustand)

    seite = TestClient(erstelle_app(style)).get(f"/projekt/{erzeugt.path.name}").text

    assert "Heute Nacht ab" in seite and "Du musst nichts tun" in seite
    assert "Die Stimme</h2>" not in seite, "Klon spricht ohne Aufnahmen"


def test_fertiges_video_steht_oben_der_rest_zugeklappt(erzeugt, style):
    style.voice.engine = "klon"
    style.autopilot.hochladen = True
    style.autopilot.nur_vorgemerkte = True
    zustand = erzeugt.read_state()
    zustand.approved = True
    for stufe in ("voice", "images", "render"):
        zustand.mark(stufe)
    erzeugt.write_state(zustand)
    erzeugt.mp4.write_bytes(b"video")

    seite = TestClient(erstelle_app(style)).get(f"/projekt/{erzeugt.path.name}").text

    video, vormerken, text, hand, technik = _reihe(
        seite, "Das fertige Video</h2>", "Zum Hochladen vormerken", "Der Text</h2>",
        "Von Hand veröffentlichen</h2>", "Dateien und Sicherheitszonen</h2>",
    )
    assert video < vormerken < text < hand < technik
    assert '<h2 data-klappe="zu">Der Text</h2>' in seite
    assert '<h2 data-klappe="zu">Von Hand veröffentlichen</h2>' in seite
    assert "Die Stimme</h2>" not in seite
