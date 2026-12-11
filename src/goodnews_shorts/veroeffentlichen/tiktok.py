"""TikTok: Anmeldung per Login Kit (Desktop) und Entwurf ueber die Content Posting API.

Das Video geht als Entwurf in den Posteingang der TikTok-App; Text, Sound und
Sichtbarkeit waehlt man dort und postet von Hand. Der Ablauf: den Entwurf
anmelden (inbox/video/init), die Datei in Stuecken hochladen, den Stand
abfragen, bis TikTok sie im Posteingang meldet.

Direct Post gab es hier bis zum 23.11.2026 als eigene Seite. Der Audit dafuer
wurde am 05.10.2026 abgelehnt, und TikToks Richtlinien schliessen Werkzeuge
fuer einen einzelnen Kanal aus (nachgelesen 17.11.2026, docs/backlog.md).
Der Code steht in der Git-Geschichte (Commit 6dc8077 und davor).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

import httpx

from ..errors import UploadError
from .felder import pruefe_antwort
from .zugang import App

ANMELDUNG = "https://www.tiktok.com/v2/auth/authorize/"
API = "https://open.tiktokapis.com/v2"
TOKEN = f"{API}/oauth/token/"
KONTO = f"{API}/post/publish/creator_info/query/"
# Entwurf in den Posteingang der TikTok-App. Kein Direct Post, deshalb kein
# Direct-Post-Audit: Veroeffentlicht wird in der App, von Hand.
ENTWURF = f"{API}/post/publish/inbox/video/init/"
STAND = f"{API}/post/publish/status/fetch/"
# video.upload fuer den Entwurf. video.publish stammt aus der Direct-Post-Zeit
# und wird nicht mehr gebraucht; es bleibt angefragt, bis jemand die
# Anmeldung ohne es live erprobt hat. Jeder Bereich muss im Entwicklerportal
# freigeschaltet sein, sonst lehnt TikTok schon die Anmeldung ab.
BEREICHE = "user.info.basic,video.publish,video.upload"

# Grenzen der API, keine Stilfragen.
STUECK_MAX = 64 * 1024 * 1024
STUECK_REGEL = 10 * 1024 * 1024
# Wie lange auf die Verarbeitung gewartet wird. Ein Short ist klein; wenn es
# nach fuenf Minuten nicht durch ist, stimmt etwas anderes nicht.
WARTEN_MAX_S = 300.0
WARTEN_TAKT_S = 5.0

JSON_KOPF = {"Content-Type": "application/json; charset=UTF-8"}


def anmelde_url(app: App, rueckweg: str, state: str, challenge: str) -> str:
    return (
        ANMELDUNG
        + "?"
        + urlencode(
            {
                "client_key": app.kennung,
                "scope": BEREICHE,
                "response_type": "code",
                "redirect_uri": rueckweg,
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
    )


def _token_antwort(antwort: httpx.Response, was: str) -> dict:
    daten = pruefe_antwort(antwort, was)
    # TikTok meldet Fehler beim Token auch mit HTTP 200.
    if daten.get("error"):
        raise UploadError(
            f"{was} fehlgeschlagen: {daten.get('error_description') or daten['error']}",
            hint="Neu verbinden." if daten["error"] == "invalid_grant" else None,
        )
    return daten


def code_tauschen(client: httpx.Client, app: App, code: str, rueckweg: str, verifier: str) -> dict:
    antwort = client.post(
        TOKEN,
        data={
            "client_key": app.kennung,
            "client_secret": app.geheimnis,
            "code": code,
            "code_verifier": verifier,
            "grant_type": "authorization_code",
            "redirect_uri": rueckweg,
        },
    )
    return _token_antwort(antwort, "Anmeldung bei TikTok")


def erneuern(client: httpx.Client, app: App, refresh_token: str) -> dict:
    antwort = client.post(
        TOKEN,
        data={
            "client_key": app.kennung,
            "client_secret": app.geheimnis,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
    )
    return _token_antwort(antwort, "Erneuern des TikTok-Zugangs")


def _api(client: httpx.Client, url: str, token: str, body: dict, was: str) -> dict:
    antwort = client.post(url, headers={**JSON_KOPF, "Authorization": f"Bearer {token}"}, json=body)
    try:
        daten = antwort.json()
    except ValueError:
        daten = {}
    fehler = (daten.get("error") or {}) if isinstance(daten, dict) else {}
    code = fehler.get("code", "")
    if antwort.is_success and code in ("", "ok"):
        return daten.get("data") or {}
    # Die Kennung dieser einen Anfrage. Mit ihr kann der TikTok-Support
    # nachsehen, was auf seiner Seite passiert ist -- ohne sie nicht.
    log_id = fehler.get("log_id", "")
    fuer_support = f" Für den TikTok-Support: log_id {log_id}." if log_id else ""
    if code == "unaudited_client_can_only_post_to_private_accounts":
        raise UploadError(
            "TikTok nimmt von dieser App nur Uploads auf private Konten an.",
            hint=(
                "Ohne Audit der App muss das ganze TikTok-Konto privat sein. "
                "Ist der Direct-Post-Audit im Entwicklerportal bestanden, TikTok "
                "neu verbinden und erneut versuchen; hilft das nicht, liegt es bei "
                "TikTok." + fuer_support
            ),
        )
    if code == "access_token_invalid":
        raise UploadError("Der TikTok-Zugang ist ungültig.", hint="Neu verbinden.")
    if code == "spam_risk_too_many_posts":
        raise UploadError("TikTok meldet zu viele Beiträge heute.", hint="Morgen erneut.")
    if code == "spam_risk_user_banned_from_posting":
        raise UploadError("TikTok lässt dieses Konto derzeit nicht posten.")
    if code == "reached_active_user_cap":
        raise UploadError(
            "Die App hat ihr Tageskontingent an Nutzern erreicht.", hint="Morgen erneut."
        )
    if not antwort.is_success:
        try:
            pruefe_antwort(antwort, was)
        except UploadError as exc:
            raise UploadError(exc.message, hint=(exc.hint or "") + fuer_support or None) from None
    raise UploadError(
        f"{was} fehlgeschlagen: {code} {fehler.get('message', '')}".strip(),
        hint=fuer_support.strip() or None,
    )


def stueckelung(groesse: int) -> tuple[int, int]:
    """(Stueckgroesse, Anzahl) nach den Regeln der Media-Transfer-Anleitung.

    Bis 64 MB am Stueck. Darueber 10-MB-Stuecke; die Anzahl ist abgerundet,
    das letzte Stueck nimmt den Rest mit auf.
    """
    if groesse <= STUECK_MAX:
        return groesse, 1
    return STUECK_REGEL, groesse // STUECK_REGEL


@dataclass
class Konto:
    """Wer verbunden ist -- fuer "Pruefen" in den Einstellungen."""

    nickname: str
    benutzername: str


def konto(client: httpx.Client, access_token: str) -> Konto:
    daten = _api(client, KONTO, access_token, {}, "Abfrage des TikTok-Kontos")
    return Konto(
        nickname=daten.get("creator_nickname", ""),
        benutzername=daten.get("creator_username", ""),
    )


def _datei_senden(
    client: httpx.Client,
    ziel: str,
    video: Path,
    stueck: int,
    anzahl: int,
    notiz: Callable[[str], None],
) -> None:
    """Die Datei in Stuecken an die Upload-Adresse, die TikTok vergeben hat."""
    groesse = video.stat().st_size
    with video.open("rb") as fh:
        for i in range(anzahl):
            anfang = i * stueck
            # Das letzte Stueck nimmt den Rest mit.
            ende = groesse if i == anzahl - 1 else anfang + stueck
            daten = fh.read(ende - anfang)
            if anzahl > 1:
                notiz(f"TikTok: Stück {i + 1} von {anzahl}")
            antwort = client.put(
                ziel,
                headers={
                    "Content-Type": "video/mp4",
                    "Content-Length": str(len(daten)),
                    "Content-Range": f"bytes {anfang}-{ende - 1}/{groesse}",
                },
                content=daten,
            )
            if antwort.status_code not in (201, 206):
                raise UploadError(
                    f"Upload zu TikTok fehlgeschlagen (HTTP {antwort.status_code}, "
                    f"Stück {i + 1} von {anzahl})."
                )


def als_entwurf(
    client: httpx.Client,
    access_token: str,
    video: Path,
    notiz: Callable[[str], None] = lambda _t: None,
    warte: Callable[[float], None] | None = None,
    hochgeladen: Callable[[str], None] = lambda _p: None,
) -> tuple[str, str]:
    """Das Video als Entwurf in den Posteingang der TikTok-App schicken.

    Gibt (publish_id, letzter Stand) zurueck. ``hochgeladen`` meldet die
    publish_id, sobald die Datei bei TikTok liegt -- vor dem Warten. Am
    08.10.2026 stand der erste echte Entwurf nach 300 s noch auf
    PROCESSING_UPLOAD; ohne die Meldung waere er nirgends vermerkt gewesen,
    und ein zweiter Klick haette ein Duplikat geschickt.

    Text, Sichtbarkeit, Musik und alles andere
    waehlt man danach in der App -- die API nimmt hier nur die Datei an.
    Deshalb gelten die Vorgaben fuer die Upload-Seite (Content Sharing
    Guidelines) nicht, und es braucht keinen Direct-Post-Audit.
    """
    warte = warte or time.sleep
    groesse = video.stat().st_size
    stueck, anzahl = stueckelung(groesse)
    angemeldet = _api(
        client,
        ENTWURF,
        access_token,
        {
            "source_info": {
                "source": "FILE_UPLOAD",
                "video_size": groesse,
                "chunk_size": stueck,
                "total_chunk_count": anzahl,
            }
        },
        "Anmelden des TikTok-Entwurfs",
    )
    publish_id = angemeldet.get("publish_id", "")
    ziel = angemeldet.get("upload_url", "")
    if not publish_id or not ziel:
        raise UploadError("TikTok hat keine Upload-Adresse zurückgegeben.")
    _datei_senden(client, ziel, video, stueck, anzahl, notiz)
    hochgeladen(publish_id)

    notiz("TikTok übernimmt das Video")
    gewartet = 0.0
    letzter = ""
    while True:
        stand = _api(client, STAND, access_token, {"publish_id": publish_id}, "Standabfrage")
        status = stand.get("status", "")
        if status != letzter:
            notiz(f"TikTok: {STATUS.get(status, status)}")
            letzter = status
        # Fuer einen Entwurf ist das der Endstand -- weiter geht es in der App.
        if status in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
            return publish_id, status
        if status == "FAILED":
            raise UploadError(
                f"TikTok hat den Entwurf abgelehnt: {stand.get('fail_reason', 'ohne Grund')}."
            )
        if gewartet >= WARTEN_MAX_S:
            # Kein Fehler: Die Datei liegt bei TikTok, nur die Verarbeitung
            # dauert. Ob sie ankommt, zeigt die App.
            notiz(
                f"TikTok verarbeitet nach {int(WARTEN_MAX_S)} s noch -- "
                "in der TikTok-App im Posteingang nachsehen"
            )
            return publish_id, status
        warte(WARTEN_TAKT_S)
        gewartet += WARTEN_TAKT_S


# Was die Standabfrage meldet, in Worten fuer das Protokoll.
STATUS = {
    "PROCESSING_UPLOAD": "Upload wird verarbeitet",
    "PROCESSING_DOWNLOAD": "Video wird übernommen",
    "SEND_TO_USER_INBOX": "an den Posteingang geschickt",
    "PUBLISH_COMPLETE": "veröffentlicht — im Profil kann es noch einige Minuten dauern",
    "FAILED": "abgelehnt",
}
