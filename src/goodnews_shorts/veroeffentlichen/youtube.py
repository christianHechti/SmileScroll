"""YouTube: Anmeldung per OAuth und Upload ueber die Data API v3.

Direkt ueber HTTP statt ueber google-api-python-client: Es sind drei Aufrufe,
und die Bibliothek zieht ein halbes Dutzend Pakete nach.

Zwei Einschraenkungen, die nicht im Code liegen, sondern bei Google:

- **Ohne Audit bleibt jeder Upload privat.** API-Projekte, die nach dem
  28.07.2020 angelegt wurden, laden bis zur Pruefung durch Google nur privat
  hoch. Die Sichtbarkeit wird deshalb aus der Antwort gelesen, nicht aus der
  Bestellung.
- **Im Testmodus verfaellt die Anmeldung nach sieben Tagen.** Solange der
  OAuth-Zustimmungsbildschirm auf "Testing" steht, gilt das refresh_token nur
  eine Woche. Danach heisst es: neu verbinden.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode

import httpx

from ..config import UploadCfg
from ..errors import UploadError
from .felder import Ergebnis, Felder, pruefe_antwort
from .zugang import App

ANMELDUNG = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
# Hochladen, dazu seit 23.11.2026 lesend die Zahlen des Kanals: Aufrufe,
# Likes, Kommentare (youtube.readonly) und Wiedergabedauer, Zuschauerbindung
# (yt-analytics.readonly). Abgeholt wird damit noch nichts -- das ist die
# geparkte Idee "Prompt nach gemessenen Zahlen" in docs/backlog.md.
# Beide APIs muessen im Google-Cloud-Projekt aktiviert sein.
BEREICHE = ("youtube.upload", "youtube.readonly", "yt-analytics.readonly")
GOOGLE_BEREICH = "https://www.googleapis.com/auth/"
BEREICH = " ".join(GOOGLE_BEREICH + b for b in BEREICHE)

# So steht ein geplanter Upload im Zustand des Projekts.
GEPLANT = "geplant"

# Grenzen der API, keine Stilfragen.
TITEL_MAX = 100
BESCHREIBUNG_MAX_BYTES = 5000
TAGS_MAX_ZEICHEN = 500


def fehlende_bereiche(scope: str) -> list[str]:
    """Bereiche, die eine gespeicherte Anmeldung noch nicht hat.

    Leer, wenn Google keinen scope mitgeschickt hat: Dann laesst sich nichts
    sagen, und ein falscher Alarm waere schlimmer als keiner.
    """
    if not scope.strip():
        return []
    vorhanden = {b.removeprefix(GOOGLE_BEREICH) for b in scope.split()}
    return [b for b in BEREICHE if b not in vorhanden]


def anmelde_url(app: App, rueckweg: str, state: str, challenge: str) -> str:
    return (
        ANMELDUNG
        + "?"
        + urlencode(
            {
                "client_id": app.kennung,
                "redirect_uri": rueckweg,
                "response_type": "code",
                "scope": BEREICH,
                # offline + consent: sonst gibt es beim zweiten Verbinden kein
                # refresh_token, und nach einer Stunde waere der Zugang weg.
                "access_type": "offline",
                "prompt": "consent",
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
    )


def code_tauschen(client: httpx.Client, app: App, code: str, rueckweg: str, verifier: str) -> dict:
    antwort = client.post(
        TOKEN,
        data={
            "client_id": app.kennung,
            "client_secret": app.geheimnis,
            "code": code,
            "code_verifier": verifier,
            "grant_type": "authorization_code",
            "redirect_uri": rueckweg,
        },
    )
    return pruefe_antwort(antwort, "Anmeldung bei YouTube")


def erneuern(client: httpx.Client, app: App, refresh_token: str) -> dict:
    antwort = client.post(
        TOKEN,
        data={
            "client_id": app.kennung,
            "client_secret": app.geheimnis,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
    )
    if antwort.status_code == 400 and "invalid_grant" in antwort.text:
        raise UploadError(
            "Die Anmeldung bei YouTube ist abgelaufen.",
            hint=(
                "Neu verbinden. Solange die Google-App im Testmodus ist, "
                "passiert das alle sieben Tage."
            ),
        )
    return pruefe_antwort(antwort, "Erneuern des YouTube-Zugangs")


def _sauber(text: str) -> str:
    """Spitze Klammern lehnt die API in Titel und Beschreibung ab."""
    return text.replace("<", "‹").replace(">", "›")


def _kuerze_bytes(text: str, grenze: int) -> str:
    roh = text.encode("utf-8")
    if len(roh) <= grenze:
        return text
    return roh[: grenze - 3].decode("utf-8", errors="ignore").rstrip() + "…"


def _tags(hashtags: list[str]) -> list[str]:
    tags, summe = [], 0
    for h in hashtags:
        # Die API zaehlt ein Komma zwischen den Tags mit.
        if summe + len(h) + 1 > TAGS_MAX_ZEICHEN:
            break
        tags.append(h)
        summe += len(h) + 1
    return tags


def _titel(titel: str, hashtags: list[str]) -> str:
    """Hashtags anhaengen, die im Titel noch fehlen; gekuerzt wird nur der Text."""
    vorhanden = titel.casefold()
    anhang = " ".join(f"#{h}" for h in hashtags if f"#{h}".casefold() not in vorhanden)
    platz = TITEL_MAX - len(anhang) - 1 if anhang else TITEL_MAX
    if len(titel) > platz:
        titel = titel[: platz - 1].rstrip() + "…"
    return f"{titel} {anhang}" if anhang else titel


def startzeit(geplant: datetime) -> str:
    """RFC 3339 in UTC, wie publishAt es verlangt. Ohne Zeitzone gilt Ortszeit."""
    return geplant.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def metadaten(
    felder: Felder, cfg: UploadCfg, geplant: datetime | None = None, sprache: str = ""
) -> dict:
    """Die Felder fuer den Upload.

    ``sprache`` ist die des Kanals: Titel, Beschreibung und Ton. Leer laesst
    die Angabe weg, dann raet YouTube.

    Mit ``geplant`` laedt YouTube das Video privat hoch und schaltet es zur
    Startzeit selbst frei -- publishAt verlangt privacyStatus "private".
    """
    titel = _titel(_sauber(felder.titel), cfg.youtube_titel_hashtags)
    beschreibung = felder.beschreibung
    if felder.hashtags:
        beschreibung = f"{beschreibung}\n\n{felder.hashtag_zeile}".strip()
    status = {
        "privacyStatus": "private" if geplant else cfg.youtube_sichtbarkeit,
        "selfDeclaredMadeForKids": cfg.selbst_fuer_kinder,
        "containsSyntheticMedia": cfg.ki_kennzeichnung,
    }
    if geplant:
        status["publishAt"] = startzeit(geplant)
    snippet = {
        "title": titel,
        "description": _kuerze_bytes(_sauber(beschreibung), BESCHREIBUNG_MAX_BYTES),
        "tags": _tags(felder.hashtags),
        "categoryId": cfg.youtube_kategorie,
    }
    if sprache:
        snippet["defaultLanguage"] = sprache
        snippet["defaultAudioLanguage"] = sprache
    return {"snippet": snippet, "status": status}


def hochladen(
    client: httpx.Client,
    access_token: str,
    video: Path,
    felder: Felder,
    cfg: UploadCfg,
    geplant: datetime | None = None,
    sprache: str = "",
) -> Ergebnis:
    """Fortsetzbarer Upload in zwei Schritten: anmelden, dann die Datei am Stueck.

    Ein Short hat 10 bis 30 MB -- Teilstuecke lohnen sich dafuer nicht.
    """
    groesse = video.stat().st_size
    kopf = {"Authorization": f"Bearer {access_token}"}
    start = client.post(
        UPLOAD,
        params={"uploadType": "resumable", "part": "snippet,status"},
        headers={
            **kopf,
            "X-Upload-Content-Length": str(groesse),
            "X-Upload-Content-Type": "video/mp4",
        },
        json=metadaten(felder, cfg, geplant, sprache),
    )
    pruefe_antwort(start, "Anmelden des YouTube-Uploads")
    ziel = start.headers.get("Location")
    if not ziel:
        raise UploadError("YouTube hat keine Upload-Adresse zurückgegeben.")

    antwort = client.put(
        ziel,
        headers={**kopf, "Content-Type": "video/mp4", "Content-Length": str(groesse)},
        content=video.read_bytes(),
    )
    daten = pruefe_antwort(antwort, "Upload zu YouTube")
    video_id = daten.get("id")
    if not video_id:
        raise UploadError("YouTube hat den Upload angenommen, aber keine Video-ID gemeldet.")
    status = daten.get("status") or {}
    sichtbarkeit = status.get("privacyStatus", "")
    # Geplant gilt nur, was YouTube mit Startzeit zurueckmeldet. Ohne Audit
    # bleibt ein Upload privat -- dann fehlt publishAt in der Antwort, und das
    # Video waere sonst als geplant vermerkt, ginge aber nie online.
    if geplant and status.get("publishAt"):
        return Ergebnis(
            plattform="youtube",
            video_id=video_id,
            url=f"https://youtube.com/shorts/{video_id}",
            sichtbarkeit=GEPLANT,
            oeffentlich=True,
            seit=geplant,
        )
    return Ergebnis(
        plattform="youtube",
        video_id=video_id,
        url=f"https://youtube.com/shorts/{video_id}",
        sichtbarkeit=sichtbarkeit,
        oeffentlich=sichtbarkeit == "public",
    )
