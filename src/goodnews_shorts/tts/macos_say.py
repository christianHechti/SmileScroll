"""macOS-Bordmittel als Ausweichmaschine.

Nicht die Stimme fuer den fertigen Kanal -- aber sie braucht kein Modell und
keinen Download, und damit laesst sich die ganze Kette von Stufe 4 bis 6
pruefen, bevor man sich auf eine Stimme festlegt.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from ..config import Style
from ..errors import VoiceError
from ..ffmpeg_utils import run
from ..log import get

log = get(__name__)

DEFAULT_VOICE = "Anna"
BASE_WPM = 180  # ungefaehres Normaltempo von `say`


class MacosSayEngine:
    text_bestimmt_laenge = True

    def __init__(self, style: Style):
        if shutil.which("say") is None:
            raise VoiceError(
                "Der Befehl `say` ist nicht verfuegbar -- das geht nur auf macOS.",
                hint="Setze voice.engine in style.yaml auf 'aufnahmen'.",
            )
        self.style = style
        # Bei dieser Maschine benennt voice.model die Systemstimme.
        model = style.voice.model
        # 'de_DE-...' ist ein Piper-Modellname aus einer alten style.yaml.
        self.voice = DEFAULT_VOICE if not model or model.startswith("de_DE-") else model
        self.name = f"macos_say/{self.voice}"

    def synthesize(self, text: str, out_path: Path) -> Path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        clean = " ".join(text.split())
        if not clean:
            raise VoiceError("Leerer Sprechtext -- daraus laesst sich kein Audio machen.")

        rate = round(BASE_WPM * self.style.voice.speed)
        # Direkt als WAV, nicht ueber AIFF: LEI16 ist little-endian, AIFF ist
        # big-endian. Die Kombination quittiert `say` mit "Opening output file
        # failed: fmt?" und legt eine Datei mit null Bytes an. Mit .wav stimmt
        # das Format auf Anhieb -- und der Umweg ueber ffmpeg entfaellt.
        run(
            [
                "say", "-v", self.voice, "-r", str(rate),
                "-o", str(out_path), "--data-format=LEI16@22050", clean,
            ],
            what="say",
            timeout=120,
        )
        if not out_path.exists() or out_path.stat().st_size == 0:
            raise VoiceError(
                f"`say` hat keine Audiodatei erzeugt ({out_path.name} ist leer).",
                hint=f"Gibt es die Stimme {self.voice!r}? Verfuegbare zeigt: say -v '?'",
            )
        return out_path
