"""Projektordner: Ablage, Zustand, Wiederaufnahme.

Jede Stufe schreibt ihr Ergebnis als Datei und vermerkt sich in state.json.
Damit kostet ein Fehlschlag in Stufe 5 nicht die Stufen 1--4 erneut.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import unicodedata
from datetime import date, datetime
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, field_validator

from .log import get
from .models import (
    Article,
    CostEntry,
    RenderedImage,
    Script,
    Timeline,
)

log = get(__name__)

T = TypeVar("T", bound=BaseModel)

# Die Faktenpruefung (frueher Stufe 3, "factcheck") ist am 29.09.2026
# entfallen. Die uebrigen Stufen behalten ihre Nummern -- Doku und Code
# verweisen darauf, etwa "Timecodes erzeugt allein Stufe 4".
STAGES = ("extract", "script", "voice", "images", "render")

# Wohin ein fertiger Short geht. Die Reihenfolge ist die Anzeigereihenfolge.
# Hochgeladen wird entweder von Hand -- dann ist der Eintrag eine Notiz des
# Menschen -- oder ueber den Knopf in der Oberflaeche, dann traegt er die
# Video-ID, die die Plattform gemeldet hat.
PLATTFORMEN: tuple[tuple[str, str], ...] = (
    ("youtube", "YouTube"),
    ("tiktok", "TikTok"),
)


def slugify(value: str, max_len: int = 48) -> str:
    """Deutscher Titel -> ASCII-Slug. Umlaute werden ausgeschrieben, nicht entfernt."""
    umlauts = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue"}
    for k, v in umlauts.items():
        value = value.replace(k, v)
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value).strip("-").lower()
    value = re.sub(r"-{2,}", "-", value)
    if len(value) > max_len:
        value = value[:max_len].rsplit("-", 1)[0] or value[:max_len]
    return value.strip("-") or "ohne-titel"


class Veroeffentlichung(BaseModel):
    """Dass der Short auf einer Plattform online ist.

    ``seit`` ist der Zeitpunkt, an dem es hier vermerkt wurde. Beim Upload
    ueber die Oberflaeche ist das der Upload selbst, beim Vermerk von Hand
    nur der Tag des Vermerks.

    ``video_id`` ist nur gesetzt, wenn die Anwendung selbst hochgeladen hat.
    Sie ist die Sperre gegen den doppelten Upload: Ein zweiter Klick auf den
    Knopf laesst diese Plattform aus.
    """

    live: bool = False
    seit: datetime | None = None
    url: str = ""
    video_id: str = ""
    # Wie die Plattform den Beitrag fuehrt, etwa "private" -- ohne Audit
    # weicht das von der Bestellung ab.
    sichtbarkeit: str = ""


class ProjectState(BaseModel):
    """Was ist fertig, was nicht. Grundlage fuer Wiederaufnahme."""

    slug: str = ""
    source_url: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None
    completed: list[str] = []
    approved: bool = False
    approved_at: datetime | None = None
    # Je Plattformschluessel aus PLATTFORMEN. Fehlt ein Schluessel, ist dort
    # nichts veroeffentlicht -- aeltere state.json bleiben damit lesbar.
    veroeffentlicht: dict[str, Veroeffentlichung] = {}
    notes: dict[str, Any] = {}

    @field_validator("completed")
    @classmethod
    def _nur_bekannte_stufen(cls, v: list[str]) -> list[str]:
        """Aeltere state.json fuehren noch "factcheck". Die Stufe gibt es nicht
        mehr; bliebe sie stehen, zeigte die Liste 6 von 5 Stufen."""
        return [s for s in v if s in STAGES]

    def mark(self, stage: str) -> None:
        if stage not in STAGES:
            raise ValueError(f"Unbekannte Stufe {stage!r}")
        if stage not in self.completed:
            self.completed.append(stage)
        self.updated_at = datetime.now()

    def unmark(self, *stages: str) -> None:
        """Eine Stufe und alles, was auf ihr aufbaut, wieder als offen markieren."""
        for s in stages:
            if s in self.completed:
                self.completed.remove(s)
        self.updated_at = datetime.now()

    def invalidate_from(self, stage: str) -> None:
        idx = STAGES.index(stage)
        self.unmark(*STAGES[idx:])

    def text_geaendert(self) -> None:
        """Der Sprechtext oder die Aufnahme hat sich geaendert.

        Ungueltig werden damit die Sprecherspur und alles, was auf ihren
        gemessenen Laengen aufbaut -- Timeline, Untertitel, Montage. Die
        **Bilder nicht**: Die haengen allein an den Bildbeschreibungen.

        Frueher stand hier ``invalidate_from("voice")``, und weil ``images``
        in der Stufenreihenfolge dazwischenliegt, hat jede Textkorrektur die
        Bilder mitgerissen. Bei vier bis fuenf Minuten je Bild ist das kein
        Schoenheitsfehler.
        """
        self.unmark("voice", "render")

    def done(self, stage: str) -> bool:
        return stage in self.completed

    # -- Veroeffentlichung -------------------------------------------------

    def live_auf(self, plattform: str) -> bool:
        eintrag = self.veroeffentlicht.get(plattform)
        return bool(eintrag and eintrag.live)

    def live_plattformen(self) -> list[str]:
        """Die Anzeigenamen der Plattformen, auf denen der Short online ist."""
        return [name for schluessel, name in PLATTFORMEN if self.live_auf(schluessel)]

    def setze_veroeffentlicht(self, plattform: str, live: bool, url: str = "") -> None:
        """Vermerken, dass der Short dort online ist -- oder es zuruecknehmen.

        Beim Zuruecknehmen bleibt der Link stehen, sofern einer eingetragen
        war: Ein versehentlich entferntes Haekchen soll nicht die Adresse
        kosten, die man sich sonst aus der Plattform zurueckholen muss.

        ``seit`` bleibt unangetastet, solange der Eintrag live bleibt. Sonst
        setzte jedes Speichern des Formulars das Datum neu.
        """
        if plattform not in dict(PLATTFORMEN):
            raise ValueError(f"Unbekannte Plattform {plattform!r}")
        vorher = self.veroeffentlicht.get(plattform)
        url = url.strip()
        # Was der Upload vermerkt hat, bleibt beim Speichern des Formulars
        # stehen -- sonst hebelte ein Haken die Sperre gegen Doppelupload aus.
        hochgeladen = {
            "video_id": vorher.video_id if vorher else "",
            "sichtbarkeit": vorher.sichtbarkeit if vorher else "",
        }
        if live:
            seit = vorher.seit if vorher and vorher.live and vorher.seit else datetime.now()
            self.veroeffentlicht[plattform] = Veroeffentlichung(
                live=True, seit=seit, url=url, **hochgeladen
            )
        elif url or hochgeladen["video_id"]:
            self.veroeffentlicht[plattform] = Veroeffentlichung(
                live=False, url=url, **hochgeladen
            )
        else:
            self.veroeffentlicht.pop(plattform, None)
        self.updated_at = datetime.now()

    def hochgeladen_auf(self, plattform: str) -> bool:
        eintrag = self.veroeffentlicht.get(plattform)
        return bool(eintrag and eintrag.video_id)

    def vermerke_upload(
        self,
        plattform: str,
        video_id: str,
        url: str,
        sichtbarkeit: str,
        oeffentlich: bool,
        seit: datetime | None = None,
    ) -> None:
        """Was die Plattform nach dem Upload gemeldet hat.

        ``live`` heisst oeffentlich sichtbar. Ein privat gelandeter Beitrag
        ist hochgeladen, aber nicht live -- und so steht er auch in der Liste.
        Ein geplanter zaehlt als live, mit ``seit`` in der Zukunft: Er geht von
        selbst online, ohne dass hier noch jemand etwas tut.
        """
        if plattform not in dict(PLATTFORMEN):
            raise ValueError(f"Unbekannte Plattform {plattform!r}")
        self.veroeffentlicht[plattform] = Veroeffentlichung(
            live=oeffentlich,
            seit=seit or datetime.now(),
            url=url,
            video_id=video_id,
            sichtbarkeit=sichtbarkeit,
        )
        self.updated_at = datetime.now()


class Project:
    """Ein Ausgabeordner output/<datum>-<slug>/ mit allen Zwischenstaenden."""

    def __init__(self, path: Path):
        self.path = Path(path).resolve()

    # -- Anlegen und Finden ------------------------------------------------

    @classmethod
    def create(cls, output_root: Path, slug: str, url: str, on: date | None = None) -> Project:
        day = (on or date.today()).isoformat()
        base = Path(output_root) / f"{day}-{slug}"
        path = base
        n = 2
        while path.exists() and any(path.iterdir()):
            path = Path(f"{base}-{n}")
            n += 1
        proj = cls(path)
        proj.ensure_dirs()
        state = ProjectState(slug=slug, source_url=url, created_at=datetime.now())
        proj.write_state(state)
        return proj

    @classmethod
    def resolve(cls, ref: str | Path, output_root: Path) -> Project:
        """Projekt per Pfad, Ordnername oder Slug finden. 'latest' nimmt das juengste."""
        ref_s = str(ref)
        p = Path(ref_s)
        if p.exists() and (p / "state.json").exists():
            return cls(p)
        root = Path(output_root)
        if ref_s in {"latest", "last", "-"}:
            cands = sorted(
                (d for d in root.glob("*") if (d / "state.json").exists()),
                key=lambda d: d.stat().st_mtime,
            )
            if not cands:
                raise FileNotFoundError(f"Kein Projekt in {root} gefunden")
            return cls(cands[-1])
        direct = root / ref_s
        if (direct / "state.json").exists():
            return cls(direct)
        matches = sorted(d for d in root.glob(f"*{ref_s}*") if (d / "state.json").exists())
        if len(matches) == 1:
            return cls(matches[0])
        if not matches:
            raise FileNotFoundError(f"Kein Projekt gefunden fuer {ref_s!r} (gesucht in {root})")
        names = ", ".join(m.name for m in matches)
        raise ValueError(f"{ref_s!r} passt auf mehrere Projekte: {names}")

    def ensure_dirs(self) -> None:
        for d in (self.path, self.audio_dir, self.images_dir, self.work_dir):
            d.mkdir(parents=True, exist_ok=True)

    # -- Pfade -------------------------------------------------------------

    @property
    def audio_dir(self) -> Path:
        return self.path / "audio"

    @property
    def images_dir(self) -> Path:
        return self.path / "images"

    @property
    def work_dir(self) -> Path:
        """Zwischendateien, die nicht Teil der Lieferung sind."""
        return self.path / ".work"

    @property
    def state_file(self) -> Path:
        return self.path / "state.json"

    @property
    def article_file(self) -> Path:
        return self.path / "article.json"

    @property
    def script_file(self) -> Path:
        return self.path / "script.json"

    @property
    def script_md(self) -> Path:
        return self.path / "script.md"



    @property
    def timeline_file(self) -> Path:
        return self.path / "timeline.json"

    @property
    def images_file(self) -> Path:
        return self.path / "images.json"

    @property
    def voiceover(self) -> Path:
        return self.audio_dir / "voiceover.wav"

    def segment_audio(self, index: int) -> Path:
        return self.audio_dir / f"segment_{index:02d}.wav"

    def segment_image(self, index: int) -> Path:
        return self.images_dir / f"{index:02d}.png"

    @property
    def thumbnail_roh(self) -> Path:
        """Das erzeugte Motiv, noch ohne Logo -- Zwischenstand."""
        return self.work_dir / "thumbnail_roh.png"

    @property
    def thumbnail(self) -> Path:
        """Das fertige Vorschaubild. Liegt neben dem Video, es wird mit hochgeladen."""
        return self.path / "thumbnail.png"

    @property
    def srt(self) -> Path:
        return self.path / "subtitles.srt"

    @property
    def ass(self) -> Path:
        return self.path / "subtitles.ass"

    @property
    def mp4(self) -> Path:
        return self.path / "short.mp4"

    @property
    def preview_mp4(self) -> Path:
        return self.path / "preview.mp4"

    @property
    def kdenlive(self) -> Path:
        return self.path / "project.kdenlive"

    @property
    def otio(self) -> Path:
        return self.path / "project.otio"

    @property
    def metadata_file(self) -> Path:
        return self.path / "metadata.yaml"

    @property
    def costs_file(self) -> Path:
        return self.path / "costs.jsonl"

    @property
    def log_file(self) -> Path:
        return self.path / "run.log"

    # -- Lesen und Schreiben ----------------------------------------------

    def _write_model(self, path: Path, model: BaseModel) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Erst daneben schreiben, dann umbenennen: Die Oberflaeche liest
        # state.json, waehrend ein Hintergrundlauf sie schreibt -- mit
        # write_text sah sie dabei eine halbe Datei (16.12.2026, im Test).
        zwischen = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}")
        zwischen.write_text(
            model.model_dump_json(indent=2, exclude_none=False) + "\n", encoding="utf-8"
        )
        os.replace(zwischen, path)
        return path

    def _read_model(self, path: Path, cls: type[T]) -> T:
        if not path.exists():
            raise FileNotFoundError(
                f"{path.name} fehlt in {self.path.name} -- "
                "die vorherige Stufe wurde nicht ausgefuehrt"
            )
        return cls.model_validate_json(path.read_text(encoding="utf-8"))

    def read_state(self) -> ProjectState:
        if not self.state_file.exists():
            return ProjectState()
        return ProjectState.model_validate_json(self.state_file.read_text(encoding="utf-8"))

    def write_state(self, state: ProjectState) -> None:
        state.updated_at = datetime.now()
        self._write_model(self.state_file, state)

    def write_article(self, a: Article) -> Path:
        return self._write_model(self.article_file, a)

    def read_article(self) -> Article:
        return self._read_model(self.article_file, Article)

    def write_script(self, s: Script) -> Path:
        return self._write_model(self.script_file, s)

    def read_script(self) -> Script:
        return self._read_model(self.script_file, Script)

    def write_timeline(self, t: Timeline) -> Path:
        return self._write_model(self.timeline_file, t)

    def read_timeline(self) -> Timeline:
        return self._read_model(self.timeline_file, Timeline)

    def write_images(self, imgs: list[RenderedImage]) -> Path:
        self.images_file.write_text(
            json.dumps([i.model_dump() for i in imgs], indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return self.images_file

    def read_images(self) -> list[RenderedImage]:
        if not self.images_file.exists():
            raise FileNotFoundError(f"images.json fehlt in {self.path.name} -- Stufe 5 fehlt")
        raw = json.loads(self.images_file.read_text(encoding="utf-8"))
        return [RenderedImage.model_validate(r) for r in raw]

    def add_cost(self, entry: CostEntry) -> None:
        with self.costs_file.open("a", encoding="utf-8") as fh:
            fh.write(entry.model_dump_json() + "\n")

    def read_costs(self) -> list[CostEntry]:
        if not self.costs_file.exists():
            return []
        out = []
        for line in self.costs_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                out.append(CostEntry.model_validate_json(line))
        return out

    def __repr__(self) -> str:  # pragma: no cover
        return f"Project({self.path.name})"


# ---------------------------------------------------------------------------
# Wegwerfen
# ---------------------------------------------------------------------------

PAPIERKORB = ".papierkorb"


def in_papierkorb(pfad: Path, ausgabe: Path) -> Path:
    """Ein Projekt wegraeumen -- verschieben, nicht loeschen.

    In einem Projektordner stecken schnell 25 Minuten Rechenzeit: fuenf Bilder
    zu je vier bis fuenf Minuten, dazu Sprecherspur und Montage. Ein
    Fehlklick in einer Liste darf das nicht endgueltig kosten.

    Bevorzugt wird der Papierkorb des Systems, weil man ihn kennt und dort
    aufraeumt, ohne dass es jemand erklaeren muss. Er ist aber nicht
    verlaesslich erreichbar: Auf macOS schuetzt ihn der Datenschutz, und ob ein
    aus dem Terminal gestarteter Prozess hineinschreiben darf, haengt daran,
    welche Rechte das Terminal bekommen hat. Deshalb wird der Fehlversuch
    aufgefangen, statt den Nutzer mit einem Serverfehler stehen zu lassen --
    dann bleibt der Ordner unter ``output/.papierkorb/`` liegen. Immer noch
    wiederherstellbar, nur unauffaelliger.

    Der Zeitstempel im Namen verhindert, dass ein zweites Wegwerfen desselben
    Projekts das erste ueberschreibt.
    """
    stempel = datetime.now().strftime("%Y%m%d-%H%M%S")
    name = f"{pfad.name}-{stempel}"

    system = Path.home() / ".Trash"
    if system.is_dir():
        try:
            return Path(shutil.move(str(pfad), str(system / name)))
        except OSError as exc:
            log.warning(
                "Systempapierkorb nicht beschreibbar -- weiche auf den Projektordner aus",
                grund=str(exc),
            )

    eigener = ausgabe / PAPIERKORB
    eigener.mkdir(parents=True, exist_ok=True)
    return Path(shutil.move(str(pfad), str(eigener / name)))
