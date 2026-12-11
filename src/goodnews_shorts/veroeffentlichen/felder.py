"""Was hochgeladen wird und was dabei herauskommt -- fuer beide Plattformen gleich."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import httpx
import yaml

from ..errors import UploadError


@dataclass
class Felder:
    """Titel, Beschreibung, Hashtags -- so, wie sie in metadata.yaml stehen.

    Gelesen wird die Datei, nicht neu gebaut: Was im Feld "Zum Hochladen" der
    Oberflaeche steht, soll auch hochgeladen werden.
    """

    titel: str
    beschreibung: str
    hashtags: list[str] = field(default_factory=list)

    @classmethod
    def aus_datei(cls, pfad: Path) -> Felder:
        if not pfad.exists():
            raise UploadError(
                "metadata.yaml fehlt -- es gibt nichts, was in die Uploadfelder käme.",
                hint="Das Video neu montieren; dabei entsteht die Datei.",
            )
        daten = yaml.safe_load(pfad.read_text(encoding="utf-8")) or {}
        titel = str(daten.get("titel") or "").strip()
        if not titel:
            raise UploadError("metadata.yaml enthält keinen Titel.")
        return cls(
            titel=titel,
            beschreibung=str(daten.get("beschreibung") or "").strip(),
            hashtags=[str(h).lstrip("#") for h in daten.get("hashtags") or []],
        )

    @property
    def hashtag_zeile(self) -> str:
        return " ".join(f"#{h}" for h in self.hashtags)


@dataclass
class Ergebnis:
    """Was eine Plattform nach dem Upload meldet."""

    plattform: str
    video_id: str
    url: str
    # Wie die Plattform den Beitrag tatsaechlich fuehrt -- nicht, was bestellt
    # war. Ohne Audit weicht das ab.
    sichtbarkeit: str
    oeffentlich: bool
    # Nur bei einem geplanten Upload: wann er online geht.
    seit: datetime | None = None


def pruefe_antwort(antwort: httpx.Response, was: str) -> dict:
    """JSON der Antwort, oder ein UploadError mit dem, was die Plattform sagt."""
    try:
        daten = antwort.json()
    except ValueError:
        daten = {}
    if antwort.is_success:
        return daten
    fehler = daten.get("error") if isinstance(daten, dict) else None
    if isinstance(fehler, dict):
        text = fehler.get("message") or fehler.get("code") or ""
    else:
        text = str(daten.get("error_description") or fehler or "") if daten else ""
    raise UploadError(
        f"{was} fehlgeschlagen (HTTP {antwort.status_code}): {text or antwort.text[:200]}"
    )
