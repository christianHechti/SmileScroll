"""Was in den Hintergrundlaeufen der Oberflaeche passiert.

Getrennt von den Routen, weil es zwei verschiedene Dinge sind: Dort wird eine
Anfrage entgegengenommen und sofort beantwortet, hier laeuft minutenlange
Arbeit. Die Funktionen bekommen einen Job, an dem sie ihren Fortschritt
vermerken -- die Seite fragt ihn per JSON ab.

Die Stufen werden erst hier importiert. Das haelt den Start der Oberflaeche
schnell: Wer nur die Projektliste ansehen will, laedt kein ffmpeg und kein
Sprachmodell.
"""

from __future__ import annotations

from ..config import Style
from ..log import get
from ..project import Project
from .jobs import Job

log = get(__name__)


def skript_schreiben(job: Job, projekt: Project, style: Style) -> str:
    from ..stages import script as s_script

    # Mit einem denkenden Skriptmodell dauert das Minuten (sw-coder-medium: gut 3).
    job.notiz("Skript wird geschrieben (einige Minuten) und gegen den Artikel geprüft")
    s_script.fuer_projekt(projekt, style)
    return "bereit zur Freigabe"


def fehlende_bilder(projekt: Project, skript) -> list[int]:
    """Segmente ohne Bilddatei. Ein abgebrochener Lauf laesst welche liegen."""
    return [s.index for s in skript.segments if not projekt.segment_image(s.index).exists()]


def aufnahmen_fehlen(projekt: Project, skript, style: Style) -> list[int]:
    """Segmente ohne eigene Aufnahme -- leer, wenn die Stimme synthetisch ist."""
    from ..tts import normiere
    from ..tts.aufnahmen import ENDUNGEN, ORDNER

    if normiere(style.voice.engine) != "aufnahmen":
        return []
    ordner = projekt.path / ORDNER
    return [
        s.index
        for s in skript.segments
        if not any(
            p.suffix.lower() in ENDUNGEN and p.stat().st_size > 0
            for p in ordner.glob(f"segment_{s.index:02d}.*")
        )
    ]


def bereit_zum_bauen(projekt: Project, style: Style) -> bool:
    """Freigegeben, alle Bilder, alle Aufnahmen, noch kein Video.

    Dann kann das Video ohne Zutun entstehen: nach der letzten Aufnahme am
    Handy oder nach dem Nachtlauf, der die letzten Bilder gerechnet hat.
    """
    try:
        skript = projekt.read_script()
    except (FileNotFoundError, ValueError):
        return False
    zustand = projekt.read_state()
    return (
        zustand.approved
        and not zustand.done("render")
        and not fehlende_bilder(projekt, skript)
        and not aufnahmen_fehlen(projekt, skript, style)
    )


# Das Vorschaubild traegt die Nummer 0 -- Segmente belegen 1..n. Dieselbe
# Zaehlung wie beim Seed in stages.images.
VORSCHAU = 0


def bildpfad(projekt: Project, nummer: int):
    return projekt.thumbnail if nummer == VORSCHAU else projekt.segment_image(nummer)


def prompt_lesen(skript, nummer: int) -> str:
    if nummer == VORSCHAU:
        return skript.thumbnail_prompt or ""
    return next(s.image_prompt for s in skript.segments if s.index == nummer)


def prompt_setzen(projekt: Project, nummer: int, prompt: str) -> bool:
    """Bildprompt im Skript ersetzen. Gibt zurueck, ob sich etwas geaendert hat.

    Nur der Bildprompt -- Sprechtext, Rollen und Zeiten bleiben unberuehrt.
    Das Manuskript wird mitgeschrieben, sonst zeigt es beim naechsten Lesen
    einen Prompt, der nicht mehr gilt.
    """
    from ..stages import script as s_script

    prompt = " ".join(prompt.split())
    if not prompt:
        return False
    skript = projekt.read_script()
    if prompt == prompt_lesen(skript, nummer):
        return False

    if nummer == VORSCHAU:
        neu = skript.model_copy(update={"thumbnail_prompt": prompt})
    else:
        segmente = [
            s.model_copy(update={"image_prompt": prompt}) if s.index == nummer else s
            for s in skript.segments
        ]
        neu = skript.model_copy(update={"segments": segmente})

    projekt.write_script(neu)
    if projekt.article_file.exists():
        s_script.write_markdown(neu, projekt.script_md, projekt.read_article())
    log.info("Bildprompt geaendert", projekt=projekt.path.name, bild=nummer)
    return True


def thumbnail_text_setzen(projekt: Project, text: str) -> bool:
    """Den Satz auf dem Vorschaubild aendern. Leer heisst: wieder der Titel."""
    from ..stages import script as s_script

    neuer = " ".join(text.split()) or None
    skript = projekt.read_script()
    if neuer == skript.thumbnail_text:
        return False
    neu = skript.model_copy(update={"thumbnail_text": neuer})
    projekt.write_script(neu)
    if projekt.article_file.exists():
        s_script.write_markdown(neu, projekt.script_md, projekt.read_article())
    log.info("Satz auf dem Vorschaubild geaendert", projekt=projekt.path.name, text=neuer)
    return True


def thumbnail_neu_beschriften(projekt: Project, style: Style) -> bool:
    """Das Vorschaubild nur neu beschriften -- ohne ComfyUI.

    Das Motiv liegt als Rohbild in .work. Nur den Satz zu aendern kostet damit
    Sekunden statt Minuten; ein voller Lauf wuerde dasselbe Motiv noch einmal
    rechnen. Gibt zurueck, ob es ein Rohbild gab.
    """
    from ..stages import images as s_images

    if not projekt.thumbnail_roh.exists():
        return False
    skript = projekt.read_script()
    satz = skript.thumbnail_text or skript.title
    s_images.vorschaubild_bauen(projekt.thumbnail_roh, projekt.thumbnail, style, text=satz)
    zustand = projekt.read_state()
    zustand.unmark("render")
    projekt.write_state(zustand)
    log.info("Vorschaubild neu beschriftet", projekt=projekt.path.name)
    return True


def bild_loeschen(projekt: Project, nummer: int) -> bool:
    """Bilddatei beiseiteschieben. Gibt zurueck, ob etwas dalag.

    Nicht loeschen, sondern nach .work/geloescht verschieben: Ein Bild kostet
    mehrere Minuten Rechenzeit, und ein Fehlklick soll das nicht vernichten.
    """
    pfad = bildpfad(projekt, nummer)
    if not pfad.exists():
        return False
    ziel = projekt.work_dir / "geloescht"
    ziel.mkdir(parents=True, exist_ok=True)
    from datetime import datetime

    pfad.replace(ziel / f"{datetime.now():%H%M%S}_{pfad.name}")

    zustand = projekt.read_state()
    zustand.unmark("render")
    if nummer != VORSCHAU:
        # Ohne vollstaendige Bilder kann Stufe 6 nicht montieren.
        zustand.unmark("images")
    projekt.write_state(zustand)
    log.info("Bild beiseitegelegt", projekt=projekt.path.name, bild=nummer)
    return True


def naechste_variante(projekt: Project, style: Style, nummer: int) -> int:
    """Die naechste noch nicht benutzte Variante dieses Bildes.

    Aus dem aufgezeichneten Seed zurueckgerechnet. Ohne Aufzeichnung -- etwa
    beim allerersten Lauf -- ist es die 1: Variante 0 ist das, was schon
    dasteht.
    """
    from ..config import VARIANTEN_ABSTAND

    if not projekt.images_file.exists():
        return 1
    for eintrag in projekt.read_images():
        if eintrag.segment_index == nummer:
            abstand = eintrag.seed - style.visual.seed_for(nummer)
            return max(0, abstand // VARIANTEN_ABSTAND) + 1
    return 1


def einzelbild(
    job: Job,
    projekt: Project,
    style: Style,
    nummer: int,
    platzhalter: bool,
    variante: int = 0,
) -> str:
    """Genau ein Bild neu erzeugen -- ein Segment oder das Vorschaubild."""
    from ..stages import images as s_images

    skript = projekt.read_script()
    zusatz = f" (Variante {variante})" if variante else ""
    if nummer == VORSCHAU:
        job.notiz(f"Vorschaubild wird erzeugt{zusatz}")
        s_images.thumbnail(skript, projekt, style, placeholder=platzhalter, variante=variante)
        return "Vorschaubild"

    job.notiz(f"Bild {nummer} wird erzeugt{zusatz}")
    s_images.run(
        skript,
        projekt,
        style,
        placeholder=platzhalter,
        only=[nummer],
        mit_thumbnail=False,
        variante=variante,
        on_cost=projekt.add_cost,
    )
    zustand = projekt.read_state()
    if not fehlende_bilder(projekt, skript):
        zustand.mark("images")
    zustand.unmark("render")
    projekt.write_state(zustand)
    return f"Bild {nummer}"


def mehrere_varianten(
    job: Job, projekt: Project, style: Style, nummern: list[int], platzhalter: bool
) -> str:
    """Von mehreren Bildern je eine neue Variante erzeugen.

    Ein Auftrag statt mehrerer: Die Oberflaeche laesst ohnehin nur einen
    gleichzeitig zu, und ComfyUI arbeitet sie nacheinander ab.

    Jedes Bild bekommt seine *eigene* naechste Variante -- sie stehen selten
    auf demselben Stand, weil man einzelne oefter nachgezogen hat als andere.
    Deshalb je Bild ein eigener Lauf statt eines gemeinsamen mit einer Zahl.
    """
    from ..stages import images as s_images

    skript = projekt.read_script()
    gueltig = {VORSCHAU} | {s.index for s in skript.segments}
    ziel = [n for n in dict.fromkeys(nummern) if n in gueltig]
    if not ziel:
        return "nichts ausgewaehlt"

    for lauf, nummer in enumerate(ziel, start=1):
        variante = naechste_variante(projekt, style, nummer)
        name = "Vorschaubild" if nummer == VORSCHAU else f"Bild {nummer}"
        job.notiz(f"{name}, Variante {variante} ({lauf} von {len(ziel)})")
        if nummer == VORSCHAU:
            s_images.thumbnail(
                skript, projekt, style, placeholder=platzhalter, variante=variante
            )
        else:
            s_images.run(
                skript,
                projekt,
                style,
                placeholder=platzhalter,
                only=[nummer],
                mit_thumbnail=False,
                variante=variante,
                on_cost=projekt.add_cost,
            )

    zustand = projekt.read_state()
    if not fehlende_bilder(projekt, skript):
        zustand.mark("images")
    zustand.unmark("render")
    projekt.write_state(zustand)
    return f"{len(ziel)} Variante(n)"


def nur_bilder(
    job: Job, projekt: Project, style: Style, platzhalter: bool, nur_fehlende: bool = False
) -> str:
    """Stufe 5 allein -- ohne Ton, ohne Montage.

    Bei eigener Stimme ist das der natuerliche zweite Schritt: Die Bilder
    brauchen eine Viertelstunde, das Einsprechen braucht dich. Beides
    gleichzeitig laufen zu lassen ist die einzige Reihenfolge, die keine
    Wartezeit verschenkt -- und Stufe 5 haengt an nichts, was Stufe 4 liefert.
    """
    from ..stages import images as s_images

    skript = projekt.read_script()
    offen = fehlende_bilder(projekt, skript) if nur_fehlende else None
    if offen is not None and not offen:
        return "alle Bilder liegen schon vor"

    anzahl = len(offen) if offen else len(skript.segments)
    # Beim Nachholen fehlender Bilder gehoert das Vorschaubild dazu, wenn es
    # noch fehlt -- sonst bleibt es liegen, weil 'only' gesetzt ist.
    thumb = None if offen is None else not projekt.thumbnail.exists()
    job.notiz(f"{anzahl} Bilder werden erzeugt")
    s_images.run(
        skript,
        projekt,
        style,
        placeholder=platzhalter,
        only=offen,
        mit_thumbnail=thumb,
        on_cost=projekt.add_cost,
    )

    zustand = projekt.read_state()
    zustand.mark("images")
    projekt.write_state(zustand)
    return f"{anzahl} Bilder"


def bilder_vom_server(job: Job, projekt: Project, style: Style) -> str:
    """Nach der Freigabe: fehlende Bilder vom Bildserver, ohne Rueckfall auf ComfyUI.

    Faellt der Server mittendrin aus, bricht der Lauf ab und der Rest bleibt
    fuer den Nachtlauf -- tagsueber zwoelf Minuten je Bild lokal waeren eine
    Ueberraschung. Liegt danach alles vor (auch die Aufnahmen), wird gleich
    das Video gebaut.
    """
    from ..stages import images as s_images

    skript = projekt.read_script()
    offen = fehlende_bilder(projekt, skript)
    if offen:
        job.notiz(f"{len(offen)} Bilder vom Bildserver")
        vollstaendig = len(offen) == len(skript.segments)
        s_images.run(
            skript,
            projekt,
            style,
            only=None if vollstaendig else offen,
            mit_thumbnail=None if vollstaendig else not projekt.thumbnail.exists(),
            on_cost=projekt.add_cost,
            backend=s_images.get_backend(style, quelle="server"),
        )
        zustand = projekt.read_state()
        zustand.mark("images")
        projekt.write_state(zustand)
    if bereit_zum_bauen(projekt, style):
        return f"{len(offen)} Bilder; " + rendern(job, projekt, style, False)
    return f"{len(offen)} Bilder"


def rendern(job: Job, projekt: Project, style: Style, platzhalter: bool) -> str:
    from .. import export
    from ..stages import images as s_images
    from ..stages import metadata as s_metadata
    from ..stages import render as s_render
    from ..stages import voice as s_voice

    skript = projekt.read_script()
    zustand = projekt.read_state()

    if zustand.done("voice") and projekt.timeline_file.exists():
        job.notiz("Stimme liegt schon vor")
        timeline = projekt.read_timeline()
    else:
        job.notiz("Stimme wird aufgenommen und gemessen")
        # Im Handbetrieb gehoert der Text dem Menschen: Er hat ihn selbst
        # hereingereicht und kann ihn im Manuskript aendern. Ein
        # Kuerzungsdurchlauf durch das Sprachmodell waere hier ein Rueckfall
        # in genau die API, die er umgehen wollte.
        timeline, skript = s_voice.run(
            skript,
            projekt,
            style,
            allow_shorten=not zustand.notes.get("handbetrieb"),
            on_cost=projekt.add_cost,
            max_s=zustand.notes.get("max_dauer_s"),
        )
        projekt.write_timeline(timeline)
        zustand = projekt.read_state()
        zustand.mark("voice")
        projekt.write_state(zustand)

    # Die Dateien entscheiden, nicht das Zustandsflag. Das Flag kann fehlen,
    # obwohl alle Bilder daliegen -- dann rechnete der Lauf eine Viertelstunde
    # fuer Bilder, die es schon gibt, und erzeugte wegen des festen Seeds
    # byteweise dieselben. Umgekehrt ist ein gesetztes Flag ohne Dateien
    # genauso falsch: Die Montage braeche mit 'Datei fehlt' ab.
    offen = fehlende_bilder(projekt, skript)
    if not offen:
        job.notiz("Bilder liegen schon vor")
        if not zustand.done("images"):
            zustand.mark("images")
            projekt.write_state(zustand)
    else:
        vollstaendig = len(offen) == len(skript.segments)
        job.notiz(
            "Bilder werden erzeugt"
            if vollstaendig
            else f"{len(offen)} fehlende Bilder werden erzeugt"
        )
        s_images.run(
            skript,
            projekt,
            style,
            placeholder=platzhalter,
            only=None if vollstaendig else offen,
            mit_thumbnail=None if vollstaendig else not projekt.thumbnail.exists(),
            on_cost=projekt.add_cost,
        )
        zustand = projekt.read_state()
        zustand.mark("images")
        projekt.write_state(zustand)

    job.notiz("Video wird montiert")
    s_render.run_stage(timeline, projekt, style)

    job.notiz("Timeline und Uploadfelder werden geschrieben")
    export.write_all(timeline, projekt, style)
    meta = s_metadata.build(skript, projekt.read_article(), timeline, style)
    s_metadata.write(meta, projekt.metadata_file)

    zustand = projekt.read_state()
    zustand.mark("render")
    projekt.write_state(zustand)
    from ..rueckblick import zu_kurz

    if zu_kurz(projekt, timeline.video_duration_s, style):
        return (
            f"{timeline.video_duration_s:.1f} s -- kürzer als "
            f"{style.rueckblick.mindest_s:.0f} s, TikTok zahlt dafür nichts"
        )
    return f"{timeline.video_duration_s:.1f} s"


def vorschau(job: Job, projekt: Project, style: Style) -> str:
    from ..stages import render as s_render

    job.notiz("Vorschau mit Sicherheitszonen")
    s_render.preview(projekt.read_timeline(), projekt, style)
    return "Vorschau fertig"


