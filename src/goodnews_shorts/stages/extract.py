"""Stufe 1 -- Artikel-Extraktion.

trafilatura holt Volltext, Titel, Autor, Datum und Bildunterschriften.
robots.txt wird respektiert, der User-Agent ist ehrlich gesetzt, und eine
Bezahlschranke fuehrt zu einem klaren Abbruch statt zu einem Skript aus
drei Teaser-Saetzen.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from urllib.parse import urlparse, urlunparse
from urllib.robotparser import RobotFileParser

import httpx

from ..errors import ExtractionError, PaywallError, RobotsDisallowed
from ..log import get
from ..models import Article

log = get(__name__)

USER_AGENT = (
    "goodnews-shorts/0.1 (+https://github.com/; Kontakt ueber die Kanalbeschreibung) "
    "python-httpx"
)

# Wenn der Volltext kuerzer ist als das, ist es kein Artikel, sondern ein Teaser.
MIN_WORDS = 120

_PAYWALL_MARKERS = (
    "paywall",
    "subscriber-only",
    "subscription-required",
    "premium-content",
    "zum weiterlesen",
    "jetzt weiterlesen",
    "artikel weiterlesen mit",
    "bereits abonnent",
    "mit plus weiterlesen",
    "sie haben das ende der leseprobe erreicht",
    "this article is for subscribers",
    "register to continue reading",
    "melden sie sich an, um weiterzulesen",
)


def _clean_url(url: str) -> str:
    """Tracking-Parameter entfernen. Sie gehoeren nicht in die Quellenangabe."""
    u = urlparse(url if "://" in url else f"https://{url}")
    if u.scheme not in ("http", "https"):
        raise ExtractionError(f"Nicht unterstuetztes Protokoll: {u.scheme!r}")
    if not u.netloc:
        raise ExtractionError(f"Keine gueltige URL: {url!r}")
    keep = [
        p
        for p in u.query.split("&")
        if p and not p.split("=")[0].lower().startswith(("utm_", "fbclid", "gclid", "ref"))
    ]
    return urlunparse(u._replace(query="&".join(keep), fragment=""))


def check_robots(url: str, timeout: float = 10.0) -> None:
    """robots.txt respektieren. Bei Unerreichbarkeit im Zweifel erlauben."""
    u = urlparse(url)
    robots_url = f"{u.scheme}://{u.netloc}/robots.txt"
    try:
        r = httpx.get(
            robots_url, timeout=timeout, headers={"User-Agent": USER_AGENT}, follow_redirects=True
        )
        if r.status_code >= 400:
            log.debug("robots.txt nicht vorhanden", url=robots_url, status=r.status_code)
            return
        parser = RobotFileParser()
        parser.parse(r.text.splitlines())
    except httpx.HTTPError as exc:
        log.debug("robots.txt nicht abrufbar, fahre fort", url=robots_url, error=str(exc))
        return

    if not parser.can_fetch(USER_AGENT, url):
        raise RobotsDisallowed(
            f"robots.txt von {u.netloc} untersagt das Abrufen dieser Seite.",
            hint="Diese Quelle scheidet aus. Nimm den Artikel von einer anderen Seite.",
        )
    log.debug("robots.txt erlaubt den Abruf", host=u.netloc)


def fetch(url: str, timeout: float = 30.0) -> str:
    try:
        r = httpx.get(
            url,
            timeout=timeout,
            follow_redirects=True,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Language": "de,en;q=0.7",
            },
        )
    except httpx.HTTPError as exc:
        raise ExtractionError(f"Abruf fehlgeschlagen: {exc}") from exc
    if r.status_code == 403:
        raise ExtractionError(
            f"Der Server hat den Abruf abgelehnt (403) -- {url}",
            hint="Viele Verlage sperren automatische Abrufe. Andere Quelle waehlen.",
        )
    if r.status_code >= 400:
        raise ExtractionError(f"HTTP {r.status_code} beim Abruf von {url}")
    if "html" not in r.headers.get("content-type", "").lower():
        raise ExtractionError(
            f"Die URL liefert kein HTML (content-type: {r.headers.get('content-type')!r})"
        )
    return r.text


def detect_paywall(html: str, text: str) -> str | None:
    """Gibt den Grund zurueck, wenn eine Bezahlschranke erkennbar ist."""
    lowered = html.lower()

    # Der zuverlaessigste Hinweis: schema.org sagt es selbst.
    for m in re.finditer(r'"isaccessibleforfree"\s*:\s*(false|"false")', lowered):
        return f"schema.org meldet isAccessibleForFree={m.group(1)}"

    # Die Merkwoerter nur ausserhalb von <script> und <style>: medicalxpress
    # fuehrt 'paywall' im Code eines freiwilligen Spendenhinweises, der Artikel
    # ist frei (09.11.2026). Eine echte Schranke steht im Markup der Seite.
    # schema.org oben bleibt auf dem ganzen Quelltext -- es steckt in einem
    # <script type="application/ld+json">.
    sichtbar = re.sub(r"<(script|style)\b.*?</\1\s*>", " ", lowered, flags=re.S)
    for marker in _PAYWALL_MARKERS:
        if marker in sichtbar:
            return f"Hinweis im Seitenquelltext: {marker!r}"

    words = len(text.split())
    if words < MIN_WORDS:
        return f"Nur {words} Woerter extrahiert (Mindestmass {MIN_WORDS}) -- vermutlich Leseprobe"

    return None


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S%z", "%Y/%m/%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(value[: len(fmt) + 6].strip(), fmt).date()
        except ValueError:
            continue
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", value)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None
    return None


def _image_captions(html: str, limit: int = 12) -> list[str]:
    """Bildunterschriften aus <figcaption>. Oft die praezisesten Fakten der Seite."""
    caps: list[str] = []
    for m in re.finditer(r"<figcaption[^>]*>(.*?)</figcaption>", html, re.S | re.I):
        txt = re.sub(r"<[^>]+>", " ", m.group(1))
        txt = " ".join(txt.split())
        if 10 < len(txt) < 400 and txt not in caps:
            caps.append(txt)
        if len(caps) >= limit:
            break
    return caps


def extract(url: str, *, ignore_robots: bool = False, allow_paywall: bool = False) -> Article:
    """Stufe 1. Wirft PaywallError oder RobotsDisallowed statt duenner Ergebnisse."""
    import trafilatura

    clean = _clean_url(url)
    log.info("Stufe 1: Extraktion", url=clean)

    if ignore_robots:
        log.warning("robots.txt wird uebersprungen (--ignore-robots)")
    else:
        check_robots(clean)

    html = fetch(clean)

    extracted = trafilatura.extract(
        html,
        url=clean,
        output_format="json",
        with_metadata=True,
        include_comments=False,
        include_tables=True,
        favor_precision=True,
    )
    if not extracted:
        raise ExtractionError(
            f"trafilatura konnte aus {clean} keinen Artikeltext gewinnen.",
            hint="Die Seite ist vermutlich stark skriptgesteuert. Andere Quelle waehlen.",
        )

    data = json.loads(extracted)
    text = " ".join((data.get("text") or "").split())
    title = (data.get("title") or "").strip()

    if not title:
        raise ExtractionError(f"Kein Titel gefunden in {clean}")

    reason = detect_paywall(html, text)
    if reason:
        if not allow_paywall:
            raise PaywallError(
                f"Bezahlschranke erkannt bei {clean}: {reason}",
                hint=(
                    "Ein Skript aus einer Leseprobe ist nicht faktensicher. "
                    "Nimm eine frei zugaengliche Quelle -- oder erzwinge mit --allow-paywall, "
                    "wenn du den Volltext geprueft hast."
                ),
            )
        log.warning("Bezahlschranke erkannt, fahre auf Wunsch fort", reason=reason)

    article = Article(
        url=clean,
        title=title,
        text=text,
        author=(data.get("author") or None),
        published=_parse_date(data.get("date")),
        sitename=(data.get("hostname") or data.get("sitename") or urlparse(clean).netloc),
        description=(data.get("description") or None),
        image_captions=_image_captions(html),
        language=data.get("language"),
        fetched_at=datetime.now(),
    )
    log.info(
        "Artikel extrahiert",
        titel=article.title[:60],
        woerter=article.word_count,
        datum=str(article.published) if article.published else "unbekannt",
        bildunterschriften=len(article.image_captions),
    )
    return article
