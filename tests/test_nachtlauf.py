"""Bildpruefung und Nachtlauf.

Das Bildmodell selbst ist hier gemockt -- wie gut es Fehler findet, steht als
Messung in docs/projektstand.md, nicht als Behauptung im Test. Geprueft wird
die Logik drumherum: Was wird wann geprueft, was nachgerechnet, was bleibt
liegen.
"""

from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient

from goodnews_shorts import bildpruefung as bp
from goodnews_shorts import nachtlauf
from goodnews_shorts.project import Project
from goodnews_shorts.web.app import erstelle_app

from .conftest import make_script


def _projekt(ausgabe, article, slug="saiga", bilder=True, render=False) -> Project:
    p = Project.create(ausgabe, slug=slug, url=article.url)
    p.write_article(article)
    skript = make_script()
    p.write_script(skript)
    if bilder:
        for seg in skript.segments:
            p.segment_image(seg.index).write_bytes(f"bild {seg.index}".encode())
        p.thumbnail_roh.parent.mkdir(parents=True, exist_ok=True)
        p.thumbnail_roh.write_bytes(b"vorschau")
        p.thumbnail.write_bytes(b"vorschau mit satz")
    zustand = p.read_state()
    zustand.mark("extract")
    zustand.mark("script")
    if render:
        zustand.mark("render")
    zustand.approved = True
    p.write_state(zustand)
    return p


class FalscherPruefer:
    """Lehnt jede Datei ab, deren Inhalt mit 'kaputt' beginnt."""

    def __init__(self):
        self.geprueft: list[str] = []

    def check(self):
        pass

    def pruefe(self, pfad):
        self.geprueft.append(pfad.name)
        kaputt = pfad.read_bytes().startswith(b"kaputt")
        return bp.Befund(
            ok=not kaputt,
            grund="drittes Bein" if kaputt else "",
            fingerabdruck=bp.fingerabdruck(pfad),
        )


def test_fehlende_handregel_faellt_abends_auf(style, tmp_path):
    style.bildpruefung.haende_python = str(tmp_path / "gibt-es-nicht")
    with pytest.raises(bp.PruefError, match="haende_python"):
        bp.Pruefer(style).check()


def test_kandidaten_sind_freigegeben_ungebaut_und_unveroeffentlicht(tmp_path, article):
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    offen = _projekt(ausgabe, article, slug="offen")
    _projekt(ausgabe, article, slug="fertig", render=True)
    draussen = _projekt(ausgabe, article, slug="draussen")
    zustand = draussen.read_state()
    zustand.setze_veroeffentlicht("youtube", True, "https://youtube.com/shorts/x")
    draussen.write_state(zustand)
    namen = [p.path.name for p in nachtlauf.kandidaten(ausgabe)]
    assert namen == [offen.path.name]


def test_befund_gilt_nur_fuer_die_datei_die_geprueft_wurde(tmp_path, article):
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _projekt(ausgabe, article)
    befunde = bp.Befunde(p)
    pfad = p.segment_image(1)
    befunde.eintragen(1, bp.Befund(ok=True, grund="", fingerabdruck=bp.fingerabdruck(pfad)))
    assert bp.Befunde(p).aktuell(1).ok

    pfad.write_bytes(b"von Hand ersetzt")
    assert bp.Befunde(p).aktuell(1) is None, "neues Bild braucht neue Pruefung"


def test_nachtlauf_rechnet_abgelehnte_und_fehlende_bis_alles_passt(
    style, tmp_path, article, monkeypatch
):
    monkeypatch.setattr(nachtlauf, "comfy_freigeben", lambda style: None)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _projekt(ausgabe, article)
    p.segment_image(2).write_bytes(b"kaputt")
    p.segment_image(3).unlink()

    gerechnet: list[int] = []

    def nachrechnen(projekt, style, nummer):
        gerechnet.append(nummer)
        projekt.segment_image(nummer).write_bytes(f"neu {nummer} {len(gerechnet)}".encode())

    pruefer = FalscherPruefer()
    bilanz = nachtlauf.run([p], style, pruefer=pruefer, nachrechnen=nachrechnen)

    assert sorted(gerechnet) == [2, 3]
    assert bilanz.offen == []
    assert bilanz.abgelehnt == 1
    # Das abgelehnte Bild ist aufgehoben, nicht weg.
    assert list((p.work_dir / "bildpruefung").glob("02_*"))
    # Ein zweiter Lauf prueft nichts doppelt.
    pruefer2 = FalscherPruefer()
    nachtlauf.run([p], style, pruefer=pruefer2, nachrechnen=nachrechnen)
    assert pruefer2.geprueft == []
    assert p.read_state().done("images")


def test_nachtlauf_gibt_nach_max_versuchen_auf(style, tmp_path, article, monkeypatch):
    monkeypatch.setattr(nachtlauf, "comfy_freigeben", lambda style: None)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _projekt(ausgabe, article)
    p.segment_image(1).write_bytes(b"kaputt")

    zaehler = []

    def immer_kaputt(projekt, style, nummer):
        zaehler.append(nummer)
        projekt.segment_image(nummer).write_bytes(f"kaputt {len(zaehler)}".encode())

    bilanz = nachtlauf.run([p], style, pruefer=FalscherPruefer(), nachrechnen=immer_kaputt)
    assert len(zaehler) == style.bildpruefung.max_versuche
    assert bilanz.offen == [(p.path.name, 1)]


def test_von_hand_freigegeben_wird_nicht_nachgerechnet(style, tmp_path, article, monkeypatch):
    monkeypatch.setattr(nachtlauf, "comfy_freigeben", lambda style: None)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _projekt(ausgabe, article)
    p.segment_image(1).write_bytes(b"kaputt")
    abdruck = bp.fingerabdruck(p.segment_image(1))
    bp.Befunde(p).eintragen(1, bp.Befund(ok=False, grund="drittes Bein", fingerabdruck=abdruck))
    bp.Befunde(p).von_hand_freigeben(1)

    gerechnet = []
    nachtlauf.run(
        [p], style, pruefer=FalscherPruefer(), nachrechnen=lambda *a: gerechnet.append(a)
    )
    assert gerechnet == []


def test_anhalten_rechnet_nichts_mehr(style, tmp_path, article, monkeypatch):
    monkeypatch.setattr(nachtlauf, "comfy_freigeben", lambda style: None)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _projekt(ausgabe, article)
    p.segment_image(1).write_bytes(b"kaputt")
    stopp = threading.Event()
    stopp.set()
    gerechnet = []
    nachtlauf.run(
        [p], style, pruefer=FalscherPruefer(), stopp=stopp,
        nachrechnen=lambda *a: gerechnet.append(a),
    )
    assert gerechnet == []


def test_projektseite_zeigt_beanstandung_mit_freigabeknopf(style, tmp_path, article):
    object.__setattr__(style, "root", tmp_path)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _projekt(ausgabe, article)
    pfad = p.segment_image(2)
    bp.Befunde(p).eintragen(
        2, bp.Befund(ok=False, grund="links: third leg", fingerabdruck=bp.fingerabdruck(pfad))
    )
    client = TestClient(erstelle_app(style))
    seite = client.get(f"/projekt/{p.path.name}").text
    assert "links: third leg" in seite
    assert f"/projekt/{p.path.name}/bild/2/passt" in seite

    client.post(f"/projekt/{p.path.name}/bild/2/passt", follow_redirects=False)
    assert bp.Befunde(p).aktuell(2).ok
    assert "third leg" not in client.get(f"/projekt/{p.path.name}").text


def test_nachtlaufseite_listet_offene_projekte(style, tmp_path, article):
    object.__setattr__(style, "root", tmp_path)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _projekt(ausgabe, article)
    seite = TestClient(erstelle_app(style)).get("/nachtlauf").text
    assert f'value="{p.path.name}"' in seite
    assert "Nachtlauf starten" in seite


def test_handregel_meldet_lose_haende_nur_wenn_personen_erkannt(style, tmp_path, monkeypatch):
    import subprocess
    from types import SimpleNamespace

    python = tmp_path / "python"
    python.write_text("")
    style.bildpruefung.haende_python = str(python)
    pruefer = bp.Pruefer(style)
    bild = tmp_path / "bild.png"
    bild.write_bytes(b"x")

    def antwort(text):
        monkeypatch.setattr(
            subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=text + "\n")
        )

    antwort('{"personen": 11, "haende": 7, "lose": [0.79, 0.56]}')
    assert pruefer.lose_haende(bild) == [0.79, 0.56]
    befund = pruefer.pruefe(bild)
    assert not befund.ok
    assert befund.grund == "2 Hände ohne Körper"
    # Ringer im Clinch: keine Person erkannt, also auch keine "losen" Haende.
    antwort('{"personen": 0, "haende": 2, "lose": [0.75, 0.64]}')
    assert pruefer.lose_haende(bild) == []
    # Ohne ComfyUI-Python bleibt die Regel stumm statt abzubrechen.
    style.bildpruefung.haende_python = str(tmp_path / "fehlt")
    assert bp.Pruefer(style).lose_haende(bild) == []


# ---------------------------------------------------------------------------
# Tagsueber anlegen, nachts rechnen
# ---------------------------------------------------------------------------


def test_nacht_gehoert_zum_abend_davor():
    from datetime import datetime

    assert nachtlauf.nacht_von(datetime(2026, 10, 7, 23, 30), "23:00", "07:00") == "2026-10-07"
    # Nach Mitternacht ist es noch dieselbe Nacht -- sonst liefe der Lauf zweimal.
    assert nachtlauf.nacht_von(datetime(2026, 10, 8, 2, 0), "23:00", "07:00") == "2026-10-07"
    assert nachtlauf.nacht_von(datetime(2026, 10, 8, 14, 0), "23:00", "07:00") is None
    assert nachtlauf.nacht_von(datetime(2026, 10, 8, 7, 0), "23:00", "07:00") is None
    # Fenster ohne Mitternacht
    assert nachtlauf.nacht_von(datetime(2026, 10, 8, 2, 0), "01:00", "06:00") == "2026-10-08"


def test_nachtauswahl_nimmt_nur_passendes_bildmodell(style, tmp_path, article):
    from goodnews_shorts.models import RenderedImage

    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    neu = _projekt(ausgabe, article, slug="neu", bilder=False)
    alt = _projekt(ausgabe, article, slug="alt")
    alt.write_images(
        [RenderedImage(segment_index=1, path="images/01.png", prompt="x", seed=1,
                       model="flux2-klein-4b-distilled", backend="comfyui")]
    )
    namen = [p.path.name for p in nachtlauf.nachtauswahl(ausgabe, style)]
    assert namen == [neu.path.name], "FLUX-Projekt bekaeme sonst Bilder eines anderen Modells"


def test_nachtwache_startet_einmal_je_nacht(style, tmp_path, article, monkeypatch):
    from datetime import datetime

    monkeypatch.setattr(nachtlauf.shutil, "which", lambda name: None)  # kein caffeinate
    style.nachtlauf.start, style.nachtlauf.bis = "23:00", "07:00"
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    _projekt(ausgabe, article, bilder=False)
    gestartet = []
    wache = nachtlauf.Nachtwache(style, ausgabe, lambda p: gestartet.append(p) or True)

    assert wache.schritt(datetime(2026, 10, 7, 15, 0)) == "tagsueber"
    assert wache.schritt(datetime(2026, 10, 7, 23, 1)) == "gestartet"
    assert wache.schritt(datetime(2026, 10, 8, 1, 0)) == "schon gelaufen"
    assert len(gestartet) == 1
    # Der Merker ueberlebt einen Neustart der Oberflaeche.
    zweite = nachtlauf.Nachtwache(style, ausgabe, lambda p: gestartet.append(p) or True)
    assert zweite.schritt(datetime(2026, 10, 8, 2, 0)) == "schon gelaufen"
    assert zweite.schritt(datetime(2026, 10, 8, 23, 5)) == "gestartet"


def test_nachtwache_ohne_arbeit_und_ohne_startzeit(style, tmp_path, monkeypatch):
    from datetime import datetime

    monkeypatch.setattr(nachtlauf.shutil, "which", lambda name: None)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    style.nachtlauf.start = "23:00"
    wache = nachtlauf.Nachtwache(style, ausgabe, lambda p: True)
    assert wache.schritt(datetime(2026, 10, 7, 23, 30)) == "nichts zu tun"
    style.nachtlauf.start = ""
    assert wache.schritt(datetime(2026, 10, 7, 23, 30)) == "aus"


def test_vorbereiten_nur_wenn_gerechnet_wird(style, tmp_path, article, monkeypatch):
    monkeypatch.setattr(nachtlauf, "comfy_freigeben", lambda style: None)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _projekt(ausgabe, article)
    aufrufe = []
    nachtlauf.run([p], style, pruefer=FalscherPruefer(), vorbereiten=lambda: aufrufe.append(1))
    assert aufrufe == [], "alles ok -- ComfyUI muss gar nicht erst starten"

    p.segment_image(2).unlink()

    def nachrechnen(projekt, style, nummer):
        projekt.segment_image(nummer).write_bytes(b"neu")

    nachtlauf.run([p], style, pruefer=FalscherPruefer(), nachrechnen=nachrechnen,
                  vorbereiten=lambda: aufrufe.append(1))
    assert aufrufe == [1]


def test_einlesen_startet_keinen_lauf(style, tmp_path, monkeypatch):
    """Tagsueber anlegen: Die Bilder kommen nachts, nicht beim Einlesen."""
    import json

    from goodnews_shorts.web import app as webapp

    object.__setattr__(style, "root", tmp_path)
    gestartet = []
    monkeypatch.setattr(webapp.laeufe, "starten", lambda *a, **k: gestartet.append(a))
    skript = make_script()
    roh = json.dumps({**skript.model_dump(mode="json"), "quelle": {"url": "https://example.org/a"}})
    antwort = TestClient(erstelle_app(style)).post(
        "/import", data={"eingefuegt": roh}, follow_redirects=False
    )
    assert antwort.headers["location"].startswith("/projekt/"), antwort.headers["location"]
    assert gestartet == []


def test_altes_rohbild_ersetzt_kein_geloeschtes_vorschaubild(tmp_path, article):
    """28.10.2026: thumbnail.png geloescht, .work/thumbnail_roh.png vom 21.10. lag noch."""
    p = _projekt(tmp_path, article)
    p.thumbnail.unlink()

    assert bp.pruefpfad(p, bp.VORSCHAU) == p.thumbnail
    assert not bp.pruefpfad(p, bp.VORSCHAU).exists(), "der Nachtlauf muss es neu rechnen"


def test_ende_liegt_immer_nach_dem_start():
    """Ein Start am Vormittag mit "bis 7 Uhr" lief frueher gar nicht erst los."""
    from datetime import datetime, time

    from goodnews_shorts.nachtlauf import ende_ab

    assert ende_ab(datetime(2026, 11, 6, 11, 45), time(7, 0)) == datetime(2026, 11, 7, 7, 0)
    assert ende_ab(datetime(2026, 11, 6, 23, 0), time(7, 0)) == datetime(2026, 11, 7, 7, 0)
    assert ende_ab(datetime(2026, 11, 7, 2, 0), time(7, 0)) == datetime(2026, 11, 7, 7, 0)
    assert ende_ab(datetime(2026, 11, 6, 14, 0), time(18, 0)) == datetime(2026, 11, 6, 18, 0)


def test_vorzeitiges_ende_behauptet_nicht_alles_passe():
    from goodnews_shorts.nachtlauf import Bilanz

    assert "alle Bilder passen" in Bilanz().als_satz()
    satz = Bilanz(abbruch="angehalten").als_satz()
    assert "alle Bilder passen" not in satz and "vorzeitig" in satz



def test_nachtwache_startet_auch_nur_zum_bauen(style, tmp_path, monkeypatch):
    """Keine Bildarbeit, aber ein Video wartet: Die Nacht muss trotzdem
    anlaufen -- sonst bleibt ein fertig bebildertes Projekt ewig liegen."""
    from datetime import datetime

    monkeypatch.setattr(nachtlauf.shutil, "which", lambda name: None)
    style.nachtlauf.start, style.nachtlauf.bis = "23:00", "07:00"
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    gestartet = []

    ohne = nachtlauf.Nachtwache(style, ausgabe, lambda p: gestartet.append(p) or True)
    assert ohne.schritt(datetime(2026, 10, 7, 23, 1)) == "nichts zu tun"

    mit = nachtlauf.Nachtwache(
        style, ausgabe, lambda p: gestartet.append(p) or True, zu_bauen=lambda: ["wartet"]
    )
    assert mit.schritt(datetime(2026, 10, 7, 23, 1)) == "gestartet"
    assert gestartet == [[]], "keine Bildarbeit -- gebaut wird im Lauf selbst"


def test_nachtlauf_baut_alle_fertig_bebilderten(style, tmp_path, article, monkeypatch):
    """Der Lauf baut nach den Bildern jedes freigegebene Projekt, dem nur das
    Video fehlt -- auch eines, das gar nicht in der Bildauswahl stand."""
    import time as zeit

    from fastapi.testclient import TestClient

    from goodnews_shorts.web import arbeit
    from goodnews_shorts.web.app import erstelle_app

    object.__setattr__(style, "root", tmp_path)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    fertig = _projekt(ausgabe, article, slug="fertig")
    _projekt(ausgabe, article, slug="ohne-bilder", bilder=False)
    _projekt(ausgabe, article, slug="schon-gebaut", render=True)
    style.voice.engine = "klon"

    monkeypatch.setattr(nachtlauf, "run", lambda *a, **k: nachtlauf.Bilanz())
    gebaut = []
    monkeypatch.setattr(arbeit, "rendern", lambda job, p, *_: gebaut.append(p.path.name) or "ok")
    app = erstelle_app(style)
    TestClient(app)
    assert app.state.nachtwache_starten([])

    for _ in range(100):
        if gebaut:
            break
        zeit.sleep(0.05)
    zeit.sleep(0.1)
    assert gebaut == [fertig.path.name]


def test_klon_braucht_keine_aufnahmen_zum_bauen(style, tmp_path, article):
    from goodnews_shorts.web import arbeit

    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _projekt(ausgabe, article)
    style.voice.engine = "aufnahmen"
    assert not arbeit.bereit_zum_bauen(p, style), "ohne Aufnahmen wartet es"
    style.voice.engine = "klon"
    assert arbeit.bereit_zum_bauen(p, style), "mit dem Klon genuegt die Freigabe"
