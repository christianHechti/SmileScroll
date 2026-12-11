"""Stufe 6 -- Montage.

Zwei Durchlaeufe statt eines Monster-Filtergraphen:

1. Je Segment ein Ken-Burns-Clip als Zwischendatei.
2. Ein Graph, der die Clips verkettet, Untertitel und Endcard einkopiert,
   den Ton mischt und das fertige MP4 schreibt.

Alle Zeiten kommen aus der gemessenen Timeline, alle Gestaltung aus style.yaml.
Hier wird nichts entschieden, was nicht schon feststeht.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .. import rueckblick
from ..config import Style
from ..ffmpeg_utils import has_filter, measure_loudness, probe_duration, require, run
from ..log import get
from ..models import Timeline
from ..project import Project
from ..render_text import (
    pixel_measure,
    render_all_cues,
    render_logo_ebene,
    render_safe_zone_overlay,
)
from ..subtitles import Cue, build_cues, wort_cues, write_ass, write_srt

log = get(__name__)


@dataclass
class Clip:
    """Ein Videoabschnitt in der Montage."""

    path: Path
    length_s: float  # Laenge der Zwischendatei, inklusive Ueberlappung
    start_s: float  # Beginn in der fertigen Timeline
    transition_s: float  # Blende *nach* diesem Clip; 0 bedeutet harter Schnitt


# ---------------------------------------------------------------------------
# Durchlauf 1 -- Ken Burns je Segment
# ---------------------------------------------------------------------------


def _kenburns_filter(
    style: Style,
    frames: int,
    zoom_in: bool,
    fokus: float = 0.5,
    zoom: tuple[float, float] | None = None,
) -> str:
    """zoompan mit d=1: ein Ausgabebild je Eingabebild, ``on`` zaehlt sie.

    Das Bild wird vorher verdoppelt, sonst zittert der Zoom sichtbar.

    ``fokus`` ist die senkrechte Bildmitte des Ausschnitts: 0.0 oben, 0.5
    Mitte, 1.0 unten. Damit lassen sich aus *einem* Bild zwei verschiedene
    Einstellungen schneiden -- der billigste Weg zu mehr Schnitttempo, denn
    ein zusaetzliches Bild kostet Minuten Rechenzeit, ein anderer Ausschnitt
    nichts.

    ``zoom`` ersetzt ``render.kenburns_zoom`` fuer diese eine Einstellung --
    fuer die Nahaufnahme nach dem ersten Schnitt.
    """
    lo, hi = zoom if zoom is not None else style.render.kenburns_zoom
    w, h = style.visual.width, style.visual.height
    n = max(frames - 1, 1)

    if zoom_in:
        z = f"{lo}+{hi - lo}*on/{n}"
    else:
        z = f"{hi}-{hi - lo}*on/{n}"

    f = min(max(fokus, 0.0), 1.0)
    return (
        f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,"
        f"crop={w * 2}:{h * 2},"
        f"zoompan=z='{z}':d=1:x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*{f:.3f}'"
        f":s={w}x{h}:fps={style.render.fps},"
        f"setsar=1,format=yuv420p"
    )


def _render_clip(
    image: Path,
    out_path: Path,
    length_s: float,
    style: Style,
    *,
    zoom_in: bool,
    fokus: float = 0.5,
    zoom: tuple[float, float] | None = None,
) -> Path:
    fps = style.render.fps
    frames = max(int(round(length_s * fps)), 2)
    run(
        [
            "ffmpeg",
            "-y",
            "-loop",
            "1",
            "-framerate",
            str(fps),
            "-t",
            f"{length_s:.4f}",
            "-i",
            str(image),
            "-vf",
            _kenburns_filter(style, frames, zoom_in, fokus, zoom),
            "-frames:v",
            str(frames),
            "-c:v",
            "libx264",
            "-crf",
            "14",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            str(out_path),
        ],
        what=f"Ken-Burns-Clip {out_path.name}",
    )
    return out_path


def _erster_schnitt(
    dauer_s: float, style: Style
) -> list[tuple[float, float, tuple[float, float] | None, float]] | None:
    """Das erste Bild in Totale und Nahaufnahme teilen -- oder None.

    Auf TikTok hoeren die meisten bei 0:02 auf; bis dahin stand bisher ein
    einziges Bild mit leichtem Zoom (docs/projektstand.md, Abschnitt 42).
    Der Schnitt bringt vor dieser Stelle eine sichtbare Veraenderung, ohne
    ein zweites Bild zu rechnen.

    Die Totale faehrt so schnell wie jede andere Einstellung, endet also
    knapp ueber kenburns_zoom[0]. Die Nahaufnahme beginnt bei
    erster_schnitt_zoom[0] und damit vorn -- kein Ruck zurueck.
    """
    r = style.render
    schnitt = r.erster_schnitt_s
    if schnitt <= 0 or dauer_s - schnitt < r.erster_schnitt_rest_min_s:
        return None
    lo, hi = r.kenburns_zoom
    totale = (lo, lo + (hi - lo) * schnitt / dauer_s)
    return [
        (0.0, schnitt, totale, 0.5),
        (schnitt, dauer_s - schnitt, tuple(r.erster_schnitt_zoom), 0.5),
    ]


def build_clips(timeline: Timeline, project: Project, style: Style) -> list[Clip]:
    """Je Segment ein Clip -- oder mehrere Einstellungen aus demselben Bild.

    Die Zoomrichtung steht in style.yaml. Herauszoomen wirkt wie ein
    Rueckzug aus dem Bild, deshalb faehrt standardmaessig jede Einstellung
    hinein und der Schnitt setzt sie zurueck.

    ``render.einstellungen_je_bild`` teilt ein Segment in mehrere Einstellungen
    auf: gleiches Bild, anderer Ausschnitt, harter Schnitt dazwischen. Sechs
    Sekunden auf einem Standbild sind fuer einen Short lang -- und ein
    zusaetzliches Bild kostet Minuten Rechenzeit, ein zweiter Ausschnitt
    nichts.
    """
    trans = style.render.transition_s
    je_bild = max(1, style.render.einstellungen_je_bild)
    clips: list[Clip] = []
    letzter = len(timeline.segments) - 1

    # Von oben nach unten und zurueck, damit zwei benachbarte Einstellungen
    # nie denselben Ausschnitt zeigen.
    fokusfolge = (0.30, 0.70)

    for n, seg in enumerate(timeline.segments):
        # Vor der Pointe ein harter Schnitt -- so steht es in der Konfiguration.
        naechster_ist_pointe = n < letzter and timeline.segments[n + 1].punchline
        hart = style.render.punchline_hard_cut and naechster_ist_pointe
        t_nach = 0.0 if (n == letzter or hart) else trans

        # Je Einstellung: (Beginn im Segment, Laenge, Zoomfahrt, Fokus).
        # None als Zoom heisst: render.kenburns_zoom.
        einstellungen = _erster_schnitt(seg.duration_s, style) if n == 0 else None
        if einstellungen is None:
            # Nur teilen, wenn die Teile nicht zu kurz zum Erkennen werden.
            teile = je_bild
            while teile > 1 and seg.duration_s / teile < style.render.mindestlaenge_einstellung_s:
                teile -= 1
            anteil = seg.duration_s / teile
            einstellungen = [
                (anteil * t, anteil, None,
                 fokusfolge[t % len(fokusfolge)] if teile > 1 else 0.5)
                for t in range(teile)
            ]
        teile = len(einstellungen)

        for t, (beginn, anteil, zoom, fokus) in enumerate(einstellungen):
            letzte_einstellung = t == teile - 1
            # Die Blende gehoert an die *Segment*grenze, also an das letzte
            # Teilstueck. Innerhalb des Segments wird hart geschnitten.
            t_dieser = t_nach if letzte_einstellung else 0.0
            laenge = anteil + t_dieser
            # Ohne eigenes Endcard-Standbild haengt der Abspann hier an: Das
            # letzte Bild laeuft weiter, waehrend der Satz gesprochen wird.
            if (
                not style.render.endcard_als_standbild
                and n == letzter
                and letzte_einstellung
            ):
                laenge += timeline.endcard_duration_s
            pfad = _render_clip(
                project.segment_image(seg.index),
                project.work_dir / f"clip_{seg.index:02d}_{t + 1}.mp4",
                laenge,
                style,
                zoom_in=(((n + t) % 2 == 0) if style.render.kenburns_wechselt else True),
                fokus=fokus,
                zoom=zoom,
            )
            clips.append(
                Clip(
                    path=pfad,
                    length_s=laenge,
                    start_s=seg.start_s + beginn,
                    transition_s=t_dieser,
                )
            )
        log.debug(
            "Clip gebaut",
            segment=seg.index,
            einstellungen=teile,
            laenge_s=round(seg.duration_s, 2),
            uebergang="hart" if t_nach == 0 else f"{t_nach:.2f}s",
        )
    return clips


def build_endcard_clip(project: Project, style: Style, timeline: Timeline) -> Clip | None:
    """Die Endcard als letzter Clip -- statisch, ohne Ken Burns."""
    if not style.render.endcard_als_standbild:
        # Der Abspann laeuft ueber dem letzten Bild -- build_clips haengt die
        # Zeit dort an. Ein eigenes Standbild waere doppelt.
        return None
    if style.render.endcard_duration_s <= 0:
        return None
    bild = style.asset_if_exists(style.branding.endcard_template)
    if bild is None:
        bild = _generate_endcard(project, style)

    out = project.work_dir / "clip_endcard.mp4"
    fps = style.render.fps
    # Aus der Timeline, nicht aus style.yaml: Steht ein gesprochener Satz auf
    # der Endcard, hat Stufe 4 sie nach dessen gemessener Laenge verlaengert.
    # Der Wert aus style.yaml waere dann zu kurz und schnitte ihn ab.
    dauer = timeline.endcard_duration_s or style.render.endcard_duration_s
    run(
        [
            "ffmpeg",
            "-y",
            "-loop",
            "1",
            "-framerate",
            str(fps),
            "-t",
            f"{dauer:.4f}",
            "-i",
            str(bild),
            "-vf",
            (
                f"scale={style.visual.width}:{style.visual.height}"
                f":force_original_aspect_ratio=increase,"
                f"crop={style.visual.width}:{style.visual.height},setsar=1,format=yuv420p"
            ),
            "-frames:v",
            str(max(int(round(dauer * fps)), 2)),
            "-c:v",
            "libx264",
            "-crf",
            "14",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            str(out),
        ],
        what="Endcard-Clip",
    )
    letztes_ende = timeline.segments[-1].end_s
    return Clip(path=out, length_s=dauer, start_s=letztes_ende, transition_s=0.0)


def _generate_endcard(project: Project, style: Style) -> Path:
    """Notbehelf, solange keine gestaltete Endcard hinterlegt ist."""
    from PIL import Image, ImageDraw

    from ..render_text import load_font

    log.warning(
        "Keine Endcard hinterlegt -- schlichte Fassung aus style.yaml erzeugt",
        erwartet=style.branding.endcard_template,
    )
    w, h = style.visual.width, style.visual.height
    x0, y0, x1, y1 = style.safe_zones.box_px(w, h)

    img = Image.new("RGB", (w, h), style.typography.rgb("outline"))
    draw = ImageDraw.Draw(img)
    gross = load_font(style, round(style.typography.size_px * 1.3))
    klein = load_font(style, round(style.typography.size_px * 0.6))

    # Der Hinweis haengt an der Unterkante dessen, was ueber ihm steht --
    # nicht an einem festen Abstand zur Mitte. Ein Logo ist mehrere hundert
    # Pixel hoch, und der Hinweis lief quer durch das Handy.
    logo = style.asset_if_exists(style.branding.logo)
    if logo is not None:
        # Mit Logo braucht es den Kanalnamen nicht doppelt -- er steht darin.
        marke = Image.open(logo).convert("RGBA")
        breite = round(w * 0.55)
        hoehe = round(marke.height * breite / marke.width)
        marke = marke.resize((breite, hoehe), Image.LANCZOS)
        oben = (y0 + y1) // 2 - hoehe // 2 - 40
        img.paste(marke, ((w - breite) // 2, oben), marke)
        unterkante = oben + hoehe
    else:
        name = style.channel.name or "Gute Nachrichten"
        box = draw.textbbox((0, 0), name, font=gross)
        oben = (y0 + y1) // 2 - 60
        draw.text(
            ((w - (box[2] - box[0])) // 2, oben),
            name,
            font=gross,
            fill=style.typography.rgb("overlay"),
        )
        unterkante = oben + (box[3] - box[1])

    hinweis = "Quelle in der Beschreibung"
    box = draw.textbbox((0, 0), hinweis, font=klein)
    draw.text(
        ((w - (box[2] - box[0])) // 2, unterkante + 48),
        hinweis,
        font=klein,
        fill=style.typography.rgb("overlay"),
    )

    out = project.work_dir / "endcard_generiert.png"
    img.save(out)
    return out


# ---------------------------------------------------------------------------
# Durchlauf 2 -- verketten, beschriften, vertonen
# ---------------------------------------------------------------------------


def uebergangszeiten(clips: list[Clip]) -> list[tuple[float, float]]:
    """Je Bildwechsel (Beginn, Dauer). Dauer 0 heisst: harter Schnitt.

    Dieselbe Rechnung wie in der Filterkette -- ein Uebergang verkuerzt die
    Gesamtlaenge um seine Dauer, der Zeitpunkt des naechsten Wechsels
    verschiebt sich also mit.
    """
    if not clips:
        return []
    zeiten: list[tuple[float, float]] = []
    acc = clips[0].length_s
    for n in range(1, len(clips)):
        vorher = clips[n - 1]
        if vorher.transition_s > 0:
            offset = acc - vorher.transition_s
            zeiten.append((offset, vorher.transition_s))
            acc = offset + clips[n].length_s
        else:
            zeiten.append((acc, 0.0))
            acc += clips[n].length_s
    return zeiten


def wischzeiten(clips: list[Clip]) -> list[float]:
    """Nur die Stellen, an denen wirklich gewischt wird.

    Harte Schnitte bekommen kein Geraeusch. Zwei Sorten gibt es davon, und
    bei beiden waere es falsch:

    - Zwischen zwei Einstellungen desselben Bildes (render.einstellungen_je_bild).
      Dort wischt nichts, der Zoom laeuft weiter -- gemeldet als 'bei Sekunde 22
      ein Zoom in ein Bild, wo auch ein Wischgeraeusch ist. Das ist falsch.'
    - Vor der Pointe (render.punchline_hard_cut). Der Schnitt ist dort die
      Betonung; ein Geraeusch davor nimmt ihm die Haerte.
    """
    return [zeit for zeit, dauer in uebergangszeiten(clips) if dauer > 0]


def _chain_video(clips: list[Clip], style: Style) -> tuple[list[str], str]:
    """Filterteile fuer die Verkettung. Gibt (Filterzeilen, Ausgangslabel) zurueck."""
    teile: list[str] = []

    # Jede Eingabe auf dieselbe Zeitbasis bringen, bevor gekettet wird.
    # Sonst bricht xfade ab, sobald davor ein concat stand: Der liefert
    # 1/1000000, der rohe Eingang 1/15360, und xfade verlangt Gleichheit.
    # Gemessen an genau diesem Fehler -- "First input link main timebase
    # do not match the corresponding second input link xfade timebase".
    for n in range(len(clips)):
        teile.append(f"[{n}:v]settb=AVTB,setpts=PTS-STARTPTS[c{n}]")

    aktuell = "[c0]"
    acc = clips[0].length_s

    for n in range(1, len(clips)):
        vorher = clips[n - 1]
        label = f"[v{n}]"
        if vorher.transition_s > 0:
            # Die Blende beginnt an der Segmentgrenze.
            offset = acc - vorher.transition_s
            teile.append(
                f"{aktuell}[c{n}]xfade=transition={style.render.xfade_name}"
                f":duration={vorher.transition_s:.4f}:offset={offset:.4f}{label}"
            )
            acc = offset + clips[n].length_s
        else:
            teile.append(f"{aktuell}[c{n}]concat=n=2:v=1:a=0{label}")
            acc += clips[n].length_s
        aktuell = label
    return teile, aktuell


def untertitel_spur(
    cues: list[Cue], cue_paths: list[Path], work_dir: Path, total_s: float, fps: int = 30
) -> Path | None:
    """Alle Untertitelebenen als *eine* Spur beschreiben. Gibt die Liste zurueck.

    Vorher war jede Einblendung eine eigene ffmpeg-Eingabe, die ueber die
    volle Videolaenge mitlief -- bei wortweiser Hervorhebung 66 bildschirm-
    grosse Ebenen fuer je ein paar Zehntelsekunden Sichtbarkeit. Gemessen
    brauchte ein Montagelauf damit 3,8 GB, und auf 16 GB kippt der Rechner
    dabei in den Swap: Die Rechenleistung fiel innerhalb weniger Laeufe von
    1,8 auf 0,58 Bilder je Sekunde.

    Die Einblendungen folgen aufeinander, ueberlappen also nicht. Damit lassen
    sie sich aneinanderhaengen: je Einblendung ihr Bild, dazwischen eine
    durchsichtige Tafel. Der concat-Demuxer liest das als einen Strom, es
    liegt immer nur ein Bild im Speicher.

    Gibt None zurueck, wenn sich zwei Einblendungen doch ueberlappen -- dann
    bleibt es beim alten Weg, der das korrekt uebereinanderlegt.
    """
    if not cues:
        return None

    leer = work_dir / "untertitel_leer.png"
    if not leer.exists():
        from PIL import Image

        breite, hoehe = Image.open(cue_paths[0]).size
        Image.new("RGBA", (breite, hoehe), (0, 0, 0, 0)).save(leer)

    # Auf das Bildraster runden. Der alte Weg entschied je Bild, ob eine Ebene
    # sichtbar ist ('enable'), und traf damit von selbst ganze Bilder. Ohne
    # diese Rundung lagen vier von 60 verglichenen Bildern um genau eines
    # daneben -- jeweils an einem Wortwechsel.
    def raster(sekunden: float) -> int:
        return round(sekunden * fps)

    zeilen: list[tuple[Path, float]] = []
    cursor = 0  # in Bildern
    for cue, pfad in zip(cues, cue_paths, strict=True):
        beginn, ende = raster(cue.start_s), raster(cue.end_s)
        if beginn < cursor:
            log.debug(
                "Einblendungen ueberlappen -- einzelne Ebenen statt einer Spur",
                bei_s=round(cue.start_s, 3),
            )
            return None
        if beginn > cursor:
            zeilen.append((leer, (beginn - cursor) / fps))
        zeilen.append((pfad, max(ende - beginn, 1) / fps))
        cursor = max(ende, beginn + 1)
    schluss = raster(total_s)
    if schluss > cursor:
        zeilen.append((leer, (schluss - cursor) / fps))

    liste = work_dir / "untertitel_spur.txt"
    text = ["# Eine Zeile je Einblendung, dazwischen durchsichtig."]
    for pfad, dauer in zeilen:
        text.append(f"file '{pfad.resolve()}'")
        # Sechs Nachkommastellen, nicht vier: Ein Bild bei 30 fps sind
        # 0,033333 s. Auf vier gerundet fehlen je Eintrag 33 Mikrosekunden,
        # und der concat-Demuxer addiert diese Dauern auf.
        text.append(f"duration {dauer:.6f}")
    # Der concat-Demuxer schneidet den letzten Eintrag sonst auf ein Bild.
    text.append(f"file '{zeilen[-1][0].resolve()}'")
    liste.write_text("\n".join(text) + "\n", encoding="utf-8")
    return liste


def _overlay_subtitles(
    start_label: str, cue_paths: list[Path], cues: list[Cue], first_input: int
) -> tuple[list[str], str]:
    """Jede Untertitel-Ebene zu ihrer Zeit einkopieren."""
    teile: list[str] = []
    aktuell = start_label
    for n, (cue, _) in enumerate(zip(cues, cue_paths, strict=True)):
        eingang = first_input + n
        label = f"[s{n}]"
        teile.append(
            f"{aktuell}[{eingang}:v]overlay=0:0"
            f":enable='between(t,{cue.start_s:.4f},{cue.end_s:.4f})'{label}"
        )
        aktuell = label
    return teile, aktuell


def _music_gain_db(style: Style, music: Path) -> float:
    """Der Pegelabstand, den ``music_gain_db`` tatsaechlich meint.

    Der Wert soll bedeuten: die Musik liegt so viele dB unter der Stimme.
    Als absoluter Gain haengt er am Ausgangspegel der Datei -- ein leises
    Musikstueck verschwindet dann, ein lautes uebertoent alles. Deshalb wird
    das Bett einmal gemessen und auf ``target_lufs + music_gain_db`` gebracht.
    """
    ziel = style.audio.target_lufs + style.audio.music_gain_db
    gemessen = measure_loudness(music).get("input_i")
    try:
        ist = float(gemessen)
    except (TypeError, ValueError):
        log.warning(
            "Lautheit des Musikbetts nicht messbar -- music_gain_db wirkt als roher Gain",
            datei=music.name,
        )
        return style.audio.music_gain_db

    gain = ziel - ist
    log.debug(
        "Musikbett eingepegelt",
        gemessen_lufs=round(ist, 1),
        ziel_lufs=round(ziel, 1),
        gain_db=round(gain, 1),
    )
    return gain


def _audio_graph(
    timeline: Timeline,
    style: Style,
    *,
    voice_input: int,
    music_input: int | None,
    music_gain_db: float = 0.0,
    sting_input: int | None,
    endcard_voice_input: int | None = None,
    wisch_inputs: list[int] | None = None,
    wisch_zeiten: list[float] | None = None,
    total_s: float,
) -> tuple[list[str], str]:
    """Sprecherspur, Endcard-Satz, Wischgeraeusche, Musikbett, Ducking, Mischung."""
    teile: list[str] = []
    audio = style.audio
    endcard_start = timeline.segments[-1].end_s

    # Die Sprecherspur auf die volle Videolaenge verlaengern.
    teile.append(
        f"[{voice_input}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"apad,atrim=0:{total_s:.4f},asetpts=N/SR/TB[voice0]"
    )
    stimme = "[voice0]"

    # Der feste Satz auf der Endcard. Er wird *vor* dem Ducking eingemischt,
    # damit er die Musik genauso absenkt wie die Sprecherspur -- sonst laege
    # die Musik am Schluss ploetzlich gleich laut ueber ihm.
    # normalize=0, weil amix sonst beide Quellen halbiert und die Stimme im
    # ganzen Video 6 dB leiser waere.
    if endcard_voice_input is not None:
        beginn_ms = round((endcard_start + audio.endcard_stimme_versatz_s) * 1000)
        teile.append(
            f"[{endcard_voice_input}:a]"
            "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"volume={audio.endcard_stimme_gain_db}dB,"
            f"adelay={beginn_ms}|{beginn_ms},"
            f"apad,atrim=0:{total_s:.4f},asetpts=N/SR/TB[endcardvoice]"
        )
        teile.append(
            f"{stimme}[endcardvoice]amix=inputs=2:duration=first:normalize=0[voice]"
        )
        stimme = "[voice]"

    # Die Wischgeraeusche. Sie laufen am Ducking vorbei: 0,2 Sekunden
    # Rauschen sollen die Musik nicht absenken, sie gehoeren zum Schnitt.
    wisch_label = _wischspur(teile, audio, wisch_inputs or [], wisch_zeiten or [], total_s)

    if music_input is None:
        if wisch_label is None:
            return teile, stimme
        teile.append(
            f"{stimme}{wisch_label}amix=inputs=2:duration=first:normalize=0[aout_nomusic]"
        )
        return teile, "[aout_nomusic]"

    punch = timeline.punchline_start_s

    musik_filter = [
        "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo",
        # Endlos wiederholen, bevor zugeschnitten wird. Ein Musikstueck, das
        # kuerzer ist als das Video, ergaebe sonst Stille bis zum Schluss --
        # und ein Kanalthema mit Wiedererkennungswert ist selten 32 Sekunden
        # lang. 'size' ist die Zahl der Samples, die dafuer gepuffert werden.
        "aloop=loop=-1:size=2147483647",
        f"atrim=0:{total_s:.4f}",
        "asetpts=N/SR/TB",
    ]

    # Tiefenschnitt am Musikbett. Unter der Sprechstimme hat Bass nichts zu
    # suchen: Das erste Bett trug seine gesamte Energie unter 300 Hz und lag
    # im fertigen Video genauso laut wie die Mitten -- hoerbar als Brummen
    # unter der Stimme. Ducking hilft dagegen nicht, es senkt alle Baender
    # gleichmaessig. Ein Hochpass nimmt genau das Band weg, in dem Musik
    # ohnehin nichts beitraegt, was ein Telefonlautsprecher wiedergibt.
    if audio.music_highpass_hz > 0:
        musik_filter.append(f"highpass=f={audio.music_highpass_hz}")

    musik_filter.append(f"volume={music_gain_db:.2f}dB")

    # Pointen-Regel: die Musik setzt mit dem Schnitt aus und kommt zur Endcard
    # zurueck. Kurze Rampen, damit es nicht knackt.
    if audio.music_stops_at_punchline and punch is not None:
        rampe = 0.12
        musik_filter.append(
            "volume=enable='between(t,{a},{b})':volume='if(lt(t,{a}+{r}),1-(t-{a})/{r},"
            "if(gt(t,{b}-{r}),(t-({b}-{r}))/{r},0))':eval=frame".format(
                a=f"{punch:.4f}", b=f"{endcard_start:.4f}", r=rampe
            )
        )

    teile.append(f"[{music_input}:a]" + ",".join(musik_filter) + "[music_raw]")

    if audio.ducking:
        # Sidechain: die Stimme steuert den Pegel der Musik.
        teile.append(f"{stimme}asplit=2[voice_out][voice_sc]")
        teile.append(
            "[music_raw][voice_sc]sidechaincompress="
            "threshold=0.05:ratio=8:attack=15:release=350:makeup=1[music]"
        )
        stimme = "[voice_out]"
    else:
        teile.append("[music_raw]anull[music]")

    quellen = [stimme, "[music]"]
    if wisch_label is not None:
        quellen.append(wisch_label)
    if sting_input is not None:
        teile.append(
            f"[{sting_input}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"volume={audio.intro_sting_gain_db}dB,adelay=0|0[sting]"
        )
        quellen.append("[sting]")

    teile.append(
        "".join(quellen) + f"amix=inputs={len(quellen)}:duration=first:dropout_transition=0,"
        f"loudnorm=I={audio.target_lufs}:TP=-1.5:LRA=11,"
        "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[aout]"
    )
    return teile, "[aout]"


def _wischspur(
    teile: list[str],
    audio,
    eingaben: list[int],
    zeiten: list[float],
    total_s: float,
) -> str | None:
    """Das Wischgeraeusch auf jeden Bildwechsel legen. Gibt sein Label zurueck.

    Je Bildwechsel eine eigene Eingabe. Mit ``asplit`` aus einer Eingabe
    verklemmte sich der Graph -- siehe die Begruendung in ``compose``.
    """
    if not eingaben or not zeiten:
        return None

    gelegt = []
    for i, (eingabe, zeit) in enumerate(zip(eingaben, zeiten, strict=True)):
        ms = max(round(zeit * 1000), 0)
        teile.append(
            f"[{eingabe}:a]aformat=sample_fmts=fltp:sample_rates=48000:"
            f"channel_layouts=stereo,volume={audio.wisch_gain_db}dB,"
            f"adelay={ms}|{ms}[wischzeit_{i}]"
        )
        gelegt.append(f"[wischzeit_{i}]")

    if len(gelegt) == 1:
        teile.append(f"{gelegt[0]}apad,atrim=0:{total_s:.4f},asetpts=N/SR/TB[wischspur]")
    else:
        teile.append(
            "".join(gelegt) + f"amix=inputs={len(gelegt)}:duration=longest:normalize=0,"
            f"apad,atrim=0:{total_s:.4f},asetpts=N/SR/TB[wischspur]"
        )
    return "[wischspur]"


def abspann_dauer(timeline: Timeline, style: Style) -> float:
    """Wie lange das Logo am Schluss steht -- 0 heisst: gar nicht.

    Bewusst an style.render und nicht allein an der Timeline: Ohne Abspann
    traegt die Timeline nur noch den Ausklang von einer Viertelsekunde. Das
    Logo darin einzublenden hiesse, es aufblitzen zu lassen.

    Beim Standbild traegt die Endcard selbst das Logo, hier also auch 0.
    """
    if style.render.endcard_als_standbild:
        return 0.0
    if style.render.endcard_duration_s <= 0:
        return 0.0
    return timeline.endcard_duration_s


def erstbild_dauer(timeline: Timeline, style: Style) -> float:
    """Wie lange der Satz im ersten Bild steht -- 0 heisst: gar nicht.

    Hoechstens bis zum ersten Bildwechsel. Liefe er ins zweite Bild, stuende
    er ueber einem Motiv, zu dem er nicht gehoert.
    """
    wunsch = style.branding.erstbild_text_s
    if wunsch <= 0 or not timeline.segments:
        return 0.0
    return min(wunsch, timeline.segments[0].end_s)


def render_erstbild_ebene(
    text: str, style: Style, ziel: Path, *, groesse: float | None = None,
    hoehe: float | None = None,
) -> Path:
    """Der Satz vom Vorschaubild als durchsichtige Ebene in Videogroesse.

    Dieselbe Zeichnung wie auf dem Vorschaubild -- Schrift, Kasten, Position
    --, damit Feed-Vorschau und erste Sekunde gleich aussehen. Das erste Bild
    ist auch das, was im Feed steht, bevor das Video anlaeuft.
    """
    from PIL import Image

    from .images import text_aufsetzen

    ebene = Image.new("RGBA", (style.visual.width, style.visual.height), (0, 0, 0, 0))
    text_aufsetzen(ebene, text, style, groesse=groesse, hoehe=hoehe).save(ziel)
    return ziel


def compose(
    timeline: Timeline,
    clips: list[Clip],
    cues: list[Cue],
    cue_paths: list[Path],
    project: Project,
    style: Style,
    *,
    out_path: Path,
    debug_overlay: bool = False,
    erstbild_text: str = "",
    tafeln: list[tuple] | None = None,
    bild_ebenen: list[tuple[float, float, Path]] | None = None,
) -> Path:
    """Der zweite Durchlauf: alles in einem ffmpeg-Aufruf.

    ``tafeln`` sind weitere Saetze wie der im ersten Bild, je (Beginn, Dauer,
    Text) oder (Beginn, Dauer, Text, Groesse, Hoehe) -- der Wochenrueckblick
    setzt damit "Platz n" auf jede Platzkarte. ``bild_ebenen`` sind fertige
    PNG in Videogroesse, je (Beginn, Ende, Datei) -- die Rangliste.
    """
    total_s = sum(c.length_s for c in clips) - sum(c.transition_s for c in clips[:-1])

    args: list[str] = ["ffmpeg", "-y"]
    for clip in clips:
        args += ["-i", str(clip.path)]

    # Untertitel: eine Spur, wenn die Einblendungen aufeinanderfolgen --
    # sonst je eine Ebene wie frueher.
    erste_untertitel_eingabe = len(clips)
    spur = (
        untertitel_spur(cues, cue_paths, project.work_dir, total_s, style.render.fps)
        if cue_paths
        else None
    )
    if spur is not None:
        args += ["-f", "concat", "-safe", "0", "-i", str(spur)]
        naechste = erste_untertitel_eingabe + 1
    else:
        for p in cue_paths:
            args += ["-loop", "1", "-t", f"{total_s:.4f}", "-i", str(p)]
        naechste = erste_untertitel_eingabe + len(cue_paths)

    debug_eingabe = None
    if debug_overlay:
        overlay_png = render_safe_zone_overlay(style, project.work_dir / "safe_zones.png")
        args += ["-loop", "1", "-t", f"{total_s:.4f}", "-i", str(overlay_png)]
        debug_eingabe = naechste
        naechste += 1

    # Das Logo als eigene Eingabe. Es laeuft nur die ersten Sekunden mit und
    # blendet aus -- eine eigene Logotafel davor wuerde die erste Sekunde
    # kosten, und die entscheidet bei einem Short ueber alles Weitere.
    logo_eingabe = None
    if style.branding.logo_intro_s > 0:
        logo_png = render_logo_ebene(style, project.work_dir / "logo_ebene.png")
        if logo_png is not None:
            # Ohne Abspann wird das Logo nach dem Intro nicht mehr gebraucht.
            logo_bis = (
                total_s
                if abspann_dauer(timeline, style) > 0
                else min(style.branding.logo_intro_s, total_s)
            )
            args += ["-loop", "1", "-t", f"{logo_bis:.4f}", "-i", str(logo_png)]
            logo_eingabe = naechste
            naechste += 1

    # Der Satz vom Vorschaubild, gross im ersten Bild. Gemessen: 74 Prozent
    # wischten weg, wer blieb, sah 91 Prozent des Videos. Entschieden wird
    # also in der ersten Sekunde -- und dort stand bisher nur ein Bild.
    erstbild_eingabe = None
    erstbild_s = erstbild_dauer(timeline, style) if erstbild_text.strip() else 0.0
    if erstbild_s > 0:
        erstbild_png = render_erstbild_ebene(
            erstbild_text, style, project.work_dir / "erstbild_text.png"
        )
        # Nur bis zum Ausblenden, nicht ueber die volle Laufzeit: Danach
        # uebernimmt eof_action=pass im Filter.
        args += ["-loop", "1", "-t", f"{erstbild_s:.4f}", "-i", str(erstbild_png)]
        erstbild_eingabe = naechste
        naechste += 1

    tafel_eingaben: list[tuple[int, float, float]] = []
    for n, tafel in enumerate(tafeln or [], start=1):
        beginn, dauer, text, *rest = tafel
        groesse, hoehe = (list(rest) + [None, None])[:2]
        if dauer <= 0 or not text.strip():
            continue
        png = render_erstbild_ebene(
            text, style, project.work_dir / f"tafel_{n:02d}.png", groesse=groesse, hoehe=hoehe
        )
        # Ueber die volle Laufzeit, damit die Zeit der Ebene der des Videos
        # entspricht; sichtbar ist sie nur zwischen Beginn und Ende.
        args += ["-loop", "1", "-t", f"{total_s:.4f}", "-i", str(png)]
        tafel_eingaben.append((naechste, beginn, dauer))
        naechste += 1

    ebenen_eingaben: list[tuple[int, float, float]] = []
    for beginn, ende, png in bild_ebenen or []:
        args += ["-loop", "1", "-t", f"{total_s:.4f}", "-i", str(png)]
        ebenen_eingaben.append((naechste, beginn, ende))
        naechste += 1

    args += ["-i", str(project.voiceover)]
    voice_eingabe = naechste
    naechste += 1

    musik = style.asset_if_exists(style.audio.music_bed)
    musik_eingabe = None
    if musik is not None:
        args += ["-stream_loop", "-1", "-i", str(musik)]
        musik_eingabe = naechste
        naechste += 1
    else:
        log.warning(
            "Kein Musikbett hinterlegt -- Video ohne Musik",
            erwartet=style.audio.music_bed,
        )

    sting = style.asset_if_exists(style.branding.intro_sting)
    sting_eingabe = None
    if sting is not None:
        args += ["-i", str(sting)]
        sting_eingabe = naechste
        naechste += 1

    # Das Wischgeraeusch, je Bildwechsel als eigene Eingabe.
    #
    # Frueher stand hier eine Eingabe, im Graphen mit asplit vervielfacht.
    # Das verklemmte die Montage: asplit gibt ein Paket erst frei, wenn alle
    # Zweige es abgeholt haben, und die unterschiedlich weit verzoegerten
    # Zweige warteten gegenseitig aufeinander. Gemessen blieb ffmpeg bei
    # 23,4 von 31,6 Sekunden stehen und rechnete endlos weiter; ohne den Ton
    # lief dieselbe Montage in 16 Sekunden durch.
    #
    # Dieselbe Datei mehrfach zu oeffnen kostet nichts -- sie ist 21 KB
    # gross --, und jede Eingabe hat ihren eigenen Dekoder.
    wisch = style.asset_if_exists(style.audio.wisch_sound)
    wisch_eingaben: list[int] = []
    if wisch is not None:
        for _ in wischzeiten(clips):
            args += ["-i", str(wisch)]
            wisch_eingaben.append(naechste)
            naechste += 1
    elif style.audio.wisch_sound:
        log.warning(
            "Wischgeraeusch hinterlegt, aber die Datei fehlt -- Schnitte bleiben stumm",
            erwartet=style.audio.wisch_sound,
        )

    endcard_stimme = style.asset_if_exists(style.branding.endcard_stimme)
    endcard_stimme_eingabe = None
    if endcard_stimme is not None:
        args += ["-i", str(endcard_stimme)]
        endcard_stimme_eingabe = naechste
        naechste += 1
    elif style.branding.endcard_stimme:
        log.warning(
            "Endcard-Satz hinterlegt, aber die Datei fehlt -- Endcard bleibt stumm",
            erwartet=style.branding.endcard_stimme,
        )

    filter_teile, video_label = _chain_video(clips, style)

    if spur is not None:
        filter_teile.append(
            f"[{erste_untertitel_eingabe}:v]settb=AVTB,fps={style.render.fps},"
            f"format=rgba,setpts=PTS-STARTPTS[untertitel]"
        )
        filter_teile.append(
            f"{video_label}[untertitel]overlay=0:0:eof_action=pass[vsub]"
        )
        video_label = "[vsub]"
    else:
        untertitel_teile, video_label = _overlay_subtitles(
            video_label, cue_paths, cues, erste_untertitel_eingabe
        )
        filter_teile += untertitel_teile

    if logo_eingabe is not None:
        # Volle Deckkraft, dann eine halbe Sekunde Ausblende. Ohne sie springt
        # das Logo weg und zieht den Blick genau dann auf sich, wenn er beim
        # Text sein soll.
        ende = style.branding.logo_intro_s
        start = style.branding.logo_start_s
        blende = min(0.5, (ende - start) / 2)
        # Mit spaeterem Start blendet das Logo ein, statt aufzuspringen.
        einblende = (
            f"fade=t=in:st={start:.3f}:d={min(0.4, (ende - start) / 2):.3f}:alpha=1,"
            if start > 0
            else ""
        )
        # Ohne eigenes Endcard-Standbild traegt das letzte Bild die Marke --
        # sonst liefe der Abspann ganz ohne Logo. Dafuer wird die Ebene
        # geteilt: einmal fuer den Anfang, einmal fuer den Schluss.
        abspann = abspann_dauer(timeline, style)
        quelle = f"[{logo_eingabe}:v]format=rgba"
        if abspann > 0:
            filter_teile.append(f"{quelle},split=2[logo_roh][logo_ende_roh]")
            filter_teile.append(
                f"[logo_roh]{einblende}"
                f"fade=t=out:st={ende - blende:.3f}:d={blende:.3f}:alpha=1[logo]"
            )
            beginn = max(total_s - abspann, 0.0)
            filter_teile.append(
                f"[logo_ende_roh]fade=t=in:st=0:d={min(0.4, abspann / 2):.3f}:alpha=1[logo_ende]"
            )
        else:
            filter_teile.append(
                f"{quelle},{einblende}"
                f"fade=t=out:st={ende - blende:.3f}:d={blende:.3f}:alpha=1[logo]"
            )
        filter_teile.append(
            f"{video_label}[logo]overlay=0:0:eof_action=pass"
            f":enable='between(t,{start:.3f},{ende:.3f})'[vlogo]"
        )
        video_label = "[vlogo]"
        if abspann > 0:
            filter_teile.append(
                f"{video_label}[logo_ende]overlay=0:0"
                f":enable='gte(t,{beginn:.3f})'[vlogo_ende]"
            )
            video_label = "[vlogo_ende]"

    if erstbild_eingabe is not None:
        # Keine Einblende: Der Satz muss im allerersten Bild stehen. Nur das
        # Ausblenden ist weich, damit er nicht mitten im Satz wegspringt.
        blende = min(0.3, erstbild_s / 2)
        filter_teile.append(
            f"[{erstbild_eingabe}:v]format=rgba,"
            f"fade=t=out:st={erstbild_s - blende:.3f}:d={blende:.3f}:alpha=1[erstbild]"
        )
        filter_teile.append(
            f"{video_label}[erstbild]overlay=0:0:eof_action=pass"
            f":enable='lt(t,{erstbild_s:.3f})'[verstbild]"
        )
        video_label = "[verstbild]"

    for n, (eingabe, beginn, dauer) in enumerate(tafel_eingaben, start=1):
        ende = beginn + dauer
        blende = min(0.3, dauer / 2)
        filter_teile.append(
            f"[{eingabe}:v]format=rgba,"
            f"fade=t=in:st={beginn:.3f}:d={blende:.3f}:alpha=1,"
            f"fade=t=out:st={ende - blende:.3f}:d={blende:.3f}:alpha=1[tafel{n}]"
        )
        filter_teile.append(
            f"{video_label}[tafel{n}]overlay=0:0"
            f":enable='between(t,{beginn:.3f},{ende:.3f})'[vtafel{n}]"
        )
        video_label = f"[vtafel{n}]"

    for n, (eingabe, beginn, ende) in enumerate(ebenen_eingaben, start=1):
        # Hart umschalten: Von Stand zu Stand kommt nur eine Zeile dazu.
        filter_teile.append(
            f"{video_label}[{eingabe}:v]overlay=0:0"
            f":enable='between(t,{beginn:.3f},{ende:.3f})'[vebene{n}]"
        )
        video_label = f"[vebene{n}]"

    if debug_eingabe is not None:
        filter_teile.append(f"{video_label}[{debug_eingabe}:v]overlay=0:0[vdbg]")
        video_label = "[vdbg]"

    audio_teile, audio_label = _audio_graph(
        timeline,
        style,
        voice_input=voice_eingabe,
        music_input=musik_eingabe,
        music_gain_db=_music_gain_db(style, musik) if musik is not None else 0.0,
        sting_input=sting_eingabe,
        endcard_voice_input=endcard_stimme_eingabe,
        wisch_inputs=wisch_eingaben,
        wisch_zeiten=wischzeiten(clips),
        total_s=total_s,
    )
    filter_teile += audio_teile

    args += [
        "-filter_complex",
        ";".join(filter_teile),
        "-map",
        video_label,
        "-map",
        audio_label,
        "-t",
        f"{total_s:.4f}",
        "-c:v",
        style.render.codec,
        "-crf",
        str(style.render.crf),
        "-preset",
        style.render.preset,
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(style.render.fps),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(out_path),
    ]

    log.info("Montage laeuft", laenge_s=round(total_s, 2), eingaben=naechste)
    run(args, what="Montage", timeout=1800)
    return out_path


# ---------------------------------------------------------------------------
# Stufe
# ---------------------------------------------------------------------------


def run_stage(
    timeline: Timeline,
    project: Project,
    style: Style,
    *,
    debug_overlay: bool | None = None,
    out_path: Path | None = None,
) -> Path:
    """Stufe 6 vollstaendig."""
    require("ffmpeg", "ffprobe")

    if debug_overlay is None:
        debug_overlay = style.safe_zones.debug_overlay

    # Timelines aus der Zeit vor dem gesprochenen Endcard-Satz tragen die alte,
    # zu kurze Endcard-Dauer. Stufe 4 laeuft bei einem Neubau nicht noch
    # einmal -- die Sprecherspur liegt ja vor -- also waere der Satz
    # abgeschnitten, ohne dass jemand saehe, woran es liegt. Der Wert kommt
    # auch hier aus einer ffprobe-Messung, nicht aus einer Schaetzung.
    from .voice import endcard_dauer

    noetig = endcard_dauer(style)
    if noetig > timeline.endcard_duration_s:
        log.info(
            "Endcard nachtraeglich verlaengert",
            vorher_s=round(timeline.endcard_duration_s, 2),
            nachher_s=round(noetig, 2),
        )
        timeline = timeline.model_copy(update={"endcard_duration_s": noetig})
        project.write_timeline(timeline)

    log.info(
        "Stufe 6: Montage",
        untertitel_weg="libass" if has_filter("subtitles") else "PNG-Ebenen",
        debug_overlay=debug_overlay,
    )

    measure, limit = pixel_measure(style)
    # Ohne Untertitel, was schon als Tafel im Bild steht ("Platz 3").
    stumm = rueckblick.ohne_untertitel(project, style)
    untertitel_timeline = (
        timeline.model_copy(
            update={"segments": [s for s in timeline.segments if s.index not in stumm]}
        )
        if stumm
        else timeline
    )
    cues = build_cues(untertitel_timeline, style, measure, limit)
    # SRT und ASS bekommen die groben Einblendungen: 66 Eintraege je Video
    # waeren in einem Uploadfeld unsinnig. Nur die eingebrannte Ebene wird
    # wortweise -- und deren Zeiten sind geschaetzt, nicht gemessen.
    write_srt(cues, project.srt)
    write_ass(cues, project.ass, style)

    ebenen = wort_cues(cues) if style.typography.wort_hervorhebung else cues
    if style.typography.wort_hervorhebung:
        log.info(
            "Untertitel wortweise",
            einblendungen=len(cues),
            ebenen=len(ebenen),
            hinweis="Wortzeiten geschaetzt, nicht gemessen",
        )
    cue_paths = render_all_cues(ebenen, style, project.work_dir)

    clips = build_clips(timeline, project, style)
    endcard = build_endcard_clip(project, style, timeline)
    if endcard is not None:
        clips.append(endcard)

    ziel = out_path or project.mp4
    compose(
        timeline,
        clips,
        # Die Ebenen, nicht die groben Cues: _overlay_subtitles zippt beide
        # mit strict=True, und bei Wort-Hervorhebung sind es verschieden viele.
        ebenen,
        cue_paths,
        project,
        style,
        out_path=ziel,
        debug_overlay=debug_overlay,
        erstbild_text=_erstbild_satz(project),
        tafeln=rueckblick.tafeln(project, timeline, style),
        bild_ebenen=rueckblick.ranglisten_ebenen(project, timeline, style),
    )

    dauer = probe_duration(ziel)
    erwartet = timeline.video_duration_s
    if abs(dauer - erwartet) > 0.5:
        log.warning(
            "Laenge weicht von der Timeline ab",
            gemessen_s=round(dauer, 2),
            erwartet_s=round(erwartet, 2),
        )
    log.info("Stufe 6 fertig", datei=ziel.name, sekunden=round(dauer, 2))
    return ziel


def _erstbild_satz(project: Project) -> str:
    """Der Satz fuers erste Bild: derselbe wie auf dem Vorschaubild.

    Ohne eigenen Satz der Titel -- so haelt es das Vorschaubild auch. Fehlt
    das Skript, bleibt das erste Bild ohne Text, statt die Montage scheitern
    zu lassen.
    """
    try:
        skript = project.read_script()
    except (FileNotFoundError, ValueError):
        return ""
    return skript.thumbnail_text or skript.title


def preview(timeline: Timeline, project: Project, style: Style, *, seconds: float = 1.0) -> Path:
    """Nur die erste Sekunde jedes Segments, mit Debug-Overlay.

    Zum Pruefen der Sicherheitszonen, ohne dreissig Sekunden zu rendern.
    """
    require("ffmpeg", "ffprobe")
    log.info("Vorschau", pro_segment_s=seconds)

    measure, limit = pixel_measure(style)
    cues = build_cues(timeline, style, measure, limit)
    teile: list[Path] = []

    for n, seg in enumerate(timeline.segments):
        # Der Untertitel, der zu Beginn des Segments steht.
        cue = next((c for c in cues if c.segment_index == seg.index), None)
        clip = _render_clip(
            project.segment_image(seg.index),
            project.work_dir / f"preview_{seg.index:02d}.mp4",
            seconds,
            style,
            zoom_in=(n % 2 == 0),
        )

        args = ["ffmpeg", "-y", "-i", str(clip)]
        filter_teile = []
        label = "[0:v]"

        if cue is not None:
            png = project.work_dir / f"preview_cue_{seg.index:02d}.png"
            from ..render_text import render_cue

            render_cue(cue, style, png)
            args += ["-loop", "1", "-t", f"{seconds:.4f}", "-i", str(png)]
            filter_teile.append(f"{label}[1:v]overlay=0:0[c]")
            label = "[c]"

        overlay_png = render_safe_zone_overlay(style, project.work_dir / "safe_zones.png")
        args += ["-loop", "1", "-t", f"{seconds:.4f}", "-i", str(overlay_png)]
        eingang = 2 if cue is not None else 1
        filter_teile.append(f"{label}[{eingang}:v]overlay=0:0[out]")

        ziel = project.work_dir / f"preview_fertig_{seg.index:02d}.mp4"
        args += [
            "-filter_complex",
            ";".join(filter_teile),
            "-map",
            "[out]",
            "-t",
            f"{seconds:.4f}",
            "-c:v",
            "libx264",
            "-crf",
            "18",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            str(ziel),
        ]
        run(args, what=f"Vorschau Segment {seg.index}")
        teile.append(ziel)

    listing = project.work_dir / "preview_list.txt"
    listing.write_text(
        "\n".join(f"file '{p.resolve().as_posix()}'" for p in teile) + "\n", encoding="utf-8"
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
            str(project.preview_mp4),
        ],
        what="Vorschau verbinden",
    )
    log.info("Vorschau fertig", datei=project.preview_mp4.name, segmente=len(teile))
    return project.preview_mp4


__all__ = ["build_clips", "compose", "preview", "run_stage"]
