"""Die Oberflaeche vom Handy: WLAN-Zugang mit Schluessel, Einsprechen im Browser."""

from __future__ import annotations

import subprocess

from fastapi.testclient import TestClient

from goodnews_shorts.project import Project
from goodnews_shorts.web import wlan
from goodnews_shorts.web.app import erstelle_app

from .conftest import make_script


def _projekt(ausgabe, article, bilder=True) -> Project:
    p = Project.create(ausgabe, slug="saiga", url=article.url)
    p.write_article(article)
    skript = make_script()
    p.write_script(skript)
    if bilder:
        for seg in skript.segments:
            p.segment_image(seg.index).write_bytes(b"bild")
    zustand = p.read_state()
    zustand.mark("extract")
    zustand.mark("script")
    zustand.approved = True
    p.write_state(zustand)
    return p


def test_schluessel_nur_ueber_den_wlan_port():
    assert not wlan.schluessel_noetig(8765, None, "192.168.2.20"), "WLAN aus"
    assert not wlan.schluessel_noetig(8765, 8443, "127.0.0.1"), "Server am Mac"
    assert wlan.schluessel_noetig(8443, 8443, "192.168.2.20")
    assert not wlan.schluessel_noetig(8443, 8443, "127.0.0.1"), "vom Mac selbst"


def test_einrichten_stellt_zertifikat_fuers_iphone_aus(tmp_path, monkeypatch):
    monkeypatch.setattr(wlan, "rechnername", lambda: "Testmac")
    monkeypatch.setattr(wlan, "wlan_adresse", lambda: "192.168.2.49")
    z = wlan.einrichten(tmp_path)
    assert len(z.schluessel) == 8
    text = subprocess.run(
        ["openssl", "x509", "-in", str(z.zertifikat), "-noout", "-text"],
        capture_output=True, text=True, check=True,
    ).stdout
    assert "DNS:Testmac.local" in text and "IP Address:192.168.2.49" in text
    assert "TLS Web Server Authentication" in text
    # Ein zweiter Start nimmt dieselbe Stelle und denselben Schluessel --
    # sonst muesste das iPhone jedes Mal neu installieren.
    ca = z.ca.read_bytes()
    z2 = wlan.einrichten(tmp_path)
    assert z2.ca.read_bytes() == ca and z2.schluessel == z.schluessel
    # Neue Adresse im WLAN: neues Server-Zertifikat, gleiche Stelle.
    monkeypatch.setattr(wlan, "wlan_adresse", lambda: "192.168.2.77")
    z3 = wlan.einrichten(tmp_path)
    assert z3.ca.read_bytes() == ca
    assert "192.168.2.77" in subprocess.run(
        ["openssl", "x509", "-in", str(z3.zertifikat), "-noout", "-text"],
        capture_output=True, text=True, check=True,
    ).stdout


def test_wlan_port_verlangt_schluessel(style, tmp_path, monkeypatch):
    object.__setattr__(style, "root", tmp_path)
    monkeypatch.setattr(wlan, "rechnername", lambda: "Testmac")
    monkeypatch.setattr(wlan, "wlan_adresse", lambda: "192.168.2.49")
    app = erstelle_app(style)
    app.state.wlan = wlan.einrichten(tmp_path)
    app.state.wlan_port = 8443
    handy = TestClient(app, base_url="https://testserver:8443")

    assert handy.get("/").status_code == 401
    assert "Schlüssel bitte" in handy.get("/nachtlauf").text
    assert handy.get("/?schluessel=falsch").status_code == 401
    # Das Zertifikat muss ohne Schluessel ladbar sein -- vorher gibt es keine
    # sichere Seite, auf der man ihn eingeben koennte.
    assert handy.get("/zertifikat").status_code == 200

    antwort = handy.get(f"/?schluessel={app.state.wlan.schluessel}", follow_redirects=False)
    assert antwort.status_code == 303
    assert wlan.COOKIE in antwort.headers["set-cookie"]
    assert handy.get("/").status_code == 200, "Cookie gesetzt, Seite offen"

    # Der Server am Mac bleibt ohne Schluessel.
    assert TestClient(app).get("/").status_code == 200


def test_aufnahme_vom_handy_baut_das_video(style, tmp_path, article, monkeypatch):
    from goodnews_shorts.web import app as webapp

    object.__setattr__(style, "root", tmp_path)
    style.voice.engine = "aufnahmen"
    monkeypatch.setattr("goodnews_shorts.tts.aufnahmen.pruefe_aufnahme", lambda p: [])
    monkeypatch.setattr("goodnews_shorts.tts.aufnahmen.unbrauchbar", lambda p: None)
    monkeypatch.setattr("goodnews_shorts.tts.aufnahmen.stille_am_rand", lambda p: (0.4, 0.3))
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _projekt(ausgabe, article)
    gestartet = []
    monkeypatch.setattr(webapp.laeufe, "starten", lambda *a, **k: gestartet.append(a[1]))
    client = TestClient(erstelle_app(style))

    nummern = [s.index for s in p.read_script().segments]
    for n in nummern[:-1]:
        stand = client.post(
            f"/projekt/{p.path.name}/aufnahmen",
            files={f"aufnahme_{n}": ("segment.m4a", b"ton", "audio/mp4")},
            headers={"X-Aufnahme": "1"},
        ).json()
        assert stand["video"] is False
    assert stand["fehlen"] == [nummern[-1]]
    assert gestartet == []

    stand = client.post(
        f"/projekt/{p.path.name}/aufnahmen",
        files={f"aufnahme_{nummern[-1]}": ("segment.webm", b"ton", "audio/webm")},
        headers={"X-Aufnahme": "1"},
    ).json()
    assert stand == {
        "abgelegt": [nummern[-1]], "abgelehnt": [], "warnungen": [], "fehlen": [], "video": True,
        "zuschnitt": {str(nummern[-1]): [0.4, 0.3]},
    }
    # Die Stille ist eingetragen, bevor das Video startet.
    from goodnews_shorts.tts.aufnahmen import zuschnitt_lesen

    schnitte = zuschnitt_lesen(p.path / "aufnahmen")
    assert set(schnitte) == set(nummern) and schnitte[nummern[0]] == (0.4, 0.3)
    assert gestartet == ["render"]
    assert sorted(p.read_state().notes["aufnahmen"]) == nummern, "einzeln, aber vollstaendig"


def test_ohne_bilder_noch_kein_video(style, tmp_path, article, monkeypatch):
    from goodnews_shorts.web import arbeit

    style.voice.engine = "aufnahmen"
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _projekt(ausgabe, article, bilder=False)
    ordner = p.path / "aufnahmen"
    ordner.mkdir()
    for s in p.read_script().segments:
        (ordner / f"segment_{s.index:02d}.m4a").write_bytes(b"ton")
    assert not arbeit.bereit_zum_bauen(p, style)
    for s in p.read_script().segments:
        p.segment_image(s.index).write_bytes(b"bild")
    assert arbeit.bereit_zum_bauen(p, style)


def test_aufnahmeseite_zeigt_jeden_satz(style, tmp_path, article):
    object.__setattr__(style, "root", tmp_path)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _projekt(ausgabe, article)
    seite = TestClient(erstelle_app(style)).get(f"/projekt/{p.path.name}/aufnehmen").text
    for s in p.read_script().segments:
        assert f'data-nummer="{s.index}"' in seite
        assert s.text in seite


def test_leere_aufnahme_wird_abgelehnt_und_ersetzt_nichts(style, tmp_path, article, monkeypatch):
    """Safari lieferte ab der zweiten Aufnahme 0-Byte-Dateien (08.10.2026)."""
    import shutil
    import subprocess

    from goodnews_shorts.web import app as webapp

    object.__setattr__(style, "root", tmp_path)
    style.voice.engine = "aufnahmen"
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _projekt(ausgabe, article)
    gestartet = []
    monkeypatch.setattr(webapp.laeufe, "starten", lambda *a, **k: gestartet.append(a[1]))
    client = TestClient(erstelle_app(style))

    # Eine echte, kurze Aufnahme -- von ffmpeg erzeugt.
    gut = tmp_path / "gut.m4a"
    if not shutil.which("ffmpeg"):
        return
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=1",
         "-c:a", "aac", str(gut)],
        check=True,
    )
    antwort = client.post(
        f"/projekt/{p.path.name}/aufnahmen",
        files={"aufnahme_1": ("segment.m4a", gut.read_bytes(), "audio/mp4")},
        headers={"X-Aufnahme": "1"},
    )
    assert antwort.status_code == 200 and antwort.json()["abgelegt"] == [1]
    vorher = (p.path / "aufnahmen" / "segment_01.m4a").read_bytes()

    antwort = client.post(
        f"/projekt/{p.path.name}/aufnahmen",
        files={"aufnahme_1": ("segment.m4a", b"", "audio/mp4")},
        headers={"X-Aufnahme": "1"},
    )
    assert antwort.status_code == 422
    assert antwort.json()["abgelehnt"] == [1]
    assert "leer" in antwort.json()["warnungen"][0]
    assert (p.path / "aufnahmen" / "segment_01.m4a").read_bytes() == vorher, "gute bleibt"
    assert gestartet == []


def test_leere_datei_zaehlt_nicht_als_aufnahme(style, tmp_path, article):
    from goodnews_shorts.web import arbeit

    style.voice.engine = "aufnahmen"
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _projekt(ausgabe, article)
    ordner = p.path / "aufnahmen"
    ordner.mkdir()
    for s in p.read_script().segments:
        (ordner / f"segment_{s.index:02d}.m4a").write_bytes(b"")
    assert not arbeit.bereit_zum_bauen(p, style), "leere Dateien starten kein Video"



def test_neue_aufnahme_ersetzt_den_alten_zuschnitt(style, tmp_path, article, monkeypatch):
    """Ein Zuschnitt gehoert zu seiner Datei. Ohne Automatik faellt er weg."""
    from goodnews_shorts.tts.aufnahmen import zuschnitt_lesen, zuschnitt_schreiben

    object.__setattr__(style, "root", tmp_path)
    style.voice.stille_automatisch = False
    monkeypatch.setattr("goodnews_shorts.tts.aufnahmen.unbrauchbar", lambda p: None)
    monkeypatch.setattr("goodnews_shorts.tts.aufnahmen.pruefe_aufnahme", lambda p: [])
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _projekt(ausgabe, article)
    zuschnitt_schreiben(p.path / "aufnahmen", {1: (1.0, 0.5), 2: (0.3, 0.2)})

    TestClient(erstelle_app(style)).post(
        f"/projekt/{p.path.name}/aufnahmen",
        files={"aufnahme_1": ("segment.m4a", b"ton", "audio/mp4")},
        headers={"X-Aufnahme": "1"},
    )
    assert zuschnitt_lesen(p.path / "aufnahmen") == {2: (0.3, 0.2)}


def test_adresse_kommt_von_der_wlan_karte_nicht_vom_vpn(monkeypatch):
    """Mit VPN fuehrte der Weg ins Netz ueber den Tunnel (20.10.2026)."""
    import subprocess

    from goodnews_shorts.web import wlan

    def lauf(befehl, **_):
        ausgaben = {
            "networksetup": "Hardware Port: Ethernet\nDevice: en5\n\n"
                            "Hardware Port: Wi-Fi\nDevice: en0\n",
            "ipconfig": "192.168.2.143\n" if befehl[-1] == "en0" else "",
        }
        return subprocess.CompletedProcess(befehl, 0, ausgaben[befehl[0]], "")

    monkeypatch.setattr(wlan.subprocess, "run", lauf)
    monkeypatch.setattr(wlan, "_ausgangsadresse", lambda: "10.13.13.17")
    assert wlan.wlan_adresse() == "192.168.2.143"
