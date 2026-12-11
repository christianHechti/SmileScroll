"""Themensuche: Feeds lesen, aussortieren, bewerten, auswaehlen.

Kein Netz: httpx.get und das Sprachmodell sind ersetzt.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from goodnews_shorts import themensuche as ts
from goodnews_shorts.config import FeedCfg

JETZT = datetime(2026, 11, 9, 18, 0, tzinfo=UTC)
FEED = FeedCfg(name="Test", url="https://feed.test/rss", sprache="de")

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>
<item><title>Korallen erholen sich</title><link>https://a.test/korallen?utm=x</link>
<pubDate>Mon, 09 Nov 2026 10:00:00 +0000</pubDate>
<description><![CDATA[<p>In <b>Stanford</b> heilen Korallen &amp; Algen.</p>]]></description></item>
<item><title>Alte Meldung</title><link>https://a.test/alt</link>
<pubDate>Mon, 26 Oct 2026 10:00:00 +0000</pubDate></item>
<item><title></title><link>https://a.test/ohne-titel</link></item>
</channel></rss>"""

ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>T</title>
<entry><title>Kindersterblichkeit sinkt</title>
<link rel="alternate" href="https://owid.test/kinder"/>
<published>2026-11-08T09:00:00Z</published><summary>Weltweit weniger.</summary></entry>
</feed>"""

SAMMEL = """<html><body>
<h2 class="wp-block-heading">
<a href="https://fr.test/segel" target="_blank">Großsegel für Frachter</a></h2>
<p class="news-teaser">
<a href="https://fr.test/segel">Michelin baut <em>aufblasbare</em> Segel.</a></p>
<h2 class="wp-block-heading">
<a href="https://ndr.test/apotheke">Safe-Space-Apotheke &amp; mehr</a></h2>
<h2 class="wp-block-heading">
<a href="https://squirrel-news.net/de/news/aeltere/">Weitere Ausgaben</a></h2>
<h2 class="wp-block-heading">Bitte unterstützt uns!</h2>
</body></html>"""


def test_rss_wird_gelesen_und_bereinigt():
    m = ts.feed_lesen(RSS, FEED)
    assert [x.titel for x in m] == ["Korallen erholen sich", "Alte Meldung"]
    assert m[0].anriss == "In Stanford heilen Korallen & Algen."
    assert m[0].datum == datetime(2026, 11, 9, 10, 0, tzinfo=UTC)
    assert m[0].quelle == "Test" and m[0].sprache == "de"


def test_atom_wird_gelesen():
    (m,) = ts.feed_lesen(ATOM, FEED)
    assert m.url == "https://owid.test/kinder"
    assert m.datum == datetime(2026, 11, 8, 9, 0, tzinfo=UTC)
    assert m.anriss == "Weltweit weniger."


def test_sammelausgabe_wird_in_einzelmeldungen_zerlegt():
    ausgabe = ts.Meldung(
        titel="Ausgabe", url="https://squirrel-news.net/de/news/x/", quelle="Squirrel News",
        sprache="de", datum=JETZT,
    )
    teile = ts.sammelseite_lesen(SAMMEL, ausgabe)
    assert [(t.titel, t.url) for t in teile] == [
        ("Großsegel für Frachter", "https://fr.test/segel"),
        ("Safe-Space-Apotheke & mehr", "https://ndr.test/apotheke"),
    ]
    assert teile[0].anriss == "Michelin baut aufblasbare Segel."
    assert teile[0].quelle == "Squirrel News" and teile[0].datum == JETZT


def test_aussortieren_zaehlt_die_gruende():
    m = ts.feed_lesen(RSS, FEED) + ts.feed_lesen(ATOM, FEED)
    m.append(m[0].model_copy(update={"url": "https://a.test/korallen/"}))  # doppelt
    m.append(m[0].model_copy(update={"titel": "Amazonas Abholzung sinkt", "url": "https://b.test/"}))
    m.append(m[0].model_copy(update={"titel": "Schon gemacht", "url": "https://c.test/x"}))
    uebrig, gruende = ts.aussortieren(
        m,
        links={"https://c.test/x"},
        juengere=[("projekt", ts.stichwoerter("Amazonas: Abholzung auf Tiefstand"))],
        alter_tage=4,
        gemeinsam=2,
        jetzt=JETZT,
    )
    assert [x.titel for x in uebrig] == ["Korallen erholen sich", "Kindersterblichkeit sinkt"]
    assert gruende == {
        "zu alt": 1, "Link schon verwendet": 1, "Thema schon dran": 1, "doppelt": 1,
    }


@pytest.fixture
def netz(monkeypatch):
    seiten: dict[str, str] = {}

    def get(url, **kwargs):
        if url not in seiten:
            return httpx.Response(404)
        return httpx.Response(200, content=seiten[url].encode())

    monkeypatch.setattr(httpx, "get", get)
    return seiten


def _feed_xml(eintraege: list[tuple[str, str]]) -> str:
    items = "".join(
        f"<item><title>{t}</title><link>{u}</link>"
        "<pubDate>Mon, 09 Nov 2026 10:00:00 +0000</pubDate></item>"
        for t, u in eintraege
    )
    return f'<?xml version="1.0"?><rss version="2.0"><channel>{items}</channel></rss>'


def test_ganzer_lauf_begrenzt_je_quelle(style, tmp_path, monkeypatch, netz):
    style.themensuche.feeds = [
        FeedCfg(name="Viel", url="https://viel.test/rss"),
        FeedCfg(name="Wenig", url="https://wenig.test/rss"),
        FeedCfg(name="Kaputt", url="https://kaputt.test/rss"),
    ]
    style.themensuche.kandidaten = 3
    style.themensuche.je_quelle = 2
    style.themensuche.mindestpunkte = 6
    style.themensuche.skripte_schreiben = False
    netz["https://viel.test/rss"] = _feed_xml(
        [(f"Thema{c} gelungen", f"https://viel.test/{c}") for c in "abcd"]
    )
    netz["https://wenig.test/rss"] = _feed_xml(
        [("Eisvogel brütet", "https://wenig.test/1"), ("Börse fällt", "https://wenig.test/2")]
    )

    punkte = {"Themaa": 10, "Themab": 9, "Themac": 9, "Themad": 8, "Eisvogel": 7, "Börse": 1}

    def fake(*, schema, user, **kwargs):
        zeilen = [z for z in user.splitlines() if z[:1].isdigit()]
        return schema(
            bewertungen=[
                ts.Bewertung(
                    nr=i,
                    punkte=next(p for k, p in punkte.items() if k in z),
                    art="daten",
                    grund="g",
                )
                for i, z in enumerate(zeilen, start=1)
            ]
        )

    monkeypatch.setattr(ts, "structured", fake)
    liste = ts.suchen(style, tmp_path, jetzt=JETZT)

    assert [k.meldung.titel for k in liste.kandidaten] == [
        "Themaa gelungen", "Themab gelungen", "Eisvogel brütet",
    ]
    assert "Kaputt" in liste.feedfehler
    assert liste.gelesen == 6 and liste.bewertet == 6

    datei = ts.speichern(liste, style.model_copy(update={"root": tmp_path}))
    assert ts.Themenliste.model_validate_json(datei.read_text()).kandidaten[0].punkte == 10


def test_sammelausgabe_laedt_nur_frische_ausgaben(netz):
    feed = FeedCfg(name="Squirrel", url="https://squirrel-news.net/de/feed", sammelausgabe=True)
    netz["https://squirrel-news.net/de/feed"] = (
        '<?xml version="1.0"?><rss version="2.0"><channel>'
        "<item><title>Neu</title><link>https://squirrel-news.net/de/neu</link>"
        "<pubDate>Mon, 09 Nov 2026 10:00:00 +0000</pubDate></item>"
        "<item><title>Alt</title><link>https://squirrel-news.net/de/alt</link>"
        "<pubDate>Mon, 19 Oct 2026 10:00:00 +0000</pubDate></item>"
        "</channel></rss>"
    )
    netz["https://squirrel-news.net/de/neu"] = SAMMEL
    # /alt fehlt absichtlich: Es darf gar nicht erst geladen werden.
    teile = ts.abrufen(feed, 5, seit=JETZT - timedelta(days=4))
    assert len(teile) == 2


def test_kanaleinstellung_hat_squirrel_news(style):
    namen = {f.name: f for f in style.themensuche.feeds}
    assert namen["Squirrel News"].sammelausgabe
    assert {f.sprache for f in style.themensuche.feeds} == {"de", "en"}
    assert style.asset(style.themensuche.prompt).exists()


def test_zu_langer_stapel_wird_halbiert(style, monkeypatch):
    from goodnews_shorts.errors import ShortsError

    style.themensuche.stapel = 4
    meldungen = [
        ts.Meldung(titel=f"M{i}", url=f"https://x.test/{i}", quelle="Q", sprache="de")
        for i in range(4)
    ]
    groessen = []

    def fake(*, schema, user, **kwargs):
        zeilen = [z for z in user.splitlines() if z[:1].isdigit()]
        groessen.append(len(zeilen))
        if len(zeilen) > 2:
            raise ShortsError("Die Antwort wurde bei 8000 Tokens abgeschnitten.")
        return schema(bewertungen=[
            ts.Bewertung(nr=i, punkte=7, art="daten", grund="g")
            for i in range(1, len(zeilen) + 1)
        ])

    monkeypatch.setattr(ts, "structured", fake)
    bewertet = ts.bewerten(meldungen, style)
    assert groessen == [4, 2, 2]
    assert [k.meldung.titel for k in bewertet] == ["M0", "M1", "M2", "M3"]


def test_themenseite_zeigt_vorschlaege_und_vorhandene_projekte(style, tmp_path):
    from fastapi.testclient import TestClient

    from goodnews_shorts.project import Project
    from goodnews_shorts.web.app import erstelle_app

    object.__setattr__(style, "root", tmp_path)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    Project.create(ausgabe, slug="mangroven", url="https://mongabay.test/mangroven/")

    def kandidat(titel, url):
        m = ts.Meldung(titel=titel, url=url, quelle="Squirrel News", sprache="en")
        return ts.Kandidat(meldung=m, punkte=9, art="daten", grund="Gute Zahl.")

    ts.speichern(
        ts.Themenliste(
            erstellt=JETZT, modell="sw-gemma", gelesen=10, bewertet=8,
            kandidaten=[
                kandidat("Mangroves return", "https://mongabay.test/mangroven"),
                kandidat("Maternal deaths drop", "https://gavi.test/sierra-leone"),
            ],
        ),
        style,
    )
    client = TestClient(erstelle_app(style), follow_redirects=False)
    seite = client.get("/themen").text

    assert "Jetzt Themen suchen" in seite
    assert "Maternal deaths drop" in seite and "Gute Zahl." in seite
    # Schon angelegt: Link zum Projekt statt eines zweiten Projekts.
    assert '/projekt/' in seite and "Zum Projekt" in seite
    assert seite.count("Skript schreiben") == 1
    assert 'value="https://gavi.test/sierra-leone"' in seite


def test_suchknopf_startet_die_suche_im_hintergrund(style, tmp_path, monkeypatch):
    import time

    from fastapi.testclient import TestClient

    from goodnews_shorts.web.app import erstelle_app

    object.__setattr__(style, "root", tmp_path)
    (tmp_path / "output").mkdir()

    def suchen(style_, ausgabe, *, fortschritt=None, **kw):
        fortschritt("Probe")
        return ts.Themenliste(erstellt=JETZT, modell="sw-gemma")

    monkeypatch.setattr(ts, "suchen", suchen)
    client = TestClient(erstelle_app(style), follow_redirects=False)
    antwort = client.post("/themen/suchen")
    assert antwort.status_code == 303

    for _ in range(50):
        job = client.get("/themen/stand").json()["job"]
        if job["status"] != "laeuft":
            break
        time.sleep(0.05)
    assert job["status"] == "fertig", job
    assert ts.letzte_liste(style) is not None


def test_gesperrte_artikel_werden_uebersprungen_der_naechste_rueckt_nach(
    style, tmp_path, monkeypatch
):
    from goodnews_shorts.errors import PaywallError, RobotsDisallowed, ScriptError
    from goodnews_shorts.models import Article
    from goodnews_shorts.stages import extract as s_extract
    from goodnews_shorts.stages import script as s_script

    style.themensuche.kandidaten = 2
    style.themensuche.je_quelle = 5
    style.themensuche.max_versuche = 10
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()

    def k(titel, punkte):
        m = ts.Meldung(titel=titel, url=f"https://x.test/{titel}", quelle="Q", sprache="de")
        return ts.Kandidat(meldung=m, punkte=punkte, art="daten", grund="g")

    rangliste = [k("zeit", 10), k("robots", 9), k("gemma", 9), k("gut", 8), k("auch", 7),
                 k("zuviel", 6)]

    def extract(url, **kw):
        if url.endswith("zeit"):
            raise PaywallError("Hinweis im Seitenquelltext: 'paywall'")
        if url.endswith("robots"):
            raise RobotsDisallowed("robots.txt verbietet den Abruf")
        return Article(url=url, title=url.rsplit("/", 1)[1], text="Text " * 200,
                       fetched_at=datetime.now())

    geschrieben = []

    def fuer_projekt(projekt, style_):
        if projekt.read_article().title == "gemma":
            raise ScriptError("Nach 3 Versuchen kein brauchbares Skript")
        geschrieben.append(projekt.path.name)

    monkeypatch.setattr(s_extract, "extract", extract)
    monkeypatch.setattr(s_script, "fuer_projekt", fuer_projekt)

    liste = ts.Themenliste(erstellt=JETZT, modell="m")
    ts._skripte_schreiben(liste, rangliste, style, ausgabe, None)

    assert [x.meldung.titel for x in liste.kandidaten] == ["gut", "auch"]
    assert all(x.projekt for x in liste.kandidaten)
    assert [(v.kandidat.meldung.titel, v.art) for v in liste.verworfen] == [
        ("zeit", "Bezahlschranke"), ("robots", "robots.txt"), ("gemma", "Skript"),
    ]
    # Am gesperrten Artikel entsteht kein Ordner; am gescheiterten Skript schon.
    assert len(list(ausgabe.iterdir())) == 3
    assert liste.verworfen[2].kandidat.projekt
