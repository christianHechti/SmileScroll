"""Sprachsynthese hinter einem schmalen Interface.

Damit die Engine austauschbar bleibt, kennt der Rest
des Codes nur ``TtsEngine.synthesize(text, pfad)`` -- und nichts darueber, wie
die Stimme zustande kommt.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from ..config import Style
from ..errors import VoiceError


@runtime_checkable
class TtsEngine(Protocol):
    """Alles, was der Rest der Pipeline von einer Stimme wissen muss."""

    name: str

    # Bestimmt der Sprechtext die Laenge des Audios? Bei Synthese ja -- kuerzt
    # man den Text, wird die Spur kuerzer. Bei fertigen Aufnahmen nein: dort
    # liegt die Laenge in der Datei, und ein Kuerzungsdurchlauf am Skript
    # aendert nichts, ausser das Sprachmodell zu bemuehen. Stufe 4 fragt hier
    # nach, bevor sie kuerzen laesst.
    text_bestimmt_laenge: bool

    def synthesize(self, text: str, out_path: Path) -> Path:
        """Einen Sprechabschnitt als WAV schreiben. Gibt den Pfad zurueck."""
        ...


# Die Maschinen und ihre geduldeten Schreibweisen. Eine Quelle, weil dieselbe
# Liste sonst an vier Stellen steht -- Auswahl, Formular, Vorlage, Weiche --
# und beim naechsten Namen genau eine davon vergessen wird.
MASCHINEN: dict[str, tuple[str, ...]] = {
    "macos_say": ("say", "macos"),
    "aufnahmen": ("aufnahme", "recordings", "eigene_stimme"),
    "klon": ("stimmklon", "qwen3_tts"),
}


def normiere(name: str) -> str:
    """Eine Schreibweise auf den kanonischen Maschinennamen bringen."""
    kandidat = name.strip().lower().replace("-", "_")
    if kandidat == "piper":
        # Entfernt am 23.11.2026: piper-tts steht seit 1.3 unter GPL-3.0 und
        # haette die Lizenz des ganzen Projekts festgelegt. Eine eigene
        # Meldung, damit eine alte style.yaml nicht nur 'unbekannt' hoert.
        raise VoiceError(
            "Die Sprachmaschine 'piper' gibt es nicht mehr.",
            hint="voice.engine in style.yaml auf 'klon' oder 'aufnahmen' stellen.",
        )
    for kanonisch, weitere in MASCHINEN.items():
        if kandidat == kanonisch or kandidat in weitere:
            return kanonisch
    raise VoiceError(
        f"Unbekannte Sprachmaschine {name!r}.",
        hint=f"Erlaubt sind: {', '.join(MASCHINEN)}.",
    )


def schliessen(engine: TtsEngine) -> None:
    """Was die Maschine an Prozessen oder Speicher haelt, freigeben.

    Nur der Stimmklon haelt etwas -- einen Rechenprozess mit 8 GB. Die anderen
    haben nichts zu schliessen.
    """
    zu = getattr(engine, "schliessen", None)
    if callable(zu):
        zu()


def stimm_kennung(style: Style) -> str:
    """Woran sich die eingestellte Stimme erkennen laesst -- fuers gemerkte Tempo."""
    if normiere(style.voice.engine) == "klon":
        return style.voice.klon_modell
    return style.voice.model


def get_engine(style: Style) -> TtsEngine:
    """Die in style.yaml eingestellte Maschine bauen."""
    maschine = normiere(style.voice.engine)

    if maschine == "macos_say":
        from .macos_say import MacosSayEngine

        return MacosSayEngine(style)
    if maschine == "klon":
        from .klon import KlonEngine

        return KlonEngine(style)

    from .aufnahmen import RecordingsEngine

    return RecordingsEngine(style)


__all__ = ["MASCHINEN", "TtsEngine", "get_engine", "normiere", "schliessen", "stimm_kennung"]
