"""Zweiter Export und Uploadfelder."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime

import pytest
import yaml

from goodnews_shorts import export
from goodnews_shorts.models import Article, SegmentRole, TimedSegment, Timeline
from goodnews_shorts.project import Project
from goodnews_shorts.stages import metadata as s_metadata

from .conftest import make_script


@pytest.fixture
def projekt(tmp_path, style) -> Project:
    p = Project(tmp_path / "2026-07-30-test")
    p.ensure_dirs()
    # Die Exporte verweisen nur auf Pfade; die Dateien muessen existieren,
    # damit as_uri() sinnvolle Werte liefert.
    for i in range(1, 4):
        p.segment_image(i).write_bytes(b"\x89PNG\r\n\x1a\n")
    p.voiceover.write_bytes(b"RIFF")
    return p


@pytest.fixture
def timeline(style) -> Timeline:
    rollen = [SegmentRole.HOOK, SegmentRole.TURN, SegmentRole.PUNCHLINE]
    segs, cursor = [], 0.0
    for i, (rolle, dauer, pause) in enumerate(
        zip(rollen, [3.0, 6.0, 5.0], [0.25, 0.7, 0.0], strict=True), start=1
    ):
        segs.append(
            TimedSegment(
                index=i,
                role=rolle,
                text=f"Segment {i}",
                punchline=(i == 3),
                audio_path=f"audio/segment_{i:02d}.wav",
                audio_duration_s=dauer,
                pause_after_s=pause,
                start_s=cursor,
            )
        )
        cursor += dauer + pause
    return Timeline(
        segments=segs,
        voiceover_path="audio/voiceover.wav",
        endcard_duration_s=style.render.endcard_duration_s,
    )


def test_otio_ist_schema_gueltig_und_zeitlich_korrekt(projekt, timeline, style):
    otio = pytest.importorskip("opentimelineio")
    pfad = export.write_otio(timeline, projekt, style)
    assert pfad is not None

    tl = otio.adapters.read_from_file(str(pfad))
    assert tl.duration().to_seconds() == pytest.approx(timeline.video_duration_s, abs=0.05)

    spuren = {t.name: t for t in tl.tracks}
    assert "Bilder" in spuren
    assert "Sprecher" in spuren
    # Ein Element je Segment -- plus eine Luecke fuer den Abspann, aber nur
    # wenn style.yaml einen vorsieht. Seit er weg ist, endet die Bildspur auf
    # der Pointe, und genau das soll sie.
    luecke = 1 if timeline.endcard_duration_s > 0 else 0
    assert len(spuren["Bilder"]) == len(timeline.segments) + luecke


def test_otio_haengt_die_abspannluecke_nur_mit_abspann_an(projekt, timeline, style):
    """Beide Faelle, unabhaengig davon, was gerade in style.yaml steht."""
    otio = pytest.importorskip("opentimelineio")

    def bildspur(dauer: float) -> int:
        timeline.endcard_duration_s = dauer
        export.write_otio(timeline, projekt, style)
        tl = otio.adapters.read_from_file(str(projekt.otio))
        return len({t.name: t for t in tl.tracks}["Bilder"])

    assert bildspur(0.0) == len(timeline.segments)
    assert bildspur(3.12) == len(timeline.segments) + 1


def test_otio_haelt_fest_woher_die_zeiten_stammen(projekt, timeline, style):
    otio = pytest.importorskip("opentimelineio")
    export.write_otio(timeline, projekt, style)
    tl = otio.adapters.read_from_file(str(projekt.otio))

    clip = tl.tracks[0][0]
    meta = clip.metadata["goodnews"]
    assert meta["audio_gemessen_s"] == pytest.approx(timeline.segments[0].audio_duration_s)
    assert meta["rolle"] == "hook"


def test_kdenlive_ist_wohlgeformtes_mlt(projekt, timeline, style):
    pfad = export.write_kdenlive(timeline, projekt, style)
    root = ET.parse(pfad).getroot()

    assert root.tag == "mlt"
    profil = root.find("profile")
    assert profil.get("width") == str(style.visual.width)
    assert profil.get("height") == str(style.visual.height)
    assert profil.get("frame_rate_num") == str(style.render.fps)

    producers = {p.get("id") for p in root.findall("producer")}
    assert "voiceover" in producers
    for seg in timeline.segments:
        assert f"bild_{seg.index}" in producers

    spuren = [t.get("producer") for t in root.find("tractor").findall("track")]
    assert spuren[0] == "background", "Kdenlive erwartet die schwarze Spur zuunterst"
    assert "playlist_video" in spuren


def test_export_kippt_den_lauf_nicht(projekt, timeline, style, monkeypatch):
    """Das MP4 ist die Lieferung -- ein Exportfehler darf sie nicht verhindern."""

    def kaputt(*a, **k):
        raise RuntimeError("Schreibfehler")

    monkeypatch.setattr(export, "write_otio", kaputt)
    monkeypatch.setattr(export, "write_kdenlive", kaputt)
    assert export.write_all(timeline, projekt, style) == []


def _article() -> Article:
    return Article(
        url="https://example.org/saiga",
        title="Saiga-Antilope nicht mehr vom Aussterben bedroht",
        text="x" * 400,
        author="FZS",
        published=datetime(2023, 12, 11).date(),
        sitename="fzs.org",
        fetched_at=datetime.now(),
    )


def test_metadaten_enthalten_quelle_und_kennzeichnung(tmp_path, timeline, style):
    meta = s_metadata.build(make_script(), _article(), timeline, style)
    pfad = s_metadata.write(meta, tmp_path / "metadata.yaml")
    data = yaml.safe_load(pfad.read_text(encoding="utf-8"))

    assert data["quelle"]["url"] == "https://example.org/saiga"
    assert "example.org/saiga" in data["beschreibung"], "Quellenlink gehoert in die Beschreibung"
    # Kein KI-Hinweis im Fliesstext: Die Plattformen verlangen das gesetzte
    # Feld im Upload-Dialog, und das steht unten in der Checkliste. Ein Satz
    # in der Beschreibung erfuellt keine Pflicht.
    assert "KI" not in data["beschreibung"]

    plattformen = {k["plattform"] for k in data["kennzeichnung"]}
    assert plattformen == {"YouTube Shorts", "TikTok"}
    for eintrag in data["kennzeichnung"]:
        assert eintrag["ki_hinweis"], "ohne KI-Hinweis waere die Checkliste sinnlos"
        assert eintrag["schritte"]


def test_metadaten_uebernehmen_titel_und_hashtags(tmp_path, timeline, style):
    script = make_script()
    meta = s_metadata.build(script, _article(), timeline, style)
    assert meta.title == script.title
    # Die Kanal-Hashtags aus style.yaml stehen davor, die des Skripts folgen.
    kanal = style.channel.hashtags
    assert meta.hashtags[: len(kanal)] == kanal
    klein = [h.lower() for h in meta.hashtags]
    assert all(h.lower() in klein for h in script.hashtags), "kein Skript-Hashtag geht verloren"
    assert len(klein) == len(set(klein)), "keiner steht doppelt"
    assert meta.duration_s == pytest.approx(timeline.video_duration_s, abs=0.01)


def test_unterstuetzungssatz_steht_nach_der_quelle(timeline, style):
    style.channel.unterstuetzung = "Schaut mal auf https://example.org/kanal"
    meta = s_metadata.build(make_script(), _article(), timeline, style)

    text = meta.description
    assert "https://example.org/kanal" in text
    assert text.index("Quelle:") < text.index("Schaut mal")


def test_ohne_unterstuetzungssatz_keine_leerzeile_zu_viel(timeline, style):
    style.channel.unterstuetzung = ""
    meta = s_metadata.build(make_script(), _article(), timeline, style)
    assert "\n\n\n" not in meta.description


def test_kanal_hashtags_stehen_vorn_und_doppeln_nicht(timeline, style):
    style.channel.hashtags = ["goodnews", "gutenachrichten"]
    script = make_script(hashtags=["Saiga", "GuteNachrichten", "#natur"])

    meta = s_metadata.build(script, _article(), timeline, style)

    assert meta.hashtags == ["goodnews", "gutenachrichten", "Saiga", "natur"]


def test_kanal_hashtags_aus_style_yaml_ohne_raute(style):
    from goodnews_shorts.config import ChannelCfg

    assert ChannelCfg(hashtags=["#goodnews", " gutenachrichten ", ""]).hashtags == [
        "goodnews",
        "gutenachrichten",
    ]
