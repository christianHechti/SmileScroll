"""Die eigene Stimme, geklont -- Qwen3-TTS ueber mlx-audio, lokal.

Gerechnet wird in einem eigenen Python (werkzeuge/stimmklon.py), weil
mlx-audio transformers und mlx mitbringt und das Projekt beides nicht
braucht. Der Prozess startet beim ersten Segment, laedt das Modell einmal und
bleibt bis zum Ende der Stufe stehen; ``schliessen()`` gibt den Speicher frei.

Gemessen am 16.11.2026 auf dem M1 Pro mit 16 GB (1.7B, 8 Bit): 4 bis 10 s
Rechenzeit je Satz, 8,5 GB Speicherspitze, Modell laden 5 s. Neben einem
laufenden ComfyUI-Bildlauf wird das eng -- siehe docs/projektstand.md.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from ..config import Style
from ..errors import VoiceError
from ..log import get

log = get(__name__)

# Liegt neben src/, nicht im Paket: Es laeuft mit einem anderen Interpreter.
KLON_SKRIPT = Path(__file__).resolve().parents[3] / "werkzeuge" / "stimmklon.py"

# Laden dauert beim ersten Mal (Download, 3 GB) Minuten, danach Sekunden.
LADEN_TIMEOUT_S = 1800
SATZ_TIMEOUT_S = 300


class KlonEngine:
    """Haelt den Rechenprozess fuer alle Segmente eines Laufs."""

    text_bestimmt_laenge = True
    # Stufe 4 sagt dazu, welches Segment die Pointe ist.
    kennt_pointe = True

    def __init__(self, style: Style):
        self.style = style
        v = style.voice
        self.name = f"klon/{v.klon_modell}"
        self._python = Path(v.klon_python).expanduser()
        self._referenz = style.asset(str(Path(v.klon_referenz).expanduser()))
        self._pointe_referenz = (
            style.asset(str(Path(v.klon_pointe_referenz).expanduser()))
            if v.klon_pointe_referenz
            else None
        )
        self._prozess: subprocess.Popen | None = None
        self._fehlerlog = None
        self._pruefen()

    def _pruefen(self) -> None:
        v = self.style.voice
        if not v.klon_python or not self._python.exists():
            raise VoiceError(
                f"Für den Stimmklon fehlt der Interpreter voice.klon_python: {v.klon_python!r}",
                hint=(
                    "Einmal einrichten (siehe docs/stimmklon.md):\n"
                    "  uv venv --python 3.12 ~/stimmklon/.venv\n"
                    "  uv pip install --python ~/stimmklon/.venv/bin/python mlx-audio soundfile"
                ),
            )
        if not v.klon_referenz or not self._referenz.exists():
            raise VoiceError(
                f"Die Referenzaufnahme für den Stimmklon fehlt: {v.klon_referenz!r}",
                hint="10 bis 20 s eigene Sprache als WAV, Wortlaut in voice.klon_referenz_text.",
            )
        if not v.klon_referenz_text.strip():
            raise VoiceError(
                "voice.klon_referenz_text ist leer.",
                hint="Der Klon braucht den Wortlaut der Referenzaufnahme, Wort für Wort.",
            )
        if self._pointe_referenz is not None:
            if not self._pointe_referenz.exists():
                raise VoiceError(
                    f"Die Referenz für die Pointe fehlt: {v.klon_pointe_referenz!r}",
                    hint="Aufnahme anlegen oder voice.klon_pointe_referenz leeren.",
                )
            if not v.klon_pointe_referenz_text.strip():
                raise VoiceError(
                    "voice.klon_pointe_referenz_text ist leer.",
                    hint="Der Klon braucht den Wortlaut der Pointen-Referenz, Wort für Wort.",
                )
        if v.speed != 1.0:
            log.warning(
                "Der Stimmklon kennt kein Tempo -- voice.speed bleibt wirkungslos",
                speed=v.speed,
            )

    # -- Prozess -------------------------------------------------------------

    def _starten(self) -> subprocess.Popen:
        if self._prozess is not None and self._prozess.poll() is None:
            return self._prozess
        v = self.style.voice
        # stderr in eine Datei: Ladebalken und Warnungen sind lang, und eine
        # volle Pipe, die keiner liest, haelt den Prozess an.
        self._fehlerlog = tempfile.TemporaryFile(mode="w+", encoding="utf-8")
        log.info("Stimmklon laden", modell=v.klon_modell)
        self._prozess = subprocess.Popen(
            [
                str(self._python), str(KLON_SKRIPT),
                v.klon_modell, str(self._referenz), v.klon_referenz_text,
                v.klon_sprache, str(v.klon_seed),
                # Leer heisst: Wert des Modells.
                "" if v.klon_temperatur is None else str(v.klon_temperatur),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._fehlerlog,
            text=True,
            encoding="utf-8",
        )
        antwort = self._lesen(LADEN_TIMEOUT_S, "Laden")
        if not antwort.get("bereit"):
            self.schliessen()
            raise VoiceError(f"Der Stimmklon meldet sich nicht bereit: {antwort}")
        if v.klon_sprache != "auto" and v.klon_sprache not in antwort.get("sprachen", []):
            self.schliessen()
            raise VoiceError(
                f"Das Klonmodell kennt die Sprache {v.klon_sprache!r} nicht.",
                hint=f"Bekannt: {', '.join(antwort.get('sprachen', []))}.",
            )
        return self._prozess

    def _lesen(self, timeout_s: float, was: str) -> dict:
        """Eine Antwortzeile lesen -- mit Frist, damit ein Haenger nicht ewig wartet."""
        import selectors

        prozess = self._prozess
        assert prozess is not None and prozess.stdout is not None
        with selectors.DefaultSelector() as sel:
            sel.register(prozess.stdout, selectors.EVENT_READ)
            if not sel.select(timeout_s):
                self.schliessen()
                raise VoiceError(f"Stimmklon: {was} dauert länger als {timeout_s:.0f} s.")
        zeile = prozess.stdout.readline()
        if not zeile:
            rest = self._fehlertext()
            self.schliessen()
            raise VoiceError(f"Der Stimmklon ist beim {was} abgebrochen.", hint=rest or None)
        try:
            return json.loads(zeile)
        except json.JSONDecodeError as exc:
            self.schliessen()
            raise VoiceError(f"Unverständliche Antwort vom Stimmklon: {zeile[:200]!r}") from exc

    def _fehlertext(self) -> str:
        if self._fehlerlog is None:
            return ""
        self._fehlerlog.seek(0)
        zeilen = [z for z in self._fehlerlog.read().splitlines() if z.strip()]
        return "\n".join(zeilen[-8:])

    def schliessen(self) -> None:
        """Den Rechenprozess beenden und seinen Speicher freigeben."""
        prozess, self._prozess = self._prozess, None
        if prozess is not None and prozess.poll() is None:
            try:
                if prozess.stdin:
                    prozess.stdin.close()
                prozess.wait(timeout=10)
            except (subprocess.TimeoutExpired, OSError):
                prozess.kill()
                prozess.wait()
        if self._fehlerlog is not None:
            self._fehlerlog.close()
            self._fehlerlog = None

    def __del__(self) -> None:  # Notbremse, falls jemand schliessen() vergisst
        try:
            self.schliessen()
        except Exception:  # noqa: BLE001
            pass

    # -- Sprechen ------------------------------------------------------------

    def synthesize(self, text: str, out_path: Path, *, pointe: bool = False) -> Path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        clean = " ".join(text.split())
        if not clean:
            raise VoiceError("Leerer Sprechtext -- daraus laesst sich kein Audio machen.")

        prozess = self._starten()
        assert prozess.stdin is not None
        try:
            auftrag = {"text": clean, "ziel": str(out_path.resolve())}
            if pointe and self._pointe_referenz is not None:
                auftrag["referenz"] = str(self._pointe_referenz)
                auftrag["referenz_text"] = self.style.voice.klon_pointe_referenz_text
            prozess.stdin.write(json.dumps(auftrag, ensure_ascii=False) + "\n")
            prozess.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            rest = self._fehlertext()
            self.schliessen()
            raise VoiceError("Der Stimmklon ist nicht mehr erreichbar.", hint=rest or None) from exc

        antwort = self._lesen(SATZ_TIMEOUT_S, "Sprechen")
        if not antwort.get("ok"):
            raise VoiceError(
                f"Der Stimmklon konnte den Abschnitt nicht sprechen: {antwort.get('fehler')}"
            )
        log.debug("Klon gesprochen", dauer_s=antwort.get("dauer_s"), datei=out_path.name)
        return out_path
