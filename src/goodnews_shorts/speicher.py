"""Wie viel Luft der Rechner noch hat.

Stufe 5 ist die einzige Stufe, die den Rechner an seine Grenze bringt: Die
Modellgewichte belegen 4,8 GB, und auf 16 GB geteiltem Speicher entscheidet
der Rest, ob gerechnet oder ausgelagert wird. Zwischen beidem liegt der
Unterschied zwischen vier Minuten je Bild und einem Abbruch nach zehn.

Gemessen wird deshalb vorher. Eine Warnung mit Zahlen vor dem Start ist mehr
wert als ein Zeitueberlauf nach zehn Minuten, bei dem nur dasteht, ComfyUI
habe nicht geantwortet.

macOS liefert die Zahlen ueber ``sysctl`` und ``vm_stat``. Anderswo gibt es
sie hier nicht -- dann wird eben nicht gewarnt, statt etwas zu behaupten.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass

from .log import get

log = get(__name__)

# Ab wann es eng wird. Gemessen an einem Lauf, der wegen Speichermangels
# 440 statt 280 Sekunden je Bild brauchte: Der Swap stand dabei bei 15,2 von
# 16 GB. Unterhalb von einem Gigabyte freiem Swap rechnet der Rechner nicht
# mehr, er tauscht.
SWAP_FREI_WARNUNG_GB = 2.0


@dataclass
class Speicherlage:
    swap_frei_gb: float
    swap_benutzt_gb: float
    swap_gesamt_gb: float

    @property
    def knapp(self) -> bool:
        return self.swap_frei_gb < SWAP_FREI_WARNUNG_GB

    def als_satz(self) -> str:
        return (
            f"Swap {self.swap_benutzt_gb:.1f} von {self.swap_gesamt_gb:.1f} GB belegt, "
            f"noch {self.swap_frei_gb:.1f} GB frei"
        )


def lage() -> Speicherlage | None:
    """Die aktuelle Speicherlage -- oder None, wenn sie sich nicht ablesen laesst."""
    try:
        roh = subprocess.run(
            ["sysctl", "-n", "vm.swapusage"], capture_output=True, text=True, timeout=5
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None

    zahlen = re.findall(r"(total|used|free)\s*=\s*([\d.]+)M", roh)
    if len(zahlen) < 3:
        return None
    werte = {name: float(wert) / 1024 for name, wert in zahlen}
    return Speicherlage(
        swap_frei_gb=werte.get("free", 0.0),
        swap_benutzt_gb=werte.get("used", 0.0),
        swap_gesamt_gb=werte.get("total", 0.0),
    )


def warne_wenn_knapp(was: str = "Die Bildgenerierung") -> Speicherlage | None:
    """Vor einem langen Lauf einmal hinsehen und es sagen, wenn es eng ist."""
    jetzt = lage()
    if jetzt is None:
        return None
    if jetzt.knapp:
        log.warning(
            f"{was} laeuft mit wenig Speicher -- rechne mit deutlich laengeren Zeiten "
            "oder einem Zeitueberlauf. Browser schliessen hilft am meisten.",
            swap_frei_gb=round(jetzt.swap_frei_gb, 1),
            swap_benutzt_gb=round(jetzt.swap_benutzt_gb, 1),
        )
    else:
        log.debug("Speicherlage", frei_gb=round(jetzt.swap_frei_gb, 1))
    return jetzt
