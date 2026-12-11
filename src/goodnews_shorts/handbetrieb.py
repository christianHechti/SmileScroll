"""Handbetrieb: ein fertiges Skript als JSON einlesen, statt es zu erzeugen.

Gedacht fuer den Weg ohne Anthropic-API: Der Prompt aus `prompts/manuell.md`
geht mitsamt Artikel in eine beliebige KI, deren JSON kommt hier herein.

Geprueft wird gegen dasselbe Pydantic-Schema, das auch die API-Antwort
durchlaufen muss. Ein von Hand erzeugtes Skript kann also nicht schlechter
validiert sein als ein erzeugtes -- Rollen, Reihenfolge, genau eine Pointe am
Ende, lueckenlose Indizes.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

from pydantic import ValidationError

from .errors import ShortsError
from .log import get
from .models import Article, Script
from .project import Project
from .umlaute import ergaenzen, ersatzschreibungen

log = get(__name__)

# Diese Schluessel gehoeren zum Artikel, nicht zum Skript.
QUELLE = "quelle"


class ScriptImportError(ShortsError):
    """Das gelieferte JSON passt nicht auf das Datenmodell."""

    exit_code = 8


def aus_text(rohtext: str) -> tuple[Script, Article]:
    """JSON-Text in Skript und Artikelangaben ueberfuehren.

    Toleriert einen ```json-Zaun drumherum -- den setzen die meisten
    Oberflaechen von sich aus, und ihn von Hand zu entfernen ist genau die
    Sorte Handgriff, die man vergisst.
    """
    text = _zaun_entfernen(rohtext.strip())
    if not text:
        raise ScriptImportError("Es wurde nichts eingegeben.")
    try:
        daten = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ScriptImportError(
            f"Das ist kein gueltiges JSON: {exc.msg} (Zeile {exc.lineno}, Spalte {exc.colno})",
            hint="Die Antwort der KI vollstaendig kopieren, von der ersten { bis zur letzten }.",
        ) from exc
    if not isinstance(daten, dict):
        raise ScriptImportError("Erwartet wird ein JSON-Objekt, kein " + type(daten).__name__ + ".")
    return aus_daten(daten)


def aus_daten(daten: dict) -> tuple[Script, Article]:
    quelle = daten.pop(QUELLE, None) or {}
    if not isinstance(quelle, dict):
        raise ScriptImportError(f"{QUELLE!r} muss ein Objekt sein.")

    daten.setdefault("source_url", str(quelle.get("url") or ""))
    daten.setdefault("source_title", str(quelle.get("title") or ""))
    daten.setdefault("generated_at", datetime.now())

    try:
        skript = Script(**daten)
    except ValidationError as exc:
        raise ScriptImportError(
            "Das Skript passt nicht auf das Datenmodell:\n" + _lesbar(exc),
            hint="Die Regeln stehen in prompts/manuell.md unter 'HARTE REGELN'.",
        ) from exc

    artikel = _artikel(quelle, skript)
    return skript, artikel


def umlaute_ergaenzen(skript: Script) -> tuple[Script, list[str]]:
    """ASCII-Ersatzschreibungen in allem, was angezeigt oder gesprochen wird.

    Nicht in den Bildbeschreibungen -- die sind englisch ("aerial") -- und
    nicht im Slug, der bewusst ASCII ist. Gibt das Skript und je Feld einen
    Hinweis zurueck, was ersetzt wurde: Ein Fehlgriff soll auffallen.
    """
    hinweise: list[str] = []

    def pruefe(feld: str, text: str | None) -> str | None:
        if not text:
            return text
        neu, aenderungen = ergaenzen(text)
        if aenderungen:
            paare = ", ".join(f"{a} → {n}" for a, n in aenderungen)
            hinweise.append(f"Umlaute ergänzt in {feld}: {paare}")
        return neu

    segmente = [
        s.model_copy(update={"text": pruefe(f"Satz {s.index}", s.text)})
        for s in skript.segments
    ]
    neu = skript.model_copy(
        update={
            "segments": segmente,
            "title": pruefe("Titel", skript.title),
            "description": pruefe("Beschreibung", skript.description),
            "thumbnail_text": pruefe("Vorschaubild", skript.thumbnail_text),
            "ranking_titel": pruefe("Ranking-Titel", skript.ranking_titel),
        }
    )
    return neu, hinweise


def warnungen(skript: Script, budget: tuple[int, int]) -> list[str]:
    """Was auffaellt, aber kein Grund ist, den Import abzulehnen.

    Die Trennung ist Absicht: Das Schema entscheidet ueber gueltig oder nicht,
    diese Liste ist redaktionell. Ein Skript mit zwei Woertern zu viel soll
    nicht am Upload scheitern -- Stufe 4 misst ohnehin die echte Laenge und
    kuerzt notfalls.
    """
    out: list[str] = []

    lo, hi = budget
    if not lo <= skript.word_count <= hi:
        out.append(
            f"Das Wortbudget ist verfehlt: {skript.word_count} Woerter, "
            f"vorgesehen sind {lo} bis {hi}. Stufe 4 misst die echte Laenge "
            "und bricht ab, wenn das Video zu lang wird."
        )

    hook = skript.segments[0]
    if hook.word_count > 12:
        out.append(f"Der Hook hat {hook.word_count} Woerter, vorgesehen sind hoechstens 12.")

    for seg in skript.segments:
        if (ersatz := ersatzschreibungen(seg.text)):
            out.append(
                f"Segment {seg.index} enthaelt ASCII-Ersatzschreibungen ({', '.join(ersatz)}) "
                "-- die Stimme liest sie vor."
            )
    for feld, wert in (("Titel", skript.title), ("Beschreibung", skript.description)):
        if (ersatz := ersatzschreibungen(wert)):
            out.append(f"{feld} enthaelt ASCII-Ersatzschreibungen ({', '.join(ersatz)}).")

    return out


def anlegen(
    skript: Script, artikel: Article, ausgabe: Path, prompt_fassung: int | None = None
) -> Project:
    """Projektordner erzeugen, als freigegeben markieren, Manuskript schreiben.

    Die Freigabe wird hier gesetzt, weil der Mensch das Skript vor dem Upload
    bereits gelesen hat -- er hat es schliesslich selbst durch eine KI gejagt
    und herkopiert. Der Zwischenstopp der Pipeline waere an dieser Stelle eine
    Wiederholung.

    ``prompt_fassung`` ist die Fassung von prompts/manuell.md beim Einlesen.
    Welche Fassung der Mensch tatsaechlich kopiert hat, sieht die Anwendung
    nicht -- in der Regel liegt beides am selben Tag.
    """
    from .stages import script as s_script

    if prompt_fassung is not None:
        skript = skript.model_copy(update={"prompt_fassung": prompt_fassung})
    projekt = Project.create(ausgabe, slug=skript.slug, url=artikel.url)
    projekt.write_article(artikel)
    projekt.write_script(skript)
    s_script.write_markdown(skript, projekt.script_md, artikel)

    zustand = projekt.read_state()
    zustand.slug = skript.slug
    zustand.mark("extract")
    zustand.mark("script")
    zustand.approved = True
    zustand.approved_at = datetime.now()
    zustand.notes["handbetrieb"] = True
    projekt.write_state(zustand)

    log.info(
        "Skript importiert",
        projekt=projekt.path.name,
        segmente=len(skript.segments),
        woerter=skript.word_count,
    )
    return projekt


# ---------------------------------------------------------------------------
# Kleinkram
# ---------------------------------------------------------------------------


def _artikel(quelle: dict, skript: Script) -> Article:
    """Die Quellenangaben als Article.

    ``text`` bleibt leer, wenn niemand ihn mitliefert. Das ist ehrlicher als
    ein Platzhalter: Stufe 3 ist die einzige Stufe, die den Volltext braucht,
    und die laeuft im Handbetrieb nicht.
    """
    veroeffentlicht = _datum(quelle.get("published"))
    return Article(
        url=str(quelle.get("url") or skript.source_url or ""),
        title=str(quelle.get("title") or skript.source_title or skript.title),
        text=str(quelle.get("text") or ""),
        author=_oder_none(quelle.get("author")),
        published=veroeffentlicht,
        sitename=_oder_none(quelle.get("sitename")),
        fetched_at=datetime.now(),
    )


def _datum(wert) -> date | None:
    if not wert:
        return None
    try:
        return date.fromisoformat(str(wert)[:10])
    except ValueError:
        return None


def _oder_none(wert) -> str | None:
    if wert is None:
        return None
    text = str(wert).strip()
    return text or None


def _zaun_entfernen(text: str) -> str:
    if not text.startswith("```"):
        return text
    zeilen = text.splitlines()
    zeilen = zeilen[1:]  # ```json
    while zeilen and not zeilen[-1].strip().startswith("```"):
        zeilen.pop()
    if zeilen:
        zeilen.pop()
    return "\n".join(zeilen).strip()


def _lesbar(exc: ValidationError) -> str:
    """Pydantic-Fehler so, dass man sie ohne Kenntnis des Modells versteht."""
    zeilen = []
    for fehler in exc.errors():
        ort = ".".join(str(t) for t in fehler["loc"]) or "(Wurzel)"
        zeilen.append(f"  {ort}: {fehler['msg']}")
    return "\n".join(zeilen)


__all__ = [
    "ScriptImportError", "anlegen", "aus_daten", "aus_text", "umlaute_ergaenzen", "warnungen",
]
