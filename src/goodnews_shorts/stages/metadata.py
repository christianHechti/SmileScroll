"""metadata.yaml -- was beim Hochladen in die Felder kommt.

Diese Datei ist die Vorlage zum Kopieren -- und die Checkliste, damit die
Kennzeichnung nicht vergessen wird. Der Knopf "Veroeffentlichen" liest Titel,
Beschreibung und Hashtags ebenfalls von hier (siehe ``veroeffentlichen``).

Kennzeichnung und Beschreibungstext sind zweierlei. Die Plattformen wollen ein
gesetztes Feld im Upload-Dialog, nicht einen Satz im Fliesstext; der Satz
erfuellt keine Pflicht und steht deshalb nicht mehr in der Beschreibung. Die
Checkliste je Plattform bleibt.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from ..config import Style
from ..log import get
from ..models import Article, PlatformChecklist, Script, Timeline, VideoMetadata

log = get(__name__)


def _checklists() -> list[PlatformChecklist]:
    return [
        PlatformChecklist(
            platform="YouTube Shorts",
            ai_disclosure=(
                "Im Upload-Dialog unter 'Altered or synthetic content' angeben, dass "
                "realistisch wirkende Szenen synthetisch erzeugt wurden."
            ),
            steps=[
                "Titel und Beschreibung aus dieser Datei uebernehmen",
                "Quellenlink in die erste Zeile der Beschreibung",
                "Hinweis auf synthetische Inhalte setzen (Pflichtangabe)",
                "Als 'Nicht fuer Kinder gemacht' einstufen, falls zutreffend",
                "Untertitel: subtitles.srt hochladen (zusaetzlich zu den eingebrannten)",
                "Sichtbarkeit pruefen: Text im mittleren Band, nichts unter dem Fortschrittsbalken",
            ],
        ),
        PlatformChecklist(
            platform="TikTok",
            ai_disclosure=(
                "Beim Posten das Label 'AI-generated' setzen. TikTok kennzeichnet "
                "erkannte KI-Inhalte sonst selbst -- besser selbst deklarieren."
            ),
            steps=[
                "Beschreibung aus dieser Datei uebernehmen, Hashtags anhaengen",
                "AI-generated-Label aktivieren (Pflichtangabe)",
                "Quellenlink in die Beschreibung oder in den ersten Kommentar",
                "Keine Musik aus der TikTok-Bibliothek hinzufuegen -- das Musikbett ist im Video",
                "Vorschau pruefen: Buttonleiste rechts verdeckt keinen Text",
            ],
        ),
    ]


def _hashtags(kanal: list[str], skript: list[str]) -> list[str]:
    """Die Kanal-Hashtags zuerst, dann die des Skripts -- ohne Doppelte.

    Zuerst, weil hinten gekuerzt wird: YouTube nimmt Tags nur bis 500 Zeichen
    an. Doppelte zaehlen ohne Gross- und Kleinschreibung; schreibt das Skript
    selbst '#GuteNachrichten', steht es nicht zweimal da.
    """
    gesehen: set[str] = set()
    out: list[str] = []
    for h in [*kanal, *skript]:
        h = h.lstrip("#")
        if h and h.lower() not in gesehen:
            gesehen.add(h.lower())
            out.append(h)
    return out


def build(
    script: Script,
    article: Article,
    timeline: Timeline,
    style: Style,
) -> VideoMetadata:
    beschreibung = script.description
    # Der Wochenrueckblick hat keinen eigenen Artikel; seine Quellen stehen
    # schon in der Beschreibung, eine je Nachricht.
    if article.url:
        beschreibung += f"\n\nQuelle: {article.title} -- {article.url}"
    if style.channel.unterstuetzung:
        beschreibung += f"\n\n{style.channel.unterstuetzung}"
    if style.channel.name:
        beschreibung += f"\n\n{style.channel.name}"
    # Bewusst kein Hinweis auf KI im Beschreibungstext. Was die Plattformen
    # verlangen, ist das Kennzeichen im Upload-Dialog -- ein Satz in der
    # Beschreibung ersetzt es nicht und wird von ihnen auch nicht gelesen.
    # Die Checkliste unter 'kennzeichnung' bleibt deshalb bestehen.
    # Die Namensnennung steht in der Beschreibung, nicht in einer Fussnote:
    # Bei CC-BY faellt die Lizenz weg, wenn sie fehlt -- und beim Upload
    # kopiert man diesen Text am Stueck.
    if style.audio.music_credit:
        beschreibung += f"\n\nMusik: {style.audio.music_credit}"

    return VideoMetadata(
        title=script.title,
        description=beschreibung,
        hashtags=_hashtags(style.channel.hashtags, script.hashtags),
        source_url=article.url,
        source_title=article.title,
        source_author=article.author,
        source_published=article.published,
        duration_s=round(timeline.video_duration_s, 2),
        checklists=_checklists(),
    )


def write(meta: VideoMetadata, path: Path) -> Path:
    data = {
        "titel": meta.title,
        "beschreibung": meta.description,
        "hashtags": meta.hashtags,
        "laenge_s": meta.duration_s,
        "quelle": {
            "titel": meta.source_title,
            "url": meta.source_url,
            "autor": meta.source_author,
            "datum": meta.source_published.isoformat() if meta.source_published else None,
        },
        "kennzeichnung": [
            {
                "plattform": c.platform,
                "ki_hinweis": c.ai_disclosure,
                "schritte": c.steps,
            }
            for c in meta.checklists
        ],
    }
    kopf = (
        "# Zum Kopieren in die Uploadfelder.\n"
        "# Die Kennzeichnung ist keine Empfehlung, sondern Pflicht auf beiden Plattformen.\n\n"
    )
    path.write_text(
        kopf + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=88),
        encoding="utf-8",
    )
    log.debug("Metadaten geschrieben", datei=path.name)
    return path
