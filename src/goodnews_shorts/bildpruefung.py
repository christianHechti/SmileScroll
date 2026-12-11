"""Bildpruefung -- jedes Bild wird angesehen, bevor ein Mensch es muss.

FLUX zeichnet Menschen meist richtig, aber nicht immer: Haende ohne Koerper,
ein drittes Bein, zwei Ringer, die ineinander verschmelzen. Bisher fiel das
erst beim Durchsehen auf, und jedes neu gewuerfelte Bild kostete dann noch
einmal vier Minuten Warten. Die Pruefung laeuft deshalb nachts mit (siehe
nachtlauf.py): pruefen, nachrechnen, wieder pruefen.

Was davon automatisch entscheidet, ist gemessen (05./06.10.2026, Abschnitt 12
in docs/projektstand.md):

- **Die Handregel** entscheidet. Ein Handdetektor und ein Personendetektor
  (YOLO, gerechnet mit dem Python von ComfyUI): Eine Hand, die in keiner
  Person liegt, ist eine Hand ohne Koerper. Fand die losen Haende in Chemnitz
  Bild 8, kein Fehlalarm auf 36 guten FLUX-Bildern.
- **Die Motivpruefung** gibt es nicht mehr (entfernt am 23.11.2026, davor
  seit 06.10. abgeschaltet). Ein Bild-Sprachmodell ueber Ollama fragte je
  Gegenstand aus der Bildbeschreibung "ist das zu sehen?". Es fand alle fuenf
  Abweichungen im Tokio-Vergleich (Schwert statt Muellzange), lehnte aber auch
  15 von 36 guten Bildern ab -- jedes dritte gute Bild waere neu gerechnet
  worden. Der Code steht in der Git-Geschichte (Commit 6dc8077 und davor).
- **Anatomie per Sprachmodell** gibt es nicht mehr. Es fuellte bei
  verschmolzenen Ringern brav "zwei Arme, zwei Beine" aus und fand keinen
  einzigen Fehler.

Verschmolzene Koerper, dritte Beine und falsch gebogene Gelenke erkennt damit
nichts. Das Durchsehen am Morgen bleibt.

Die Befunde stehen je Projekt in ``.work/bildpruefung.json``, verknuepft mit
einem Fingerabdruck der Bilddatei. Ein Bild wird also nur einmal geprueft,
und wer es von Hand ersetzt, bekommt automatisch eine neue Pruefung.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from .config import Style
from .errors import ShortsError
from .log import get
from .project import Project

log = get(__name__)

# Die Nummer des Vorschaubilds -- dieselbe Zaehlung wie in stages.images.
VORSCHAU = 0


class PruefError(ShortsError):
    pass


@dataclass
class Befund:
    """Das Urteil ueber genau eine Bilddatei."""

    ok: bool
    grund: str
    fingerabdruck: str
    geprueft: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    # "modell" oder "hand" -- von Hand freigegeben schlaegt jedes Pruefurteil.
    von: str = "modell"
    sekunden: float = 0.0


def fingerabdruck(pfad: Path) -> str:
    return hashlib.sha1(pfad.read_bytes()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Die Handregel
# ---------------------------------------------------------------------------


# Liegt neben src/, nicht im Paket: Es laeuft mit einem anderen Interpreter.
HAENDE_SKRIPT = Path(__file__).resolve().parents[2] / "werkzeuge" / "haende.py"


class Pruefer:
    """Die Handregel."""

    def __init__(self, style: Style):
        self.cfg = style.bildpruefung

    def check(self) -> None:
        """Vor dem Lauf, nicht mittendrin: Was fehlt, soll abends auffallen."""
        if self.cfg.haende_python:
            for name, wert in (
                ("haende_python", self.cfg.haende_python),
                ("handmodell", self.cfg.handmodell),
                ("personenmodell", self.cfg.personenmodell),
            ):
                if not Path(wert).expanduser().exists():
                    raise PruefError(
                        f"Für die Handregel fehlt bildpruefung.{name}: {wert}",
                        hint=(
                            "Die Handregel rechnet mit dem Python von ComfyUI "
                            "(Impact-Pack bringt ultralytics mit). Pfade in style.yaml "
                            "prüfen, oder haende_python leer lassen, um sie abzuschalten."
                        ),
                    )

    def pruefe(self, pfad: Path) -> Befund:
        t0 = time.monotonic()
        gruende = []
        lose = self.lose_haende(pfad)
        if lose:
            haende = "1 Hand" if len(lose) == 1 else f"{len(lose)} Hände"
            gruende.append(f"{haende} ohne Körper")
        return Befund(
            ok=not gruende,
            grund="; ".join(gruende)[:500],
            fingerabdruck=fingerabdruck(pfad),
            sekunden=round(time.monotonic() - t0, 1),
        )

    def lose_haende(self, pfad: Path) -> list[float]:
        """Die Handregel: Konfidenzen der Haende, die in keiner Person liegen.

        Das Bild-Sprachmodell uebersah klatschende Haende ohne Koerper, die
        jeder Mensch sofort sieht (Chemnitz Bild 8, 05.10.2026). Ein
        Handdetektor findet sie, weil er nicht urteilt, sondern zaehlt.
        Unter einer Konfidenz von 0,55 meldete er an zwei SDXL-Bildern
        schwache Treffer; die echten lagen bei 0,56 bis 0,79.

        Ohne erkannte Person wird nichts gemeldet: Ringer im Clinch erkennt
        der Personendetektor nicht, ihre Haende waeren sonst alle "lose".
        """
        python = Path(self.cfg.haende_python).expanduser() if self.cfg.haende_python else None
        if python is None or not python.exists():
            return []
        try:
            lauf = subprocess.run(
                [
                    str(python),
                    str(HAENDE_SKRIPT),
                    str(Path(self.cfg.handmodell).expanduser()),
                    str(Path(self.cfg.personenmodell).expanduser()),
                    str(self.cfg.hand_schwelle),
                    str(pfad),
                ],
                capture_output=True,
                text=True,
                timeout=300,
            )
            ergebnis = json.loads(lauf.stdout.strip().splitlines()[-1])
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError, IndexError) as exc:
            log.warning("Handregel nicht ausgefuehrt", bild=pfad.name, grund=str(exc))
            return []
        if not ergebnis.get("personen"):
            return []
        return list(ergebnis.get("lose", []))


# ---------------------------------------------------------------------------
# Die Befunde je Projekt
# ---------------------------------------------------------------------------


def pruefpfad(projekt: Project, nummer: int) -> Path:
    """Welche Datei geprueft wird.

    Beim Vorschaubild das unbeschriftete Motiv: Der aufgesetzte Satz und das
    Logo verdecken genau die obere Bildhaelfte und stoeren das Modell nur.
    Fehlt das fertige Vorschaubild, gilt es als fehlend -- auch wenn ein
    altes Rohbild herumliegt. Am 28.10.2026 hielt ein Rohbild vom 21.10. den
    Nachtlauf davon ab, zwei geloeschte Vorschaubilder neu zu rechnen.
    """
    if nummer == VORSCHAU:
        if not projekt.thumbnail.exists():
            return projekt.thumbnail
        return projekt.thumbnail_roh if projekt.thumbnail_roh.exists() else projekt.thumbnail
    return projekt.segment_image(nummer)


class Befunde:
    """``.work/bildpruefung.json`` eines Projekts."""

    def __init__(self, projekt: Project):
        self.projekt = projekt
        self.pfad = projekt.work_dir / "bildpruefung.json"
        self.daten: dict[str, dict] = {}
        if self.pfad.exists():
            try:
                self.daten = json.loads(self.pfad.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                self.daten = {}

    def speichern(self) -> None:
        self.pfad.parent.mkdir(parents=True, exist_ok=True)
        self.pfad.write_text(
            json.dumps(self.daten, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def aktuell(self, nummer: int) -> Befund | None:
        """Der Befund zur Datei, die *jetzt* daliegt -- sonst None."""
        eintrag = self.daten.get(str(nummer), {}).get("befund")
        pfad = pruefpfad(self.projekt, nummer)
        if not eintrag or not pfad.exists():
            return None
        if eintrag.get("fingerabdruck") != fingerabdruck(pfad):
            return None
        return Befund(**eintrag)

    def eintragen(self, nummer: int, befund: Befund) -> None:
        eintrag = self.daten.setdefault(str(nummer), {})
        eintrag["befund"] = asdict(befund)
        if not befund.ok:
            # Die Ablehnungen bleiben stehen. Ohne sie liesse sich spaeter
            # nicht messen, wie oft und woran FLUX scheitert.
            eintrag.setdefault("abgelehnt", []).append(
                {"geprueft": befund.geprueft, "grund": befund.grund}
            )
        self.speichern()

    def von_hand_freigeben(self, nummer: int) -> bool:
        pfad = pruefpfad(self.projekt, nummer)
        if not pfad.exists():
            return False
        self.eintragen(
            nummer,
            Befund(
                ok=True,
                grund="von Hand freigegeben",
                fingerabdruck=fingerabdruck(pfad),
                von="hand",
            ),
        )
        return True

    def uebersicht(self, nummern: list[int]) -> dict[int, dict]:
        """{Nummer: {"stand": ok|abgelehnt|ungeprueft|fehlt, "grund": ...}} fuer die Seite."""
        out: dict[int, dict] = {}
        for n in nummern:
            if not pruefpfad(self.projekt, n).exists():
                out[n] = {"stand": "fehlt", "grund": ""}
                continue
            b = self.aktuell(n)
            if b is None:
                out[n] = {"stand": "ungeprueft", "grund": ""}
            else:
                out[n] = {
                    "stand": "ok" if b.ok else "abgelehnt",
                    "grund": b.grund,
                    "von": b.von,
                }
        return out


def nummern(skript) -> list[int]:
    """Vorschaubild zuerst, dann die Segmente."""
    return [VORSCHAU] + [s.index for s in skript.segments]
