"""Faktenpruefung: Skript gegen den Artikel, aus dem es stammt.

Seit 11.11.2026 wieder da (vorher Stufe 3, entfernt am 29.09.2026, weil es
keinen API-Schluessel gab -- siehe docs/entscheidungen.md, Abschnitt 11).
Sie haelt nichts an und ersetzt den Zwischenstopp nicht: Der Bericht ist eine
Hilfe beim Freigeben. Ob er mehr sein darf, entscheidet die Messung
(docs/projektstand.md, Abschnitt 31).

Was im Bericht als ``note`` ankommt, zeigt die Oberflaeche nicht: In der
Messung waren das fast nur Saetze wie "korrekt wiedergegeben".

Zwei Schichten:

1. ``zahlen_pruefen`` -- ohne Sprachmodell. Jede Ziffernzahl im Skript muss
   als Zahl im Artikel vorkommen. Schnell, reproduzierbar, aber blind fuer
   ausgeschriebene Zahlen und fuer Umrechnungen.
2. ``pruefen`` -- das Sprachmodell gleicht Aussage fuer Aussage ab. Ohne
   Internet: Der Massstab ist allein der Artikeltext, nicht die Wahrheit.

Kein stilles Korrigieren. Ein Befund ist ein Hinweis an den Menschen.
"""

from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from ..config import Style
from ..errors import ScriptError, ShortsError
from ..llm import structured
from ..log import get
from ..models import Article, Script

log = get(__name__)

PROMPT_DATEI = "prompts/faktenpruefung.md"


class Schwere(StrEnum):
    BLOCKER = "blocker"  # falsch, erfunden, ungedeckt
    WARNING = "warning"  # zugespitzt, am Rand des Gedeckten
    NOTE = "note"  # redaktionell auffaellig


class Befund(BaseModel):
    segment_index: int
    claim: str = Field(description="Die beanstandete Stelle, woertlich aus dem Skript")
    severity: Schwere
    reason: str
    source_quote: str | None = Field(
        default=None, description="Belegstelle im Artikel, woertlich; leer, wenn es keine gibt"
    )
    suggestion: str | None = None


class Aenderung(BaseModel):
    """Ein eingesetzter Vorschlag -- mit dem alten Text, zum Zuruecknehmen."""

    segment_index: int
    vorher: str
    nachher: str
    grund: str
    severity: Schwere


class _Antwort(BaseModel):
    issues: list[Befund]


class Bericht(BaseModel):
    modell: str
    geprueft: datetime
    skript_revision: int = 0
    # Die geprueften Sprechtexte. Weicht das Skript davon ab, ist der Bericht
    # veraltet -- die Revisionsnummer zaehlt nicht jede Aenderung mit.
    texte: list[str] = Field(default_factory=list)
    zahlen: list[Befund] = Field(default_factory=list)
    befunde: list[Befund] = Field(default_factory=list)
    # Vorschlaege, die vor dieser Pruefung ins Skript eingesetzt wurden.
    # Die Befunde oben gelten dem Text danach.
    uebernommen: list[Aenderung] = Field(default_factory=list)
    # Vorschlaege, die nicht eingesetzt wurden, mit Grund.
    nicht_uebernommen: list[str] = Field(default_factory=list)

    @property
    def alle(self) -> list[Befund]:
        return [*self.zahlen, *self.befunde]

    @property
    def blocker(self) -> int:
        return sum(1 for b in self.alle if b.severity is Schwere.BLOCKER)

    @property
    def sichtbar(self) -> list[Befund]:
        """Blocker und Warnungen, Blocker zuerst."""
        rang = {Schwere.BLOCKER: 0, Schwere.WARNING: 1}
        return sorted(
            (b for b in self.alle if b.severity in rang),
            key=lambda b: (rang[b.severity], b.segment_index),
        )

    def je_segment(self) -> dict[int, list[Befund]]:
        out: dict[int, list[Befund]] = {}
        for b in self.sichtbar:
            out.setdefault(b.segment_index, []).append(b)
        return out

    def aktuell(self, skript: Script) -> bool:
        return self.texte == [s.text for s in skript.segments]


# ----------------------------------------------------------------- Zahlen

# Ziffern mit Tausender- und Dezimaltrennern in beiden Schreibweisen:
# 49.000, 49,000, 2,5, 2.5, 1 200 (schmales Leerzeichen kommt in Feeds vor).
_ZAHL = re.compile(r"\d+(?:[.,  ]\d+)*")


def _werte(roh: str) -> set[float]:
    """Alle Lesarten einer Ziffernfolge -- '2,500' kann 2500 oder 2,5 sein."""
    s = roh.replace(" ", "").replace(" ", "")
    lesarten = {s.replace(".", "").replace(",", ".")}  # deutsch
    lesarten.add(s.replace(",", ""))  # englisch
    if s.count(",") == 1 and "." not in s:
        lesarten.add(s.replace(",", "."))
    if s.count(".") == 1 and "," not in s:
        lesarten.add(s)
    werte = set()
    for x in lesarten:
        try:
            werte.add(float(x))
        except ValueError:
            pass
    return werte


def _zahlen(text: str) -> list[tuple[str, set[float]]]:
    return [(m.group(), _werte(m.group())) for m in _ZAHL.finditer(text)]


def zahlen_pruefen(artikel: Article, skript: Script) -> list[Befund]:
    """Jede Ziffernzahl im Skript muss im Artikel stehen -- als Zahl, nicht als Text.

    'Millionen' und 'million' fallen weg, die Ziffer davor bleibt: '2,5
    Millionen' findet '2.5 million'. Was nicht passt, ist eine Warnung, kein
    Blocker -- gerundet oder umgerechnet kann es stimmen.
    """
    im_artikel: set[float] = set()
    for _, werte in _zahlen(f"{artikel.title}\n{artikel.description or ''}\n{artikel.text}"):
        im_artikel |= werte
    befunde = []
    for seg in skript.segments:
        for roh, werte in _zahlen(seg.text):
            if werte & im_artikel:
                continue
            befunde.append(
                Befund(
                    segment_index=seg.index,
                    claim=roh,
                    severity=Schwere.WARNING,
                    reason=f"Die Zahl {roh} kommt im Artikel nicht vor.",
                )
            )
    return befunde


# ----------------------------------------------------------- Sprachmodell


def _system(style: Style) -> str:
    p = style.asset(PROMPT_DATEI)
    if not p.exists():
        raise ScriptError(f"Prompt fuer die Faktenpruefung fehlt: {p}")
    return p.read_text(encoding="utf-8")


def _user(artikel: Article, skript: Script) -> str:
    segmente = "\n".join(f"{s.index}. [{s.role.value}] {s.text}" for s in skript.segments)
    return f"""Pruefe dieses Skript gegen den Artikel.

## Das Skript

Titel: {skript.title}

{segmente}

## Der Artikel

Titel: {artikel.title}
Quelle: {artikel.sitename or "unbekannt"}
Datum: {artikel.published.isoformat() if artikel.published else "unbekannt"}

{artikel.text}
"""


def pruefen(artikel: Article, skript: Script, style: Style, *, on_cost=None) -> Bericht:
    """Beide Schichten. Wirft nur, wenn das Sprachmodell nicht antwortet."""
    zahlen = zahlen_pruefen(artikel, skript)
    antwort = structured(
        schema=_Antwort,
        system=_system(style),
        user=_user(artikel, skript),
        model=style.llm.model,
        max_tokens=style.llm.max_tokens,
        effort="high",
        stage="fakten",
        on_cost=on_cost,
        cfg=style.llm,
    )
    gueltig = [b for b in antwort.issues if 1 <= b.segment_index <= len(skript.segments)]
    if len(gueltig) < len(antwort.issues):
        log.warning(
            "Befunde mit unbekanntem Segment verworfen",
            anzahl=len(antwort.issues) - len(gueltig),
        )
    bericht = Bericht(
        modell=style.llm.model,
        geprueft=datetime.now(),
        skript_revision=skript.revision,
        texte=[s.text for s in skript.segments],
        zahlen=zahlen,
        befunde=gueltig,
    )
    log.info(
        "Faktenpruefung",
        blocker=bericht.blocker,
        befunde=len(bericht.befunde),
        zahlen=len(zahlen),
    )
    return bericht


# Anfuehrungszeichen, die ein Modell gern um einen Vorschlag setzt.
_ZEICHEN = "\"'„“”‚‘’«»"


def _sauber(text: str) -> str:
    return " ".join(text.split()).strip(_ZEICHEN + " ")


def vorschlaege_einbauen(
    skript: Script, bericht: Bericht, style: Style, *, nur_segment: int | None = None
) -> tuple[Script, list[Aenderung], list[str]]:
    """Die Vorschlaege als neue Sprechtexte einsetzen.

    Je Segment hoechstens einer, der schwerste zuerst. Ausgelassen wird, was
    leer ist, nichts aendert oder das Skript ueber das Wortbudget hebt -- die
    Laenge ist gemessen und kalibriert, ein Vorschlag darf sie nicht sprengen.
    """
    # Von Hand fuer ein Segment angeklickt: jede Schwere.
    erlaubt = {"blocker", "warning"} if nur_segment else set(style.fakten.schweren)
    texte = {s.index: s.text for s in skript.segments}
    obergrenze = style.structure.word_budget[1]
    aenderungen: list[Aenderung] = []
    ausgelassen: list[str] = []
    for b in bericht.sichtbar:
        if b.severity.value not in erlaubt or not b.suggestion:
            continue
        if nur_segment is not None and b.segment_index != nur_segment:
            continue
        neu = _sauber(b.suggestion)
        alt = texte[b.segment_index]
        if any(a.segment_index == b.segment_index for a in aenderungen) or neu == alt:
            continue
        if len(neu.split()) < 2:
            ausgelassen.append(f"Segment {b.segment_index}: Vorschlag zu knapp")
            continue
        # Kuerzer oder gleich lang geht immer -- auch in einem Skript, das
        # schon ueber dem Budget liegt.
        woerter = sum(len(t.split()) for t in texte.values()) - len(alt.split())
        if len(neu.split()) > len(alt.split()) and woerter + len(neu.split()) > obergrenze:
            ausgelassen.append(
                f"Segment {b.segment_index}: Vorschlag sprengt das Wortbudget ({obergrenze})"
            )
            continue
        texte[b.segment_index] = neu
        aenderungen.append(
            Aenderung(
                segment_index=b.segment_index,
                vorher=alt,
                nachher=neu,
                grund=b.reason,
                severity=b.severity,
            )
        )
    if not aenderungen:
        return skript, [], ausgelassen
    segmente = [s.model_copy(update={"text": texte[s.index]}) for s in skript.segments]
    neu_skript = skript.model_copy(
        update={"segments": segmente, "revision": skript.revision + 1}
    )
    return Script.model_validate(neu_skript.model_dump()), aenderungen, ausgelassen


DATEI = "fakten.json"


def lesen(projekt) -> Bericht | None:
    pfad = projekt.path / DATEI
    if not pfad.exists():
        return None
    try:
        return Bericht.model_validate_json(pfad.read_text(encoding="utf-8"))
    except ValueError:
        log.warning("Faktenbericht unlesbar", datei=str(pfad))
        return None


def fuer_projekt(projekt, style: Style, *, einbauen: bool | None = None) -> Bericht | None:
    """Pruefen und ablegen. Antwortet das Sprachmodell nicht, bleibt es beim
    Hinweis im Log -- die Pruefung haelt nichts an.

    Mit ``einbauen`` (Voreinstellung: ``fakten.vorschlaege_uebernehmen``)
    kommen die Vorschlaege ins Skript, und das neue Skript wird ein zweites
    Mal geprueft -- die Befunde auf der Seite gelten dann dem Text, der dort
    steht. Nur vor der Freigabe: Danach gehoert der Text dem Menschen.
    """
    if einbauen is None:
        einbauen = style.fakten.vorschlaege_uebernehmen
    try:
        artikel, skript = projekt.read_article(), projekt.read_script()
        bericht = pruefen(artikel, skript, style, on_cost=projekt.add_cost)
        if einbauen and not projekt.read_state().approved:
            neu, aenderungen, ausgelassen = vorschlaege_einbauen(skript, bericht, style)
            if aenderungen:
                from .script import write_markdown

                projekt.write_script(neu)
                write_markdown(neu, projekt.script_md, artikel)
                log.info("Vorschlaege der Faktenpruefung eingesetzt", anzahl=len(aenderungen))
                bericht = pruefen(artikel, neu, style, on_cost=projekt.add_cost)
            bericht.uebernommen = aenderungen
            bericht.nicht_uebernommen = ausgelassen
    except ShortsError as exc:
        log.warning("Faktenpruefung fehlgeschlagen", grund=exc.message)
        return None
    ablegen(projekt, bericht)
    return bericht


def _skript_schreiben(projekt, skript: Script) -> None:
    """Neues Skript ablegen. Nach der Freigabe gilt es wie eine Textaenderung:
    Ton und Video muessen neu, die Bilder bleiben."""
    from .script import write_markdown

    projekt.write_script(skript)
    write_markdown(skript, projekt.script_md, projekt.read_article())
    zustand = projekt.read_state()
    if zustand.approved:
        zustand.text_geaendert()
        projekt.write_state(zustand)


def uebernehmen(projekt, style: Style, segment_index: int) -> str | None:
    """Den Vorschlag fuer ein Segment von Hand einsetzen. None, wenn es
    geklappt hat, sonst der Grund."""
    bericht = lesen(projekt)
    skript = projekt.read_script()
    if bericht is None or not bericht.aktuell(skript):
        return "Der Bericht gilt einer älteren Fassung -- erst erneut prüfen."
    neu, aenderungen, ausgelassen = vorschlaege_einbauen(
        skript, bericht, style, nur_segment=segment_index
    )
    if not aenderungen:
        return ausgelassen[0] if ausgelassen else "Kein Vorschlag für dieses Segment."
    _skript_schreiben(projekt, neu)
    bericht.uebernommen = [
        *[a for a in bericht.uebernommen if a.segment_index != segment_index], *aenderungen
    ]
    # Die Befunde zu diesem Segment sind erledigt; die uebrigen gelten weiter,
    # also zaehlt der Bericht als aktuell fuer den neuen Text.
    bericht.befunde = [b for b in bericht.befunde if b.segment_index != segment_index]
    bericht.zahlen = [b for b in bericht.zahlen if b.segment_index != segment_index]
    bericht.texte = [s.text for s in neu.segments]
    ablegen(projekt, bericht)
    return None


def zuruecknehmen(projekt, segment_index: int) -> bool:
    """Einen eingesetzten Vorschlag zuruecknehmen: der alte Sprechtext zurueck.

    Nur, solange im Segment noch der eingesetzte Text steht -- hat der Mensch
    es inzwischen selbst geaendert, gilt seine Fassung.
    """
    bericht = lesen(projekt)
    if bericht is None:
        return False
    treffer = [a for a in bericht.uebernommen if a.segment_index == segment_index]
    if not treffer:
        return False
    skript = projekt.read_script()
    seg = next((s for s in skript.segments if s.index == segment_index), None)
    if seg is None or seg.text != treffer[0].nachher:
        return False
    stand_vorher = bericht.aktuell(skript)
    seg.text = treffer[0].vorher
    skript.revision += 1
    _skript_schreiben(projekt, skript)
    bericht.uebernommen = [a for a in bericht.uebernommen if a.segment_index != segment_index]
    if stand_vorher:
        bericht.texte = [s.text for s in skript.segments]
    ablegen(projekt, bericht)
    return True


def ablegen(projekt, bericht: Bericht) -> None:
    (projekt.path / DATEI).write_text(bericht.model_dump_json(indent=2), encoding="utf-8")
