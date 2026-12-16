"""Startseite: offene Projekte nach naechstem Schritt, Veroeffentlichtes im Archiv."""

from fastapi.testclient import TestClient

from goodnews_shorts.project import Project
from goodnews_shorts.web.app import _gruppe, erstelle_app


def _projekt(ausgabe, slug, *, frei=False, stufen=(), live=()):
    p = Project.create(ausgabe, slug=slug, url=f"https://beispiel.test/{slug}")
    zustand = p.read_state()
    zustand.approved = frei
    for stufe in stufen:
        zustand.mark(stufe)
    for plattform in live:
        zustand.setze_veroeffentlicht(plattform, True)
    p.write_state(zustand)
    return p


def test_gruppe_folgt_dem_naechsten_schritt(style, tmp_path):
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()

    def gruppe(slug, fehlen=0, **kw):
        return _gruppe(_projekt(ausgabe, slug, **kw).read_state(), fehlen)

    assert gruppe("a") == "freigabe"
    # Ohne Skript gibt es nichts freizugeben.
    assert _gruppe(_projekt(ausgabe, "f").read_state(), 0, hat_skript=False) == "ohne_skript"
    assert gruppe("b", fehlen=3, frei=True) == "bilder"
    assert gruppe("c", frei=True, stufen=["images"]) == "bauen"
    assert gruppe("d", frei=True, stufen=["images", "voice", "render"]) == "hochladen"
    # Eine Plattform reicht fuers Archiv.
    assert gruppe("e", frei=True, stufen=["render"], live=["youtube"]) == "archiv"


def test_startseite_zeigt_offenes_und_verweist_aufs_archiv(style, script, tmp_path):
    object.__setattr__(style, "root", tmp_path)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    _projekt(ausgabe, "wartet-auf-freigabe", stufen=["script"]).write_script(script)
    _projekt(ausgabe, "schon-draussen", frei=True, stufen=["render"], live=["youtube"])

    client = TestClient(erstelle_app(style), follow_redirects=False)
    start = client.get("/").text
    assert "Skript lesen und freigeben" in start
    assert "/projekt/2" in start  # das offene Projekt steht da
    assert "schon-draussen" not in start
    assert 'href="/archiv"' in start and "(1)" in start

    archiv = client.get("/archiv").text
    assert "schon-draussen" in archiv
    assert "wartet-auf-freigabe" not in archiv
    assert "YouTube live" in archiv


# ------------------------------------------------------------ Heute (18.11.)


def _heute(style, tmp_path):
    object.__setattr__(style, "root", tmp_path)
    style.autopilot.hochladen = True
    style.autopilot.nur_vorgemerkte = True
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    return ausgabe


def test_heute_ordnet_nach_entscheidung(style, script, tmp_path):
    """Oben, was ein Mensch entscheidet; was die Nacht erledigt, nur als Zeile."""
    from datetime import datetime, timedelta

    from goodnews_shorts.stages import fakten

    ausgabe = _heute(style, tmp_path)
    frei = _projekt(ausgabe, "zum-freigeben", stufen=["script"])
    frei.write_script(script)
    fakten.ablegen(frei, fakten.Bericht(modell="test", geprueft=datetime.now()))
    nachts = _projekt(ausgabe, "wartet-auf-die-nacht", frei=True, stufen=["script"])
    nachts.write_script(script)
    fertig = _projekt(ausgabe, "zum-auswaehlen", frei=True, stufen=["render"])
    fertig.mp4.write_bytes(b"video")
    geplant = _projekt(ausgabe, "schon-geplant", frei=True, stufen=["render"])
    z = geplant.read_state()
    z.vermerke_upload("youtube", "v1", "", "private", True,
                      seit=datetime.now() + timedelta(days=1))
    z.vermerke_upload("tiktok", "t1", "", "ENTWURF", False)
    geplant.write_state(z)

    start = TestClient(erstelle_app(style)).get("/").text
    abschnitt = {
        teil: start.split(f'id="{teil}"')[1].split("</section>")[0]
        for teil in ("freigeben", "auswaehlen", "geplant", "von-selbst")
    }
    assert "zum-freigeben" in abschnitt["freigeben"]
    assert f"„{script.segments[0].text}“" in abschnitt["freigeben"]
    assert "Fakten ohne Befund" in abschnitt["freigeben"]
    assert "zum-auswaehlen" in abschnitt["auswaehlen"] and "Vormerken" in abschnitt["auswaehlen"]
    assert "schon-geplant" in abschnitt["geplant"]
    assert "TikTok-Entwurf in der App posten" in abschnitt["geplant"]
    assert "Gepostet" in abschnitt["geplant"]
    assert "wartet-auf-die-nacht" in abschnitt["von-selbst"]
    assert "Heute Nacht ab" in abschnitt["von-selbst"]
    # Themen und Stimme stehen nicht mehr auf der Startseite.
    assert "Jetzt Themen suchen" not in start
    assert 'name="engine"' not in start
    assert 'href="/einstellungen"' in start and 'href="/themen"' in start


def test_vorgemerktes_wandert_nach_geplant(style, tmp_path):
    from goodnews_shorts import autopilot

    ausgabe = _heute(style, tmp_path)
    p = _projekt(ausgabe, "gewaehlt", frei=True, stufen=["render"])
    p.mp4.write_bytes(b"video")
    client = TestClient(erstelle_app(style))

    autopilot.vormerken(p)
    start = client.get("/").text
    assert 'id="auswaehlen"' not in start
    geplant = start.split('id="geplant"')[1].split("</section>")[0]
    assert "gewaehlt" in geplant and "lädt in den nächsten Minuten hoch" in geplant
    assert "Zurücknehmen" in geplant


def test_gepostet_vermerkt_tiktok_live(style, tmp_path):
    ausgabe = _heute(style, tmp_path)
    p = _projekt(ausgabe, "entwurf", frei=True, stufen=["render"])
    z = p.read_state()
    z.vermerke_upload("tiktok", "t1", "https://tiktok.test/1", "ENTWURF", False)
    p.write_state(z)
    client = TestClient(erstelle_app(style), follow_redirects=False)

    antwort = client.post(f"/projekt/{p.path.name}/gepostet")

    assert antwort.headers["location"] == "/#geplant"
    stand = p.read_state().veroeffentlicht["tiktok"]
    assert stand.live and stand.video_id == "t1" and stand.url == "https://tiktok.test/1"
    assert "entwurf" not in client.get("/").text.split('id="von-selbst"')[0]


def test_einstellungen_haben_eigene_seite(style, tmp_path, monkeypatch):
    from goodnews_shorts import einstellungen

    _heute(style, tmp_path)
    gesetzt = []
    monkeypatch.setattr(einstellungen, "setze", lambda *a, **kw: gesetzt.append(a))
    monkeypatch.setattr(type(style), "reload", lambda self: None)
    client = TestClient(erstelle_app(style), follow_redirects=False)

    seite = client.get("/einstellungen").text
    assert 'name="engine"' in seite and 'href="/nachtlauf"' in seite and 'href="/wlan"' in seite
    antwort = client.post("/einstellungen", data={"engine": "klon"})
    assert antwort.headers["location"] == "/einstellungen"
    assert gesetzt


# ------------------------------------------------ Ohne Skript (16.12.2026)


def test_projekt_ohne_skript_steht_nicht_in_der_freigabe(style, article, tmp_path):
    """Gescheiterte Stufe 2: eigener Abschnitt mit Artikeltitel, Grund und
    Knopf -- nicht mehr ein leerer Eintrag unter "Freigeben"."""
    ausgabe = _heute(style, tmp_path)
    p = _projekt(ausgabe, "gescheitert", stufen=["extract"])
    p.write_article(article)
    z = p.read_state()
    z.notes["skript_fehler"] = "Sprachmodell nicht erreichbar."
    p.write_state(z)

    start = TestClient(erstelle_app(style)).get("/").text

    assert 'id="freigeben"' not in start
    abschnitt = start.split('id="ohne-skript"')[1].split("</section>")[0]
    assert article.title in abschnitt
    assert "Sprachmodell nicht erreichbar." in abschnitt
    assert f"/projekt/{p.path.name}/skript/schreiben" in abschnitt
    assert "1 ohne Skript" in start

    seite = TestClient(erstelle_app(style)).get(f"/projekt/{p.path.name}").text
    assert "Noch kein Skript." in seite and "Sprachmodell nicht erreichbar." in seite


def test_skript_neu_schreiben_startet_stufe_zwei(style, article, script, tmp_path, monkeypatch):
    from goodnews_shorts.stages import fakten
    from goodnews_shorts.stages import script as s_script

    ausgabe = _heute(style, tmp_path)
    p = _projekt(ausgabe, "nochmal", stufen=["extract"])
    p.write_article(article)
    z = p.read_state()
    z.notes["skript_fehler"] = "Zeitueberschreitung"
    p.write_state(z)
    monkeypatch.setattr(s_script, "generate", lambda *a, **kw: script)
    monkeypatch.setattr(fakten, "fuer_projekt", lambda *a, **kw: None)
    app = erstelle_app(style)
    client = TestClient(app, follow_redirects=False)

    antwort = client.post(
        f"/projekt/{p.path.name}/skript/schreiben", data={"zurueck": "/#ohne-skript"}
    )

    assert antwort.headers["location"] == "/#ohne-skript"
    import time

    for _ in range(100):
        if p.read_state().done("script"):
            break
        time.sleep(0.05)
    zustand = p.read_state()
    assert zustand.done("script") and "skript_fehler" not in zustand.notes
    assert 'id="ohne-skript"' not in client.get("/").text


def test_gescheitertes_skript_vermerkt_den_grund(style, article, tmp_path, monkeypatch):
    import pytest

    from goodnews_shorts.errors import ShortsError
    from goodnews_shorts.stages import script as s_script

    p = _projekt(tmp_path, "grund", stufen=["extract"])
    p.write_article(article)

    def scheitert(*a, **kw):
        raise ShortsError("Sprachmodell antwortet nicht.")

    monkeypatch.setattr(s_script, "generate", scheitert)
    with pytest.raises(ShortsError):
        s_script.fuer_projekt(p, style)
    assert p.read_state().notes["skript_fehler"] == "Sprachmodell antwortet nicht."
