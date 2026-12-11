"""Gemeinsame Testdaten.

Stufen 1--3 werden mit gemockten API-Antworten geprueft, Stufen 4--6 mit
echten ffmpeg-Laeufen auf kurzen Dateien.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from goodnews_shorts.config import AutopilotCfg, Style
from goodnews_shorts.models import Article, Script, Segment, SegmentRole

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def style() -> Style:
    s = Style.load(REPO / "style.yaml")
    # Der Autopilot laedt hoch und fragt den Bildserver -- in Tests nur, wo
    # ein Test ihn ausdruecklich einschaltet. Tests gehen nicht ins Netz.
    s.autopilot = AutopilotCfg()
    return s


@pytest.fixture
def article() -> Article:
    return Article(
        url="https://example.org/saiga",
        title="Saiga-Antilope nicht mehr vom Aussterben bedroht",
        text=(
            "Die Weltnaturschutzunion IUCN hat die Saiga-Antilope auf der Roten Liste "
            "von 'vom Aussterben bedroht' auf 'potenziell gefährdet' herabgestuft. "
            "Der Bestand in Kasachstan wuchs von rund 39.000 Tieren im Jahr 2005 auf "
            "über 1,9 Millionen. Es ist eine der erfolgreichsten Erholungen eines "
            "Landsäugetiers, die je verzeichnet wurden. Möglich wurde sie durch "
            "zwei Jahrzehnte Arbeit der kasachischen Regierung, von Forschungs"
            "organisationen und nationalen wie internationalen Naturschutzverbänden. "
            "In den frühen 1990er Jahren lebten schätzungsweise eine Million Saigas "
            "in Russland und Zentralasien. Nach dem Zusammenbruch der Sowjetunion "
            "dezimierte Wilderei die Bestände auf etwa sechs Prozent."
        ),
        author="FZS",
        published=datetime(2023, 12, 11).date(),
        sitename="fzs.org",
        image_captions=["Eine Herde Saiga-Antilopen in der kasachischen Steppe."],
        fetched_at=datetime.now(),
    )


def make_script(**overrides) -> Script:
    """Ein strukturell gueltiges Skript. Einzelne Felder ueberschreibbar."""
    segments = [
        Segment(
            index=1,
            role=SegmentRole.HOOK,
            text="Eine Art kehrt zurück, und niemand hat es gemerkt.",
            image_prompt="wide steppe at dawn, low horizon, dry grass, vast sky",
        ),
        Segment(
            index=2,
            role=SegmentRole.SITUATION,
            text=(
                "In den frühen Neunzigern lebte eine Million Saigas. "
                "Nach der Sowjetunion dezimierte Wilderei sie auf sechs Prozent."
            ),
            image_prompt="empty steppe under grey sky, scattered bones, cold light",
        ),
        Segment(
            index=3,
            role=SegmentRole.TURN,
            text=(
                "Dann kam der Schutz. Von 39.000 Tieren 2005 auf über 1,9 Millionen heute."
            ),
            image_prompt="large herd of antelope moving across open grassland, aerial view",
        ),
        Segment(
            index=4,
            role=SegmentRole.CONTEXT,
            text=(
                "Die Weltnaturschutzunion nennt es eine der erfolgreichsten "
                "Erholungen überhaupt. Zwei Jahrzehnte Arbeit."
            ),
            image_prompt="rolling steppe hills in warm afternoon light, animals grazing",
        ),
        # Der Schluss laesst etwas stehen, statt die Nachricht zurueckzunehmen
        # -- so verlangt es prompts/script_system.md seit v4.
        Segment(
            index=5,
            role=SegmentRole.PUNCHLINE,
            text=(
                "Zwanzig Jahre zuvor stand sie auf der Liste der vom Aussterben "
                "bedrohten Arten. Heute nicht mehr."
            ),
            image_prompt="a single antelope grazing on sunlit grassland, calm composition",
            punchline=True,
        ),
    ]
    data = dict(
        slug="saiga-antilope-rote-liste",
        title="Die Rückkehr der Saiga-Antilope",
        description="Wie eine fast ausgestorbene Art in zwanzig Jahren zurückkam.",
        hashtags=["artenschutz", "gutenachrichten", "saiga", "kasachstan"],
        segments=segments,
        source_url="https://example.org/saiga",
        source_title="Saiga-Antilope nicht mehr vom Aussterben bedroht",
        generated_at=datetime.now(),
    )
    data.update(overrides)
    return Script(**data)


@pytest.fixture
def script() -> Script:
    return make_script()
