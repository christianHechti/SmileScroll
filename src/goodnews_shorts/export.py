"""Zweiter Export: offene Timeline neben dem fertigen MP4.

Die meisten Videos wird niemand je oeffnen. Aber wenn eine Pointe zwei Sekunden
mehr Luft braucht, soll man einmal ziehen und neu rendern koennen, statt die
Pipeline anzufassen.

Zwei Formate, weil sie verschiedene Staerken haben:

* ``project.otio`` wird mit der OpenTimelineIO-Bibliothek geschrieben und ist
  damit schema-gueltig. Resolve, Flow und etliche Konverter lesen es.
* ``project.kdenlive`` ist MLT-XML, das Format, das Kdenlive selbst benutzt.
  Es wird nach der MLT-Spezifikation erzeugt, konnte hier aber nicht gegen eine
  echte Kdenlive-Installation geprueft werden -- im Zweifel ist die OTIO-Datei
  der verlaesslichere Weg.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from xml.dom import minidom

from .config import Style
from .log import get
from .models import Timeline
from .project import Project

log = get(__name__)


# ---------------------------------------------------------------------------
# OpenTimelineIO
# ---------------------------------------------------------------------------


def write_otio(timeline: Timeline, project: Project, style: Style) -> Path | None:
    """Schema-gueltige OTIO-Timeline. Gibt None zurueck, wenn die Bibliothek fehlt."""
    try:
        import opentimelineio as otio
    except ImportError:
        log.warning("opentimelineio nicht installiert -- OTIO-Export uebersprungen")
        return None

    fps = style.render.fps

    def rt(seconds: float):
        return otio.opentime.RationalTime(round(seconds * fps), fps)

    def span(start: float, dauer: float):
        return otio.opentime.TimeRange(start_time=rt(start), duration=rt(dauer))

    tl = otio.schema.Timeline(name=f"{style.channel.name} -- {project.path.name}")
    tl.global_start_time = rt(0)

    bilder = otio.schema.Track(name="Bilder", kind=otio.schema.TrackKind.Video)
    for seg in timeline.segments:
        pfad = project.segment_image(seg.index)
        clip = otio.schema.Clip(
            name=f"{seg.index:02d} {seg.role.value}",
            media_reference=otio.schema.ExternalReference(
                target_url=pfad.as_uri(),
                available_range=span(0, seg.duration_s),
            ),
            source_range=span(0, seg.duration_s),
        )
        clip.metadata["goodnews"] = {
            "segment": seg.index,
            "rolle": seg.role.value,
            "punchline": seg.punchline,
            "text": seg.text,
            # Damit im Schnittprogramm sichtbar bleibt, woher die Zeit stammt.
            "audio_gemessen_s": round(seg.audio_duration_s, 3),
            "pause_danach_s": round(seg.pause_after_s, 3),
        }
        bilder.append(clip)

    if timeline.endcard_duration_s > 0:
        bilder.append(
            otio.schema.Gap(
                name="Endcard",
                source_range=span(0, timeline.endcard_duration_s),
            )
        )
    tl.tracks.append(bilder)

    stimme = otio.schema.Track(name="Sprecher", kind=otio.schema.TrackKind.Audio)
    stimme.append(
        otio.schema.Clip(
            name="voiceover",
            media_reference=otio.schema.ExternalReference(
                target_url=project.voiceover.as_uri(),
                available_range=span(0, timeline.speech_end_s),
            ),
            source_range=span(0, timeline.speech_end_s),
        )
    )
    tl.tracks.append(stimme)

    musik = style.asset_if_exists(style.audio.music_bed)
    if musik is not None:
        spur = otio.schema.Track(name="Musik", kind=otio.schema.TrackKind.Audio)
        spur.append(
            otio.schema.Clip(
                name=musik.name,
                media_reference=otio.schema.ExternalReference(
                    target_url=musik.as_uri(),
                    available_range=span(0, timeline.video_duration_s),
                ),
                source_range=span(0, timeline.video_duration_s),
            )
        )
        tl.tracks.append(spur)

    otio.adapters.write_to_file(tl, str(project.otio))
    log.debug("OTIO geschrieben", datei=project.otio.name, spuren=len(tl.tracks))
    return project.otio


# ---------------------------------------------------------------------------
# Kdenlive (MLT-XML)
# ---------------------------------------------------------------------------


def _prop(parent: ET.Element, name: str, value) -> None:
    el = ET.SubElement(parent, "property", {"name": name})
    el.text = str(value)


def write_kdenlive(timeline: Timeline, project: Project, style: Style) -> Path:
    """MLT-XML fuer Kdenlive.

    Bewusst schlicht gehalten: eine Bildspur, eine Sprecherspur, eine Musikspur.
    Was Kdenlive an eigenen Metadaten sonst noch schreibt, ist zum Oeffnen nicht
    noetig und wuerde beim naechsten Speichern ohnehin ersetzt.
    """
    fps = style.render.fps
    w, h = style.visual.width, style.visual.height

    def frames(seconds: float) -> int:
        return max(int(round(seconds * fps)), 1)

    def tc(seconds: float) -> str:
        gesamt = round(seconds * fps)
        std, rest = divmod(gesamt, fps * 3600)
        minute, rest = divmod(rest, fps * 60)
        sek, f = divmod(rest, fps)
        return f"{std:02d}:{minute:02d}:{sek:02d}.{round(f * 1000 / fps):03d}"

    mlt = ET.Element(
        "mlt",
        {
            "LC_NUMERIC": "C",
            "version": "7.24.0",
            "producer": "main_bin",
            "root": str(project.path),
        },
    )
    ET.SubElement(
        mlt,
        "profile",
        {
            "description": f"{w}x{h} {fps}fps",
            "width": str(w),
            "height": str(h),
            "progressive": "1",
            "sample_aspect_num": "1",
            "sample_aspect_den": "1",
            "display_aspect_num": str(w),
            "display_aspect_den": str(h),
            "frame_rate_num": str(fps),
            "frame_rate_den": "1",
            "colorspace": "709",
        },
    )

    gesamt_frames = frames(timeline.video_duration_s)

    # Hintergrund -- Kdenlive erwartet eine schwarze Spur ganz unten.
    schwarz = ET.SubElement(
        mlt, "producer", {"id": "black", "in": "00:00:00.000", "out": tc(timeline.video_duration_s)}
    )
    _prop(schwarz, "mlt_service", "color")
    _prop(schwarz, "resource", "0")
    _prop(schwarz, "set.test_audio", 0)

    hintergrund = ET.SubElement(mlt, "playlist", {"id": "background"})
    ET.SubElement(
        hintergrund,
        "entry",
        {"producer": "black", "in": "00:00:00.000", "out": tc(timeline.video_duration_s)},
    )

    # Bildspur
    bild_playlist = ET.SubElement(mlt, "playlist", {"id": "playlist_video"})
    for seg in timeline.segments:
        pid = f"bild_{seg.index}"
        prod = ET.SubElement(
            mlt, "producer", {"id": pid, "in": "00:00:00.000", "out": tc(seg.duration_s)}
        )
        _prop(prod, "mlt_service", "qimage")
        _prop(prod, "resource", str(project.segment_image(seg.index)))
        _prop(prod, "length", frames(seg.duration_s))
        _prop(prod, "kdenlive:clipname", f"{seg.index:02d} {seg.role.value}")
        ET.SubElement(
            bild_playlist,
            "entry",
            {"producer": pid, "in": "00:00:00.000", "out": tc(seg.duration_s)},
        )
    if timeline.endcard_duration_s > 0:
        ET.SubElement(bild_playlist, "blank", {"length": tc(timeline.endcard_duration_s)})

    # Tonspuren
    stimme_playlist = ET.SubElement(mlt, "playlist", {"id": "playlist_voice"})
    prod = ET.SubElement(
        mlt, "producer", {"id": "voiceover", "in": "00:00:00.000", "out": tc(timeline.speech_end_s)}
    )
    _prop(prod, "mlt_service", "avformat-novalidate")
    _prop(prod, "resource", str(project.voiceover))
    _prop(prod, "length", frames(timeline.speech_end_s))
    _prop(prod, "kdenlive:clipname", "Sprecher")
    ET.SubElement(
        stimme_playlist,
        "entry",
        {"producer": "voiceover", "in": "00:00:00.000", "out": tc(timeline.speech_end_s)},
    )

    musik_playlist = ET.SubElement(mlt, "playlist", {"id": "playlist_music"})
    musik = style.asset_if_exists(style.audio.music_bed)
    if musik is not None:
        prod = ET.SubElement(
            mlt,
            "producer",
            {"id": "musik", "in": "00:00:00.000", "out": tc(timeline.video_duration_s)},
        )
        _prop(prod, "mlt_service", "avformat-novalidate")
        _prop(prod, "resource", str(musik))
        _prop(prod, "length", gesamt_frames)
        _prop(prod, "kdenlive:clipname", "Musikbett")
        ET.SubElement(
            musik_playlist,
            "entry",
            {"producer": "musik", "in": "00:00:00.000", "out": tc(timeline.video_duration_s)},
        )

    tractor = ET.SubElement(
        mlt,
        "tractor",
        {"id": "tractor_main", "in": "00:00:00.000", "out": tc(timeline.video_duration_s)},
    )
    _prop(tractor, "kdenlive:projectTractor", 1)
    for pid, audio_only in (
        ("background", False),
        ("playlist_video", False),
        ("playlist_voice", True),
        ("playlist_music", True),
    ):
        attrs = {"producer": pid}
        if audio_only:
            attrs["hide"] = "video"
        ET.SubElement(tractor, "track", attrs)

    roh = ET.tostring(mlt, encoding="utf-8")
    schoen = minidom.parseString(roh).toprettyxml(indent="  ", encoding="utf-8")
    project.kdenlive.write_bytes(schoen)
    log.debug("Kdenlive-Projekt geschrieben", datei=project.kdenlive.name)
    return project.kdenlive


def write_all(timeline: Timeline, project: Project, style: Style) -> list[Path]:
    """Beide Exporte. Fehlschlaege sind nicht fatal -- das MP4 ist die Lieferung."""
    out: list[Path] = []
    try:
        if (p := write_otio(timeline, project, style)) is not None:
            out.append(p)
    except Exception as exc:  # noqa: BLE001 -- ein Exportfehler darf den Lauf nicht kippen
        log.warning("OTIO-Export fehlgeschlagen", grund=str(exc))
    try:
        out.append(write_kdenlive(timeline, project, style))
    except Exception as exc:  # noqa: BLE001
        log.warning("Kdenlive-Export fehlgeschlagen", grund=str(exc))
    if out:
        log.info("Offene Timeline exportiert", dateien=[p.name for p in out])
    return out
