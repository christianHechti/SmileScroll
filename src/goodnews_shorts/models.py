"""Datenmodelle zwischen den Stufen.

Die wichtigste Designentscheidung des Projekts ist hier strukturell verankert:
``Segment`` hat kein Feld fuer Timecodes. Es *kann* keine erfundenen Zeiten
transportieren. Zeiten existieren ausschliesslich in ``TimedSegment`` und
``Timeline``, und die werden nur von ``stages.voice`` erzeugt -- aus per
ffprobe gemessenen Audiolaengen.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# --------------------------------------------------------------------------
# Stufe 1 -- Extraktion
# --------------------------------------------------------------------------


class Article(BaseModel):
    """Der extrahierte Originalartikel. Einzige Wahrheitsquelle fuer Stufe 3."""

    url: str
    title: str
    text: str
    author: str | None = None
    published: date | None = None
    sitename: str | None = None
    description: str | None = None
    image_captions: list[str] = Field(default_factory=list)
    language: str | None = None
    fetched_at: datetime
    word_count: int = 0

    @model_validator(mode="after")
    def _count_words(self) -> Article:
        if not self.word_count:
            object.__setattr__(self, "word_count", len(self.text.split()))
        return self


# --------------------------------------------------------------------------
# Stufe 2 -- Skript
# --------------------------------------------------------------------------


class SegmentRole(StrEnum):
    """Die erzwungene Dramaturgie aus Abschnitt 2 des Plans."""

    HOOK = "hook"
    SITUATION = "situation"
    TURN = "turn"
    CONTEXT = "context"
    PUNCHLINE = "punchline"


class Segment(BaseModel):
    """Ein Sprechabschnitt. Bewusst ohne jede Zeitangabe."""

    index: int = Field(ge=1)
    role: SegmentRole
    text: str = Field(min_length=1)
    image_prompt: str = Field(
        min_length=10,
        description="Bildbeschreibung auf Englisch, ohne Stil-Suffix -- der kommt aus style.yaml",
    )
    punchline: bool = False

    @property
    def word_count(self) -> int:
        return len(self.text.split())

    @field_validator("text")
    @classmethod
    def _single_paragraph(cls, v: str) -> str:
        return " ".join(v.split())


class Script(BaseModel):
    """Das komplette Skript, wie es das Sprachmodell liefert."""

    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    title: str
    description: str
    hashtags: list[str] = Field(default_factory=list)
    segments: list[Segment]
    # Das Vorschaubild. Kein Segmentbild: Es fasst die Meldung zusammen und
    # soll zum Antippen bewegen, waehrend die Segmentbilder je einem Satz
    # folgen. Optional, damit aeltere Projekte weiter lesbar bleiben -- Stufe 5
    # ueberspringt es dann und sagt das.
    thumbnail_prompt: str | None = Field(
        default=None,
        description="Bildbeschreibung auf Englisch fuer das Vorschaubild, ohne Stil-Suffix",
    )
    # Die gute Nachricht in einem Satz, auf Deutsch, fuer das Vorschaubild.
    # Ohne Angabe wird der Titel genommen -- der ist dafuer geschrieben und
    # damit ein brauchbarer Rueckfall, aber selten der knackigste Satz.
    thumbnail_text: str | None = Field(
        default=None,
        description="Kurzer deutscher Satz, der auf dem Vorschaubild steht",
    )
    # Drei, vier Woerter fuer die Rangliste im Wochenrueckblick ("Taucher
    # bergen Geisternetze"). Optional: aeltere Skripte haben ihn nicht, dann
    # schlaegt der Rueckblick die ersten Woerter von thumbnail_text vor.
    ranking_titel: str | None = Field(
        default=None,
        description="Drei bis vier deutsche Woerter fuer die Rangliste im Rueckblick",
    )
    source_url: str = ""
    source_title: str = ""
    generated_at: datetime | None = None
    revision: int = 0
    # Mit welcher Prompt-Fassung das Skript entstand ("Version N" im Kopf von
    # prompts/script_system.md bzw. prompts/manuell.md). Ohne sie laesst sich
    # keine Plattformzahl einer Fassung zuordnen. None bei aelteren Projekten.
    prompt_fassung: int | None = None

    @property
    def word_count(self) -> int:
        return sum(s.word_count for s in self.segments)

    @property
    def punchline_index(self) -> int | None:
        for s in self.segments:
            if s.punchline:
                return s.index
        return None

    @model_validator(mode="after")
    def _structure(self) -> Script:
        if not self.segments:
            raise ValueError("Skript ohne Segmente")
        indices = [s.index for s in self.segments]
        if indices != list(range(1, len(indices) + 1)):
            raise ValueError(f"Segmentindizes muessen 1..n lueckenlos sein, sind {indices}")
        if self.segments[0].role is not SegmentRole.HOOK:
            raise ValueError("Erstes Segment muss die Rolle 'hook' haben")
        marked = [s for s in self.segments if s.punchline]
        if len(marked) != 1:
            raise ValueError(f"Genau ein Segment muss punchline=true sein, es sind {len(marked)}")
        if marked[0].index != len(self.segments):
            raise ValueError("Die Pointe muss das letzte Segment sein")
        if marked[0].role is not SegmentRole.PUNCHLINE:
            raise ValueError("Das Pointen-Segment muss die Rolle 'punchline' haben")
        return self


# --------------------------------------------------------------------------
# Stufe 4 -- Zeiten. Ab hier gibt es Sekunden, und nur gemessene.
# --------------------------------------------------------------------------


class TimedSegment(BaseModel):
    """Ein Segment mit Zeiten, die aus einer echten Audiodatei stammen."""

    index: int
    role: SegmentRole
    text: str
    punchline: bool
    audio_path: str
    audio_duration_s: float = Field(gt=0, description="ffprobe-Messung, nicht geschaetzt")
    pause_after_s: float = Field(ge=0, default=0.0)
    start_s: float = Field(ge=0)

    @property
    def speech_end_s(self) -> float:
        """Ende des Sprechens -- hier endet der Untertitel."""
        return self.start_s + self.audio_duration_s

    @property
    def end_s(self) -> float:
        """Ende des Bildes -- laeuft durch die Pause weiter."""
        return self.speech_end_s + self.pause_after_s

    @property
    def duration_s(self) -> float:
        return self.audio_duration_s + self.pause_after_s


class Timeline(BaseModel):
    """Die gemessene Timeline. Grundlage fuer Untertitel, Bildwechsel, Schnitt."""

    segments: list[TimedSegment]
    voiceover_path: str
    lead_in_s: float = Field(default=0.0, ge=0, description="Vorlauf durch den Intro-Sting")
    endcard_duration_s: float = 0.0
    measured_at: datetime | None = None

    @property
    def speech_end_s(self) -> float:
        return self.segments[-1].speech_end_s if self.segments else 0.0

    @property
    def video_duration_s(self) -> float:
        last = self.segments[-1].end_s if self.segments else 0.0
        return last + self.endcard_duration_s

    @property
    def punchline_start_s(self) -> float | None:
        for s in self.segments:
            if s.punchline:
                return s.start_s
        return None


# --------------------------------------------------------------------------
# Stufe 5 -- Bilder
# --------------------------------------------------------------------------


class RenderedImage(BaseModel):
    segment_index: int
    path: str
    prompt: str = Field(description="Vollstaendiger Prompt inklusive Stil-Suffix")
    seed: int
    model: str
    backend: str
    attempts: int = 1


# --------------------------------------------------------------------------
# Metadaten und Kosten
# --------------------------------------------------------------------------


class PlatformChecklist(BaseModel):
    """Kennzeichnungspflicht -- gehoert in die Ausgabe, nicht in den Kopf."""

    platform: str
    ai_disclosure: str
    steps: list[str]


class VideoMetadata(BaseModel):
    title: str
    description: str
    hashtags: list[str]
    source_url: str
    source_title: str
    source_author: str | None = None
    source_published: date | None = None
    duration_s: float
    checklists: list[PlatformChecklist] = Field(default_factory=list)


class CostEntry(BaseModel):
    stage: str
    kind: Literal["llm", "gpu", "tts"]
    detail: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    usd: float = 0.0
    at: datetime
