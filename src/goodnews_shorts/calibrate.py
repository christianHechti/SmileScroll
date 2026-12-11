"""Sprechtempo der eingestellten Stimme messen.

Das Wortbudget in style.yaml ist keine Geschmacksfrage, sondern eine Folge des
Sprechtempos. Jede Stimme und jedes Tempo verschiebt es. Statt zu raten, laesst
sich das in zwanzig Sekunden messen -- und danach steht in style.yaml eine Zahl,
die zur tatsaechlichen Stimme passt.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .config import Style
from .ffmpeg_utils import probe_duration
from .log import get
from .tts import get_engine, schliessen, stimm_kennung

log = get(__name__)

# Drei Proben in der Laenge, wie sie im Betrieb vorkommen. Kurze Saetze sprechen
# sich relativ langsamer als lange, deshalb wird ueber alle drei gemittelt.
#
# Zwei Dinge, die hier schon einmal falsch waren:
#
# Echte Umlaute. Die Proben schrieben frueher 'zurueck' und 'Landsaeugetiers' --
# die Stimme las den Ersatz vor, und gemessen wurde eine Aussprache, die im
# fertigen Video gar nicht vorkommt.
#
# Zahlen in Ziffern. Die dritte Probe traegt sie bewusst: '39.000' ist *ein*
# Wort und dauert wie vier. Ohne Ziffern misst die Kalibrierung ein Tempo, das
# echte Skripte nie erreichen -- gemessen 2,64 W/s gegen 2,40 W/s an einem
# echten Skript. Genau diese Luecke hat ein Skript im Wortbudget an der
# 32-Sekunden-Grenze scheitern lassen.
PROBEN = [
    "Eine Art kehrt zurück, und niemand hat es gemerkt.",
    (
        "In den frühen Neunzigern lebte noch eine Million Tiere in der Steppe. "
        "Nach dem Zusammenbruch der Sowjetunion dezimierte Wilderei sie auf sechs Prozent."
    ),
    (
        "Von 39.000 Tieren im Jahr 2005 auf über 1,9 Millionen heute. Die "
        "Weltnaturschutzunion nennt es eine der erfolgreichsten Erholungen eines "
        "Landsäugetiers, die je verzeichnet wurden."
    ),
]


@dataclass
class Calibration:
    engine: str
    words_per_second: float
    samples: list[tuple[int, float]]  # (Woerter, Sekunden) je Probe
    pause_budget_s: float
    recommended_budget: tuple[int, int]
    target_duration_s: float
    max_duration_s: float

    @property
    def words_per_minute(self) -> float:
        return self.words_per_second * 60


def measure_rate(style: Style) -> Calibration:
    """Die eingestellte Stimme sprechen lassen und das Tempo messen."""
    engine = get_engine(style)
    log.info("Sprechtempo messen", maschine=engine.name)

    samples: list[tuple[int, float]] = []
    with tempfile.TemporaryDirectory() as tmp:
        try:
            for n, text in enumerate(PROBEN, start=1):
                path = Path(tmp) / f"probe_{n}.wav"
                engine.synthesize(text, path)
                dauer = probe_duration(path)
                woerter = len(text.split())
                samples.append((woerter, dauer))
                log.debug("Probe", nummer=n, woerter=woerter, sekunden=round(dauer, 2))
        finally:
            schliessen(engine)

    gesamt_w = sum(w for w, _ in samples)
    gesamt_s = sum(s for _, s in samples)
    rate = gesamt_w / gesamt_s

    # Schlechtester Fall bei den Pausen: die maximale Segmentzahl.
    max_segmente = style.structure.segments[1]
    pausen = (max_segmente - 2) * style.voice.pause_between_s + style.voice.pause_before_punchline_s

    unten = int((style.structure.target_duration_s - 2.0 - pausen) * rate)
    oben = int((style.structure.max_duration_s - 0.5 - pausen) * rate)

    return Calibration(
        engine=engine.name,
        words_per_second=rate,
        samples=samples,
        pause_budget_s=pausen,
        recommended_budget=(unten, oben),
        target_duration_s=style.structure.target_duration_s,
        max_duration_s=style.structure.max_duration_s,
    )


# ---------------------------------------------------------------------------
# Zwischenspeicher -- damit die Oberflaeche nicht bei jedem Aufruf misst
# ---------------------------------------------------------------------------

CACHE = ".tempo.json"


def _cache_pfad(style: Style) -> Path:
    return style.root / CACHE


def tempo_merken(style: Style, cal: Calibration) -> Path:
    """Das gemessene Tempo ablegen. Die Oberflaeche liest es fuers Laengenlineal."""
    import json

    pfad = _cache_pfad(style)
    pfad.write_text(
        json.dumps(
            {
                "engine": cal.engine,
                "speed": style.voice.speed,
                "words_per_second": round(cal.words_per_second, 4),
                "gemessen_am": datetime.now().isoformat(timespec="seconds"),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return pfad


def gespeichertes_tempo(style: Style) -> float | None:
    """Das zuletzt gemessene Tempo -- nur, wenn es zur eingestellten Stimme passt."""
    import json

    pfad = _cache_pfad(style)
    if not pfad.exists():
        return None
    try:
        daten = json.loads(pfad.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None

    # Nach einem Stimmen- oder Tempowechsel ist der alte Wert wertlos.
    if not str(daten.get("engine", "")).endswith(stimm_kennung(style)):
        return None
    if abs(float(daten.get("speed", 0)) - style.voice.speed) > 1e-6:
        return None
    wert = daten.get("words_per_second")
    return float(wert) if wert else None
