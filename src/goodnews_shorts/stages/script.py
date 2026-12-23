"""Stufe 2 -- Skriptgenerierung.

Das Modell liefert eine Segmentliste ohne jede Zeitangabe. Zeiten entstehen
erst in Stufe 4 aus gemessenen Audiolaengen.

Zwischen Modellausgabe und ``Script`` liegt bewusst ein zweites Modell:
``ScriptDraft`` ist die lockere Form, in die das Modell antwortet, ``Script``
die strenge mit allen Struktur-Invarianten. Passt der Entwurf nicht, bekommt
das Modell die Beanstandungen zurueck und versucht es erneut -- statt dass ein
halbgares Skript durchrutscht.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from ..config import Style
from ..errors import ScriptError, UngueltigeAntwortError
from ..llm import structured
from ..log import get
from ..models import Article, Script, Segment, SegmentRole
from ..project import slugify
from ..umlaute import ersatzschreibungen

log = get(__name__)

PROMPT_FILE = "prompts/script_system.md"
MAX_ATTEMPTS = 3
# Schutz gegen leeren Artikeltext, keine Qualitaetsgrenze -- die Leseproben-
# Erkennung in Stufe 1 (extract.MIN_WORDS) ist strenger und bleibt dort.
MIN_ARTIKEL_WOERTER = 40


class SegmentDraft(BaseModel):
    """Wie das Modell antwortet -- flach, ohne Querbezuege."""

    role: SegmentRole
    text: str
    image_prompt: str = Field(description="Bildbeschreibung auf Englisch, ohne Stilangaben")
    punchline: bool = False


class ScriptDraft(BaseModel):
    slug: str
    title: str
    description: str
    hashtags: list[str]
    segments: list[SegmentDraft]
    # Das Vorschaubild. Optional, damit ein Modell, das die Felder auslaesst,
    # nicht den ganzen Lauf kippt -- Stufe 5 faellt dann auf den Titel zurueck
    # bzw. laesst das Vorschaubild weg und sagt das.
    thumbnail_prompt: str | None = Field(
        default=None, description="Bildbeschreibung auf Englisch fuer das Vorschaubild"
    )
    thumbnail_text: str | None = Field(
        default=None,
        description=(
            "Die gute Nachricht in einem deutschen Satz -- steht auf dem "
            "Vorschaubild und im ersten Bild des Videos und ergaenzt den "
            "Hook, statt ihn zu wiederholen"
        ),
    )
    ranking_titel: str | None = Field(
        default=None,
        description="Drei bis vier deutsche Woerter fuer die Rangliste im Wochenrueckblick",
    )


_FASSUNG = re.compile(r"<!--\s*Version\s+(\d+)")


def prompt_fassung(text: str) -> int | None:
    """Die Fassung aus dem Kopfkommentar eines Prompts ("<!-- Version 21.")."""
    treffer = _FASSUNG.search(text)
    return int(treffer.group(1)) if treffer else None


def _system_prompt(style: Style) -> str:
    p = style.asset(PROMPT_FILE)
    if not p.exists():
        raise ScriptError(f"Systemprompt fehlt: {p}")
    return p.read_text(encoding="utf-8")


def _user_prompt(article: Article, style: Style) -> str:
    lo, hi = style.structure.word_budget
    smin, smax = style.structure.segments
    captions = ""
    if article.image_captions:
        joined = "\n".join(f"- {c}" for c in article.image_captions[:8])
        captions = f"\n## Bildunterschriften der Seite\n{joined}\n"

    # Ein konkretes Ziel statt nur einer Spanne: sw-gemma blieb mit der
    # Spanne allein durchweg unter der Untergrenze (09.11.2026).
    ziel = round((lo + hi) / 2)
    je_segment = round(ziel / round((smin + smax) / 2))

    return f"""Schreibe das Skript zu diesem Artikel.

Vorgaben fuer diesen Lauf:
- Segmente: {smin} bis {smax}
- Wortbudget insgesamt: {lo} bis {hi} Woerter. Ziel: rund {ziel} Woerter, \
also etwa {je_segment} Woerter je Segment. Unter {lo} Woertern wird das Skript abgelehnt.
- Nennt der Artikel Zahlen, die die gute Nachricht belegen, gehoert mindestens \
eine davon woertlich ins Skript.
- Das letzte Segment hat die Rolle punchline und punchline: true.
- Sprache des Sprechtexts: {style.channel.language}

## Artikel

Titel: {article.title}
Quelle: {article.sitename or "unbekannt"}
Datum: {article.published.isoformat() if article.published else "unbekannt"}
Autor: {article.author or "unbekannt"}

{article.text}
{captions}"""


def _to_script(
    draft: ScriptDraft, article: Article, revision: int, prompt_fassung: int | None = None
) -> Script:
    """Entwurf in die strenge Form ueberfuehren. Wirft ValidationError bei Verstoessen."""
    # Rolle und Markierung sagen dasselbe. Markiert das Modell nichts, aber
    # genau ein Segment hat die Rolle punchline, ist die Absicht eindeutig --
    # dafuer lohnt kein ganzer neuer Versuch (sw-gemma, 09.11.2026).
    rollen = [d.role == SegmentRole.PUNCHLINE for d in draft.segments]
    ergaenzen = not any(d.punchline for d in draft.segments) and sum(rollen) == 1
    segments = [
        Segment(
            index=i,
            role=d.role,
            text=d.text,
            image_prompt=d.image_prompt,
            punchline=d.punchline or (ergaenzen and rolle),
        )
        for i, (d, rolle) in enumerate(zip(draft.segments, rollen, strict=True), start=1)
    ]
    return Script(
        slug=slugify(draft.slug or draft.title),
        title=draft.title.strip(),
        description=draft.description.strip(),
        hashtags=[h.lstrip("#").strip().lower() for h in draft.hashtags if h.strip()],
        segments=segments,
        thumbnail_prompt=(draft.thumbnail_prompt or "").strip() or None,
        thumbnail_text=(draft.thumbnail_text or "").strip() or None,
        ranking_titel=(draft.ranking_titel or "").strip() or None,
        source_url=article.url,
        source_title=article.title,
        generated_at=datetime.now(),
        revision=revision,
        prompt_fassung=prompt_fassung,
    )


def _entwurf_als_text(draft: ScriptDraft | None) -> str:
    """Der vorige Sprechtext mit Wortzahl je Segment.

    Ohne ihn schreibt ein Modell beim neuen Versuch von vorn, statt zu
    verlaengern -- sw-gemma blieb so drei Versuche lang bei 24 bis 30
    Woertern (09.11.2026). Die Zahl je Segment nimmt ihm das Zaehlen ab.
    """
    if draft is None:
        return ""
    zeilen = "\n".join(
        f"{i}. [{d.role.value}, {len(d.text.split())} Woerter] {d.text}"
        for i, d in enumerate(draft.segments, start=1)
    )
    gesamt = sum(len(d.text.split()) for d in draft.segments)
    return f"## Dein voriger Sprechtext ({gesamt} Woerter)\n\n{zeilen}\n\n"


def _budget_complaints(script: Script, style: Style) -> list[str]:
    """Verstoesse, die das Schema nicht abfangen kann."""
    out = []
    lo, hi = style.structure.word_budget
    if script.word_count < lo:
        out.append(
            f"Das Skript ist zu kurz: {script.word_count} Woerter, erlaubt sind {lo} bis {hi}. "
            f"Es fehlen mindestens {lo - script.word_count} Woerter. Verlaengere die "
            "kuerzesten Segmente um eine konkrete Angabe aus dem Artikel -- eine Zahl, "
            "einen Ort, einen Namen --, statt Fuellwoerter einzusetzen."
        )
    elif script.word_count > hi:
        out.append(
            f"Das Wortbudget ist verfehlt: {script.word_count} Woerter, erlaubt sind {lo} bis {hi}."
        )
    smin, smax = style.structure.segments
    if not smin <= len(script.segments) <= smax:
        out.append(
            f"Falsche Segmentzahl: {len(script.segments)}, erlaubt sind {smin} bis {smax}."
        )
    hook = script.segments[0]
    if hook.word_count > 12:
        out.append(f"Der Hook hat {hook.word_count} Woerter, erlaubt sind hoechstens 12.")
    for s in script.segments:
        if len(s.image_prompt.split()) < 6:
            out.append(f"Die Bildbeschreibung von Segment {s.index} ist zu knapp.")
    return out


def _fehlende_felder(script: Script) -> list[str]:
    """Felder, die das Modell gelegentlich auslaesst (sw-coder-xhigh, 12/2026).

    Ohne sie steht der lange Titel auf der Tafel im ersten Bild. Ein Grund
    fuer einen neuen Versuch, aber keiner, das Skript zu verwerfen.
    """
    out = []
    if not script.thumbnail_text:
        out.append("Das Feld thumbnail_text fehlt: der Satz auf der Tafel im ersten Bild.")
    if not script.ranking_titel:
        out.append("Das Feld ranking_titel fehlt: drei bis vier Woerter fuer den Rueckblick.")
    return out


def _echte_umlaute(script: Script) -> Script:
    """Schrieb das Modell in Ersatzschreibung, die Umlaute ergaenzen.

    Nur wenn eine eindeutige Form vorkommt: ergaenzen() allein machte aus
    "Venezuela" ein "Venezüla", und hier liest niemand die Aenderungen mit.
    """
    texte = [s.text for s in script.segments]
    texte += [script.title, script.description, script.thumbnail_text, script.ranking_titel]
    if not any(ersatzschreibungen(t) for t in texte if t):
        return script
    from ..handbetrieb import umlaute_ergaenzen

    neu, hinweise = umlaute_ergaenzen(script)
    log.warning("Skript in Ersatzschreibung, Umlaute ergaenzt", hinweise=hinweise)
    return neu


def generate(article: Article, style: Style, *, on_cost=None) -> Script:
    """Stufe 2. Bis zu drei Anlaeufe, jeder mit den Beanstandungen des vorigen."""
    log.info("Stufe 2: Skriptgenerierung", modell=style.llm.skript_model)

    # Ohne Artikeltext schreibt das Modell trotzdem -- aus der Ueberschrift
    # und erfunden (sw-gemma an drei Handbetriebsprojekten, 09.11.2026).
    woerter = len(article.text.split())
    if woerter < MIN_ARTIKEL_WOERTER:
        raise ScriptError(
            f"Der Artikeltext hat nur {woerter} Woerter (Mindestmass {MIN_ARTIKEL_WOERTER}).",
            hint="Artikel neu einlesen oder das Skript im Handbetrieb schreiben.",
        )

    system = _system_prompt(style)
    base_user = _user_prompt(article, style)
    complaints: list[str] = []
    last_error: str = ""
    voriger: ScriptDraft | None = None
    # Brauchbar, nur ohne Tafelsatz oder Rangtitel: besser als kein Skript.
    unvollstaendig: Script | None = None

    for attempt in range(1, MAX_ATTEMPTS + 1):
        user = base_user
        if complaints:
            joined = "\n".join(f"- {c}" for c in complaints)
            user = (
                f"{base_user}\n\n## Der vorige Versuch wurde beanstandet\n\n{joined}\n\n"
                f"{_entwurf_als_text(voriger)}"
                "Schreibe das Skript neu und behebe genau diese Punkte. "
                "Aendere nichts, was nicht beanstandet wurde."
            )

        try:
            draft = structured(
                schema=ScriptDraft,
                system=system,
                user=user,
                model=style.llm.skript_model,
                max_tokens=style.llm.skript_tokens,
                effort="high",
                stage="script",
                on_cost=on_cost,
                cfg=style.llm,
            )
        except UngueltigeAntwortError as exc:
            # Leerer Inhalt nach fertigem Denken (sw-coder-medium, 23.11.2026)
            # oder bis zur Token-Grenze gedacht (AbgeschnittenError, 11.12.2026):
            # kein Fehler des Skripts, also dieselbe Anfrage noch einmal.
            last_error = exc.message
            log.warning("Antwort unbrauchbar", versuch=attempt, grund=last_error)
            continue
        voriger = draft

        try:
            script = _to_script(
                draft, article, revision=attempt - 1, prompt_fassung=prompt_fassung(system)
            )
        except ValidationError as exc:
            complaints = [e["msg"].removeprefix("Value error, ") for e in exc.errors()]
            last_error = "; ".join(complaints)
            log.warning("Struktur verfehlt", versuch=attempt, grund=last_error)
            continue

        script = _echte_umlaute(script)
        complaints = _budget_complaints(script, style)
        if not complaints:
            complaints = _fehlende_felder(script)
            if complaints:
                unvollstaendig = script
        if not complaints:
            log.info(
                "Skript erzeugt",
                segmente=len(script.segments),
                woerter=script.word_count,
                versuche=attempt,
            )
            return script

        last_error = "; ".join(complaints)
        log.warning("Vorgaben verfehlt", versuch=attempt, grund=last_error)

    if unvollstaendig is not None:
        log.warning("Skript ohne alle Felder uebernommen", grund=_fehlende_felder(unvollstaendig))
        return unvollstaendig

    raise ScriptError(
        f"Nach {MAX_ATTEMPTS} Versuchen kein brauchbares Skript: {last_error}",
        hint="Der Artikel gibt das Format womoeglich nicht her. Anderes Thema waehlen.",
    )


def fuer_projekt(projekt, style: Style) -> Script:
    """Stufe 2 fuer ein angelegtes Projekt: Skript schreiben und ablegen.

    Gemeinsam fuer die Oberflaeche (web/arbeit.py) und die Themensuche.
    """
    artikel = projekt.read_article()
    try:
        skript = generate(artikel, style, on_cost=projekt.add_cost)
    except Exception as exc:
        # Festhalten, warum: Sonst steht das Projekt ohne Skript in der
        # Freigabe, und niemand sieht, was schiefging (16.12.2026). Die
        # Meldung des Hintergrundlaufs lebt nur im Speicher.
        zustand = projekt.read_state()
        zustand.notes["skript_fehler"] = getattr(exc, "message", None) or str(exc)
        projekt.write_state(zustand)
        raise
    projekt.write_script(skript)
    write_markdown(skript, projekt.script_md, artikel)
    zustand = projekt.read_state()
    zustand.slug = skript.slug
    zustand.mark("script")
    zustand.notes.pop("skript_fehler", None)
    projekt.write_state(zustand)
    # Gleich mitpruefen: Wer das Skript freigibt, soll die Befunde daneben sehen.
    from . import fakten

    fakten.fuer_projekt(projekt, style)
    return skript


def shorten(script: Script, style: Style, overshoot_s: float, *, on_cost=None) -> Script:
    """Kuerzungsdurchlauf, wenn die gemessene Gesamtlaenge zu lang ist.

    Wird von Stufe 4 aufgerufen. Bewusst ein Modelldurchlauf und kein
    Zeitraffer -- schneller sprechen klingt gehetzt, kuerzer sprechen nicht.
    """
    log.info("Kuerzungsdurchlauf", ueberschuss_s=round(overshoot_s, 2))

    # Rund 2.5 Woerter je Sekunde bei normalem deutschen Sprechtempo.
    target_cut = max(3, round(overshoot_s * 2.5) + 2)
    current = script.word_count

    segments_txt = "\n".join(
        f"{s.index}. [{s.role.value}{', POINTE' if s.punchline else ''}] {s.text}"
        for s in script.segments
    )

    system = _system_prompt(style)
    user = f"""Dieses Skript ist zu lang. Die gemessene Sprechdauer ueberschreitet das
Maximum um {overshoot_s:.1f} Sekunden.

Kuerze es um mindestens {target_cut} Woerter, von derzeit {current} auf hoechstens
{current - target_cut} Woerter.

Regeln fuer die Kuerzung:
- Die Anzahl der Segmente bleibt gleich, ebenso ihre Reihenfolge und ihre Rollen.
- Die Pointe bleibt im Wortlaut moeglichst unangetastet. Kuerze zuerst in
  'situation' und 'context'.
- Streiche ganze Nebensaetze statt einzelne Woerter. Ein gekuerzter Satz muss
  weiterhin sprechbar klingen.
- Keine Zahl und kein Eigenname darf sich aendern.
- Die Bildbeschreibungen bleiben unveraendert.

## Das zu kuerzende Skript

Titel: {script.title}
Slug: {script.slug}

{segments_txt}

## Die zugehoerigen Bildbeschreibungen (unveraendert uebernehmen)

{chr(10).join(f"{s.index}. {s.image_prompt}" for s in script.segments)}
"""

    draft = structured(
        schema=ScriptDraft,
        system=system,
        user=user,
        model=style.llm.skript_model,
        max_tokens=style.llm.skript_tokens,
        effort="high",
        stage="shorten",
        on_cost=on_cost,
        cfg=style.llm,
    )

    if len(draft.segments) != len(script.segments):
        raise ScriptError(
            f"Der Kuerzungsdurchlauf hat die Segmentzahl veraendert "
            f"({len(script.segments)} -> {len(draft.segments)})."
        )

    shortened = Script(
        slug=script.slug,
        title=script.title,
        description=script.description,
        hashtags=script.hashtags,
        segments=[
            Segment(
                index=old.index,
                role=old.role,
                text=new.text,
                image_prompt=old.image_prompt,  # Bilder bleiben, sie sind schon bezahlt
                punchline=old.punchline,
            )
            for old, new in zip(script.segments, draft.segments, strict=True)
        ],
        # Bleiben ebenfalls: Der Kuerzungsdurchlauf betrifft nur den
        # Sprechtext, und das Vorschaubild ist womoeglich schon gerechnet.
        thumbnail_prompt=script.thumbnail_prompt,
        thumbnail_text=script.thumbnail_text,
        ranking_titel=script.ranking_titel,
        source_url=script.source_url,
        source_title=script.source_title,
        generated_at=datetime.now(),
        revision=script.revision + 1,
        # Gekuerzt wird nur der Sprechtext; Aufbau und Hook stammen weiter
        # aus der Fassung, mit der das Skript entstand.
        prompt_fassung=script.prompt_fassung,
    )

    if shortened.word_count >= current:
        raise ScriptError(
            f"Der Kuerzungsdurchlauf hat nichts gekuerzt ({current} -> {shortened.word_count})."
        )

    log.info("Skript gekuerzt", vorher=current, nachher=shortened.word_count)
    return shortened


def write_markdown(script: Script, path: Path, article: Article | None = None) -> Path:
    """Die Freigabefassung. Das hier liest ein Mensch -- nicht script.json."""
    lines = [
        f"# {script.title}",
        "",
        f"**Quelle:** [{script.source_title}]({script.source_url})",
        f"**Woerter:** {script.word_count}  |  **Segmente:** {len(script.segments)}",
        "",
        "---",
        "",
    ]
    for s in script.segments:
        marker = "  ← POINTE" if s.punchline else ""
        lines += [
            f"### {s.index}. {s.role.value}{marker}",
            "",
            s.text,
            "",
            f"*Bild:* `{s.image_prompt}`",
            "",
        ]
    lines += [
        "---",
        "",
        "## Uploadfelder",
        "",
        f"**Titel:** {script.title}",
        "",
        f"**Beschreibung:** {script.description}",
        "",
        f"**Hashtags:** {' '.join('#' + h for h in script.hashtags)}",
        "",
        "---",
        "",
        "Aenderungen am Sprechtext hier eintragen und dann `shorts approve <projekt>`",
        "ausfuehren -- die Aenderungen werden zurueck nach script.json uebernommen.",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


# Die ganze Ueberschriftszeile, damit der Inhalt erst danach beginnt.
_SECTION = re.compile(r"^###\s+(\d+)\..*$", re.M)


def read_markdown_edits(path: Path, script: Script) -> tuple[Script, list[int]]:
    """Sprechtext aus der Freigabefassung zurueckholen.

    Der Zwischenstopp taugt nur etwas, wenn Aenderungen an script.md auch
    ankommen. Gelesen wird ausschliesslich der Sprechtext -- Bildbeschreibungen,
    Rollen und die Pointen-Markierung bleiben, wie das Modell sie gesetzt hat.
    Gibt das aktualisierte Skript und die Indizes der geaenderten Segmente zurueck.
    """
    if not path.exists():
        return script, []

    raw = path.read_text(encoding="utf-8")
    # Je Abschnitt: Segmentnummer, Beginn des Inhalts, Beginn der Ueberschrift.
    bounds = [(int(m.group(1)), m.end(), m.start()) for m in _SECTION.finditer(raw)]
    if not bounds:
        return script, []

    texts: dict[int, str] = {}
    for pos, (index, start, _) in enumerate(bounds):
        end = bounds[pos + 1][2] if pos + 1 < len(bounds) else len(raw)
        block = raw[start:end]
        # Der Sprechtext ist alles bis zur Bildzeile bzw. bis zum naechsten Abschnitt.
        for stop in ("\n*Bild:*", "\n---", "\n###"):
            cut = block.find(stop)
            if cut != -1:
                block = block[:cut]
        cleaned = " ".join(block.split())
        if cleaned:
            texts[index] = cleaned

    changed: list[int] = []
    segments = []
    for s in script.segments:
        new_text = texts.get(s.index, s.text)
        if new_text != s.text:
            changed.append(s.index)
        segments.append(
            Segment(
                index=s.index,
                role=s.role,
                text=new_text,
                image_prompt=s.image_prompt,
                punchline=s.punchline,
            )
        )

    if not changed:
        return script, []

    # Kopie statt Neubau: Ein Neubau verlor bisher still Vorschaubild,
    # Rangtitel und Prompt-Fassung, weil hier niemand sie aufzaehlte.
    updated = script.model_copy(update={"segments": segments, "revision": script.revision + 1})
    log.info("Aenderungen aus script.md uebernommen", segmente=changed)
    return updated, changed
