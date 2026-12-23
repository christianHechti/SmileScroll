"""Zahlen der eigenen Videos abholen, statt sie in Studio abzulesen.

YouTube liefert sie ueber zwei Schnittstellen, beide mit dem Zugang, der
auch hochlaedt (Rechte ``youtube.readonly`` und ``yt-analytics.readonly``,
seit 23.11.2026 Teil der Anmeldung):

- **Data API v3**: alle Uploads des Kanals mit Titel, Zeitpunkt, Laenge und
  den oeffentlichen Zaehlern (Aufrufe, Likes, Kommentare).
- **Analytics API**: je Video Wiedergabedauer und Anteil gesehen. Den Wert
  "angesehen statt weggewischt" aus Studio gibt es dort nicht.

TikTok fehlt mit Absicht: Die App hat nur ``video.upload``, die Zahlen
braeuchten die Display-API (``video.list``) und damit eine neue Pruefung
durch TikTok (docs/backlog.md, "Prompt nach gemessenen Zahlen").

Jeder Abruf wird als Momentaufnahme unter ``output/zahlen/`` gespeichert --
so laesst sich spaeter sehen, wie ein Video gewachsen ist. Der Ordner ist
nicht im Repository: Die Zahlen gehoeren dem Kanal, nicht dem Code.
"""

from __future__ import annotations

import json
import statistics
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

import httpx

from .errors import UploadError
from .log import get
from .project import Project

log = get(__name__)

DATA = "https://www.googleapis.com/youtube/v3"
ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
# Was die Analytics-API je Video liefern soll. engagedViews kam 2025 dazu
# und wird getrennt gefragt: Kennt die API eine Kennzahl nicht, scheitert
# die ganze Abfrage.
KENNZAHLEN = (
    "views",
    "averageViewDuration",
    "averageViewPercentage",
    "likes",
    "shares",
    "subscribersGained",
)
ZUSATZ = ("engagedViews",)
# Das erste hochgeladene Video des Kanals liegt danach; frueher schadet nicht.
ANALYTICS_START = "2025-01-01"


@dataclass
class VideoZahlen:
    video_id: str
    titel: str
    veroeffentlicht: str  # ISO, UTC
    dauer_s: float
    aufrufe: int
    likes: int
    kommentare: int
    # Aus der Analytics-API; None, wenn sie (noch) nichts liefert.
    analytics: dict[str, float] = field(default_factory=dict)
    # Aus dem Projektordner, wenn das Video von hier hochgeladen wurde.
    projekt: str = ""
    prompt_fassung: str = ""
    rueckblick: bool = False

    def alter_tage(self, jetzt: datetime) -> float:
        return (jetzt - datetime.fromisoformat(self.veroeffentlicht)).total_seconds() / 86400


def _dauer_s(iso: str) -> float:
    """ISO-8601-Dauer wie PT1M3S in Sekunden. Shorts kommen ohne Stunden aus,
    Stunden werden trotzdem gelesen."""
    rest = iso.removeprefix("PT")
    s = 0.0
    zahl = ""
    for z in rest:
        if z.isdigit() or z == ".":
            zahl += z
            continue
        s += float(zahl or 0) * {"H": 3600, "M": 60, "S": 1}.get(z, 0)
        zahl = ""
    return s


def _get(client: httpx.Client, url: str, token: str, params: dict, was: str) -> dict:
    antwort = client.get(url, params=params, headers={"Authorization": f"Bearer {token}"})
    if antwort.status_code == 403 and "insufficient" in antwort.text.lower():
        raise UploadError(
            f"{was}: Der YouTube-Zugang darf keine Zahlen lesen.",
            hint="In den Einstellungen neu verbinden -- die Anmeldung fragt seit "
            "23.11.2026 nach den Leserechten.",
        )
    if antwort.status_code >= 400:
        raise UploadError(f"{was}: HTTP {antwort.status_code}", hint=antwort.text[:300])
    return antwort.json()


def video_ids(client: httpx.Client, token: str) -> list[str]:
    """Alle Uploads des Kanals, neueste zuerst -- auch geplante und private."""
    kanal = _get(
        client, f"{DATA}/channels", token, {"part": "contentDetails", "mine": "true"}, "Kanal lesen"
    )
    if not kanal.get("items"):
        raise UploadError("Zum YouTube-Zugang gehört kein Kanal.")
    liste = kanal["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    ids: list[str] = []
    seite = ""
    while True:
        params = {"part": "contentDetails", "playlistId": liste, "maxResults": 50}
        if seite:
            params["pageToken"] = seite
        antwort = _get(client, f"{DATA}/playlistItems", token, params, "Uploads lesen")
        ids += [i["contentDetails"]["videoId"] for i in antwort.get("items", [])]
        seite = antwort.get("nextPageToken", "")
        if not seite:
            return ids


def videos(client: httpx.Client, token: str, ids: list[str]) -> list[VideoZahlen]:
    """Oeffentliche Zaehler je Video, in Fuenfzigerpaketen (Grenze der API).

    Geplante Videos, die noch nicht oeffentlich sind, fallen heraus: Sie
    haben noch keine Zuschauer, und ihr publishedAt ist der Upload."""
    out: list[VideoZahlen] = []
    for i in range(0, len(ids), 50):
        antwort = _get(
            client,
            f"{DATA}/videos",
            token,
            {"part": "snippet,statistics,contentDetails,status", "id": ",".join(ids[i : i + 50])},
            "Videos lesen",
        )
        for v in antwort.get("items", []):
            if v.get("status", {}).get("privacyStatus") != "public":
                continue
            st = v.get("statistics", {})
            out.append(
                VideoZahlen(
                    video_id=v["id"],
                    titel=v["snippet"]["title"],
                    veroeffentlicht=v["snippet"]["publishedAt"].replace("Z", "+00:00"),
                    dauer_s=_dauer_s(v["contentDetails"]["duration"]),
                    aufrufe=int(st.get("viewCount", 0)),
                    likes=int(st.get("likeCount", 0)),
                    kommentare=int(st.get("commentCount", 0)),
                )
            )
    return out


def analytics(client: httpx.Client, token: str, bis: date) -> dict[str, dict[str, float]]:
    """Kennzahlen je Video seit Kanalbeginn. Leer, wenn die API nichts liefert.

    Die Analytics-API hinkt zwei bis drei Tage hinterher -- ganz neue Videos
    fehlen hier, obwohl die Data API schon Aufrufe zaehlt."""

    def abfrage(kennzahlen: tuple[str, ...]) -> dict[str, dict[str, float]]:
        antwort = _get(
            client,
            ANALYTICS,
            token,
            {
                "ids": "channel==MINE",
                "startDate": ANALYTICS_START,
                "endDate": bis.isoformat(),
                "dimensions": "video",
                "metrics": ",".join(kennzahlen),
                "sort": "-views" if "views" in kennzahlen else f"-{kennzahlen[0]}",
                "maxResults": 200,
            },
            "Analytics lesen",
        )
        namen = [k["name"] for k in antwort.get("columnHeaders", [])]
        return {z[0]: dict(zip(namen[1:], z[1:], strict=True)) for z in antwort.get("rows", [])}

    werte = abfrage(KENNZAHLEN)
    try:
        for vid, extra in abfrage(ZUSATZ).items():
            werte.setdefault(vid, {}).update(extra)
    except UploadError as e:
        log.info("Analytics: Zusatzkennzahl nicht verfuegbar", grund=e.message)
    return werte


def projekte_zuordnen(zahlen: list[VideoZahlen], ausgabe: Path) -> None:
    """Projekt und Prompt-Fassung an die Videos haengen, die von hier kamen.

    Zugeordnet wird ueber die video_id aus state.json. Von Hand
    hochgeladene Videos (vor 24.09.2026) bleiben ohne Projekt."""
    nach_id: dict[str, Path] = {}
    if ausgabe.exists():
        for d in ausgabe.iterdir():
            if not (d / "state.json").exists():
                continue
            eintrag = Project(d).read_state().veroeffentlicht.get("youtube")
            if eintrag and eintrag.video_id:
                nach_id[eintrag.video_id] = d
    for z in zahlen:
        d = nach_id.get(z.video_id)
        if d is None:
            z.rueckblick = "gute Nachrichten der Woche" in z.titel
            continue
        z.projekt = d.name
        z.rueckblick = "rueckblick" in d.name
        skript = d / "script.json"
        if skript.exists():
            try:
                z.prompt_fassung = str(
                    json.loads(skript.read_text("utf-8")).get("prompt_fassung") or ""
                )
            except (OSError, json.JSONDecodeError):
                pass


def abholen(
    client: httpx.Client, token: str, ausgabe: Path, heute: date | None = None
) -> list[VideoZahlen]:
    heute = heute or date.today()
    zahlen = videos(client, token, video_ids(client, token))
    try:
        werte = analytics(client, token, heute)
    except UploadError as e:
        # Die oeffentlichen Zaehler sind auch allein etwas wert.
        log.warning("Analytics nicht gelesen", grund=e.message)
        werte = {}
    for z in zahlen:
        z.analytics = werte.get(z.video_id, {})
    projekte_zuordnen(zahlen, ausgabe)
    return zahlen


def speichern(zahlen: list[VideoZahlen], ordner: Path, jetzt: datetime | None = None) -> Path:
    jetzt = jetzt or datetime.now(UTC)
    ordner.mkdir(parents=True, exist_ok=True)
    pfad = ordner / f"youtube-{jetzt:%Y-%m-%d-%H%M}.json"
    pfad.write_text(
        json.dumps(
            {"abgerufen": jetzt.isoformat(), "videos": [asdict(z) for z in zahlen]},
            indent=1,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return pfad


def geblieben_prozent(z: VideoZahlen) -> float | None:
    """Engaged Views je Aufruf, beides aus der Analytics-API und damit vom
    selben Stand. None, wenn eins fehlt oder es noch keine Aufrufe gibt."""
    aufrufe = z.analytics.get("views")
    engagiert = z.analytics.get("engagedViews")
    if not aufrufe or engagiert is None:
        return None
    return 100 * engagiert / aufrufe


@dataclass
class Gruppe:
    name: str
    anzahl: int
    median_aufrufe: float
    median_gesehen_prozent: float | None
    # Anteil der Aufrufe, die ueber die ersten Sekunden hinausgingen. Der beste
    # Ersatz per API fuer "angesehen statt weggewischt" aus Studio, aber nicht
    # derselbe Wert.
    median_geblieben_prozent: float | None = None
    # Videos, die in der ersten Testgruppe steckengeblieben sind.
    unter_100: int = 0


def nach_fassung(zahlen: list[VideoZahlen], jetzt: datetime, min_alter_tage: float) -> list[Gruppe]:
    """Median je Prompt-Fassung, nur Kurzvideos, die alt genug sind.

    Median, weil einzelne Ausreisser (1.483 neben 2) jeden Mittelwert
    bestimmen wuerden (Abschnitt 51 in docs/projektstand.md)."""
    gruppen: dict[str, list[VideoZahlen]] = {}
    for z in zahlen:
        if z.rueckblick or z.alter_tage(jetzt) < min_alter_tage:
            continue
        name = f"v{z.prompt_fassung}" if z.prompt_fassung else "ohne Angabe"
        gruppen.setdefault(name, []).append(z)
    out = []
    for name, vs in sorted(gruppen.items()):
        prozente = [
            v.analytics["averageViewPercentage"]
            for v in vs
            if "averageViewPercentage" in v.analytics
        ]
        geblieben = [p for v in vs if (p := geblieben_prozent(v)) is not None]
        out.append(
            Gruppe(
                name,
                len(vs),
                statistics.median(v.aufrufe for v in vs),
                statistics.median(prozente) if prozente else None,
                statistics.median(geblieben) if geblieben else None,
                sum(v.aufrufe < 100 for v in vs),
            )
        )
    return out
