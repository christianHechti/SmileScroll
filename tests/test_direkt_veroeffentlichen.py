"""Der Knopf, der auf YouTube und TikTok veroeffentlicht.

Nie gegen die echten Plattformen gelaufen. Die Antworten hier sind nach
deren Dokumentation nachgebaut -- sie pruefen, dass der Ablauf stimmt und
dass ein halber Erfolg nicht verlorengeht, nicht, dass die Plattformen
wirklich so antworten.
"""

from __future__ import annotations

import json
import stat
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote

import httpx
import pytest
from fastapi.testclient import TestClient

import goodnews_shorts.veroeffentlichen as v
from goodnews_shorts.config import UploadCfg
from goodnews_shorts.errors import UploadError
from goodnews_shorts.project import Project
from goodnews_shorts.veroeffentlichen import tiktok, tiktok_entwurf, veroeffentlichen, youtube
from goodnews_shorts.veroeffentlichen.felder import Felder
from goodnews_shorts.veroeffentlichen.zugang import Tokenablage, pkce_paar
from goodnews_shorts.web.app import erstelle_app

METADATEN = """\
titel: Pinguine bekommen eine Impfung
beschreibung: |-
  Im Zoo von Zürich werden Pinguine gegen Vogelgrippe geimpft.

  Quelle: Zoo Zürich -- https://example.org/pinguine
hashtags:
- Pinguine
- GuteNachrichten
"""


@pytest.fixture
def projekt(style, tmp_path) -> Project:
    object.__setattr__(style, "root", tmp_path)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    p = Project.create(ausgabe, slug="pinguine", url="https://example.org/pinguine")
    p.mp4.write_bytes(b"\0" * 1234)
    p.metadata_file.write_text(METADATEN, encoding="utf-8")
    zustand = p.read_state()
    for stufe in ("voice", "images", "render"):
        zustand.mark(stufe)
    p.write_state(zustand)
    return p


def _verbunden(style, *plattformen: str) -> None:
    ablage = Tokenablage(style.root)
    for p in plattformen:
        ablage.schreiben(
            p, {"access_token": f"at-{p}", "refresh_token": f"rt-{p}", "expires_in": 3600}
        )


class Plattformen:
    """Beide APIs in einem MockTransport. Merkt sich jede Anfrage."""

    def __init__(self, youtube_status="public", tiktok_fehler: str = "", konto=None):
        self.konto = {
            "creator_nickname": "SmileScroll",
            "creator_username": "gutenachrichten",
            "privacy_level_options": ["PUBLIC_TO_EVERYONE", "SELF_ONLY"],
            "comment_disabled": False,
            "duet_disabled": False,
            "stitch_disabled": False,
            "max_video_post_duration_sec": 600,
            **(konto or {}),
        }
        self.anfragen: list[httpx.Request] = []
        self.youtube_status = youtube_status
        self.tiktok_fehler = tiktok_fehler
        self.stand_abfragen = 0
        self.planen_klappt = True

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.anfragen.append(req)
        url = str(req.url)
        if url.startswith(youtube.UPLOAD):
            return httpx.Response(200, headers={"Location": "https://upload.example/yt/1"})
        if url == "https://upload.example/yt/1":
            status = {"privacyStatus": self.youtube_status}
            # Die Startzeit kommt zurueck, wenn sie bestellt war -- so wie
            # YouTube sie bei einem geplanten Upload meldet.
            bestellt = json.loads(self.anfragen[0].content)["status"]
            if "publishAt" in bestellt and self.planen_klappt:
                status = {"privacyStatus": "private", "publishAt": bestellt["publishAt"]}
            return httpx.Response(200, json={"id": "yt123", "status": status})
        if url == tiktok.KONTO:
            return httpx.Response(
                200,
                json={"data": self.konto, "error": {"code": "ok"}},
            )
        if url == tiktok.ENTWURF:
            if self.tiktok_fehler:
                return httpx.Response(
                    403, json={"data": {}, "error": {"code": self.tiktok_fehler, "message": ""}}
                )
            return httpx.Response(
                200,
                json={
                    "data": {"publish_id": "entwurf1", "upload_url": "https://upload.example/tt/1"},
                    "error": {"code": "ok"},
                },
            )
        if url == "https://upload.example/tt/1":
            return httpx.Response(201)
        if url == tiktok.STAND:
            self.stand_abfragen += 1
            status = "PROCESSING_UPLOAD" if self.stand_abfragen < 2 else "SEND_TO_USER_INBOX"
            return httpx.Response(
                200,
                json={
                    "data": {"status": status, "publicaly_available_post_id": [777]},
                    "error": {"code": "ok"},
                },
            )
        raise AssertionError(f"Unerwartete Anfrage: {req.method} {url}")

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self))


@pytest.fixture(autouse=True)
def nicht_warten(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda _s: None)


# -- YouTube -----------------------------------------------------------------


def test_youtube_meldet_die_tatsaechliche_sichtbarkeit(tmp_path):
    """Ohne Audit setzt Google auf privat -- dann ist das Video nicht live."""
    video = tmp_path / "short.mp4"
    video.write_bytes(b"x" * 100)
    api = Plattformen(youtube_status="private")

    e = youtube.hochladen(api.client(), "at", video, Felder("Titel", "Text", ["a"]), UploadCfg())

    assert e.video_id == "yt123"
    assert e.url == "https://youtube.com/shorts/yt123"
    assert e.sichtbarkeit == "private"
    assert not e.oeffentlich
    start = json.loads(api.anfragen[0].content)
    assert start["status"]["containsSyntheticMedia"] is True
    assert start["status"]["privacyStatus"] == "public"
    assert api.anfragen[0].headers["X-Upload-Content-Length"] == "100"


def test_youtube_titel_wird_gekuerzt_und_bereinigt():
    lang = "Ein <sehr> langer Titel " * 10
    meta = youtube.metadaten(Felder(lang, "a > b", ["x"]), UploadCfg())
    assert len(meta["snippet"]["title"]) <= youtube.TITEL_MAX
    assert "<" not in meta["snippet"]["title"]
    assert ">" not in meta["snippet"]["description"]
    assert meta["snippet"]["description"].endswith("#x")


def test_youtube_titel_bekommt_die_hashtags_angehaengt():
    cfg = UploadCfg(youtube_titel_hashtags=["goodnews", "gutenachrichten"])
    meta = youtube.metadaten(Felder("Elche kehren zurück", "", []), cfg)
    assert meta["snippet"]["title"] == "Elche kehren zurück #goodnews #gutenachrichten"


def test_langer_titel_wird_gekuerzt_die_hashtags_bleiben():
    cfg = UploadCfg(youtube_titel_hashtags=["goodnews", "gutenachrichten"])
    titel = youtube.metadaten(Felder("Wort " * 40, "", []), cfg)["snippet"]["title"]
    assert len(titel) <= youtube.TITEL_MAX
    assert titel.endswith("… #goodnews #gutenachrichten")


def test_vorhandene_hashtags_im_titel_werden_nicht_verdoppelt():
    cfg = UploadCfg(youtube_titel_hashtags=["goodnews", "gutenachrichten"])
    titel = youtube.metadaten(Felder("Elche #GoodNews", "", []), cfg)["snippet"]["title"]
    assert titel == "Elche #GoodNews #gutenachrichten"


def test_sprache_des_kanals_geht_mit():
    snippet = youtube.metadaten(Felder("T", "", []), UploadCfg(), sprache="de")["snippet"]
    assert snippet["defaultLanguage"] == "de"
    assert snippet["defaultAudioLanguage"] == "de"
    assert "defaultLanguage" not in youtube.metadaten(Felder("T", "", []), UploadCfg())["snippet"]


def test_der_knopf_nimmt_die_sprache_aus_style(projekt, style):
    _verbunden(style, "youtube")
    api = Plattformen()

    veroeffentlichen(projekt, style, ["youtube"], client=api.client())

    start = next(a for a in api.anfragen if str(a.url).startswith(youtube.UPLOAD))
    assert json.loads(start.content)["snippet"]["defaultAudioLanguage"] == style.channel.language


def test_geplanter_upload_bestellt_privat_mit_startzeit():
    um = datetime(2026, 11, 6, 17, 0, tzinfo=timezone(timedelta(hours=1)))
    meta = youtube.metadaten(Felder("Titel", "Text", []), UploadCfg(), um)
    assert meta["status"]["privacyStatus"] == "private"
    assert meta["status"]["publishAt"] == "2026-11-06T16:00:00Z"


def test_ohne_planen_keine_startzeit():
    meta = youtube.metadaten(Felder("Titel", "Text", []), UploadCfg())
    assert "publishAt" not in meta["status"]
    assert meta["status"]["privacyStatus"] == "public"


def test_geplant_gilt_als_live_ab_der_startzeit(projekt, style):
    _verbunden(style, "youtube")
    um = datetime.now().replace(microsecond=0) + timedelta(days=1)

    veroeffentlichen(projekt, style, ["youtube"], client=Plattformen().client(), geplant=um)

    eintrag = projekt.read_state().veroeffentlicht["youtube"]
    assert eintrag.live and eintrag.sichtbarkeit == "geplant" and eintrag.seit == um
    assert eintrag.video_id == "yt123"


def test_ohne_startzeit_in_der_antwort_nicht_als_geplant_vermerkt(projekt, style):
    """Ohne Audit bleibt der Upload privat -- dann geht er nie von selbst online."""
    _verbunden(style, "youtube")
    api = Plattformen("private")
    api.planen_klappt = False

    veroeffentlichen(
        projekt, style, ["youtube"], client=api.client(),
        geplant=datetime.now() + timedelta(days=1),
    )

    eintrag = projekt.read_state().veroeffentlicht["youtube"]
    assert not eintrag.live and eintrag.sichtbarkeit == "private"


def test_vergangene_planzeit_wird_abgewiesen(projekt, style):
    _verbunden(style, "youtube")
    api = Plattformen()
    with pytest.raises(UploadError, match="vorbei"):
        veroeffentlichen(
            projekt, style, ["youtube"], client=api.client(),
            geplant=datetime.now() - timedelta(minutes=1),
        )
    assert api.anfragen == []


def test_planen_vorschlag_heute_oder_morgen():
    from goodnews_shorts.web.app import _planen_vorschlag

    assert _planen_vorschlag("17:00", datetime(2026, 11, 5, 9, 0)) == "2026-11-05T17:00"
    assert _planen_vorschlag("17:00", datetime(2026, 11, 5, 16, 50)) == "2026-11-06T17:00"
    assert _planen_vorschlag("", datetime(2026, 11, 5, 9, 0)) == ""


def test_formular_planen_kommt_beim_upload_an(projekt, style, monkeypatch):
    gesehen = {}

    def falsch_veroeffentlichen(projekt_, style_, plattformen, **kw):
        gesehen.update(kw)
        return []

    monkeypatch.setattr(v, "veroeffentlichen", falsch_veroeffentlichen)
    _verbunden(style, "youtube")
    client = TestClient(erstelle_app(style), follow_redirects=False)
    morgen = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%dT17:00")

    seite = client.get(f"/projekt/{projekt.path.name}").text
    assert 'name="planen_um"' in seite
    antwort = client.post(
        f"/projekt/{projekt.path.name}/veroeffentlichen",
        data={"auf_youtube": "1", "planen": "1", "planen_um": morgen},
    )
    assert antwort.status_code == 303
    for _ in range(50):
        if gesehen:
            break
        time.sleep(0.01)
    assert gesehen["geplant"] == datetime.strptime(morgen, "%Y-%m-%dT%H:%M")


def test_formular_mit_vergangener_planzeit_laedt_nicht_hoch(projekt, style):
    _verbunden(style, "youtube")
    client = TestClient(erstelle_app(style), follow_redirects=False)
    antwort = client.post(
        f"/projekt/{projekt.path.name}/veroeffentlichen",
        data={"auf_youtube": "1", "planen": "1", "planen_um": "2020-01-01T17:00"},
    )
    assert "vorbei" in unquote(antwort.headers["location"])
    assert not projekt.read_state().hochgeladen_auf("youtube")


# -- TikTok ------------------------------------------------------------------


def _video(tmp_path, groesse=500):
    video = tmp_path / "short.mp4"
    video.write_bytes(b"x" * groesse)
    return video


def test_tiktok_ohne_audit_sagt_was_zu_tun_ist(tmp_path):
    api = Plattformen(tiktok_fehler="unaudited_client_can_only_post_to_private_accounts")

    with pytest.raises(UploadError) as info:
        tiktok.als_entwurf(api.client(), "at", _video(tmp_path), warte=lambda _s: None)

    # Nicht SELF_ONLY -- das reicht nicht. Das ganze Konto muss privat sein.
    assert "Konto privat" in (info.value.hint or "")


def test_tiktok_stueckelung_nach_anleitung():
    assert tiktok.stueckelung(20 * 1024 * 1024) == (20 * 1024 * 1024, 1)
    groesse = 150 * 1024 * 1024 + 123
    stueck, anzahl = tiktok.stueckelung(groesse)
    assert (stueck, anzahl) == (10 * 1024 * 1024, 15)
    # Das letzte Stueck nimmt den Rest und bleibt unter 128 MB.
    assert groesse - (anzahl - 1) * stueck < 128 * 1024 * 1024


# -- Zusammenspiel -----------------------------------------------------------


def test_knopf_fuer_youtube_entwurf_fuer_tiktok(projekt, style):
    style.upload.plattformen = ["youtube", "tiktok"]
    _verbunden(style, "youtube", "tiktok")

    ergebnisse = veroeffentlichen(projekt, style, client=Plattformen().client())
    assert [e.plattform for e in ergebnisse] == ["youtube"], "TikTok nie ueber den Knopf"

    tiktok_entwurf(projekt, style, client=Plattformen().client(), warte=lambda _s: None)

    zustand = projekt.read_state()
    assert zustand.hochgeladen_auf("tiktok")
    assert zustand.live_plattformen() == ["YouTube"], "TikTok erst nach dem Posten in der App"


def test_tiktok_entwurf_erneut_nur_ausdruecklich(projekt, style):
    style.upload.plattformen = ["youtube", "tiktok"]
    _verbunden(style, "tiktok")
    tiktok_entwurf(projekt, style, client=Plattformen().client(), warte=lambda _s: None)

    api = Plattformen()
    with pytest.raises(UploadError, match="schon an TikTok"):
        tiktok_entwurf(projekt, style, client=api.client())
    assert api.anfragen == []

    tiktok_entwurf(projekt, style, client=api.client(), erneut=True, warte=lambda _s: None)
    assert any(str(a.url) == tiktok.ENTWURF for a in api.anfragen)


def test_privat_gelandet_heisst_hochgeladen_aber_nicht_live(projekt, style):
    _verbunden(style, "youtube")

    veroeffentlichen(projekt, style, ["youtube"], client=Plattformen("private").client())

    zustand = projekt.read_state()
    assert zustand.hochgeladen_auf("youtube")
    assert not zustand.live_auf("youtube")
    assert zustand.veroeffentlicht["youtube"].sichtbarkeit == "private"


def test_ohne_verbindung_klare_meldung(projekt, style):
    with pytest.raises(UploadError, match="Nicht mit YouTube verbunden"):
        veroeffentlichen(projekt, style, ["youtube"], client=Plattformen().client())


def test_ohne_fertiges_video_kein_upload(projekt, style):
    zustand = projekt.read_state()
    zustand.unmark("render")
    projekt.write_state(zustand)
    with pytest.raises(UploadError, match="kein fertiges Video"):
        veroeffentlichen(projekt, style, client=Plattformen().client())


def test_abgelaufenes_token_wird_erneuert(projekt, style, monkeypatch):
    monkeypatch.setenv("YOUTUBE_CLIENT_ID", "id")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "geheim")
    ablage = Tokenablage(style.root)
    ablage.schreiben("youtube", {"access_token": "alt", "refresh_token": "rt", "expires_in": 10})

    api = Plattformen()

    def mit_erneuerung(req):
        if str(req.url) == youtube.TOKEN:
            return httpx.Response(200, json={"access_token": "neu", "expires_in": 3600})
        return api(req)

    veroeffentlichen(
        projekt,
        style,
        ["youtube"],
        client=httpx.Client(transport=httpx.MockTransport(mit_erneuerung)),
    )

    upload = next(a for a in api.anfragen if str(a.url).startswith(youtube.UPLOAD))
    assert upload.headers["Authorization"] == "Bearer neu"
    assert ablage.lesen("youtube")["refresh_token"] == "rt", "altes refresh_token bleibt"


def test_tokens_nur_fuer_den_eigenen_nutzer_lesbar(style, tmp_path):
    object.__setattr__(style, "root", tmp_path)
    _verbunden(style, "tiktok")
    pfad = Tokenablage(tmp_path).pfad("tiktok")
    assert stat.S_IMODE(pfad.stat().st_mode) == 0o600


def test_pkce_je_plattform_anders_kodiert():
    _v, google = pkce_paar()
    _v, tik = pkce_paar(hex_challenge=True)
    assert len(tik) == 64 and all(c in "0123456789abcdef" for c in tik)
    assert "=" not in google and len(google) == 43


# -- Oberflaeche -------------------------------------------------------------


def test_haken_von_hand_loescht_die_uploadsperre_nicht(projekt, style):
    _verbunden(style, "youtube")
    veroeffentlichen(projekt, style, ["youtube"], client=Plattformen("private").client())
    client = TestClient(erstelle_app(style), follow_redirects=False)

    # Formular ohne Haken: der Mensch hat nichts angekreuzt.
    client.post(f"/projekt/{projekt.path.name}/veroeffentlicht", data={})

    assert projekt.read_state().hochgeladen_auf("youtube")


def test_seite_zeigt_knopf_und_verbindungsstand(projekt, style, monkeypatch):
    style.upload.plattformen = ["youtube", "tiktok"]
    monkeypatch.setenv("TIKTOK_CLIENT_KEY", "k")
    monkeypatch.setenv("TIKTOK_CLIENT_SECRET", "s")
    monkeypatch.delenv("YOUTUBE_CLIENT_ID", raising=False)
    client = TestClient(erstelle_app(style), follow_redirects=False)

    seite = client.get(f"/projekt/{projekt.path.name}").text

    assert f'action="/projekt/{projekt.path.name}/veroeffentlichen"' in seite
    assert "/verbinden/tiktok?zurueck=" in seite
    assert "YOUTUBE_CLIENT_ID und YOUTUBE_CLIENT_SECRET" in seite


def test_verbinden_schickt_zur_plattform_mit_pkce(style, tmp_path, monkeypatch):
    object.__setattr__(style, "root", tmp_path)
    monkeypatch.setenv("TIKTOK_CLIENT_KEY", "k")
    monkeypatch.setenv("TIKTOK_CLIENT_SECRET", "s")
    client = TestClient(erstelle_app(style), follow_redirects=False)

    antwort = client.get("/verbinden/tiktok?zurueck=/projekt/x")

    ziel = antwort.headers["location"]
    assert ziel.startswith(tiktok.ANMELDUNG)
    assert "code_challenge=" in ziel and "client_key=k" in ziel
    assert "redirect_uri=http%3A%2F%2Ftestserver%2Fverbinden%2Ftiktok%2Fzurueck" in ziel


def test_fremde_rueckmeldung_wird_abgewiesen(style, tmp_path):
    """Nur Anmeldungen, die die Oberflaeche selbst begonnen hat."""
    object.__setattr__(style, "root", tmp_path)
    client = TestClient(erstelle_app(style), follow_redirects=False)

    antwort = client.get("/verbinden/youtube/zurueck?code=abc&state=erfunden")

    assert "fehler=" in antwort.headers["location"]
    assert not Tokenablage(tmp_path).verbunden("youtube")


def test_zurueck_nur_innerhalb_der_oberflaeche(style, tmp_path, monkeypatch):
    object.__setattr__(style, "root", tmp_path)
    monkeypatch.delenv("YOUTUBE_CLIENT_ID", raising=False)
    client = TestClient(erstelle_app(style), follow_redirects=False)

    antwort = client.get("/verbinden/youtube?zurueck=//boese.example")

    assert antwort.headers["location"].startswith("/?")


def test_metadaten_werden_aus_der_datei_gelesen(tmp_path):
    pfad = Path(tmp_path) / "metadata.yaml"
    pfad.write_text(METADATEN, encoding="utf-8")
    f = Felder.aus_datei(pfad)
    assert f.titel == "Pinguine bekommen eine Impfung"
    assert f.hashtag_zeile == "#Pinguine #GuteNachrichten"
    assert "Zürich" in f.beschreibung


# -- TikTok abgeschaltet, bis der Audit da ist -------------------------------


def test_voreinstellung_nur_youtube(projekt, style):
    """Ohne Audit muss das ganze TikTok-Konto privat sein -- fuer einen
    oeffentlichen Kanal kein gangbarer Weg. Deshalb bedient der Knopf TikTok
    erst, wenn es in style.yaml eingeschaltet ist."""
    assert UploadCfg().plattformen == ["youtube"], "Voreinstellung ohne TikTok"
    style.upload.plattformen = ["youtube"]
    _verbunden(style, "youtube", "tiktok")
    api = Plattformen()

    veroeffentlichen(projekt, style, client=api.client())

    assert not any(str(a.url).startswith(tiktok.API) for a in api.anfragen)
    assert not projekt.read_state().hochgeladen_auf("tiktok")


def test_tiktok_nie_ueber_den_knopf(projekt, style):
    style.upload.plattformen = ["youtube", "tiktok"]
    _verbunden(style, "tiktok")
    with pytest.raises(UploadError, match="nicht über den Knopf"):
        veroeffentlichen(projekt, style, ["tiktok"], client=Plattformen().client())


def test_abgeschaltetes_tiktok_wird_abgewiesen(projekt, style):
    style.upload.plattformen = ["youtube"]
    _verbunden(style, "tiktok")
    with pytest.raises(UploadError, match="nicht eingeschaltet"):
        tiktok_entwurf(projekt, style, client=Plattformen().client())


def test_seite_zeigt_tiktok_nicht_am_knopf(projekt, style):
    style.upload.plattformen = ["youtube"]
    client = TestClient(erstelle_app(style), follow_redirects=False)

    seite = client.get(f"/projekt/{projekt.path.name}").text

    assert 'name="auf_tiktok"' not in seite
    assert 'name="auf_youtube"' in seite
    assert "von Hand hoch" in seite
    assert 'name="live_tiktok"' in seite, "der Vermerk von Hand bleibt"


def test_uploadtext_hat_einen_kopierknopf(projekt, style):
    client = TestClient(erstelle_app(style), follow_redirects=False)

    seite = client.get(f"/projekt/{projekt.path.name}").text

    assert 'id="kopiertext"' in seite
    assert 'id="kopierknopf"' in seite
    assert "Pinguine bekommen eine Impfung" in seite


def test_tiktok_fehler_nennt_die_log_id_fuer_den_support(tmp_path):
    """Ohne log_id kann der TikTok-Support eine Ablehnung nicht nachvollziehen."""

    def antwort(req):
        if str(req.url) == tiktok.KONTO:
            return httpx.Response(200, json={"data": Plattformen().konto, "error": {"code": "ok"}})
        return httpx.Response(
            403,
            json={"data": {}, "error": {
                "code": "unaudited_client_can_only_post_to_private_accounts",
                "message": "", "log_id": "20261005ABC123"}},
        )

    client = httpx.Client(transport=httpx.MockTransport(antwort))
    with pytest.raises(UploadError) as info:
        tiktok.als_entwurf(client, "at", _video(tmp_path), warte=lambda _s: None)

    assert "20261005ABC123" in info.value.hint


def test_herkunft_warnt_wenn_die_umgebung_env_ueberstimmt(tmp_path, monkeypatch):
    from goodnews_shorts.veroeffentlichen.zugang import herkunft

    env = tmp_path / ".env"
    env.write_text("TIKTOK_CLIENT_KEY=awneu123\nTIKTOK_CLIENT_SECRET=x\n", encoding="utf-8")

    monkeypatch.setenv("TIKTOK_CLIENT_KEY", "awneu123")
    assert herkunft("tiktok", env) == "Production, aus .env"

    monkeypatch.setenv("TIKTOK_CLIENT_KEY", "sbalt999")
    meldung = herkunft("tiktok", env)
    assert meldung.startswith("Sandbox") and "ACHTUNG" in meldung

    monkeypatch.delenv("TIKTOK_CLIENT_KEY")
    assert herkunft("tiktok", env) == "kein Schlüssel"



# -- TikTok-Entwurf (ohne Direct-Post-Audit) ----------------------------------


def test_tiktok_entwurf_schickt_nur_die_datei(tmp_path):
    """Kein post_info: Text, Sichtbarkeit und Sound waehlt man in der App."""
    api = Plattformen()
    gemeldet = []
    publish_id, stand = tiktok.als_entwurf(
        api.client(), "at", _video(tmp_path), warte=lambda _s: None, hochgeladen=gemeldet.append
    )

    assert publish_id == "entwurf1" and stand == "SEND_TO_USER_INBOX"
    assert gemeldet == ["entwurf1"], "vor dem Warten gemeldet"
    init = json.loads(next(a for a in api.anfragen if str(a.url) == tiktok.ENTWURF).content)
    assert "post_info" not in init
    assert init["source_info"]["source"] == "FILE_UPLOAD"
    assert not any(str(a.url) == tiktok.KONTO for a in api.anfragen)
    assert api.stand_abfragen == 2, "wartet, bis der Entwurf im Posteingang ist"


def test_tiktok_anmeldung_fragt_nach_entwurfsrecht():
    assert "video.upload" in tiktok.BEREICHE.split(",")


def test_tiktok_entwurf_wird_vermerkt_aber_nicht_live(projekt, style, monkeypatch):
    from goodnews_shorts import veroeffentlichen as v

    style.upload.plattformen = ["youtube", "tiktok"]
    _verbunden(style, "tiktok")
    monkeypatch.setenv("TIKTOK_CLIENT_KEY", "k")
    monkeypatch.setenv("TIKTOK_CLIENT_SECRET", "s")

    e = v.tiktok_entwurf(projekt, style, client=Plattformen().client(), warte=lambda _s: None)

    assert e.sichtbarkeit == "ENTWURF" and not e.oeffentlich
    zustand = projekt.read_state()
    assert zustand.hochgeladen_auf("tiktok"), "Sperre gegen den zweiten Entwurf"
    assert not zustand.live_auf("tiktok"), "live erst nach dem Posten in der App"
    with pytest.raises(UploadError, match="schon an TikTok"):
        v.tiktok_entwurf(projekt, style, client=Plattformen().client())



def test_tiktok_entwurf_langsame_verarbeitung_ist_kein_fehler(tmp_path, monkeypatch):
    """Am 08.10.2026 stand der erste Entwurf nach 300 s noch auf PROCESSING_UPLOAD."""
    api = Plattformen()
    monkeypatch.setattr(api, "stand_abfragen", -10**6)  # bleibt in der Verarbeitung
    publish_id, stand = tiktok.als_entwurf(
        api.client(), "at", _video(tmp_path), warte=lambda _s: None
    )
    assert publish_id == "entwurf1"
    assert stand == "PROCESSING_UPLOAD"


# -- Verbindungen auf der Einstellungsseite ------------------------------------


def _token_api(*, abgelaufen: bool = False, konto: str = "SmileScroll"):
    """Token-Erneuerung beider Plattformen plus TikToks Kontoabfrage."""

    def antwort(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if url == youtube.TOKEN:
            if abgelaufen:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(
                200,
                json={"access_token": "neu-yt", "expires_in": 3600,
                      "refresh_token_expires_in": 7 * 24 * 3600},
            )
        if url == tiktok.TOKEN:
            return httpx.Response(
                200,
                json={"access_token": "neu-tt", "refresh_token": "rt-neu", "expires_in": 86400,
                      "refresh_expires_in": 365 * 24 * 3600},
            )
        if url == tiktok.KONTO:
            return httpx.Response(
                200,
                json={"data": {"creator_nickname": konto, "creator_username": "gutenachrichten"},
                      "error": {"code": "ok"}},
            )
        raise AssertionError(f"Unerwartete Anfrage: {url}")

    return lambda: httpx.Client(transport=httpx.MockTransport(antwort))


@pytest.fixture
def schluessel(monkeypatch):
    for name in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET",
                 "TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET"):
        monkeypatch.setenv(name, "x")


def test_googles_ablauf_der_erneuerung_wird_zum_zeitpunkt(tmp_path):
    """Im Testmodus laeuft die YouTube-Anmeldung nach sieben Tagen ab --
    als Dauer gespeichert waere das beim naechsten Lesen wertlos."""
    ablage = Tokenablage(tmp_path)
    ablage.schreiben(
        "youtube",
        {"access_token": "a", "refresh_token": "r", "refresh_token_expires_in": 3600},
        anmeldung=True,
    )
    t = ablage.lesen("youtube")
    assert "refresh_token_expires_in" not in t
    assert t["erneuerung_laeuft_ab"] == pytest.approx(time.time() + 3600, abs=5)
    assert t["verbunden_am"] == pytest.approx(time.time(), abs=5)


def test_erneuern_behaelt_die_eigenen_vermerke(tmp_path):
    ablage = Tokenablage(tmp_path)
    ablage.schreiben("tiktok", {"access_token": "a", "refresh_token": "r"}, anmeldung=True)
    ablage.vermerken("tiktok", konto="SmileScroll", geprueft_am=1.0, fremd="nein")
    seit = ablage.lesen("tiktok")["verbunden_am"]

    # TikTok schickt beim Erneuern ein neues refresh_token -- keine neue Anmeldung.
    ablage.schreiben("tiktok", {"access_token": "b", "refresh_token": "r2"})

    t = ablage.lesen("tiktok")
    assert t["konto"] == "SmileScroll" and t["verbunden_am"] == seit
    assert "fremd" not in t, "nur eigene Vermerke"

    ablage.schreiben("tiktok", {"access_token": "c", "refresh_token": "r3"}, anmeldung=True)
    assert "konto" not in ablage.lesen("tiktok"), "neue Anmeldung, neues Konto moeglich"


def test_status_je_plattform(style, tmp_path, schluessel):
    from goodnews_shorts.web.app import _verbindungen

    object.__setattr__(style, "root", tmp_path)
    style.upload.plattformen = ["youtube", "tiktok"]
    ablage = Tokenablage(tmp_path)

    stand = {v_["schluessel"]: v_["zustand"] for v_ in _verbindungen(style)}
    assert stand == {"youtube": "getrennt", "tiktok": "getrennt"}

    ablage.schreiben("youtube", {"access_token": "a", "refresh_token": "r",
                                 "refresh_token_expires_in": -10}, anmeldung=True)
    ablage.schreiben("tiktok", {"access_token": "a", "refresh_token": "r",
                                "refresh_expires_in": 3600}, anmeldung=True)
    stand = {v_["schluessel"]: v_["zustand"] for v_ in _verbindungen(style)}
    assert stand == {"youtube": "abgelaufen", "tiktok": "bald_ab"}

    fehler = {"tiktok": {"anzahl": 2, "grund": "Token ungültig", "neu_verbinden": True}}
    ablage.schreiben("tiktok", {"access_token": "a", "refresh_expires_in": 10**7})
    stand = {v_["schluessel"]: v_["zustand"] for v_ in _verbindungen(style, fehler)}
    assert stand["tiktok"] == "gescheitert"


def test_status_ohne_app_schluessel(style, tmp_path, monkeypatch):
    from goodnews_shorts.web.app import _verbindungen

    object.__setattr__(style, "root", tmp_path)
    style.upload.plattformen = ["youtube"]
    monkeypatch.delenv("YOUTUBE_CLIENT_ID", raising=False)
    assert _verbindungen(style)[0]["zustand"] == "schluessel_fehlen"


def test_einstellungen_zeigen_verbindungen_mit_knoepfen(style, tmp_path, schluessel):
    object.__setattr__(style, "root", tmp_path)
    style.upload.plattformen = ["youtube", "tiktok"]
    Tokenablage(tmp_path).schreiben(
        "tiktok", {"access_token": "a", "refresh_token": "r", "refresh_expires_in": 10**7},
        anmeldung=True,
    )
    client = TestClient(erstelle_app(style), follow_redirects=False)

    seite = client.get("/einstellungen").text

    assert "<h2>Verbindungen</h2>" in seite
    assert 'href="/verbinden/youtube?zurueck=/einstellungen"' in seite
    assert "Nicht verbunden" in seite
    assert 'action="/verbinden/tiktok/pruefen"' in seite
    assert 'action="/verbinden/tiktok/trennen"' in seite
    assert 'action="/verbinden/youtube/pruefen"' not in seite, "ohne Verbindung nichts zu prüfen"


def test_pruefen_erneuert_und_merkt_sich_das_konto(style, tmp_path, schluessel, monkeypatch):
    object.__setattr__(style, "root", tmp_path)
    style.upload.plattformen = ["youtube", "tiktok"]
    _verbunden(style, "tiktok")
    monkeypatch.setattr(v, "neuer_client", _token_api())
    client = TestClient(erstelle_app(style), follow_redirects=False)

    antwort = client.post("/verbinden/tiktok/pruefen", data={"zurueck": "/einstellungen"})

    ziel = unquote(antwort.headers["location"])
    assert ziel.startswith("/einstellungen?hinweis=")
    assert "SmileScroll (@gutenachrichten)" in ziel
    t = Tokenablage(tmp_path).lesen("tiktok")
    assert t["access_token"] == "neu-tt" and t["refresh_token"] == "rt-neu"
    assert t["konto"] == "SmileScroll (@gutenachrichten)" and t["geprueft_am"]
    seite = client.get("/einstellungen").text
    assert "SmileScroll (@gutenachrichten)" in seite


def test_pruefen_meldet_abgelaufene_anmeldung(style, tmp_path, schluessel, monkeypatch):
    object.__setattr__(style, "root", tmp_path)
    _verbunden(style, "youtube")
    monkeypatch.setattr(v, "neuer_client", _token_api(abgelaufen=True))
    client = TestClient(erstelle_app(style), follow_redirects=False)

    antwort = client.post("/verbinden/youtube/pruefen", data={"zurueck": "//boese.example"})

    ziel = unquote(antwort.headers["location"])
    assert ziel.startswith("/einstellungen?fehler=")
    assert "abgelaufen" in ziel
    assert "geprueft_am" not in Tokenablage(tmp_path).lesen("youtube")


def test_trennen_von_den_einstellungen_fuehrt_dorthin_zurueck(style, tmp_path):
    object.__setattr__(style, "root", tmp_path)
    _verbunden(style, "tiktok")
    client = TestClient(erstelle_app(style), follow_redirects=False)

    antwort = client.post("/verbinden/tiktok/trennen", data={"zurueck": "/einstellungen"})

    assert antwort.headers["location"].startswith("/einstellungen?hinweis=")
    assert not Tokenablage(tmp_path).verbunden("tiktok")


def test_einstellungen_warnen_unter_fremder_adresse(style, tmp_path):
    """Der Rueckweg ist nur fuer 127.0.0.1 eingetragen -- vom Handy scheitert es."""
    object.__setattr__(style, "root", tmp_path)
    fremd = TestClient(erstelle_app(style), base_url="https://192.168.1.20:8443")
    eigen = TestClient(erstelle_app(style), base_url="http://127.0.0.1:8765")

    assert "nur am Mac" in fremd.get("/einstellungen").text
    assert "nur am Mac" not in eigen.get("/einstellungen").text


def test_youtube_anmeldung_fragt_auch_nach_den_zahlen(style, tmp_path, schluessel):
    """Hochladen plus lesend Statistik und Analytics -- in einer Anmeldung."""
    object.__setattr__(style, "root", tmp_path)
    client = TestClient(erstelle_app(style), follow_redirects=False)

    from urllib.parse import parse_qs, urlsplit

    ziel = client.get("/verbinden/youtube").headers["location"]

    bereiche = parse_qs(urlsplit(ziel).query)["scope"][0].split()
    assert bereiche == [
        "https://www.googleapis.com/auth/youtube.upload",
        "https://www.googleapis.com/auth/youtube.readonly",
        "https://www.googleapis.com/auth/yt-analytics.readonly",
    ]


def test_alte_youtube_anmeldung_zeigt_fehlende_rechte(style, tmp_path, schluessel):
    from goodnews_shorts.web.app import _verbindungen

    object.__setattr__(style, "root", tmp_path)
    style.upload.plattformen = ["youtube"]
    ablage = Tokenablage(tmp_path)
    ablage.schreiben("youtube", {"access_token": "a", "refresh_token": "r",
                                 "scope": "https://www.googleapis.com/auth/youtube.upload"},
                     anmeldung=True)

    eintrag = _verbindungen(style)[0]
    assert eintrag["fehlende_rechte"] == ["youtube.readonly", "yt-analytics.readonly"]
    assert eintrag["zustand"] == "ok", "Hochladen geht weiter -- kein Alarm"
    seite = TestClient(erstelle_app(style)).get("/einstellungen").text
    assert "für die Kanalzahlen einmal „Neu verbinden“" in seite

    ablage.schreiben("youtube", {"access_token": "a", "refresh_token": "r",
                                 "scope": youtube.BEREICH})
    assert _verbindungen(style)[0]["fehlende_rechte"] == []
    ablage.schreiben("youtube", {"access_token": "a", "refresh_token": "r"})
    assert _verbindungen(style)[0]["fehlende_rechte"] == [], "ohne scope kein falscher Alarm"
