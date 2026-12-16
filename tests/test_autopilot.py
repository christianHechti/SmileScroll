"""Autopilot: Themensuche nach Zeitplan, Bilder nach Freigabe, Hochladen. Ohne Netz."""

import os
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from goodnews_shorts import autopilot as a
from goodnews_shorts.config import AutopilotCfg
from goodnews_shorts.errors import UploadError
from goodnews_shorts.project import Project

# Mittwoch, 11.11.2026
MI = datetime(2026, 11, 11, 12, 0)
PLAN = ["So 18:00", "Mi 18:00"]


def test_zeitplan_wird_geprueft():
    with pytest.raises(ValueError):
        AutopilotCfg(themensuche=["Mittwoch 18:00"])
    with pytest.raises(ValueError):
        AutopilotCfg(themensuche=["Mi 25:00"])


def test_suche_faellig_nach_dem_termin_und_nur_einmal():
    # Der Sonntag liegt mehr als einen Tag zurueck: nicht nachholen.
    assert a.faellige_suche(PLAN, MI, None) is None
    abends = MI.replace(hour=18, minute=5)
    termin = a.faellige_suche(PLAN, abends, None)
    assert termin == datetime(2026, 11, 11, 18, 0)
    assert a.faellige_suche(PLAN, abends, termin) is None
    # Mac war zu: am naechsten Morgen nachholen.
    assert a.faellige_suche(PLAN, datetime(2026, 11, 12, 9, 0), None) == termin
    assert a.naechste_suche(PLAN, MI) == datetime(2026, 11, 11, 18, 0)
    assert a.naechste_suche(PLAN, abends) == datetime(2026, 11, 15, 18, 0)
    assert a.naechste_suche([], MI) is None


def _fertig(ausgabe, slug, *, angelegt=date(2026, 11, 10), frei=True, **notes):
    p = Project.create(ausgabe, slug=slug, url=f"https://beispiel.test/{slug}")
    p.mp4.write_bytes(b"video")
    z = p.read_state()
    z.created_at = datetime.combine(angelegt, datetime.min.time())
    z.approved = frei
    for stufe in ("extract", "script", "voice", "images", "render"):
        z.mark(stufe)
    z.notes.update(notes)
    p.write_state(z)
    return p


@pytest.fixture
def an(style):
    style.autopilot = AutopilotCfg(hochladen=True, hochladen_ab=date(2026, 11, 9))
    style.upload.plattformen = ["youtube", "tiktok"]
    style.upload.youtube_planen_uhrzeit = "17:00"
    # TikTok gleich mit -- die Kopplung an den YouTube-Tag prueft ihr eigener Test.
    style.upload.tiktok_entwurf_uhrzeit = ""
    # Rueckblicke an jedem Tag auf YouTube -- die Beschraenkung auf Sonntag
    # prueft ihr eigener Test.
    style.upload.youtube_rueckblick_tage = []
    return style


def test_kandidaten_nur_neue_freigegebene_fertige_kurzvideos(an, tmp_path):
    _fertig(tmp_path, "neu")
    _fertig(tmp_path, "alt", angelegt=date(2026, 8, 5))
    _fertig(tmp_path, "nicht-frei", frei=False)
    _fertig(tmp_path, "rueckblick", rueckblick={})
    halb = _fertig(tmp_path, "halb")
    z = halb.read_state()
    z.setze_veroeffentlicht("youtube", True)  # von Hand als live vermerkt
    halb.write_state(z)
    gescheitert = _fertig(
        tmp_path, "gescheitert",
        autopilot_fehler={"youtube": {"um": MI.isoformat(), "grund": "Token"}},
    )

    namen = {p.path.name.split("-", 3)[3]: pl for p, pl in a.upload_kandidaten(tmp_path, an, MI)}
    assert namen == {"neu": ["youtube", "tiktok"], "halb": ["tiktok"], "gescheitert": ["tiktok"]}
    # Nach sechs Stunden wieder dran.
    spaeter = MI.replace(hour=19)
    assert "youtube" in dict(
        (p.path.name, pl) for p, pl in a.upload_kandidaten(tmp_path, an, spaeter)
    )[gescheitert.path.name]

    an.autopilot.hochladen = False
    assert a.upload_kandidaten(tmp_path, an, MI) == []


def test_termin_ein_video_je_tag(tmp_path):
    assert a.naechster_termin(tmp_path, "17:00", MI) == datetime(2026, 11, 11, 17, 0)
    # Weniger als eine Viertelstunde Luft: morgen.
    assert a.naechster_termin(tmp_path, "17:00", MI.replace(hour=16, minute=50)).day == 12
    p = _fertig(tmp_path, "geplant")
    z = p.read_state()
    z.vermerke_upload("youtube", "v1", "", "geplant", True, seit=datetime(2026, 11, 11, 17))
    p.write_state(z)
    assert a.naechster_termin(tmp_path, "17:00", MI) == datetime(2026, 11, 12, 17, 0)
    assert a.naechster_termin(tmp_path, "", MI) is None


def test_rueckblick_hat_eigenen_platz_je_tag(tmp_path, an):
    """Rueckblicke gehen zusaetzlich zum Kurzvideo hoch, nicht an seiner Stelle."""
    kurz = _fertig(tmp_path, "kurz")
    z = kurz.read_state()
    z.vermerke_upload("youtube", "v1", "", "geplant", True, seit=datetime(2026, 11, 11, 17))
    kurz.write_state(z)
    rb = _fertig(tmp_path, "rb", rueckblick={"teile": []})
    neues_kurz = _fertig(tmp_path, "kurz2")

    # Ohne eigene Uhrzeit: ein gemeinsamer Platz, der Rueckblick rueckt auf morgen.
    an.upload.youtube_rueckblick_uhrzeit = ""
    assert a.youtube_termin(rb.read_state(), tmp_path, an, MI) == datetime(2026, 11, 12, 17)

    an.upload.youtube_rueckblick_uhrzeit = "19:00"
    assert a.youtube_termin(rb.read_state(), tmp_path, an, MI) == datetime(2026, 11, 11, 19)
    z = rb.read_state()
    z.vermerke_upload("youtube", "v2", "", "geplant", True, seit=datetime(2026, 11, 11, 19))
    rb.write_state(z)
    # Der geplante Rueckblick nimmt dem naechsten Kurzvideo keinen Tag weg ...
    assert a.youtube_termin(neues_kurz.read_state(), tmp_path, an, MI) == datetime(
        2026, 11, 12, 17
    )
    # ... und der naechste Rueckblick bekommt den naechsten Rueckblick-Tag.
    rb2 = _fertig(tmp_path, "rb2", rueckblick={"teile": []})
    assert a.youtube_termin(rb2.read_state(), tmp_path, an, MI) == datetime(2026, 11, 12, 19)


def test_rueckblick_uhrzeit_wird_geprueft():
    from goodnews_shorts.config import UploadCfg

    with pytest.raises(ValueError):
        UploadCfg(youtube_rueckblick_uhrzeit="19 Uhr")


def test_hochladen_nacheinander_mit_eigenem_tag_und_fehlervermerk(an, tmp_path, monkeypatch):
    from goodnews_shorts import veroeffentlichen as v

    eins, zwei = _fertig(tmp_path, "eins"), _fertig(tmp_path, "zwei")
    termine = []

    def yt(projekt, style, plattformen, notiz=None, geplant=None, **kw):
        termine.append(geplant)
        z = projekt.read_state()
        z.vermerke_upload("youtube", "id", "", "geplant", True, seit=geplant)
        projekt.write_state(z)

    def tt(projekt, style, notiz=None, **kw):
        raise UploadError("TikTok nicht verbunden.")

    monkeypatch.setattr(v, "veroeffentlichen", yt)
    monkeypatch.setattr(v, "tiktok_entwurf", tt)
    satz = a.hochladen(a.upload_kandidaten(tmp_path, an), an, tmp_path)

    assert satz == "2 hochgeladen, 2 gescheitert"
    assert len({t.date() for t in termine}) == 2  # zwei Videos, zwei Tage
    fehler = eins.read_state().notes["autopilot_fehler"]
    assert fehler["tiktok"]["grund"] == "TikTok nicht verbunden."
    # Gerade gescheitert: beim naechsten Nachsehen nicht gleich wieder.
    assert a.upload_kandidaten(tmp_path, an) == []
    assert zwei.read_state().hochgeladen_auf("youtube")


def test_wache_startet_suche_einmal_je_termin(an, tmp_path):
    an.autopilot.themensuche = PLAN
    an.autopilot.hochladen = False
    gestartet = []
    pilot = a.Autopilot(
        an, tmp_path, lambda: gestartet.append("s") or True, lambda k: True
    )
    abends = MI.replace(hour=18, minute=1)
    assert pilot.schritt(MI) == []
    assert pilot.schritt(abends) == ["themensuche"]
    assert pilot.schritt(abends.replace(minute=2)) == []
    assert gestartet == ["s"]


def test_besetzte_suche_wird_spaeter_nachgeholt(an, tmp_path):
    an.autopilot.themensuche = PLAN
    belegt = [True]
    pilot = a.Autopilot(an, tmp_path, lambda: not belegt[0], lambda k: True)
    abends = MI.replace(hour=18, minute=1)
    assert pilot.schritt(abends) == []
    belegt[0] = False
    assert pilot.schritt(abends.replace(minute=2)) == ["themensuche"]


def _wartet_auf_freigabe(ausgabe, script):
    p = Project.create(ausgabe, slug="frei", url="https://beispiel.test/frei")
    p.write_script(script)
    z = p.read_state()
    z.mark("extract")
    z.mark("script")
    p.write_state(z)
    return p


@pytest.mark.parametrize("server_da", [True, False])
def test_freigabe_startet_bilder_nur_mit_server(style, script, tmp_path, monkeypatch, server_da):
    from goodnews_shorts.stages import images as s_images
    from goodnews_shorts.web import app as webapp
    from goodnews_shorts.web import arbeit

    object.__setattr__(style, "root", tmp_path)
    style.autopilot = AutopilotCfg(bilder_nach_freigabe=True)
    style.visual.quelle = "server"
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _wartet_auf_freigabe(ausgabe, script)
    monkeypatch.setattr(
        s_images, "server_pruefen", lambda st, **kw: None if server_da else "weg"
    )
    gerufen = []
    monkeypatch.setattr(
        arbeit, "bilder_vom_server", lambda job, projekt, st: gerufen.append(projekt) or "ok"
    )
    client = TestClient(webapp.erstelle_app(style), follow_redirects=False)
    client.post(f"/projekt/{p.path.name}/freigeben", data={})

    for _ in range(50):
        if not webapp.laeufe.laeuft(p.path.name):
            break
        import time

        time.sleep(0.02)
    assert p.read_state().approved
    assert bool(gerufen) is server_da


def test_nur_ein_prozess_bekommt_den_autopiloten(an, tmp_path):
    eins = a.Autopilot(an, tmp_path, lambda: False, lambda k: False)
    zwei = a.Autopilot(an, tmp_path, lambda: False, lambda k: False)
    try:
        assert eins.anfangen() is True
        # flock gilt je geoeffneter Datei -- ein zweites open sperrt wie ein
        # zweiter Prozess.
        assert zwei.anfangen() is False
    finally:
        eins.aufhoeren()
        zwei.aufhoeren()
    drei = a.Autopilot(an, tmp_path, lambda: False, lambda k: False)
    assert drei.anfangen() is True
    drei.aufhoeren()


def test_lokal_keine_bilder_nach_der_freigabe(style, script, tmp_path, monkeypatch):
    """Mit visual.quelle comfyui bleibt es beim Nachtlauf -- auch wenn der Server antwortet."""
    from goodnews_shorts.stages import images as s_images
    from goodnews_shorts.web import app as webapp
    from goodnews_shorts.web import arbeit

    object.__setattr__(style, "root", tmp_path)
    style.autopilot = AutopilotCfg(bilder_nach_freigabe=True)
    style.visual.quelle = "comfyui"
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _wartet_auf_freigabe(ausgabe, script)
    monkeypatch.setattr(s_images, "server_pruefen", lambda st, **kw: None)
    gerufen = []
    monkeypatch.setattr(arbeit, "bilder_vom_server", lambda *a_: gerufen.append(1) or "ok")
    client = TestClient(webapp.erstelle_app(style), follow_redirects=False)
    client.post(f"/projekt/{p.path.name}/freigeben", data={})
    assert p.read_state().approved and not gerufen


# ------------------------------------------------ Fehler sichtbar machen


def test_fehler_uebersicht_und_vergessen_nach_dem_verbinden(an, tmp_path):
    eins = _fertig(tmp_path, "eins", autopilot_fehler={
        "youtube": {"um": "2026-11-13T20:00:00", "grund": "alt"}})
    _fertig(tmp_path, "zwei", autopilot_fehler={
        "youtube": {"um": "2026-11-16T15:00:00", "grund": "Anmeldung abgelaufen."}})
    uebersicht = a.fehler_uebersicht(tmp_path)
    assert uebersicht == {
        "youtube": {"anzahl": 2, "grund": "Anmeldung abgelaufen.",
                    "um": "2026-11-16T15:00:00", "neu_verbinden": True}
    }
    assert a.fehler_vergessen_alle(tmp_path, "youtube") == 2
    assert a.fehler_uebersicht(tmp_path) == {}
    assert "youtube" in dict((p.path.name, pl) for p, pl in a.upload_kandidaten(
        tmp_path, an, MI))[eins.path.name]


def test_hinweis_oben_auf_jeder_seite(an, tmp_path):
    from goodnews_shorts.web.app import erstelle_app

    object.__setattr__(an, "root", tmp_path)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    _fertig(ausgabe, "eins", autopilot_fehler={
        "youtube": {"um": "2026-11-16T15:00:00", "grund": "Die Anmeldung ist abgelaufen."}})
    client = TestClient(erstelle_app(an), follow_redirects=False)
    for pfad in ("/", "/archiv", "/nachtlauf"):
        seite = client.get(pfad).text
        assert "YouTube: 1 Video nicht hochgeladen." in seite, pfad
        assert "/verbinden/youtube?zurueck=" in seite
    an.autopilot.hochladen = False
    assert "nicht hochgeladen" not in TestClient(erstelle_app(an)).get("/").text


def test_mitteilung_nur_eingeschaltet_und_als_argument(an, monkeypatch):
    aufrufe = []
    monkeypatch.setattr(a.shutil, "which", lambda n: "/usr/bin/osascript")
    monkeypatch.setattr(a.subprocess, "run", lambda argv, **kw: aufrufe.append(argv))
    a.mitteilen(an, "nichts")
    assert aufrufe == []
    an.autopilot.mitteilung = True
    a.mitteilen(an, 'Titel mit "Anführung"')
    assert aufrufe[0][0] == "osascript" and 'Titel mit "Anführung"' in aufrufe[0]


def test_eine_mitteilung_je_plattform_und_lauf(an, tmp_path, monkeypatch):
    from goodnews_shorts import veroeffentlichen as v

    an.upload.plattformen = ["youtube"]
    _fertig(tmp_path, "eins")
    _fertig(tmp_path, "zwei")

    def kaputt(*args, **kw):
        raise UploadError("Anmeldung abgelaufen.")

    monkeypatch.setattr(v, "veroeffentlichen", kaputt)
    meldungen = []
    monkeypatch.setattr(a, "mitteilen", lambda st, text: meldungen.append(text))
    a.hochladen(a.upload_kandidaten(tmp_path, an), an, tmp_path)
    assert meldungen == ["Upload gescheitert: Anmeldung abgelaufen."]


# -------------------------------------------------------------- Rueckblick


def _woche(ausgabe, tmp_path):
    from goodnews_shorts import themensuche as ts

    from .test_rueckblick import _kurzvideo

    jetzt = datetime.now()
    teile = {}
    for slug, tage in (("alt", 15), ("eins", 1), ("zwei", 2), ("drei", 3), ("vier", 4)):
        p = _kurzvideo(ausgabe, "2026-11-10", slug)
        # Fertig geworden vor 'tage' Tagen -- das zaehlt, nicht das Anlegen.
        p.mp4.write_bytes(b"video")
        stempel = (jetzt - timedelta(days=tage)).timestamp()
        os.utime(p.mp4, (stempel, stempel))
        teile[slug] = p

    def k(slug, punkte):
        m = ts.Meldung(titel=slug, url=f"https://example.org/{slug}", quelle="Q", sprache="de")
        return ts.Kandidat(meldung=m, punkte=punkte, art="daten", grund="")

    ablage = tmp_path / ".themen"
    ablage.mkdir(exist_ok=True)
    (ablage / "liste.json").write_text(ts.Themenliste(
        erstellt=jetzt, modell="m", kandidaten=[k("drei", 9), k("vier", 8), k("alt", 10)]
    ).model_dump_json())
    return teile


def test_rueckblick_nimmt_die_besten_der_woche(an, tmp_path):
    object.__setattr__(an, "root", tmp_path)
    ausgabe = tmp_path / "output"
    teile = _woche(ausgabe, tmp_path)
    auswahl = [p.path.name for p in a.rueckblick_auswahl(ausgabe, an)]
    # 'alt' wurde vor 15 Tagen fertig (Grenze 14); 'drei' und 'vier' haben
    # Punkte, 'eins' ist das neueste ohne.
    assert auswahl == [teile[n].path.name for n in ("drei", "vier", "eins")]

    projekt = a.rueckblick_anlegen(ausgabe, an)
    zustand = projekt.read_state()
    assert zustand.notes[a.AUTO_RUECKBLICK] is True
    assert projekt.read_script().segments[0].text.startswith("Drei ")
    # Keine gemerkten Aufnahmen unter tmp: wartet auf Einstieg und Ansagen,
    # wird also noch nicht hochgeladen.
    assert all(p.path != projekt.path for p, _ in a.upload_kandidaten(ausgabe, an))
    zustand.mark("render")
    projekt.write_state(zustand)
    projekt.mp4.write_bytes(b"rueckblick")
    assert any(p.path == projekt.path for p, _ in a.upload_kandidaten(ausgabe, an))

    # Was schon in einem Rueckblick steckt, kommt nicht noch einmal.
    assert [p.path.name for p in a.rueckblick_auswahl(ausgabe, an)] == [teile["zwei"].path.name]
    assert a.rueckblick_anlegen(ausgabe, an) is None


def test_von_hand_gebaute_rueckblicke_laedt_er_nicht_hoch(an, tmp_path):
    p = _fertig(tmp_path, "rueckblick-kw46", rueckblick={"teile": []})
    assert all(k.path != p.path for k, _ in a.upload_kandidaten(tmp_path, an, MI))


def test_wache_startet_den_rueckblick_einmal(an, tmp_path):
    an.autopilot.rueckblick = ["So 10:00"]
    an.autopilot.hochladen = False
    gestartet = []
    pilot = a.Autopilot(an, tmp_path, lambda: False, lambda k: False,
                        rueckblick_starten=lambda: gestartet.append(1) or True)
    sonntag = datetime(2026, 11, 15, 10, 30)
    assert pilot.schritt(sonntag) == ["rueckblick"]
    assert pilot.schritt(sonntag.replace(minute=31)) == []
    assert gestartet == [1]


# ------------------------------------------------- Vormerken (nur_vorgemerkte)


def test_nur_vorgemerkte_in_der_reihenfolge_des_vormerkens(an, tmp_path):
    """Christian waehlt aus: nur Vorgemerktes geht hoch, das zuerst gewaehlte zuerst.
    Alt oder Rueckblick spielt dann keine Rolle -- er hat es ja gewaehlt."""
    an.autopilot.nur_vorgemerkte = True
    _fertig(tmp_path, "nicht-gewaehlt")
    _fertig(tmp_path, "a-spaet", zum_hochladen="2026-11-17T09:30:00")
    _fertig(tmp_path, "b-frueh", zum_hochladen="2026-11-17T08:00:00")
    _fertig(tmp_path, "alt", angelegt=date(2026, 8, 5), zum_hochladen="2026-11-17T10:00:00")
    _fertig(tmp_path, "rueckblick", rueckblick={}, zum_hochladen="2026-11-17T11:00:00")
    _fertig(tmp_path, "nicht-frei", frei=False, zum_hochladen="2026-11-17T07:00:00")

    reihe = [p.path.name.split("-", 3)[3] for p, _ in a.upload_kandidaten(tmp_path, an, MI)]
    assert reihe == ["b-frueh", "a-spaet", "alt", "rueckblick"]

    # Ohne die Einstellung bleibt alles wie bisher.
    an.autopilot.nur_vorgemerkte = False
    alle = {p.path.name.split("-", 3)[3] for p, _ in a.upload_kandidaten(tmp_path, an, MI)}
    assert alle == {"nicht-gewaehlt", "a-spaet", "b-frueh"}


def test_vormerken_behaelt_den_ersten_zeitpunkt(tmp_path):
    p = _fertig(tmp_path, "eins")
    a.vormerken(p)
    erst = a.vorgemerkt(p.read_state())
    assert erst
    p.write_state(p.read_state())
    a.vormerken(p)
    assert a.vorgemerkt(p.read_state()) == erst
    a.vormerken(p, an=False)
    assert a.vorgemerkt(p.read_state()) is None


def test_vormerken_ueber_die_oberflaeche(an, tmp_path):
    from goodnews_shorts.web.app import erstelle_app

    object.__setattr__(an, "root", tmp_path)
    an.autopilot.nur_vorgemerkte = True
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    # Ohne Artikel und Skript: Die Projektseite zeigt dann nur Video und Upload.
    fertig, halb = _fertig(ausgabe, "fertig"), _fertig(ausgabe, "halb")
    for p, weg in ((fertig, ("extract", "script")), (halb, ("extract", "script", "render"))):
        z = p.read_state()
        z.completed = [s for s in z.completed if s not in weg]
        p.write_state(z)
    client = TestClient(erstelle_app(an), follow_redirects=False)

    assert "Zum Hochladen vormerken" in client.get(f"/projekt/{fertig.path.name}").text
    antwort = client.post(
        f"/projekt/{fertig.path.name}/vormerken", data={"an": "1", "zurueck": "/#gruppe-hochladen"}
    )
    assert antwort.headers["location"] == "/#gruppe-hochladen"
    assert a.vorgemerkt(fertig.read_state())
    assert "vorgemerkt" in client.get("/").text
    assert "Vormerkung zurücknehmen" in client.get(f"/projekt/{fertig.path.name}").text

    # Ein ungebautes Video laesst sich nicht vormerken.
    client.post(f"/projekt/{halb.path.name}/vormerken", data={"an": "1"})
    assert a.vorgemerkt(halb.read_state()) is None

    # Fremde Ziele beim Zurueckspringen gibt es nicht.
    antwort = client.post(
        f"/projekt/{fertig.path.name}/vormerken", data={"an": "0", "zurueck": "https://boese.test"}
    )
    assert antwort.headers["location"] == f"/projekt/{fertig.path.name}"
    assert a.vorgemerkt(fertig.read_state()) is None

    # Ohne nur_vorgemerkte kein Knopf -- er wuerde nichts bewirken.
    an.autopilot.nur_vorgemerkte = False
    assert "Zum Hochladen vormerken" not in TestClient(erstelle_app(an)).get(
        f"/projekt/{fertig.path.name}").text


# ------------------------------------------- TikTok: hoechstens fuenf Entwuerfe


def _entwurf(p, seit, gepostet=False):
    z = p.read_state()
    z.vermerke_upload("tiktok", "v_inbox_1", "", "ENTWURF", False, seit=seit)
    if gepostet:
        z.setze_veroeffentlicht("tiktok", True)
    p.write_state(z)


def test_hoechstens_fuenf_offene_tiktok_entwuerfe_je_tag(an, tmp_path):
    # 18.11.2026: fuenf gingen durch, der sechste scheiterte bei TikTok.
    for i in range(4):
        _entwurf(_fertig(tmp_path, f"offen{i}"), MI - timedelta(hours=2))
    _entwurf(_fertig(tmp_path, "gepostet"), MI - timedelta(hours=2), gepostet=True)
    _entwurf(_fertig(tmp_path, "gestern"), MI - timedelta(hours=25))
    assert a.offene_tiktok_entwuerfe(tmp_path, MI) == 4

    _fertig(tmp_path, "x-eins")
    _fertig(tmp_path, "x-zwei")
    kandidaten = {p.path.name.split("-", 3)[3]: pl
                  for p, pl in a.upload_kandidaten(tmp_path, an, MI)}
    # Ein Platz ist frei: der erste bekommt ihn, der zweite nur YouTube.
    assert kandidaten["x-eins"] == ["youtube", "tiktok"]
    assert kandidaten["x-zwei"] == ["youtube"]

    # Einen Tag spaeter ist wieder Platz.
    morgen = {p.path.name.split("-", 3)[3]: pl
              for p, pl in a.upload_kandidaten(tmp_path, an, MI + timedelta(days=1))}
    assert morgen["x-zwei"] == ["youtube", "tiktok"]


def test_voller_posteingang_rät_nicht_zum_neu_verbinden(an, tmp_path, monkeypatch):
    from goodnews_shorts import veroeffentlichen as v
    from goodnews_shorts.web.app import erstelle_app

    object.__setattr__(an, "root", tmp_path)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _fertig(ausgabe, "eins")
    z = p.read_state()
    z.vermerke_upload("youtube", "id", "", "geplant", True)
    p.write_state(z)

    def tt(projekt, style, notiz=None, **kw):
        raise UploadError("Anmelden des TikTok-Entwurfs fehlgeschlagen (HTTP 400): "
                          "spam_risk_too_many_pending_share")

    monkeypatch.setattr(v, "tiktok_entwurf", tt)
    a.hochladen(a.upload_kandidaten(ausgabe, an), an, ausgabe)
    assert p.read_state().notes["autopilot_fehler"]["tiktok"]["grund"] == a.ENTWUERFE_VOLL
    assert a.fehler_uebersicht(ausgabe)["tiktok"]["neu_verbinden"] is False
    seite = TestClient(erstelle_app(an)).get("/").text
    assert "TikTok: 1 Video nicht hochgeladen." in seite
    assert "/verbinden/tiktok" not in seite
    assert "sobald wieder Platz ist" in seite


def test_tiktok_entwurf_erst_am_youtube_tag(an, tmp_path, monkeypatch):
    from goodnews_shorts.web.app import erstelle_app

    an.upload.tiktok_entwurf_uhrzeit = "08:00"
    an.autopilot.nur_vorgemerkte = True
    object.__setattr__(an, "root", tmp_path)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = _fertig(ausgabe, "grippe", zum_hochladen="2026-11-18T16:25:45")

    # YouTube noch nicht oben: der Termin steht nicht fest, TikTok wartet.
    assert [pl for _, pl in a.upload_kandidaten(ausgabe, an, MI)] == [["youtube"]]

    z = p.read_state()
    z.vermerke_upload("youtube", "id", "", "geplant", True, seit=datetime(2026, 11, 21, 17))
    p.write_state(z)
    assert a.tiktok_entwurf_ab(p.read_state(), an) == datetime(2026, 11, 21, 8)
    assert a.upload_kandidaten(ausgabe, an, datetime(2026, 11, 21, 7, 59)) == []
    assert [pl for _, pl in a.upload_kandidaten(ausgabe, an, datetime(2026, 11, 21, 8))] == [
        ["tiktok"]
    ]

    # Unter "Geplant" steht, wann er kommt. Die Startseite zeigt nur kommende
    # Termine, also hier einer in der Zukunft statt des festen Datums.
    kommend = (datetime.now() + timedelta(days=2)).replace(
        hour=17, minute=0, second=0, microsecond=0
    )
    z = p.read_state()
    z.vermerke_upload("youtube", "id", "", "geplant", True, seit=kommend)
    p.write_state(z)
    monkeypatch.setattr(type(an), "reload", lambda self: self)
    seite = TestClient(erstelle_app(an)).get("/").text
    tag = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"][kommend.weekday()]
    assert f"TikTok-Entwurf kommt {tag} {kommend:%d.%m.}, 08:00" in seite

    # Leer: wie frueher gleich nach YouTube.
    an.upload.tiktok_entwurf_uhrzeit = ""
    assert [pl for _, pl in a.upload_kandidaten(ausgabe, an, MI)] == [["tiktok"]]


def test_geloeschten_entwurf_neu_schicken(an, tmp_path, monkeypatch):
    from goodnews_shorts import veroeffentlichen as v
    from goodnews_shorts.web.app import erstelle_app

    an.upload.tiktok_entwurf_uhrzeit = "08:00"
    an.autopilot.nur_vorgemerkte = True
    object.__setattr__(an, "root", tmp_path)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    heute = datetime.now().replace(hour=17, minute=0, second=0, microsecond=0)
    p = _fertig(ausgabe, "gift", zum_hochladen="2026-11-18T07:59:52")
    z = p.read_state()
    z.vermerke_upload("youtube", "id", "", "geplant", True, seit=heute)
    p.write_state(z)
    _entwurf(p, datetime.now())
    monkeypatch.setattr(type(an), "reload", lambda self: self)
    client = TestClient(erstelle_app(an), follow_redirects=False)
    assert "Neu schicken" in client.get("/").text

    # Vorgemerkt: der Autopilot uebernimmt, sein Tag ist heute.
    antwort = client.post(f"/projekt/{p.path.name}/tiktok/neu", data={"zurueck": "/#geplant"})
    assert antwort.headers["location"] == "/#geplant"
    assert p.read_state().veroeffentlicht.get("tiktok") is None
    assert [pl for _, pl in a.upload_kandidaten(ausgabe, an)] == [["tiktok"]]

    # Nicht vorgemerkt: gleich von Hand.
    _entwurf(p, datetime.now())
    a.vormerken(p, an=False)
    geschickt = []
    monkeypatch.setattr(v, "tiktok_entwurf", lambda projekt, style, notiz=None: geschickt.append(1))
    client.post(f"/projekt/{p.path.name}/tiktok/neu", data={"zurueck": "//boese.test"})
    for _ in range(50):
        if geschickt:
            break
        __import__("time").sleep(0.05)
    assert geschickt == [1]
    # Gepostete bleiben unangetastet.
    z = p.read_state()
    z.setze_veroeffentlicht("tiktok", True)
    p.write_state(z)
    client.post(f"/projekt/{p.path.name}/tiktok/neu")
    assert p.read_state().live_auf("tiktok")
    assert geschickt == [1]


def test_rueckblick_nur_sonntags_auf_youtube(an, tmp_path):
    """Seit 11.12.2026: ein Rueckblick je Woche auf YouTube, alle auf TikTok."""
    an.upload.youtube_rueckblick_tage = ["So"]
    an.upload.tiktok_entwurf_uhrzeit = "08:00"
    flag = {a.AUTO_RUECKBLICK: True, "rueckblick": {"teile": []}}
    dienstag = _fertig(tmp_path, "rueckblick-di", angelegt=date(2026, 12, 8), **flag)
    sonntag = _fertig(tmp_path, "rueckblick-so", angelegt=date(2026, 12, 6), **flag)
    kurz = _fertig(tmp_path, "kurzvideo", angelegt=date(2026, 12, 8))
    jetzt = datetime(2026, 12, 9, 12)
    offen = {p.path.name: pl for p, pl in a.upload_kandidaten(tmp_path, an, jetzt)}
    # Dienstag: kein YouTube, und TikTok wartet nicht auf einen Termin.
    assert offen[dienstag.path.name] == ["tiktok"]
    assert offen[sonntag.path.name] == ["youtube"]
    assert offen[kurz.path.name] == ["youtube"]

    an.upload.youtube_rueckblick_tage = []
    offen = {p.path.name: pl for p, pl in a.upload_kandidaten(tmp_path, an, jetzt)}
    assert offen[dienstag.path.name] == ["youtube"]


def test_rueckblick_tage_werden_geprueft():
    from goodnews_shorts.config import UploadCfg

    with pytest.raises(ValueError):
        UploadCfg(youtube_rueckblick_tage=["Sonntag"])
