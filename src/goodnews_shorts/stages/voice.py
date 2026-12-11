"""Stufe 4 -- Sprachsynthese und Timecodes.

Die Reihenfolge aus Abschnitt 2 des Plans, und sie ist der Grund, warum diese
Pipeline nicht verrutscht:

1. Jedes Segment einzeln als Audiodatei rendern.
2. Die *reale* Laenge per ffprobe messen.
3. Timecodes daraus berechnen, plus die konfigurierten Pausen.
4. Gesamtlaenge pruefen -- bei Ueberschreitung ein Kuerzungsdurchlauf durch das
   Sprachmodell, kein Zeitraffer.

Nirgendwo in dieser Datei wird eine Dauer geschaetzt.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from .. import llm
from ..config import Style
from ..errors import TooLongError, VoiceError
from ..ffmpeg_utils import (
    concat_audio,
    normalize_loudness,
    probe_duration,
    probe_stream,
    silence,
)
from ..ffmpeg_utils import run as ffmpeg_run
from ..log import get
from ..models import Script, TimedSegment, Timeline
from ..project import Project
from ..render_text import pixel_measure
from ..subtitles import build_cues, write_srt
from ..tts import get_engine, schliessen
from ..umlaute import ersatzschreibungen

log = get(__name__)

MAX_SHORTEN_PASSES = 2


def endcard_dauer(style: Style) -> float:
    """Wie lang die Endcard steht.

    Ohne gesprochenen Satz der Wert aus style.yaml. Mit einem: so lang, dass
    er hineinpasst -- Versatz davor, Aufnahme, Versatz danach. Die Laenge der
    Aufnahme wird gemessen, nicht geschaetzt; sonst schnitte die Endcard das
    letzte Wort ab, und niemand saehe, woran es liegt.
    """
    vorgabe = style.render.endcard_duration_s
    if vorgabe <= 0:
        # Kein Abspann. Was bleibt, ist die Luft nach dem letzten Wort.
        return style.render.ausklang_s
    stimme = style.asset_if_exists(style.branding.endcard_stimme)
    if stimme is None:
        return vorgabe

    versatz = style.audio.endcard_stimme_versatz_s
    noetig = versatz + probe_duration(stimme) + versatz
    if noetig <= vorgabe:
        return vorgabe
    log.info(
        "Endcard verlaengert, damit der gesprochene Satz hineinpasst",
        vorgabe_s=round(vorgabe, 2),
        neu_s=round(noetig, 2),
        datei=stimme.name,
    )
    return round(noetig, 3)


def _pause_after(script: Script, index: int, style: Style) -> float:
    """Die Pause *nach* Segment ``index`` (1-basiert).

    Vor der Pointe steht ein eigener, laengerer Wert -- sie traegt dramaturgisch.
    Nach dem letzten Segment gibt es keine Pause; dort folgt die Endcard.
    """
    if index >= len(script.segments):
        return 0.0
    naechstes = script.segments[index]  # index ist 1-basiert, also das Folgesegment
    if naechstes.punchline:
        return style.voice.pause_before_punchline_s
    return style.voice.pause_between_s


def dehnen(datei: Path, tempo: float) -> Path:
    """Eine Aufnahme schneller oder langsamer, bei gleicher Tonhoehe -- an Ort und Stelle.

    Fuer die Pointe (``voice.pointe_tempo``). Laeuft direkt nach dem Sprechen,
    vor dem Messen: Die Timecodes kommen danach wie immer per ffprobe aus der
    gedehnten Datei.
    """
    zwischen = datei.with_name(datei.stem + "_tempo" + datei.suffix)
    ffmpeg_run(
        ["ffmpeg", "-y", "-i", str(datei), "-filter:a", f"atempo={tempo:.4f}", str(zwischen)],
        what="Pointe dehnen",
        timeout=120,
    )
    zwischen.replace(datei)
    log.info("Pointe gedehnt", tempo=tempo, datei=datei.name)
    return datei


def synthesize_segments(script: Script, project: Project, style: Style) -> list[Path]:
    """Ein WAV je Segment. Der teure Teil -- deshalb einzeln und wiederverwendbar."""
    engine = get_engine(style)
    log.info("Stufe 4: Sprachsynthese", maschine=engine.name, segmente=len(script.segments))

    paths = []
    try:
        for seg in script.segments:
            # Die Stimme spricht vor, was dasteht. 'zurueck' wird 'zu-ru-eck', und
            # keine andere Stufe meldet das -- die Buchstaben sind ja darstellbar.
            if (ersatz := ersatzschreibungen(seg.text)):
                log.warning(
                    "ASCII-Ersatzschreibung im Sprechtext -- die Stimme liest sie vor",
                    index=seg.index,
                    formen=ersatz,
                )
            target = project.segment_audio(seg.index)
            if seg.punchline and getattr(engine, "kennt_pointe", False):
                engine.synthesize(seg.text, target, pointe=True)
            else:
                engine.synthesize(seg.text, target)
            if not target.exists() or target.stat().st_size == 0:
                raise VoiceError(f"Segment {seg.index} hat keine Audiodatei erzeugt.")
            if seg.punchline and style.voice.pointe_tempo != 1.0:
                dehnen(target, style.voice.pointe_tempo)
            paths.append(target)
            log.debug("Segment gesprochen", index=seg.index, datei=target.name)
    finally:
        # Der Stimmklon haelt 8 GB -- nicht bis zum Rendern liegen lassen.
        schliessen(engine)
    return paths


def measure(script: Script, project: Project, style: Style) -> Timeline:
    """Timecodes aus den gemessenen Laengen. Der Kern der Stufe."""
    lead_in = 0.0
    sting = style.asset_if_exists(style.branding.intro_sting)
    if sting is not None:
        lead_in = probe_duration(sting)
        log.debug("Intro-Sting als Vorlauf", sekunden=round(lead_in, 3))

    segments: list[TimedSegment] = []
    cursor = lead_in
    for seg in script.segments:
        audio = project.segment_audio(seg.index)
        duration = probe_duration(audio)  # <- die einzige Quelle fuer Zeiten
        pause = _pause_after(script, seg.index, style)
        segments.append(
            TimedSegment(
                index=seg.index,
                role=seg.role,
                text=seg.text,
                punchline=seg.punchline,
                audio_path=str(audio.relative_to(project.path)),
                audio_duration_s=duration,
                pause_after_s=pause,
                start_s=cursor,
            )
        )
        cursor += duration + pause

    timeline = Timeline(
        segments=segments,
        voiceover_path=str(project.voiceover.relative_to(project.path)),
        lead_in_s=lead_in,
        endcard_duration_s=endcard_dauer(style),
        measured_at=datetime.now(),
    )
    log.info(
        "Timecodes gemessen",
        sprechende_s=round(timeline.speech_end_s, 2),
        video_s=round(timeline.video_duration_s, 2),
    )
    return timeline


def build_voiceover(timeline: Timeline, project: Project, style: Style) -> Path:
    """Die durchgehende Sprecherspur: Segmente mit den Pausen dazwischen."""
    stream = probe_stream(project.segment_audio(timeline.segments[0].index))
    rate = int(stream.get("sample_rate", 22050))
    channels = int(stream.get("channels", 1))

    parts: list[Path] = []
    if timeline.lead_in_s > 0:
        parts.append(
            silence(
                project.work_dir / "lead_in.wav",
                timeline.lead_in_s,
                sample_rate=rate,
                channels=channels,
            )
        )
    for seg in timeline.segments:
        parts.append(project.segment_audio(seg.index))
        if seg.pause_after_s > 0:
            parts.append(
                silence(
                    project.work_dir / f"pause_{seg.index:02d}.wav",
                    seg.pause_after_s,
                    sample_rate=rate,
                    channels=channels,
                )
            )

    raw = project.work_dir / "voiceover_raw.wav"
    concat_audio(parts, raw, work_dir=project.work_dir)
    normalize_loudness(raw, project.voiceover, style.audio.target_lufs)

    gemessen = probe_duration(project.voiceover)
    log.info("Sprecherspur gebaut", sekunden=round(gemessen, 2), lufs=style.audio.target_lufs)
    return project.voiceover


def run(
    script: Script,
    project: Project,
    style: Style,
    *,
    allow_shorten: bool = True,
    on_cost=None,
    max_s: float | None = None,
) -> tuple[Timeline, Script]:
    """Stufe 4 vollstaendig. Gibt Timeline und (ggf. gekuerztes) Skript zurueck.

    ``max_s`` ersetzt ``structure.max_duration_s`` -- der Wochenrueckblick ist
    absichtlich laenger als ein Kurzvideo.
    """
    from . import script as s_script

    max_s = max_s or style.structure.max_duration_s

    for durchlauf in range(MAX_SHORTEN_PASSES + 1):
        synthesize_segments(script, project, style)
        timeline = measure(script, project, style)

        # Geprueft wird die Sprechdauer samt Pausen -- die Endcard ist festes
        # Branding und steht nicht zur Disposition.
        laenge = timeline.segments[-1].end_s
        if laenge <= max_s:
            build_voiceover(timeline, project, style)
            # Dasselbe Mass wie beim Einbrennen -- sonst weichen SRT und Bild ab.
            # Nicht 'measure' nennen: das ist hier die Modulfunktion.
            breite, limit = pixel_measure(style)
            cues = build_cues(timeline, style, breite, limit)
            write_srt(cues, project.srt)
            log.info(
                "Stufe 4 fertig",
                laenge_s=round(laenge, 2),
                untertitel=len(cues),
                kuerzungen=durchlauf,
            )
            return timeline, script

        ueberschuss = laenge - max_s
        log.warning(
            "Zu lang",
            gemessen_s=round(laenge, 2),
            maximum_s=max_s,
            ueberschuss_s=round(ueberschuss, 2),
        )

        # Bei fertigen Aufnahmen liegt die Laenge in der Datei. Das Skript zu
        # kuerzen wuerde das Sprachmodell bemuehen und danach vor derselben
        # Aufnahme stehen -- also gar nicht erst anfangen, sondern sagen,
        # welches Segment neu eingesprochen gehoert.
        eigene_aufnahmen = not getattr(get_engine(style), "text_bestimmt_laenge", True)

        if eigene_aufnahmen:
            laengstes = max(timeline.segments, key=lambda s: s.audio_duration_s)
            raise TooLongError(
                f"Die Aufnahmen ergeben {laenge:.1f} s, erlaubt sind {max_s:.0f} s "
                f"-- {ueberschuss:.1f} s zu viel.",
                hint=(
                    f"Sprich Segment {laengstes.index} neu ein "
                    f"({laengstes.audio_duration_s:.1f} s, das laengste) oder kuerze dort den "
                    "Text in script.md und nimm die Stelle noch einmal auf. "
                    "Am Skript zu kuerzen hilft hier nicht -- die Laenge steckt "
                    "in der Aufnahme."
                ),
            )

        # Ohne Schluessel gibt es keinen Kuerzungsdurchlauf. Frueher stolperte
        # die Stufe dann mitten im Lauf ueber 'Kein Schluessel gefunden' --
        # eine Meldung, die im Handbetrieb nichts erklaert und nichts zu tun
        # gibt.
        ohne_schluessel = not llm.hat_schluessel(style.llm)

        if not allow_shorten or ohne_schluessel or durchlauf >= MAX_SHORTEN_PASSES:
            laengstes = max(timeline.segments, key=lambda s: s.audio_duration_s)
            woerter = len(script.segments[laengstes.index - 1].text.split())
            raise TooLongError(
                f"Das Skript ergibt {laenge:.1f} s Sprechdauer, erlaubt sind {max_s:.0f} s "
                f"-- {ueberschuss:.1f} s zu viel.",
                hint=(
                    f"Kuerze den Sprechtext in script.md, am ehesten Segment "
                    f"{laengstes.index} ({laengstes.audio_duration_s:.1f} s, {woerter} Woerter, "
                    f"das laengste), und lass 'shorts redo-voice' laufen. "
                    f"Rund {round(ueberschuss * 2.5) + 1} Woerter weniger reichen. "
                    "Schneller sprechen ist keine Loesung -- es klingt gehetzt."
                ),
            )

        script = s_script.shorten(script, style, ueberschuss, on_cost=on_cost)
        project.write_script(script)
        s_script.write_markdown(script, project.script_md)

    raise TooLongError("Kuerzung fehlgeschlagen.")  # pragma: no cover
