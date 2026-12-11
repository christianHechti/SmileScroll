"""Zugang zu den Plattformen: App-Schluessel aus .env, Tokens auf der Platte.

Beide Plattformen verlangen OAuth. Der Nutzer meldet sich einmal im Browser
an, die Plattform schickt ihn mit einem Code an die Oberflaeche zurueck, und
der Code wird gegen ein Token getauscht. Das Token liegt danach unter
``.zugang/<plattform>.json`` -- ausserhalb des Git und nur fuer den eigenen
Nutzer lesbar, denn wer es hat, kann auf dem Kanal veroeffentlichen.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
from dataclasses import dataclass
from pathlib import Path

from ..errors import ConfigError

ORDNER = ".zugang"

# Welche Umgebungsvariablen die App-Schluessel tragen. TikTok nennt die
# Kennung "client key", Google "client id" -- gemeint ist dasselbe.
SCHLUESSEL: dict[str, tuple[str, str]] = {
    "youtube": ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET"),
    "tiktok": ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET"),
}

# Was die Oberflaeche selbst zum Token vermerkt -- nicht von der Plattform.
VERMERKE = ("verbunden_am", "geprueft_am", "konto")

# Ein Token, das in weniger als dieser Zeit ablaeuft, wird vorher erneuert.
# Ein Upload dauert selbst eine Weile; mitten darin soll es nicht verfallen.
PUFFER_S = 300


@dataclass
class App:
    """Die Kennung der eigenen App bei der Plattform."""

    kennung: str
    geheimnis: str


def app_schluessel(plattform: str) -> App | None:
    """Die App-Schluessel aus der Umgebung, oder None, wenn einer fehlt."""
    name_kennung, name_geheimnis = SCHLUESSEL[plattform]
    kennung = os.environ.get(name_kennung, "").strip()
    geheimnis = os.environ.get(name_geheimnis, "").strip()
    if not kennung or not geheimnis:
        return None
    return App(kennung, geheimnis)


def app_oder_fehler(plattform: str) -> App:
    app = app_schluessel(plattform)
    if app is None:
        a, b = SCHLUESSEL[plattform]
        raise ConfigError(
            f"{a} und {b} fehlen in .env.",
            hint="Einrichtung in docs/veroeffentlichen.md.",
        )
    return app


def pkce_paar(hex_challenge: bool = False) -> tuple[str, str]:
    """(verifier, challenge).

    Google erwartet den SHA-256 als base64url, TikTok fuer Desktop-Apps als
    Hexadezimalzahl -- so steht es in deren Anleitung, auch wenn es vom
    RFC abweicht.
    """
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    if hex_challenge:
        return verifier, digest.hex()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class Tokenablage:
    """Die Tokens je Plattform, als JSON unter .zugang/."""

    def __init__(self, root: Path):
        self.ordner = Path(root) / ORDNER

    def pfad(self, plattform: str) -> Path:
        return self.ordner / f"{plattform}.json"

    def lesen(self, plattform: str) -> dict | None:
        p = self.pfad(plattform)
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def schreiben(self, plattform: str, token: dict, *, anmeldung: bool = False) -> None:
        """Speichern, mit Ablaufzeit als Zeitpunkt statt als Dauer.

        ``anmeldung`` heisst: frisch im Browser angemeldet, nicht erneuert.
        Dann beginnen die eigenen Vermerke (verbunden seit, geprueft) neu.

        ``expires_in`` ist relativ zum Moment der Antwort -- beim naechsten
        Lesen waere es wertlos.
        """
        daten = dict(token)
        jetzt = time.time()
        if "expires_in" in daten:
            daten["laeuft_ab"] = jetzt + float(daten.pop("expires_in"))
        # TikTok nennt es refresh_expires_in, Google refresh_token_expires_in
        # (nur solange die Google-App im Testmodus ist: sieben Tage).
        for feld in ("refresh_expires_in", "refresh_token_expires_in"):
            if feld in daten:
                daten["erneuerung_laeuft_ab"] = jetzt + float(daten.pop(feld))
        # Manche Erneuerungen liefern kein neues refresh_token -- dann gilt das alte.
        alt = self.lesen(plattform) or {}
        if not daten.get("refresh_token") and alt.get("refresh_token"):
            daten["refresh_token"] = alt["refresh_token"]
        # Was die Plattform beim Erneuern nicht neu schickt, gilt weiter.
        # Nach einer neuen Anmeldung beginnt der Vermerk von vorn.
        if not anmeldung:
            for feld in VERMERKE + ("erneuerung_laeuft_ab",):
                if feld not in daten and feld in alt:
                    daten[feld] = alt[feld]
        else:
            daten["verbunden_am"] = jetzt

        self.ordner.mkdir(parents=True, exist_ok=True)
        os.chmod(self.ordner, 0o700)
        p = self.pfad(plattform)
        p.write_text(json.dumps(daten, indent=2, ensure_ascii=False), encoding="utf-8")
        os.chmod(p, 0o600)

    def vermerken(self, plattform: str, **felder) -> None:
        """Eigene Vermerke ans Token haengen, ohne es anzufassen."""
        daten = self.lesen(plattform)
        if daten is None:
            return
        daten.update({k: v for k, v in felder.items() if k in VERMERKE})
        p = self.pfad(plattform)
        p.write_text(json.dumps(daten, indent=2, ensure_ascii=False), encoding="utf-8")
        os.chmod(p, 0o600)

    def loeschen(self, plattform: str) -> None:
        self.pfad(plattform).unlink(missing_ok=True)

    def verbunden(self, plattform: str) -> bool:
        token = self.lesen(plattform)
        return bool(token and token.get("refresh_token"))

    @staticmethod
    def frisch(token: dict) -> bool:
        return time.time() + PUFFER_S < float(token.get("laeuft_ab", 0))


def herkunft(plattform: str, env_datei: Path) -> str:
    """Welcher App-Schluessel greift, und woher er kommt -- fuer die Startmeldung.

    load_env laesst bereits gesetzte Umgebungsvariablen stehen. Bringt das
    Terminal noch einen alten Schluessel mit, gewinnt der gegen .env, und man
    sucht den Fehler an der falschen Stelle. Deshalb wird es beim Start gesagt.
    """
    from dotenv import dotenv_values

    name, _ = SCHLUESSEL[plattform]
    aktiv = os.environ.get(name, "").strip()
    if not aktiv:
        return "kein Schlüssel"
    art = "Sandbox" if plattform == "tiktok" and aktiv.startswith("sb") else "Production"
    if plattform != "tiktok":
        art = "eingerichtet"
    datei = (dotenv_values(env_datei).get(name) or "").strip() if env_datei.exists() else ""
    if datei and datei != aktiv:
        return f"{art} -- ACHTUNG: aus der Umgebung, nicht aus .env (dort steht ein anderer Wert)"
    return f"{art}, aus .env" if datei else f"{art}, aus der Umgebung"
