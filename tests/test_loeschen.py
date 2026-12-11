"""Projekte wegraeumen.

Zwei Dinge sind hier wichtiger als die Funktion selbst: dass nichts endgueltig
verschwindet, und dass der Name aus der URL nicht aus dem Ausgabeordner
herausfuehrt.

Alle Tests biegen ``Path.home`` auf einen Temporaerordner um -- sonst legten
sie beim Laufen echte Ordner in den Papierkorb des Rechners.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from goodnews_shorts import project as m_project
from goodnews_shorts.project import PAPIERKORB, Project, in_papierkorb
from goodnews_shorts.web.app import erstelle_app


@pytest.fixture(autouse=True)
def eigener_papierkorb(tmp_path, monkeypatch):
    """Kein Test fasst den echten Papierkorb an."""
    zuhause = tmp_path / "zuhause"
    (zuhause / ".Trash").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", staticmethod(lambda: zuhause))
    return zuhause / ".Trash"


def _projekt(ausgabe: Path, name: str = "testprojekt") -> Project:
    ausgabe.mkdir(parents=True, exist_ok=True)
    p = Project.create(ausgabe, slug=name, url="https://example.org/x")
    (p.path / "short.mp4").write_bytes(b"nicht wirklich ein Video")
    return p


@pytest.fixture
def client_und_ausgabe(style, tmp_path):
    object.__setattr__(style, "root", tmp_path)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir(exist_ok=True)
    return TestClient(erstelle_app(style), follow_redirects=False), ausgabe


def test_papierkorb_verschiebt_statt_zu_loeschen(tmp_path, eigener_papierkorb):
    ausgabe = tmp_path / "output"
    projekt = _projekt(ausgabe)
    inhalt = (projekt.path / "short.mp4").read_bytes()

    ziel = in_papierkorb(projekt.path, ausgabe)

    assert not projekt.path.exists(), "der alte Ort ist frei"
    assert ziel.parent == eigener_papierkorb, "der Systempapierkorb wird bevorzugt"
    assert (ziel / "short.mp4").read_bytes() == inhalt, "das Video ist noch da"


def test_ohne_systempapierkorb_bleibt_es_im_ausgabeordner(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path / "gibtsnicht"))
    ausgabe = tmp_path / "output"
    projekt = _projekt(ausgabe)

    ziel = in_papierkorb(projekt.path, ausgabe)

    assert ziel.parent == ausgabe / PAPIERKORB
    assert (ziel / "short.mp4").exists()


def test_zweimal_wegraeumen_ueberschreibt_nicht(tmp_path, monkeypatch):
    """Gleicher Projektname, zweimal weggeworfen -- der erste Wurf bleibt."""
    ausgabe = tmp_path / "output"
    erste = in_papierkorb(_projekt(ausgabe).path, ausgabe)
    inhalt_erste = (erste / "short.mp4").read_bytes()

    # Der Zeitstempel hat Sekundenaufloesung. Ohne Vorruecken kaeme im selben
    # Testlauf derselbe Name heraus -- genau der Fall, den der Stempel abwehrt.
    class SpaeterePlanung:
        @staticmethod
        def now():
            return datetime(2030, 1, 1, 12, 0, 0)

    monkeypatch.setattr(m_project, "datetime", SpaeterePlanung)
    zweite = in_papierkorb(_projekt(ausgabe).path, ausgabe)

    assert erste != zweite
    assert (erste / "short.mp4").read_bytes() == inhalt_erste, "der erste Wurf ist unversehrt"
    assert (zweite / "short.mp4").exists()


def test_loeschen_ueber_die_oberflaeche(client_und_ausgabe, eigener_papierkorb):
    client, ausgabe = client_und_ausgabe
    projekt = _projekt(ausgabe)

    antwort = client.post(f"/projekt/{projekt.path.name}/loeschen")

    assert antwort.status_code == 303
    assert "hinweis=" in antwort.headers["location"], "die Meldung nennt den Verbleib"
    assert not projekt.path.exists()
    assert list(eigener_papierkorb.glob(f"{projekt.path.name}-*")), "im Papierkorb gelandet"


def test_pfadausbruch_wird_abgewiesen(client_und_ausgabe, tmp_path):
    """'../' im Namen darf nicht aus dem Ausgabeordner herausfuehren."""
    client, _ = client_und_ausgabe
    fremd = tmp_path / "fremd"
    fremd.mkdir()
    (fremd / "state.json").write_text(json.dumps({"completed": []}), encoding="utf-8")

    client.post("/projekt/..%2Ffremd/loeschen")

    assert fremd.exists(), "ein Ordner ausserhalb von output/ bleibt unberuehrt"
    assert (fremd / "state.json").exists()


def test_unbekanntes_projekt_meldet_statt_zu_stolpern(client_und_ausgabe):
    client, _ = client_und_ausgabe
    antwort = client.post("/projekt/gibtsnicht/loeschen")

    assert antwort.status_code == 303
    assert "fehler=" in antwort.headers["location"]


def test_laufendes_projekt_wird_nicht_weggeraeumt(client_und_ausgabe):
    """Mitten im Rendern den Ordner wegzuziehen, endet in halben Dateien."""
    from goodnews_shorts.web.jobs import laeufe

    client, ausgabe = client_und_ausgabe
    projekt = _projekt(ausgabe)
    fertig = {"wert": False}

    laeufe.starten(projekt.path.name, "render", lambda job: _warten(fertig))
    try:
        antwort = client.post(f"/projekt/{projekt.path.name}/loeschen")
        assert projekt.path.exists(), "solange etwas laeuft, bleibt der Ordner"
        assert "fehler=" in antwort.headers["location"]
    finally:
        fertig["wert"] = True
        shutil.rmtree(projekt.path, ignore_errors=True)


def _warten(fertig: dict) -> str:
    import time

    for _ in range(200):
        if fertig["wert"]:
            break
        time.sleep(0.01)
    return "fertig"


def test_gesperrter_systempapierkorb_fuehrt_nicht_zum_absturz(tmp_path, monkeypatch):
    """macOS schuetzt ~/.Trash. Ob ein Prozess hineindarf, haengt an den
    Rechten des Terminals -- und ein Fehlversuch darf den Nutzer nicht mit
    einem Serverfehler stehen lassen."""
    echtes_move = shutil.move

    def gesperrt(src, dst):
        if ".Trash" in str(dst):
            raise PermissionError("Operation not permitted")
        return echtes_move(src, dst)

    monkeypatch.setattr(m_project.shutil, "move", gesperrt)

    ausgabe = tmp_path / "output"
    projekt = _projekt(ausgabe)
    ziel = in_papierkorb(projekt.path, ausgabe)

    assert ziel.parent == ausgabe / PAPIERKORB, "es weicht auf den Projektordner aus"
    assert (ziel / "short.mp4").exists(), "nichts ist verloren gegangen"
    assert not projekt.path.exists()


def test_textaenderung_wirft_die_bilder_nicht_weg(client_und_ausgabe):
    """Aufnahmen ablegen darf Stufe 5 nicht ungueltig machen.

    Die Bilder haengen an den Bildbeschreibungen, nicht am Ton. Frueher stand
    dort invalidate_from("voice"), und weil 'images' in der Stufenreihenfolge
    dahinter liegt, kostete jede Textkorrektur vier bis fuenf Minuten je Bild.
    """
    client, ausgabe = client_und_ausgabe
    projekt = _projekt(ausgabe)
    zustand = projekt.read_state()
    for stufe in ("extract", "script", "voice", "images", "render"):
        zustand.mark(stufe)
    projekt.write_state(zustand)

    zustand.text_geaendert()

    assert zustand.done("images"), "die Bilder bleiben"
    assert zustand.done("script"), "am Skript aendert sich nichts"
    assert not zustand.done("voice"), "der Ton muss neu"
    assert not zustand.done("render"), "die Montage auch"


def test_video_url_traegt_eine_version(client_und_ausgabe):
    """Sonst zeigt der Browser nach dem Neubau weiter das alte Video.

    Gemeldet: Video mit eigener Stimme gebaut, im Browser lief weiter die
    synthetische. Auf der Platte lag die richtige Fassung -- der Pfad war nur
    derselbe geblieben, und ein Video, das der Browser schon hat, laedt er
    ohne Rueckfrage erneut ab.
    """
    from goodnews_shorts import handbetrieb

    client, ausgabe = client_und_ausgabe
    skript, artikel = handbetrieb.aus_daten(
        {
            "slug": "videotest",
            "title": "Test",
            "description": "Test",
            "segments": [
                {"index": 1, "role": "hook", "text": "Eins.",
                 "image_prompt": "a metal tap on a concrete post"},
                {"index": 2, "role": "punchline", "text": "Zwei.",
                 "image_prompt": "a woman filling a steel pot", "punchline": True},
            ],
        }
    )
    projekt = handbetrieb.anlegen(skript, artikel, ausgabe)
    projekt.mp4.write_bytes(b"nicht wirklich ein Video")
    zustand = projekt.read_state()
    zustand.mark("voice")
    zustand.mark("images")
    zustand.mark("render")
    projekt.write_state(zustand)

    seite = client.get(f"/projekt/{projekt.path.name}").text
    assert "short.mp4?v=" in seite, "die Video-URL braucht ein Anhaengsel"

    antwort = client.get(f"/projekt/{projekt.path.name}/datei/short.mp4")
    assert "no-cache" in antwort.headers.get("cache-control", "")
