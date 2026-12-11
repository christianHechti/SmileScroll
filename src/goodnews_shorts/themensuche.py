"""Themensuche: Schlagzeilen aus Feeds, bewertet vom Sprachmodell.

Ablauf: Feeds abrufen (style.yaml, themensuche.feeds), zu alte Meldungen und
schon verwendete Links aussortieren, Themen der letzten Wochen per
Stichwortvergleich (themen.py) ausschliessen, den Rest stapelweise vom
Sprachmodell nach prompts/themen_bewertung.md bewerten lassen. Heraus kommt
eine Vorschlagsliste unter themensuche.ablage; weiter geht es von Hand mit
'shorts make <link>'.

Ein Feed, der nicht antwortet, kippt nicht den ganzen Lauf -- er steht als
Fehler in der Liste. Bewertet wird nur, was ein Mensch danach noch einmal
ansieht; die Punkte entscheiden nichts allein.
"""

from __future__ import annotations

import html
import json
import re
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Literal
from xml.etree import ElementTree

import httpx
from pydantic import BaseModel, Field

from .config import FeedCfg, Style
from .errors import ExtractionError, PaywallError, RobotsDisallowed, ShortsError
from .llm import structured
from .log import get
from .project import Project, slugify
from .themen import stichwoerter

log = get(__name__)

ATOM = "{http://www.w3.org/2005/Atom}"
# Anriss je Meldung, damit ein Stapel in den Kontext des Modells passt.
ANRISS_ZEICHEN = 300
KENNUNG = "goodnews-shorts/0.1 (Themensuche)"


class Meldung(BaseModel):
    titel: str
    url: str
    quelle: str
    sprache: str
    datum: datetime | None = None
    anriss: str = ""


class Bewertung(BaseModel):
    nr: int
    punkte: int = Field(ge=0, le=10)
    art: Literal["daten", "menschen", "keins"]
    grund: str


class Bewertungen(BaseModel):
    bewertungen: list[Bewertung]


class Kandidat(BaseModel):
    meldung: Meldung
    punkte: int
    art: str
    grund: str
    # Gesetzt, wenn die Themensuche das Projekt samt Skript angelegt hat.
    projekt: str = ""


class Verworfen(BaseModel):
    """Ein Vorschlag, aus dem kein Skript wurde -- und warum."""

    kandidat: Kandidat
    art: Literal["Bezahlschranke", "robots.txt", "Abruf", "Skript"]
    grund: str


class Themenliste(BaseModel):
    erstellt: datetime
    modell: str
    gelesen: int = 0
    bewertet: int = 0
    kandidaten: list[Kandidat] = Field(default_factory=list)
    aussortiert: dict[str, int] = Field(default_factory=dict)
    feedfehler: dict[str, str] = Field(default_factory=dict)
    verworfen: list[Verworfen] = Field(default_factory=list)


# --- Feeds lesen -----------------------------------------------------------


def _text(el: ElementTree.Element | None) -> str:
    if el is None:
        return ""
    roh = "".join(el.itertext())
    ohne_tags = re.sub(r"<[^>]+>", " ", html.unescape(roh))
    return re.sub(r"\s+", " ", ohne_tags).strip()


def _datum(wert: str) -> datetime | None:
    wert = wert.strip()
    if not wert:
        return None
    try:
        d = parsedate_to_datetime(wert)  # RSS: RFC 822
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(wert.replace("Z", "+00:00"))  # Atom: ISO 8601
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def feed_lesen(xml: str | bytes, feed: FeedCfg) -> list[Meldung]:
    """RSS 2.0 und Atom. Eintraege ohne Titel oder Link fallen weg."""
    wurzel = ElementTree.fromstring(xml)
    out: list[Meldung] = []

    for item in wurzel.iter("item"):  # RSS
        titel, link = _text(item.find("title")), _text(item.find("link"))
        if titel and link:
            out.append(
                Meldung(
                    titel=titel,
                    url=link,
                    quelle=feed.name,
                    sprache=feed.sprache,
                    datum=_datum(_text(item.find("pubDate"))),
                    anriss=_text(item.find("description"))[:ANRISS_ZEICHEN],
                )
            )

    for entry in wurzel.iter(f"{ATOM}entry"):  # Atom
        titel = _text(entry.find(f"{ATOM}title"))
        links = entry.findall(f"{ATOM}link")
        link = next(
            (lk.get("href", "") for lk in links if lk.get("rel", "alternate") == "alternate"),
            "",
        )
        if titel and link:
            datum = _text(entry.find(f"{ATOM}published")) or _text(entry.find(f"{ATOM}updated"))
            anriss = _text(entry.find(f"{ATOM}summary")) or _text(entry.find(f"{ATOM}content"))
            out.append(
                Meldung(
                    titel=titel,
                    url=link,
                    quelle=feed.name,
                    sprache=feed.sprache,
                    datum=_datum(datum),
                    anriss=anriss[:ANRISS_ZEICHEN],
                )
            )
    return out


def _laden(url: str, name: str, timeout: float) -> httpx.Response:
    try:
        r = httpx.get(url, timeout=timeout, follow_redirects=True, headers={"User-Agent": KENNUNG})
    except httpx.HTTPError as exc:
        raise ShortsError(f"{name}: nicht erreichbar ({type(exc).__name__})") from exc
    if r.status_code != 200:
        raise ShortsError(f"{name}: HTTP {r.status_code}")
    return r


# Eine Einzelmeldung auf einer Sammelseite: Ueberschrift als Link auf die
# Originalquelle, darunter optional ein Anriss. So aufgebaut bei Squirrel
# News (WordPress, 09.11.2026).
_SAMMEL = re.compile(
    r'<h2[^>]*>\s*<a[^>]+href="(?P<url>https?://[^"]+)"[^>]*>(?P<titel>.*?)</a>\s*</h2>'
    r'(?:\s*<p[^>]*class="news-teaser"[^>]*>(?P<anriss>.*?)</p>)?',
    re.S,
)


def sammelseite_lesen(seite: str, ausgabe: Meldung) -> list[Meldung]:
    """Die Einzelmeldungen einer Sammelausgabe, ohne Links auf die Seite selbst."""
    eigen = re.sub(r"^https?://([^/]+).*$", r"\1", ausgabe.url)
    out = []
    for m in _SAMMEL.finditer(seite):
        url = html.unescape(m.group("url"))
        titel = _text(ElementTree.fromstring(f"<x>{_sauber(m.group('titel'))}</x>"))
        if not titel or eigen in url:
            continue
        anriss = _sauber(m.group("anriss") or "")
        out.append(
            ausgabe.model_copy(
                update={
                    "titel": titel,
                    "url": url,
                    "anriss": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", anriss)).strip()[
                        :ANRISS_ZEICHEN
                    ],
                }
            )
        )
    return out


def _sauber(fetzen: str) -> str:
    """HTML-Fetzen zu Text, ohne dass ein fehlerhaftes Tag den Parser stoert."""
    return html.escape(html.unescape(re.sub(r"<[^>]+>", " ", fetzen)), quote=False)


def abrufen(feed: FeedCfg, timeout: float, seit: datetime | None = None) -> list[Meldung]:
    r = _laden(feed.url, feed.name, timeout)
    try:
        meldungen = feed_lesen(r.content, feed)
    except ElementTree.ParseError as exc:
        raise ShortsError(f"{feed.name}: kein lesbarer Feed ({exc})") from exc
    if not feed.sammelausgabe:
        return meldungen

    einzeln: list[Meldung] = []
    for ausgabe in meldungen:
        if seit and ausgabe.datum and ausgabe.datum < seit:
            continue  # Seite gar nicht erst laden
        try:
            seite = _laden(ausgabe.url, feed.name, timeout).text
        except ShortsError as exc:
            log.warning("Sammelausgabe nicht gelesen", ausgabe=ausgabe.url, grund=exc.message)
            continue
        teile = sammelseite_lesen(seite, ausgabe)
        log.info("Sammelausgabe zerlegt", feed=feed.name, meldungen=len(teile))
        einzeln.extend(teile)
    return einzeln


# --- Aussortieren ------------------------------------------------------------


def _normal(url: str) -> str:
    """Link ohne Abfrageteil, Anker und Schraegstrich am Ende."""
    return re.sub(r"[?#].*$", "", url.strip()).rstrip("/").lower()


def bisherige_projekte(
    ausgabe: Path, tage: int, jetzt: datetime
) -> tuple[set[str], list[tuple[str, set[str]]]]:
    """Alle je verwendeten Links -- und die Stichwoerter der juengeren Projekte."""
    links: set[str] = set()
    juengere: list[tuple[str, set[str]]] = []
    grenze = jetzt - timedelta(days=tage)
    for d in sorted(ausgabe.glob("*")):
        if not (d / "state.json").exists():
            continue
        p = Project(d)
        zustand = p.read_state()
        if zustand.source_url:
            links.add(_normal(zustand.source_url))
        if "rueckblick" in zustand.notes or tage <= 0:
            continue
        erstellt = zustand.created_at
        if erstellt and erstellt.replace(tzinfo=None) >= grenze.replace(tzinfo=None):
            text = " ".join(
                str(_feld(datei, feld))
                for datei, feld in (
                    (p.script_file, "title"),
                    (p.article_file, "title"),
                    (p.script_file, "ranking_titel"),
                )
            )
            juengere.append((d.name, stichwoerter(text)))
    return links, juengere


def _feld(pfad: Path, feld: str) -> str:
    try:
        return str(json.loads(pfad.read_text(encoding="utf-8")).get(feld) or "")
    except (OSError, ValueError):
        return ""


def aussortieren(
    meldungen: list[Meldung],
    *,
    links: set[str],
    juengere: list[tuple[str, set[str]]],
    alter_tage: int,
    gemeinsam: int,
    jetzt: datetime,
) -> tuple[list[Meldung], dict[str, int]]:
    """Was gar nicht erst zur Bewertung geht. Zaehlt die Gruende mit."""
    grenze = jetzt - timedelta(days=alter_tage)
    gruende = {"zu alt": 0, "Link schon verwendet": 0, "Thema schon dran": 0, "doppelt": 0}
    gesehen: set[str] = set()
    out = []
    for m in meldungen:
        url = _normal(m.url)
        if m.datum and m.datum < grenze:
            gruende["zu alt"] += 1
        elif url in links:
            gruende["Link schon verwendet"] += 1
        elif url in gesehen:
            gruende["doppelt"] += 1
        elif gemeinsam > 0 and any(
            len(stichwoerter(m.titel) & woerter) >= gemeinsam for _, woerter in juengere
        ):
            gruende["Thema schon dran"] += 1
        else:
            gesehen.add(url)
            out.append(m)
    return out, {k: v for k, v in gruende.items() if v}


# --- Bewerten ----------------------------------------------------------------


def _stapeltext(stapel: list[Meldung]) -> str:
    zeilen = []
    for i, m in enumerate(stapel, start=1):
        zeilen.append(f"{i}. [{m.quelle}, {m.sprache}] {m.titel}")
        if m.anriss:
            zeilen.append(f"   {m.anriss}")
    return "\n".join(zeilen)


def bewerten(
    meldungen: list[Meldung], style: Style, *, on_cost=None, fortschritt=None
) -> list[Kandidat]:
    cfg = style.themensuche
    prompt = style.asset(cfg.prompt)
    if not prompt.exists():
        raise ShortsError(f"Bewertungsprompt fehlt: {prompt}")
    system = prompt.read_text(encoding="utf-8")

    out: list[Kandidat] = []
    stapel_liste = [
        meldungen[i : i + cfg.stapel] for i in range(0, len(meldungen), cfg.stapel)
    ]
    while stapel_liste:
        stapel = stapel_liste.pop(0)
        try:
            antwort = structured(
                schema=Bewertungen,
                system=system,
                user=f"Bewerte diese {len(stapel)} Schlagzeilen.\n\n{_stapeltext(stapel)}",
                model=style.llm.model,
                max_tokens=cfg.max_tokens,
                stage="themen",
                on_cost=on_cost,
                cfg=style.llm,
            )
        except ShortsError as exc:
            # Abgeschnitten oder Schema verfehlt: halbiert noch einmal, statt
            # den ganzen Lauf zu verlieren. Ein einzelner Fehlschlag fehlt.
            if len(stapel) > 1:
                log.warning("Stapel halbiert", schlagzeilen=len(stapel), grund=exc.message)
                mitte = len(stapel) // 2
                stapel_liste[:0] = [stapel[:mitte], stapel[mitte:]]
            else:
                log.warning("Schlagzeile nicht bewertet", titel=stapel[0].titel,
                            grund=exc.message)
            continue
        fehlend = len(stapel)
        for b in antwort.bewertungen:
            if 1 <= b.nr <= len(stapel):
                out.append(Kandidat(meldung=stapel[b.nr - 1], punkte=b.punkte, art=b.art,
                                    grund=b.grund))
                fehlend -= 1
        if fehlend > 0:
            log.warning("Nicht alle Schlagzeilen bewertet", fehlend=fehlend)
        log.info("Stapel bewertet", schlagzeilen=len(stapel))
        if fortschritt:
            fortschritt(f"{len(out)} von {len(meldungen)} Schlagzeilen bewertet")
    return out


def _themen_verschieden(kandidaten: list[Kandidat], gemeinsam: int) -> list[Kandidat]:
    """Dieselbe Geschichte aus zwei Feeds nur einmal -- die besser bewertete."""
    behalten: list[Kandidat] = []
    for k in kandidaten:
        eigene = stichwoerter(k.meldung.titel)
        if gemeinsam > 0 and any(
            len(eigene & stichwoerter(b.meldung.titel)) >= gemeinsam for b in behalten
        ):
            continue
        behalten.append(k)
    return behalten


# --- Ganzer Lauf ---------------------------------------------------------------


def suchen(
    style: Style,
    ausgabe: Path,
    *,
    bewerten_lassen: bool = True,
    jetzt: datetime | None = None,
    on_cost=None,
    fortschritt=None,
) -> Themenliste:
    """``fortschritt`` bekommt kurze Zwischenmeldungen (fuer die Oberflaeche)."""
    cfg = style.themensuche
    if not cfg.feeds:
        raise ShortsError("Keine Feeds eingetragen.", hint="style.yaml, themensuche.feeds")
    jetzt = jetzt or datetime.now(UTC)

    liste = Themenliste(erstellt=jetzt, modell=style.llm.model if bewerten_lassen else "")
    alle: list[Meldung] = []
    for feed in cfg.feeds:
        try:
            meldungen = abrufen(feed, cfg.timeout_s, jetzt - timedelta(days=cfg.alter_tage))
        except ShortsError as exc:
            liste.feedfehler[feed.name] = exc.message
            log.warning("Feed nicht gelesen", feed=feed.name, grund=exc.message)
            continue
        log.info("Feed gelesen", feed=feed.name, meldungen=len(meldungen))
        if fortschritt:
            fortschritt(f"{feed.name}: {len(meldungen)} Meldungen")
        alle.extend(meldungen)
    liste.gelesen = len(alle)

    links, juengere = bisherige_projekte(ausgabe, style.wiederholung.tage, jetzt)
    uebrig, liste.aussortiert = aussortieren(
        alle,
        links=links,
        juengere=juengere,
        alter_tage=cfg.alter_tage,
        gemeinsam=style.wiederholung.gemeinsame_stichwoerter,
        jetzt=jetzt,
    )
    if not bewerten_lassen:
        liste.kandidaten = [Kandidat(meldung=m, punkte=0, art="", grund="") for m in uebrig]
        return liste

    bewertet = bewerten(uebrig, style, on_cost=on_cost, fortschritt=fortschritt)
    liste.bewertet = len(bewertet)
    gut = sorted(
        (k for k in bewertet if k.punkte >= cfg.mindestpunkte and k.art != "keins"),
        key=lambda k: -k.punkte,
    )
    rangliste = _themen_verschieden(gut, style.wiederholung.gemeinsame_stichwoerter)
    if cfg.skripte_schreiben:
        _skripte_schreiben(liste, rangliste, style, ausgabe, fortschritt)
        return liste

    je_quelle: dict[str, int] = {}
    for k in rangliste:
        if je_quelle.get(k.meldung.quelle, 0) >= cfg.je_quelle:
            continue
        je_quelle[k.meldung.quelle] = je_quelle.get(k.meldung.quelle, 0) + 1
        liste.kandidaten.append(k)
        if len(liste.kandidaten) >= cfg.kandidaten:
            break
    return liste


def _skripte_schreiben(
    liste: Themenliste, rangliste: list[Kandidat], style: Style, ausgabe: Path, fortschritt
) -> None:
    """Von oben durch die Rangliste: Artikel holen, Projekt anlegen, Skript
    schreiben -- bis ``kandidaten`` Skripte stehen oder ``max_versuche``
    erschoepft sind. Was scheitert, steht mit Grund in ``liste.verworfen``.

    Bewusst ohne --allow-paywall: Hinter der Schranke bleibt nur der Anriss,
    und aus dem erfindet das Sprachmodell den Rest.
    """
    from .stages import extract as s_extract
    from .stages import script as s_script

    cfg = style.themensuche
    je_quelle: dict[str, int] = {}
    versuche = 0
    for k in rangliste:
        if len(liste.kandidaten) >= cfg.kandidaten or versuche >= cfg.max_versuche:
            break
        if je_quelle.get(k.meldung.quelle, 0) >= cfg.je_quelle:
            continue
        versuche += 1
        nr = len(liste.kandidaten) + 1
        if fortschritt:
            fortschritt(f"Skript {nr} von {cfg.kandidaten}: {k.meldung.titel[:70]}")

        try:
            artikel = s_extract.extract(k.meldung.url)
        except PaywallError as exc:
            _verwerfen(liste, k, "Bezahlschranke", exc, fortschritt)
            continue
        except RobotsDisallowed as exc:
            _verwerfen(liste, k, "robots.txt", exc, fortschritt)
            continue
        except ExtractionError as exc:
            _verwerfen(liste, k, "Abruf", exc, fortschritt)
            continue

        projekt = Project.create(ausgabe, slug=slugify(artikel.title), url=artikel.url)
        projekt.write_article(artikel)
        zustand = projekt.read_state()
        zustand.mark("extract")
        zustand.notes["themensuche"] = {"punkte": k.punkte, "quelle": k.meldung.quelle}
        projekt.write_state(zustand)
        try:
            s_script.fuer_projekt(projekt, style)
        except ShortsError as exc:
            # Das Projekt bleibt liegen: Der Artikel ist geholt, ein zweiter
            # Versuch auf der Projektseite kostet nur Sekunden.
            k = k.model_copy(update={"projekt": projekt.path.name})
            _verwerfen(liste, k, "Skript", exc, fortschritt)
            continue

        je_quelle[k.meldung.quelle] = je_quelle.get(k.meldung.quelle, 0) + 1
        liste.kandidaten.append(k.model_copy(update={"projekt": projekt.path.name}))
        log.info("Skript geschrieben", projekt=projekt.path.name, punkte=k.punkte)


def _verwerfen(liste: Themenliste, k: Kandidat, art: str, exc: ShortsError, fortschritt) -> None:
    liste.verworfen.append(Verworfen(kandidat=k, art=art, grund=exc.message))
    log.warning("Vorschlag uebersprungen", art=art, titel=k.meldung.titel, grund=exc.message)
    if fortschritt:
        fortschritt(f"  übersprungen ({art}): {k.meldung.titel[:60]}")


def speichern(liste: Themenliste, style: Style) -> Path:
    ziel = style.asset(style.themensuche.ablage)
    ziel.mkdir(parents=True, exist_ok=True)
    datei = ziel / f"{liste.erstellt.astimezone():%Y-%m-%d-%H%M}.json"
    datei.write_text(liste.model_dump_json(indent=2), encoding="utf-8")
    return datei


def letzte_liste(style: Style) -> Themenliste | None:
    """Die juengste gespeicherte Vorschlagsliste -- nur bewertete zaehlen."""
    ablage = style.asset(style.themensuche.ablage)
    for datei in sorted(ablage.glob("*.json"), reverse=True):
        try:
            liste = Themenliste.model_validate_json(datei.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if liste.modell:  # 'shorts themen --ohne-bewertung' hinterlaesst keine Vorschlaege
            return liste
    return None
