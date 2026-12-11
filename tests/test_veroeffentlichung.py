"""Wo der Short online ist.

Hochgeladen wird von Hand -- die Pipeline endet bei short.mp4. Der Zustand
hier ist deshalb eine Notiz des Menschen, und das Einzige, was schiefgehen
kann, ist dass sie verlorengeht oder sich selbst umschreibt.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from goodnews_shorts.project import PLATTFORMEN, Project
from goodnews_shorts.web.app import erstelle_app


@pytest.fixture
def client_und_ausgabe(style, tmp_path):
    object.__setattr__(style, "root", tmp_path)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir(exist_ok=True)
    return TestClient(erstelle_app(style), follow_redirects=False), ausgabe


def _projekt(ausgabe: Path, name: str = "testprojekt") -> Project:
    ausgabe.mkdir(parents=True, exist_ok=True)
    p = Project.create(ausgabe, slug=name, url="https://example.org/x")
    p.mp4.write_bytes(b"nicht wirklich ein Video")
    zustand = p.read_state()
    # Ohne 'extract': dazu gehoerte eine article.json, und fuer diesen Zustand
    # braucht die Seite sie nicht.
    for stufe in ("voice", "images", "render"):
        zustand.mark(stufe)
    p.write_state(zustand)
    return p


def test_beide_plattformen_sind_vorgesehen():
    assert [s for s, _ in PLATTFORMEN] == ["youtube", "tiktok"]


def test_status_wird_gespeichert_und_ueberdauert_das_neuladen(client_und_ausgabe):
    client, ausgabe = client_und_ausgabe
    projekt = _projekt(ausgabe)

    antwort = client.post(
        f"/projekt/{projekt.path.name}/veroeffentlicht",
        data={"live_youtube": "1", "url_youtube": "https://youtube.com/shorts/abc"},
    )

    assert antwort.status_code == 303
    zustand = projekt.read_state()
    assert zustand.live_auf("youtube")
    assert not zustand.live_auf("tiktok"), "was nicht angehakt war, bleibt offen"
    assert zustand.veroeffentlicht["youtube"].url == "https://youtube.com/shorts/abc"
    assert zustand.live_plattformen() == ["YouTube"]


def test_archiv_zeigt_die_marke(client_und_ausgabe):
    """Live heisst Archiv -- die Startseite zeigt nur noch Offenes."""
    client, ausgabe = client_und_ausgabe
    projekt = _projekt(ausgabe)
    client.post(
        f"/projekt/{projekt.path.name}/veroeffentlicht",
        data={"live_youtube": "1", "live_tiktok": "1"},
    )

    seite = client.get("/archiv").text

    assert "YouTube live" in seite
    assert "TikTok live" in seite
    assert projekt.path.name not in client.get("/").text


def test_detailansicht_zeigt_den_stand(client_und_ausgabe):
    client, ausgabe = client_und_ausgabe
    projekt = _projekt(ausgabe)
    client.post(
        f"/projekt/{projekt.path.name}/veroeffentlicht",
        data={"live_tiktok": "1", "url_tiktok": "https://tiktok.com/@kanal/video/1"},
    )

    seite = client.get(f"/projekt/{projekt.path.name}").text

    assert "Live vermerken" in seite
    assert 'name="live_youtube"' in seite
    assert "https://tiktok.com/@kanal/video/1" in seite
    assert "TikTok" in seite


def test_zuruecknehmen_laesst_den_link_stehen(client_und_ausgabe):
    """Ein versehentlich entferntes Häkchen darf nicht die Adresse kosten."""
    client, ausgabe = client_und_ausgabe
    projekt = _projekt(ausgabe)
    client.post(
        f"/projekt/{projekt.path.name}/veroeffentlicht",
        data={"live_youtube": "1", "url_youtube": "https://youtube.com/shorts/abc"},
    )

    client.post(
        f"/projekt/{projekt.path.name}/veroeffentlicht",
        data={"url_youtube": "https://youtube.com/shorts/abc"},
    )

    zustand = projekt.read_state()
    assert not zustand.live_auf("youtube")
    assert zustand.veroeffentlicht["youtube"].url == "https://youtube.com/shorts/abc"


def test_erneutes_speichern_ruecht_das_datum_nicht_vor(client_und_ausgabe):
    """Sonst zeigte jedes Speichern des Formulars den heutigen Tag."""
    client, ausgabe = client_und_ausgabe
    projekt = _projekt(ausgabe)
    zustand = projekt.read_state()
    zustand.setze_veroeffentlicht("youtube", live=True)
    zustand.veroeffentlicht["youtube"].seit = datetime(2026, 1, 5, 9, 30)
    projekt.write_state(zustand)

    client.post(
        f"/projekt/{projekt.path.name}/veroeffentlicht", data={"live_youtube": "1"}
    )

    assert projekt.read_state().veroeffentlicht["youtube"].seit == datetime(2026, 1, 5, 9, 30)


def test_unbekannte_plattform_wird_abgewiesen():
    """Der Schlüssel kommt aus dem Formular -- ein Tippfehler soll auffallen,
    statt einen Eintrag anzulegen, den nie jemand anzeigt."""
    from goodnews_shorts.project import ProjectState

    with pytest.raises(ValueError, match="Unbekannte Plattform"):
        ProjectState().setze_veroeffentlicht("instagram", live=True)


def test_alte_projekte_ohne_das_feld_bleiben_lesbar(tmp_path):
    ausgabe = tmp_path / "output"
    projekt = _projekt(ausgabe)
    roh = projekt.state_file.read_text(encoding="utf-8")
    assert '"veroeffentlicht"' in roh

    import json

    daten = json.loads(roh)
    del daten["veroeffentlicht"]
    projekt.state_file.write_text(json.dumps(daten), encoding="utf-8")

    zustand = projekt.read_state()
    assert zustand.veroeffentlicht == {}
    assert zustand.live_plattformen() == []
