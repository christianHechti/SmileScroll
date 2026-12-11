"""Einzelne Werte in style.yaml aendern, ohne den Rest anzufassen.

Die Oberflaeche soll die Stimme umstellen koennen. Naheliegend waere, die
Datei zu laden und neu zu schreiben -- aber dann waeren alle Kommentare weg,
und in style.yaml stehen die Begruendungen: warum GGUF, warum dieser
Stil-Suffix, warum das Wortbudget bei 70 gedeckelt ist. Diese Kommentare sind
die Dokumentation der Entscheidungen und ueberleben ein
``yaml.safe_dump`` nicht.

Deshalb ein zeilenweiser Eingriff: gesucht wird genau der Schluessel im
genannten Abschnitt, ersetzt wird nur sein Wert. Alles andere bleibt
byteweise, wie es war.

Danach wird die Datei neu geladen. Laesst sie sich nicht mehr lesen, wird der
alte Stand zurueckgeschrieben -- eine kaputte style.yaml waere schlimmer als
eine nicht umgestellte Stimme.
"""

from __future__ import annotations

import re
from pathlib import Path

from .errors import ConfigError
from .log import get
from .tts import MASCHINEN

log = get(__name__)

# Was die Oberflaeche setzen darf. Freitext aus einem Formular hat in einer
# Konfigurationsdatei nichts zu suchen -- was hier nicht steht, geht nicht.
ERLAUBT: dict[tuple[str, str], set[str] | None] = {
    ("voice", "engine"): set(MASCHINEN),
}


def setze(
    pfad: Path,
    abschnitt: str,
    schluessel: str,
    wert: str,
    *,
    erlaubte: set[str] | None = None,
) -> None:
    """``abschnitt.schluessel`` auf ``wert`` setzen. Kommentare bleiben erhalten.

    ``erlaubte`` ergaenzt die feste Liste fuer Werte, die erst zur Laufzeit
    feststehen -- etwa die tatsaechlich vorhandenen Stimmmodelle.
    """
    if (abschnitt, schluessel) not in ERLAUBT:
        raise ConfigError(
            f"{abschnitt}.{schluessel} darf nicht ueber die Oberflaeche gesetzt werden."
        )
    zulaessig = ERLAUBT[(abschnitt, schluessel)] if erlaubte is None else erlaubte
    if zulaessig is not None and wert not in zulaessig:
        raise ConfigError(
            f"{wert!r} ist kein gueltiger Wert fuer {abschnitt}.{schluessel}.",
            hint=f"Erlaubt: {', '.join(sorted(zulaessig))}.",
        )

    original = pfad.read_text(encoding="utf-8")
    neu = _ersetze(original, abschnitt, schluessel, wert)
    pfad.write_text(neu, encoding="utf-8")

    try:
        from .config import Style

        Style.load(pfad)
    except Exception as exc:
        pfad.write_text(original, encoding="utf-8")
        raise ConfigError(
            f"Nach dem Aendern liess sich {pfad.name} nicht mehr laden: {exc}",
            hint="Der alte Stand wurde zurueckgeschrieben.",
        ) from exc

    log.info("Einstellung geaendert", schluessel=f"{abschnitt}.{schluessel}", wert=wert)


def _ersetze(text: str, abschnitt: str, schluessel: str, wert: str) -> str:
    """Nur die eine Zeile. Eingerueckte Schluessel gehoeren zum Abschnitt darueber."""
    zeilen = text.splitlines(keepends=True)
    im_abschnitt = False
    muster = re.compile(rf"^(\s+){re.escape(schluessel)}:\s*(.*?)(\s*(?:#.*)?)$")

    for i, zeile in enumerate(zeilen):
        if re.match(rf"^{re.escape(abschnitt)}:\s*$", zeile):
            im_abschnitt = True
            continue
        # Ein neuer Abschnitt beginnt ganz links und beendet den vorigen.
        if im_abschnitt and zeile.strip() and not zeile[0].isspace() and not zeile.startswith("#"):
            break
        if not im_abschnitt:
            continue
        treffer = muster.match(zeile.rstrip("\n"))
        if treffer:
            einzug, _alt, rest = treffer.groups()
            zeilen[i] = f"{einzug}{schluessel}: {wert}{rest}\n"
            return "".join(zeilen)

    raise ConfigError(f"{abschnitt}.{schluessel} nicht in der Datei gefunden.")
