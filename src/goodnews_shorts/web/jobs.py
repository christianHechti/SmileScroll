"""Hintergrundlaeufe fuer die Oberflaeche.

Die Stufen dauern Minuten. Der Browser soll darauf nicht warten, also laufen
sie in einem Thread, und die Seite fragt den Stand ab.

Bewusst schlicht gehalten: ein Prozess, ein Nutzer, ein Lauf je Projekt. Eine
Aufgabenwarteschlange waere hier Aufwand ohne Gegenwert.
"""

from __future__ import annotations

import threading
import traceback
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from ..errors import ShortsError

Status = Literal["laeuft", "fertig", "fehler"]


@dataclass
class Job:
    """Ein laufender oder abgeschlossener Durchlauf."""

    projekt: str
    was: str  # "make" oder "render"
    status: Status = "laeuft"
    begonnen: datetime = field(default_factory=datetime.now)
    beendet: datetime | None = None
    schritt: str = ""
    meldung: str = ""
    hinweis: str = ""
    zeilen: deque[str] = field(default_factory=lambda: deque(maxlen=200))
    ergebnis: str = ""

    def notiz(self, text: str) -> None:
        self.schritt = text
        self.zeilen.append(f"{datetime.now():%H:%M:%S}  {text}")

    @property
    def dauer_s(self) -> float:
        ende = self.beendet or datetime.now()
        return (ende - self.begonnen).total_seconds()

    def als_dict(self) -> dict:
        return {
            "projekt": self.projekt,
            "was": self.was,
            "status": self.status,
            "schritt": self.schritt,
            "meldung": self.meldung,
            "hinweis": self.hinweis,
            "ergebnis": self.ergebnis,
            "dauer_s": round(self.dauer_s),
            "zeilen": list(self.zeilen)[-12:],
        }


class Laeufe:
    """Alle Laeufe dieser Sitzung, je Projekt hoechstens einer gleichzeitig."""

    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._sperre = threading.Lock()

    def laeuft(self, projekt: str) -> bool:
        job = self._jobs.get(projekt)
        return job is not None and job.status == "laeuft"

    def get(self, projekt: str) -> Job | None:
        return self._jobs.get(projekt)

    def starten(self, projekt: str, was: str, arbeit: Callable[[Job], str]) -> Job:
        """``arbeit`` bekommt den Job (fuer Zwischenmeldungen) und gibt ein Ergebnis zurueck."""
        with self._sperre:
            if self.laeuft(projekt):
                raise ShortsError(
                    "Fuer dieses Projekt laeuft schon ein Durchlauf.",
                    hint="Warte, bis er fertig ist.",
                )
            job = Job(projekt=projekt, was=was)
            self._jobs[projekt] = job

        def huelle() -> None:
            try:
                job.ergebnis = arbeit(job) or ""
                job.status = "fertig"
                job.notiz("fertig")
            except ShortsError as exc:
                job.status = "fehler"
                job.meldung = exc.message
                job.hinweis = exc.hint or ""
                job.notiz(f"Abbruch: {exc.message}")
            except Exception as exc:  # noqa: BLE001 -- sonst stirbt der Thread stumm
                job.status = "fehler"
                job.meldung = f"Unerwarteter Fehler: {exc}"
                job.hinweis = "Einzelheiten stehen in run.log im Projektordner."
                job.zeilen.append(traceback.format_exc().strip().splitlines()[-1])
            finally:
                job.beendet = datetime.now()

        threading.Thread(target=huelle, daemon=True, name=f"{was}:{projekt}").start()
        return job

    def aufraeumen(self, projekt: str) -> None:
        """Einen abgeschlossenen Lauf vergessen, damit die Seite ihn nicht mehr zeigt."""
        job = self._jobs.get(projekt)
        if job is not None and job.status != "laeuft":
            del self._jobs[projekt]


laeufe = Laeufe()
