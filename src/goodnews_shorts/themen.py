"""Ob ein Thema schon dran war.

Verglichen werden Stichwoerter aus Skripttitel, Artikeltitel und
Ranglistentitel. Ein Stichwort ist ein Wort ab fuenf Buchstaben, gekuerzt auf
seine ersten sechs -- so treffen sich "Abholzung" und "Amazonas-Abholzung",
"Tiefstand" und "Tiefststand". Das ist grob und soll es sein: Der Hinweis
entscheidet nichts, er macht nur aufmerksam.

Anlass war das zweite Amazonas-Kurzvideo binnen elf Tagen (YouTube: 54 gegen
649 Aufrufe, docs/projektstand.md, Abschnitt 26). Ob YouTube Wiederholungen
tatsaechlich bremst, ist nicht belegt.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .config import WiederholungCfg
from .project import Project

WORT_MIN = 5
STAMM = 6

# Woerter, die in vielen Schlagzeilen stehen, ohne ein Thema zu benennen.
FUELLWOERTER = {
    "durch", "nicht", "werden", "wieder", "haben", "mehr", "weniger", "immer",
    "jetzt", "erste", "erster", "erstes", "ersten", "erstmals", "neuer",
    "neues", "neuen", "gegen", "unter", "einen", "einem", "einer", "diese",
    "dieser", "zwei", "drei", "prozent", "deutlich", "weltweit", "zurück",
    "nachrichten", "woche",
}


@dataclass
class Treffer:
    name: str
    titel: str
    datum: datetime | None
    veroeffentlicht: bool
    gemeinsam: list[str]


def stichwoerter(text: str) -> set[str]:
    woerter = re.findall(r"[a-zäöüß]+", text.lower())
    return {w[:STAMM] for w in woerter if len(w) >= WORT_MIN and w not in FUELLWOERTER}


def _titel(pfad: Path, feld: str) -> str:
    try:
        return str(json.loads(pfad.read_text(encoding="utf-8")).get(feld) or "")
    except (OSError, ValueError):
        return ""


def _themenzeile(projekt: Project) -> tuple[str, str]:
    """Der Anzeigetitel und der Text, aus dem die Stichwoerter kommen."""
    skript = _titel(projekt.script_file, "title")
    artikel = _titel(projekt.article_file, "title")
    rangliste = _titel(projekt.script_file, "ranking_titel")
    return skript or artikel, " ".join((skript, artikel, rangliste))


def _datum(projekt: Project) -> tuple[datetime | None, bool]:
    """Wann das Projekt online ging -- oder, wenn noch nicht, angelegt wurde."""
    zustand = projekt.read_state()
    seit = [v.seit for v in zustand.veroeffentlicht.values() if v.live and v.seit]
    if seit:
        return min(seit), True
    return zustand.created_at, False


def schon_dran(
    projekt: Project, ausgabe: Path, cfg: WiederholungCfg, jetzt: datetime | None = None
) -> list[Treffer]:
    """Andere Kurzvideos der letzten ``cfg.tage`` Tage mit demselben Thema."""
    if cfg.tage <= 0:
        return []
    _, text = _themenzeile(projekt)
    eigene = stichwoerter(text)
    if not eigene:
        return []
    grenze = (jetzt or datetime.now()) - timedelta(days=cfg.tage)

    treffer = []
    for d in sorted(ausgabe.glob("*"), reverse=True):
        if d.resolve() == projekt.path.resolve() or not (d / "state.json").exists():
            continue
        anderes = Project(d)
        if "rueckblick" in anderes.read_state().notes:
            continue
        datum, live = _datum(anderes)
        if datum is None or datum < grenze:
            continue
        titel, text = _themenzeile(anderes)
        gemeinsam = eigene & stichwoerter(text)
        if len(gemeinsam) >= cfg.gemeinsame_stichwoerter:
            treffer.append(Treffer(d.name, titel, datum, live, sorted(gemeinsam)))
    return treffer
