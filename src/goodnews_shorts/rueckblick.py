"""Wochenrueckblick: mehrere fertige Kurzvideos in einem langen Video.

TikTok bezahlt nur Videos ueber einer Minute. Die Kurzvideos bleiben das
Format fuer Reichweite; der Rueckblick setzt aus zwei bis fuenf fertigen
Projekten ein neues zusammen und nimmt deren Bilder und Aufnahmen mit. Neu
ist nur der Einstiegssatz, der eingesprochen wird, und ein Einstiegsbild aus
Streifen der Kurzvideos -- kein Bild muss gerechnet werden.

Das Ergebnis ist ein gewoehnliches Projekt: Stufe 4 misst die Aufnahmen per
ffprobe, Stufe 6 montiert. Zwei Abweichungen stehen im Zustand (``notes``):

- ``max_dauer_s`` ersetzt fuer Stufe 4 ``structure.max_duration_s``, die fuer
  die Kurzvideos gilt.
- ``rueckblick.kapitel`` nennt, wo jede Nachricht beginnt. Dort blendet
  Stufe 6 eine Tafel ein ("Nr. 2: ...") -- Zeiten dafuer kommen aus der
  gemessenen Timeline, nicht von hier.
"""

from __future__ import annotations

import shutil
from datetime import datetime

from .config import Style
from .errors import ShortsError
from .log import get
from .models import Article, Script, Segment, SegmentRole, Timeline
from .project import Project, slugify
from .tts.aufnahmen import ENDUNGEN, ORDNER, zuschnitt_lesen, zuschnitt_schreiben

log = get(__name__)

NOTIZ = "rueckblick"


def ist_rueckblick(projekt: Project) -> bool:
    return NOTIZ in projekt.read_state().notes


def kandidaten(ausgabe, style: Style) -> list[Project]:
    """Fertige Kurzvideos, neueste zuerst -- ohne Rueckblicke selbst."""
    from .web.arbeit import aufnahmen_fehlen, fehlende_bilder

    out = []
    for d in sorted(ausgabe.glob("*"), reverse=True):
        if not (d / "state.json").exists() or not (d / "script.json").exists():
            continue
        p = Project(d)
        zustand = p.read_state()
        if NOTIZ in zustand.notes or not zustand.done("render"):
            continue
        try:
            skript = p.read_script()
        except ValueError:
            continue
        # Aeltere Projekte wurden mit Piper gesprochen und haben keine
        # Aufnahmen; die liessen sich nicht uebernehmen.
        if fehlende_bilder(p, skript) or aufnahmen_fehlen(p, skript, style):
            continue
        out.append(p)
    return out


def verwendet(ausgabe) -> dict[str, list[Project]]:
    """Welches Kurzvideo steckt schon in welchen Rueckblicken."""
    out: dict[str, list[Project]] = {}
    for d in sorted(ausgabe.glob("*")):
        if not (d / "state.json").exists():
            continue
        p = Project(d)
        angaben = p.read_state().notes.get(NOTIZ)
        if not angaben:
            continue
        for name in angaben.get("teile", []):
            out.setdefault(name, []).append(p)
    return out


def _satz(skript: Script) -> str:
    return skript.thumbnail_text or skript.title


def kurzvorschlag(skript: Script, style: Style) -> str:
    """Der Text in der Rangliste: der Ranking-Titel des Skripts, sonst die
    ersten Woerter vom Satz des Vorschaubilds."""
    if skript.ranking_titel:
        return skript.ranking_titel
    woerter = _satz(skript).split()[: style.rueckblick.rangliste.kurz_woerter]
    return " ".join(woerter).rstrip(".,:;!?–-")


def _aufnahme(ordner, nummer: int):
    for kandidat in sorted(ordner.glob(f"segment_{nummer:02d}.*")):
        if kandidat.suffix.lower() in ENDUNGEN and kandidat.stat().st_size > 0:
            return kandidat
    return None


def einstiegsbild(teile: list[Project], ziel, style: Style):
    """Waagerechte Streifen aus dem ersten Bild jedes Kurzvideos, untereinander."""
    from PIL import Image

    breite, hoehe = style.visual.width, style.visual.height
    bild = Image.new("RGB", (breite, hoehe))
    oben = 0
    for n, teil in enumerate(teile):
        unten = hoehe * (n + 1) // len(teile)
        streifen = unten - oben
        quelle = Image.open(teil.segment_image(1)).convert("RGB").resize((breite, hoehe))
        # Wo der Streifen im Bild sitzt. Die Hook-Bilder stellen das Motiv
        # ins untere Drittel -- aus der Mitte geschnitten fehlte es.
        mitte = int((hoehe - streifen) * style.rueckblick.einstieg_fokus)
        bild.paste(quelle.crop((0, mitte, breite, mitte + streifen)), (0, oben))
        oben = unten
    ziel.parent.mkdir(parents=True, exist_ok=True)
    bild.save(ziel)
    return ziel


def platzbild(teil: Project, ziel, style: Style):
    """Die Karte vor einer Nachricht: ihr erstes Bild, unscharf.

    Unscharf statt eines eigenen Motivs: Danach kommt dasselbe Bild scharf --
    das wirkt wie ein Aufziehen, nicht wie ein Sprung zurueck auf ein Bild,
    das man gerade schon gesehen hat.
    """
    from PIL import Image, ImageFilter

    bild = Image.open(teil.segment_image(1)).convert("RGB")
    bild = bild.resize((style.visual.width, style.visual.height))
    bild = bild.filter(ImageFilter.GaussianBlur(style.rueckblick.platz_unschaerfe))
    ziel.parent.mkdir(parents=True, exist_ok=True)
    bild.save(ziel)
    return ziel


def _platzordner(style: Style):
    return style.asset(style.rueckblick.platz_aufnahmen)


def gemerkte_platzaufnahme(platz: int, style: Style):
    """Die einmal eingesprochene Ansage "Platz n" -- oder None."""
    ordner = _platzordner(style)
    if not ordner.exists():
        return None
    for kandidat in sorted(ordner.glob(f"platz_{platz}.*")):
        if kandidat.suffix.lower() in ENDUNGEN and kandidat.stat().st_size > 0:
            return kandidat
    return None


def platzaufnahme_merken(projekt: Project, nummer: int, pfad, style: Style) -> int | None:
    """Ist Satz ``nummer`` eine Platz-Ansage, wird sie fuer kuenftige Rueckblicke gemerkt.

    Gibt den Platz zurueck oder None. Die neue Aufnahme ersetzt die alte --
    wer "Platz 2" neu einspricht, will sie ab jetzt so hoeren.
    """
    angaben = projekt.read_state().notes.get(NOTIZ) or {}
    platz = next(
        (k["platz"] for k in angaben.get("kapitel", [])
         if isinstance(k, dict) and k["index"] == nummer),
        None,
    )
    if platz is None:
        return None
    ordner = _platzordner(style)
    ordner.mkdir(parents=True, exist_ok=True)
    for alt in ordner.glob(f"platz_{platz}.*"):
        alt.unlink()
    shutil.copy2(pfad, ordner / f"platz_{platz}{pfad.suffix.lower()}")
    log.info("Platz-Ansage gemerkt", platz=platz, datei=pfad.name)
    return platz


def _einleitung_datei(text: str) -> str:
    return "einleitung_" + slugify(text, max_len=60)


def gemerkte_einleitung(text: str, ausgabe, style: Style):
    """Eine schon eingesprochene Aufnahme genau dieses Einstiegssatzes -- oder None.

    Zuerst die gemerkte unter ``platz_aufnahmen``, sonst die eines frueheren
    Rueckblicks mit demselben Satz (die gab es schon, bevor gemerkt wurde).
    """
    text = " ".join(text.split())
    ordner = _platzordner(style)
    if ordner.exists():
        for kandidat in sorted(ordner.glob(_einleitung_datei(text) + ".*")):
            if kandidat.suffix.lower() in ENDUNGEN and kandidat.stat().st_size > 0:
                return kandidat
    for d in sorted(ausgabe.glob("*"), reverse=True):
        if not (d / "state.json").exists() or not (d / "script.json").exists():
            continue
        p = Project(d)
        if NOTIZ not in p.read_state().notes:
            continue
        try:
            erster = p.read_script().segments[0].text
        except ValueError:
            continue
        if " ".join(erster.split()) == text and (quelle := _aufnahme(d / ORDNER, 1)):
            return quelle
    return None


def aufnahme_merken(projekt: Project, nummer: int, pfad, style: Style) -> str | None:
    """Einstiegssatz oder Platz-Ansage eines Rueckblicks fuer die naechsten merken.

    Gibt zurueck, was gemerkt wurde ("einleitung", "platz 2") oder None.
    """
    if not ist_rueckblick(projekt):
        return None
    if nummer == 1:
        text = projekt.read_script().segments[0].text
        ordner = _platzordner(style)
        ordner.mkdir(parents=True, exist_ok=True)
        name = _einleitung_datei(text)
        for alt in ordner.glob(name + ".*"):
            alt.unlink()
        shutil.copy2(pfad, ordner / f"{name}{pfad.suffix.lower()}")
        log.info("Einstiegssatz gemerkt", text=text)
        return "einleitung"
    platz = platzaufnahme_merken(projekt, nummer, pfad, style)
    return None if platz is None else f"platz {platz}"


def anlegen(
    teile: list[Project],
    einleitung: str,
    ausgabe,
    style: Style,
    kurz: dict[str, str] | None = None,
) -> Project:
    """Das Rueckblick-Projekt anlegen, als Countdown.

    ``teile`` nach Platz: ``teile[0]`` ist Platz 1. Das Video laeuft
    andersherum -- vom hoechsten Platz hinauf zu Platz 1, dessen Pointe das
    Ende ist. Vor jeder Nachricht steht ein eigener Satz "Platz n." mit
    unscharfem Bild. Danach fehlen der Einstiegssatz und die Platz-Ansagen,
    die noch nie eingesprochen wurden.

    ``kurz`` ordnet Projektnamen den Kurztext fuer die Rangliste zu; fehlt
    einer, gilt ``kurzvorschlag``.
    """
    from .stages import images as s_images
    from .stages import script as s_script
    from .tts.aufnahmen import stille_am_rand

    cfg = style.rueckblick
    lo, hi = cfg.teile
    if not lo <= len(teile) <= hi:
        raise ShortsError(
            f"Ein Rückblick braucht {lo} bis {hi} Kurzvideos, gewählt sind {len(teile)}."
        )
    einleitung = " ".join(einleitung.split())
    if not einleitung:
        raise ShortsError("Der Einstiegssatz fehlt.")

    anzahl = len(teile)
    # (Platz, Projekt, Skript) in der Reihenfolge des Videos.
    folge = [(n, t, t.read_script()) for n, t in enumerate(teile, start=1)][::-1]
    titel = cfg.titel.format(anzahl=anzahl)

    segmente = [
        Segment(
            index=1,
            role=SegmentRole.HOOK,
            text=einleitung,
            image_prompt="Collage of the first images of the stories in this video.",
        )
    ]
    # (Projekt, Segment im Kurzvideo, Segment im Rueckblick)
    zuordnung: list[tuple[Project, int, int]] = []
    kapitel: list[dict] = []
    for platz, teil, skript in folge:
        index = len(segmente) + 1
        kurztext = " ".join(((kurz or {}).get(teil.path.name) or "").split())
        kapitel.append({"index": index, "platz": platz, "satz": _satz(skript),
                        "kurz": kurztext or kurzvorschlag(skript, style),
                        "projekt": teil.path.name})
        segmente.append(
            Segment(
                index=index,
                role=SegmentRole.TURN,
                text=cfg.platz_text.format(platz=platz),
                image_prompt=f"Blurred first image of the story on place {platz}.",
            )
        )
        for seg in skript.segments:
            neu = len(segmente) + 1
            segmente.append(seg.model_copy(update={"index": neu, "punchline": False}))
            zuordnung.append((teil, seg.index, neu))
    # Der Aufmacher ist die Nachricht, die zuerst laeuft: Der Titel haelt damit
    # sofort, was er verspricht, und verraet Platz 1 nicht.
    upload_titel = (cfg.upload_titel or cfg.titel).format(
        anzahl=anzahl, aufmacher=kapitel[0]["kurz"]
    )

    # Die Pointe von Platz 1 ist die Pointe des Ganzen.
    segmente[-1] = segmente[-1].model_copy(update={"punchline": True})

    skripte = [s for _, _, s in folge]
    hashtags: list[str] = []
    for h in [*cfg.hashtags, *(h for s in skripte for h in s.hashtags)]:
        if h.lower() not in {x.lower() for x in hashtags}:
            hashtags.append(h)

    liste = "\n".join(f"Platz {pl}: {s.title}" for pl, _, s in folge)
    quellen = "\n".join(
        f"Platz {pl}: {s.source_title or s.title} -- {s.source_url}"
        for pl, _, s in folge
        if s.source_url
    )
    beschreibung = liste + (f"\n\nQuellen:\n{quellen}" if quellen else "")

    datum = datetime.now()
    slug = slugify(f"rueckblick-kw{datum.isocalendar().week}")
    skript = Script(
        slug=slug,
        title=upload_titel,
        description=beschreibung,
        hashtags=hashtags[:8],
        segments=segmente,
        thumbnail_text=titel,
        generated_at=datum,
    )
    artikel = Article(url="", title=upload_titel, text=beschreibung, fetched_at=datum)

    projekt = Project.create(ausgabe, slug=slug, url="")
    projekt.write_article(artikel)
    projekt.write_script(skript)
    s_script.write_markdown(skript, projekt.script_md, artikel)

    # Bilder: Einstieg und Platzkarten neu, alle anderen kopiert.
    einstiegsbild([t for _, t, _ in folge], projekt.segment_image(1), style)
    shutil.copy2(projekt.segment_image(1), projekt.thumbnail_roh)
    s_images.vorschaubild_bauen(projekt.thumbnail_roh, projekt.thumbnail, style, text=titel)
    for k, (_, teil, _) in zip(kapitel, folge, strict=True):
        platzbild(teil, projekt.segment_image(k["index"]), style)

    ziel_ordner = projekt.path / ORDNER
    ziel_ordner.mkdir(exist_ok=True)
    schnitte: dict[int, tuple[float, float]] = {}
    for teil, alt, neu in zuordnung:
        shutil.copy2(teil.segment_image(alt), projekt.segment_image(neu))
        quelle = _aufnahme(teil.path / ORDNER, alt)
        if quelle is not None:
            shutil.copy2(quelle, ziel_ordner / f"segment_{neu:02d}{quelle.suffix.lower()}")
            schnitt = zuschnitt_lesen(teil.path / ORDNER).get(alt)
            if schnitt:
                schnitte[neu] = schnitt
    # Die Platz-Ansagen, sofern schon einmal eingesprochen.
    for k in kapitel:
        quelle = gemerkte_platzaufnahme(k["platz"], style)
        if quelle is None:
            continue
        ziel = ziel_ordner / f"segment_{k['index']:02d}{quelle.suffix.lower()}"
        shutil.copy2(quelle, ziel)
        if style.voice.stille_automatisch:
            try:
                schnitte[k["index"]] = stille_am_rand(ziel)
            except ShortsError:
                pass
    # Der Einstiegssatz, falls genau dieser Satz schon einmal eingesprochen wurde.
    if (quelle := gemerkte_einleitung(einleitung, ausgabe, style)) is not None:
        ziel = ziel_ordner / f"segment_01{quelle.suffix.lower()}"
        shutil.copy2(quelle, ziel)
        if style.voice.stille_automatisch:
            try:
                schnitte[1] = stille_am_rand(ziel)
            except ShortsError:
                pass
    if schnitte:
        zuschnitt_schreiben(ziel_ordner, schnitte)

    zustand = projekt.read_state()
    zustand.mark("script")
    zustand.mark("images")
    zustand.approved = True
    zustand.approved_at = datum
    zustand.notes["handbetrieb"] = True
    zustand.notes["max_dauer_s"] = cfg.max_dauer_s
    zustand.notes[NOTIZ] = {"teile": [t.path.name for _, t, _ in folge], "kapitel": kapitel}
    projekt.write_state(zustand)
    log.info("Rückblick angelegt", projekt=projekt.path.name, teile=anzahl, segmente=len(segmente))
    return projekt


def ohne_untertitel(projekt: Project, style: Style) -> set[int]:
    """Die Platz-Ansagen: Ihr Text steht gross auf der Karte, ein Untertitel
    darunter sagte dasselbe noch einmal."""
    if not style.rueckblick.platz_ohne_untertitel:
        return set()
    angaben = projekt.read_state().notes.get(NOTIZ) or {}
    return {k["index"] for k in angaben.get("kapitel", []) if isinstance(k, dict)}


def tafeln(projekt: Project, timeline: Timeline, style: Style) -> list[tuple]:
    """(Beginn, Dauer, Text) je Nachricht -- leer fuer gewoehnliche Projekte.

    Beginn und Dauer kommen aus der gemessenen Timeline. Die Tafel steht
    hoechstens bis zum naechsten Bildwechsel -- beim Countdown also genau
    so lange wie die Platzkarte.
    """
    cfg = style.rueckblick
    angaben = projekt.read_state().notes.get(NOTIZ)
    if not angaben or cfg.kapitel_s <= 0:
        return []
    nach_index = {s.index: s for s in timeline.segments}
    anzahl = len(angaben["kapitel"])
    out = []
    for nummer, k in enumerate(angaben["kapitel"], start=1):
        # Vor dem Countdown (bis 20.10.2026) eine Liste [Index, Satz].
        if isinstance(k, dict):
            index, platz, satz = k["index"], k["platz"], k["satz"]
            vorlage, groesse, hoehe = cfg.kapitel, cfg.platz_schrift, cfg.platz_hoehe
        else:
            (index, satz), platz = k, nummer
            vorlage, groesse, hoehe = cfg.kapitel_alt, None, None
        seg = nach_index.get(index)
        if seg is None:
            continue
        dauer = min(cfg.kapitel_s, seg.end_s - seg.start_s)
        text = vorlage.format(nummer=nummer, platz=platz, anzahl=anzahl, satz=satz)
        out.append((seg.start_s, dauer, text, groesse, hoehe))
    return out


def rangliste_ebene(eintraege: list[tuple[int, str, bool]], aktuell: int, style: Style, ziel):
    """Die Rangliste als durchsichtige Ebene in Videogroesse.

    ``eintraege`` sind (Platz, Kurztext, aufgedeckt), Platz 1 oben. Noch
    nicht aufgedeckte Plaetze stehen nur als Ziffer da -- die Spannung, die
    der Countdown erzeugen soll.
    """
    from PIL import Image, ImageDraw

    from .render_text import _text_size, load_font

    cfg = style.rueckblick.rangliste
    typo = style.typography
    breite, hoehe = style.visual.width, style.visual.height
    links, zone_oben, rechts, _ = style.safe_zones.box_px(breite, hoehe)
    ebene = Image.new("RGBA", (breite, hoehe), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ebene, "RGBA")

    groesse = round(breite * cfg.schrift)
    schrift = load_font(style, groesse)
    zeilenhoehe = round(groesse * cfg.zeilenabstand)
    polster = round(groesse * 0.35)
    oben = max(round(hoehe * cfg.oben), zone_oben + polster)

    def farbe(hex_: str) -> tuple[int, int, int]:
        return (int(hex_[1:3], 16), int(hex_[3:5], 16), int(hex_[5:7], 16))

    zeilen = []
    for platz, text, sichtbar in sorted(eintraege):
        nummer = f"{platz}."
        rest = f" {text}" if sichtbar else ""
        # Zu lang fuer die Zone: abschneiden statt ueber die Buttonleiste.
        while rest and _text_size(draw, nummer + rest, schrift)[0] > rechts - links - 2 * polster:
            rest = rest[:-2].rstrip() + "…"
        zeilen.append((platz, nummer, rest))

    breitestes = max(_text_size(draw, n + r, schrift)[0] for _, n, r in zeilen)
    if cfg.box_deckkraft > 0:
        draw.rounded_rectangle(
            [links, oben - polster, links + breitestes + 2 * polster,
             oben + zeilenhoehe * len(zeilen) + polster // 2],
            radius=polster,
            fill=(*typo.rgb("box"), round(cfg.box_deckkraft * 255)),
        )
    kontur = max(2, round(breite * 0.003))
    for n, (platz, nummer, rest) in enumerate(zeilen):
        y = oben + n * zeilenhoehe
        x = links + polster
        ziffer = (
            farbe(cfg.platz_farben[platz - 1])
            if platz <= len(cfg.platz_farben)
            else typo.rgb("overlay")
        )
        draw.text((x, y), nummer, font=schrift, fill=(*ziffer, 255),
                  stroke_width=kontur, stroke_fill=(*typo.rgb("outline"), 255))
        if rest:
            text_farbe = typo.rgb("akzent") if platz == aktuell else typo.rgb("overlay")
            draw.text((x + _text_size(draw, nummer, schrift)[0], y), rest, font=schrift,
                      fill=(*text_farbe, 255), stroke_width=kontur,
                      stroke_fill=(*typo.rgb("outline"), 255))
    ziel.parent.mkdir(parents=True, exist_ok=True)
    ebene.save(ziel)
    return ziel


def ranglisten_ebenen(projekt: Project, timeline: Timeline, style: Style) -> list[tuple]:
    """(Beginn, Ende, PNG) je Stand der Rangliste -- leer ohne Countdown.

    Ein Stand beginnt mit der Platzkarte und reicht bis zur naechsten; der
    letzte bis zum Ende des Videos. Zeiten aus der gemessenen Timeline.
    """
    if not style.rueckblick.rangliste.an:
        return []
    angaben = projekt.read_state().notes.get(NOTIZ) or {}
    kapitel = [k for k in angaben.get("kapitel", []) if isinstance(k, dict)]
    if not kapitel:
        return []
    nach_index = {s.index: s for s in timeline.segments}
    out = []
    for n, k in enumerate(kapitel):
        seg = nach_index.get(k["index"])
        if seg is None:
            continue
        ende = (
            nach_index[kapitel[n + 1]["index"]].start_s
            if n + 1 < len(kapitel) and kapitel[n + 1]["index"] in nach_index
            else timeline.video_duration_s
        )
        # Aufgedeckt ist, was bis jetzt dran war: der aktuelle und alle davor.
        aufgedeckt = {x["platz"] for x in kapitel[: n + 1]}
        eintraege = [
            (x["platz"], x.get("kurz") or x["satz"], x["platz"] in aufgedeckt) for x in kapitel
        ]
        png = rangliste_ebene(
            eintraege, k["platz"], style, projekt.work_dir / f"rangliste_{n + 1:02d}.png"
        )
        out.append((seg.start_s, ende, png))
    return out


def zu_kurz(projekt: Project, dauer_s: float, style: Style) -> bool:
    return ist_rueckblick(projekt) and dauer_s < style.rueckblick.mindest_s
