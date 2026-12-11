"""ffmpeg und ffprobe.

Alles, was Prozesse startet, laeuft hierueber -- damit Fehlermeldungen an einer
Stelle lesbar gemacht werden und nicht als 300 Zeilen ffmpeg-Ausgabe im
Terminal landen.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from .errors import ConfigError, RenderError
from .log import get, to_file

log = get(__name__)


def require(*tools: str) -> None:
    """Fehlende Werkzeuge frueh und mit Installationshinweis melden."""
    missing = [t for t in tools if shutil.which(t) is None]
    if missing:
        raise ConfigError(
            f"Nicht gefunden: {', '.join(missing)}",
            hint="Auf macOS: brew install ffmpeg",
        )


def run(
    args: list[str],
    *,
    what: str = "ffmpeg",
    timeout: float = 900.0,
    mit_stderr: bool = False,
) -> str:
    """Einen Prozess ausfuehren. Bei Fehlschlag die letzten Zeilen zeigen, nicht alle.

    ``mit_stderr`` haengt den Fehlerkanal an die Rueckgabe. ffmpeg schreibt
    seine Messwerte dorthin -- ``silencedetect`` etwa meldet die Fundstellen
    ueber stderr, waehrend stdout leer bleibt.
    """
    cmd = [str(a) for a in args]
    to_file(f"$ {' '.join(cmd)}")
    log.debug("Prozess", werkzeug=cmd[0], argumente=len(cmd) - 1)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as exc:
        raise ConfigError(f"{cmd[0]} nicht gefunden.", hint="brew install ffmpeg") from exc
    except subprocess.TimeoutExpired as exc:
        raise RenderError(
            f"{what} lief laenger als {timeout:.0f} s und wurde abgebrochen."
        ) from exc

    to_file(proc.stderr)
    if proc.returncode != 0:
        tail = "\n".join(z for z in proc.stderr.strip().splitlines()[-12:] if z.strip())
        raise RenderError(f"{what} ist fehlgeschlagen (Code {proc.returncode}):\n{tail}")
    return proc.stdout + proc.stderr if mit_stderr else proc.stdout


def probe_duration(path: Path) -> float:
    """Die *echte* Laenge einer Mediendatei in Sekunden.

    Der Dreh- und Angelpunkt des ganzen Projekts: Timecodes entstehen aus
    dieser Messung und nirgendwo sonst.
    """
    if not Path(path).exists():
        raise RenderError(f"Datei fehlt: {path}")
    out = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(path),
        ],
        what="ffprobe",
        timeout=60,
    )
    try:
        value = json.loads(out)["format"]["duration"]
        duration = float(value)
    except (KeyError, ValueError, json.JSONDecodeError) as exc:
        raise RenderError(f"ffprobe liefert keine Dauer fuer {path.name}") from exc
    if duration <= 0:
        raise RenderError(f"{path.name} hat die Laenge {duration} s -- vermutlich leer")
    return duration


def probe_stream(path: Path) -> dict:
    """Erster Audio- oder Videostrom als dict. Fuer Abtastrate und Kanalzahl."""
    out = run(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)],
        what="ffprobe",
        timeout=60,
    )
    streams = json.loads(out).get("streams", [])
    return streams[0] if streams else {}


def silence(path: Path, seconds: float, *, sample_rate: int = 22050, channels: int = 1) -> Path:
    """Eine Stille erzeugen -- die Pausen zwischen den Segmenten."""
    layout = "mono" if channels == 1 else "stereo"
    run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=r={sample_rate}:cl={layout}",
            "-t",
            f"{seconds:.4f}",
            "-c:a",
            "pcm_s16le",
            str(path),
        ],
        what="Stille erzeugen",
        timeout=60,
    )
    return path


def concat_audio(parts: list[Path], out_path: Path, *, work_dir: Path) -> Path:
    """Audiodateien aneinanderhaengen, ohne neu zu kodieren."""
    if not parts:
        raise RenderError("Nichts zu verbinden -- keine Audioteile uebergeben")
    work_dir.mkdir(parents=True, exist_ok=True)
    listing = work_dir / "concat_audio.txt"
    listing.write_text(
        "\n".join(f"file '{p.resolve().as_posix()}'" for p in parts) + "\n", encoding="utf-8"
    )
    run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(listing),
            "-c",
            "copy",
            str(out_path),
        ],
        what="Audio verbinden",
    )
    return out_path


def normalize_loudness(src: Path, dst: Path, target_lufs: float = -14.0) -> Path:
    """Lautheit auf den Zielwert bringen (EBU R128).

    Ein Durchlauf. Fuer die Sprecherspur allein reicht das; der Gesamtmix wird
    in Stufe 6 zweistufig normalisiert.
    """
    run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(src),
            "-af",
            f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11",
            "-ar",
            "48000",
            "-c:a",
            "pcm_s16le",
            str(dst),
        ],
        what="Lautheitsnormalisierung",
    )
    return dst


def measure_loudness(path: Path) -> dict:
    """Gemessene Lautheit. Fuer die zweite Stufe der Normalisierung und die Kontrolle."""
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-i",
        str(path),
        "-af",
        "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    text = proc.stderr
    start = text.rfind("{")
    end = text.rfind("}")
    if start == -1 or end == -1:
        return {}
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return {}


def has_filter(name: str) -> bool:
    """Ist ein ffmpeg-Filter einkompiliert?

    Homebrews ffmpeg wird ohne libass ausgeliefert -- 'subtitles' und 'drawtext'
    fehlen dann. Stufe 6 weicht in dem Fall auf gerenderte PNG-Overlays aus.
    """
    try:
        out = subprocess.run(
            ["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, timeout=30
        ).stdout
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == name:
            return True
    return False
