"""Die Oberflaeche: ein Artikel-Link rein, ein freigegebenes Video raus.

Server-gerendertes HTML, kein Bauschritt, keine externen Ressourcen -- die
Anwendung laeuft lokal und soll auch ohne Netz aufgehen. Die Seite fragt den
Stand laufender Stufen per JSON ab.
"""

from __future__ import annotations

import shutil
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import themen
from ..autopilot import vorgemerkt as autopilot_vorgemerkt
from ..config import Style
from ..errors import ShortsError
from ..llm import load_env
from ..log import get
from ..models import Script, Segment
from ..project import PLATTFORMEN, Project, slugify
from ..tts import normiere
from . import arbeit
from .jobs import laeufe

log = get(__name__)

HIER = Path(__file__).parent

# Nur diese Dateien gibt die Oberflaeche heraus.
ERLAUBTE_DATEIEN = {
    "short.mp4",
    "preview.mp4",
    "thumbnail.png",
    "subtitles.srt",
    "metadata.yaml",
    "project.otio",
    "project.kdenlive",
    "script.md",
}

STUFEN = [
    ("extract", "Artikel geholt"),
    ("script", "Skript geschrieben"),
    ("voice", "Stimme aufgenommen"),
    ("images", "Bilder erzeugt"),
    ("render", "Video montiert"),
]

def _gruppe(zustand, fehlende_bilder: int, hat_skript: bool = True) -> str:
    """Der naechste Schritt eines Projekts -- die Startseite (``heute``)
    ordnet danach.

    Live auf irgendeiner Plattform heisst Archiv -- auch wenn die andere
    noch fehlt; die Marken in der Archivliste zeigen, wo es steht.

    Ohne lesbares Skript gibt es nichts freizugeben: Stufe 2 ist
    gescheitert oder wurde unterbrochen (Server neu gestartet, Sprachmodell
    nicht erreichbar). Solche Projekte standen bis 16.12.2026 mit blossem
    Titel unter "Freigeben".
    """
    if zustand.live_plattformen():
        return "archiv"
    if not zustand.approved and not hat_skript:
        return "ohne_skript"
    if not zustand.approved:
        return "freigabe"
    if zustand.done("render"):
        return "hochladen"
    if fehlende_bilder:
        return "bilder"
    return "bauen"


# Unter diesem Namen fuehrt die Lauf-Liste den Nachtlauf. Er gehoert zu
# keinem einzelnen Projekt, sondern zu allen offenen.
NACHTLAUF = "__nachtlauf__"
THEMENSUCHE = "__themensuche__"
# Die Uploads des Autopiloten -- ein Lauf fuer alle, siehe hochladen_starten.
AUTOPILOT = "__autopilot__"
RUECKBLICK = "__rueckblick__"
# Der Knopf "Anhalten" setzt es; der Nachtlauf hoert nach dem laufenden Bild auf.
nachtlauf_stopp = threading.Event()


def erstelle_app(style: Style) -> FastAPI:
    app = FastAPI(title="goodnews-shorts", docs_url=None, redoc_url=None)
    # Wann dieser Prozess gestartet ist. Die Oberflaeche laedt Code nicht neu:
    # Wer style.yaml oder eine Quelldatei aendert und die Seite offen laesst,
    # baut weiter mit dem Stand von vorhin. Das ist dreimal passiert -- einmal
    # lagen zwei Tage zwischen Serverstart und Video. Deshalb warnt die Seite
    # jetzt, statt es stillschweigend zu tun.
    gestartet = time.time()
    app.mount("/static", StaticFiles(directory=HIER / "static"), name="static")
    vorlagen = Jinja2Templates(directory=str(HIER / "templates"))

    ausgabe = style.root / "output"
    ausgabe.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # WLAN-Zugang (web/wlan.py). Ohne --wlan bleibt beides None, und die
    # Pruefung unten laesst alles durch.
    # ------------------------------------------------------------------
    app.state.wlan = None
    app.state.wlan_port = None

    @app.middleware("http")
    async def wlan_schluessel(request: Request, call_next):
        from . import wlan

        server = request.scope.get("server") or (None, None)
        client = request.client.host if request.client else None
        if not wlan.schluessel_noetig(server[1], app.state.wlan_port, client):
            return await call_next(request)
        if request.url.path.startswith("/static") or request.url.path == "/zertifikat":
            return await call_next(request)
        zugang = app.state.wlan
        if request.cookies.get(wlan.COOKIE) == zugang.schluessel:
            return await call_next(request)
        if request.query_params.get("schluessel", "").strip().lower() == zugang.schluessel:
            antwort = RedirectResponse(request.url.path, status_code=303)
            antwort.set_cookie(
                wlan.COOKIE, zugang.schluessel, max_age=365 * 24 * 3600,
                httponly=True, secure=True, samesite="lax",
            )
            return antwort
        falsch = "schluessel" in request.query_params
        return vorlagen.TemplateResponse(
            request, "wlan_schluessel.html",
            {"kanal": style.channel.name or "goodnews-shorts", "falsch": falsch,
             "stil_version": _stil_version()},
            status_code=401,
        )

    @app.get("/zertifikat")
    def zertifikat():
        """Die eigene Zertifizierungsstelle -- einmal aufs iPhone, dann ist die Seite sicher."""
        if app.state.wlan is None:
            return JSONResponse({"fehler": "WLAN-Zugang ist nicht eingeschaltet."}, status_code=404)
        return FileResponse(
            app.state.wlan.ca, media_type="application/x-x509-ca-cert",
            filename="goodnews-shorts-wlan.crt",
        )

    @app.get("/prompt", response_class=HTMLResponse)
    def prompt_seite(request: Request, url: str = "", trotzdem: bool = False):
        """Der Prompt fuer den Handbetrieb -- zum Kopieren in eine KI-App.

        Mit ``url`` haengt der Artikeltext gleich an. Ohne ihn bekam die KI
        nur den Link und schrieb Saetze, die ohne Artikel gehen: Im
        Ungarn-Skript (20.10.2026) stand keine der Tatsachen des DW-Artikels,
        der Abruf scheiterte dort schon am Webwerkzeug.
        """
        from ..stages import extract as s_extract

        prompt = _handprompt(style.root)
        artikel, fehler, hinweis = None, "", ""
        if url.strip():
            try:
                artikel = s_extract.extract(
                    url.strip(), ignore_robots=trotzdem, allow_paywall=trotzdem
                )
            except ShortsError as exc:
                fehler, hinweis = exc.message, exc.hint or ""
            else:
                prompt = prompt.rstrip() + "\n\n" + _artikelblock(artikel)
                _artikel_merken(ausgabe, artikel)
        return seite(
            request, "prompt.html",
            prompt=prompt, url=url, artikel=artikel, fehler=fehler, hinweis=hinweis,
        )

    @app.get("/wlan", response_class=HTMLResponse)
    def wlan_seite(request: Request):
        z = app.state.wlan
        return seite(
            request, "wlan.html",
            zugang=z,
            links=z.links(app.state.wlan_port) if z else [],
        )

    # ------------------------------------------------------------------
    # Hilfen
    # ------------------------------------------------------------------

    def nachtlauf_passt(p: Project) -> bool:
        from ..nachtlauf import passt

        return passt(p, style)

    def _tiktok_ab(zustand) -> datetime | None:
        from .. import autopilot

        if (
            "tiktok" not in style.upload.plattformen
            or not style.autopilot.hochladen
            or not autopilot_vorgemerkt(zustand)
            or zustand.veroeffentlicht.get("tiktok")
        ):
            return None
        ab = autopilot.tiktok_entwurf_ab(zustand, style)
        return ab if isinstance(ab, datetime) else None

    def projekte(rueckblicke: bool = False) -> list[dict]:
        """Die Kurzvideos -- oder, mit ``rueckblicke``, nur die Wochenrueckblicke.

        Getrennt, weil ein Rueckblick aus Kurzvideos besteht: In derselben
        Liste stuende jede Nachricht zweimal.
        """
        eintraege = []
        for d in sorted(ausgabe.glob("*"), reverse=True):
            if not (d / "state.json").exists():
                continue
            p = Project(d)
            zustand = p.read_state()
            if ("rueckblick" in zustand.notes) != rueckblicke:
                continue
            titel = d.name
            fehlen = 0
            anfang = ""
            hat_skript = False
            try:
                skript_ = p.read_script()
                titel = skript_.title
                fehlen = len(arbeit.fehlende_bilder(p, skript_))
                anfang = skript_.segments[0].text if skript_.segments else ""
                hat_skript = bool(skript_.segments)
            except (FileNotFoundError, ValueError):
                # Ohne Skript wenigstens den Artikeltitel statt des Ordnernamens.
                try:
                    titel = p.read_article().title or titel
                except (FileNotFoundError, ValueError):
                    pass
            yt = zustand.veroeffentlicht.get("youtube")
            tt = zustand.veroeffentlicht.get("tiktok")
            eintraege.append(
                {
                    "name": d.name,
                    "titel": titel,
                    "stufen": len(zustand.completed),
                    "freigegeben": zustand.approved,
                    "fertig": zustand.done("render"),
                    "laeuft": laeufe.laeuft(d.name),
                    # Wo der Short online ist. Steht in der Liste neben dem
                    # Zustand -- sonst sieht man einem fertigen Video nicht an,
                    # ob es noch hochgeladen werden muss.
                    "live": zustand.live_plattformen(),
                    "vorgemerkt": bool(autopilot_vorgemerkt(zustand)),
                    "anfang": anfang,
                    "vorschaubild": (
                        _dateiversion(p.thumbnail) if p.thumbnail.exists() else None
                    ),
                    "video_version": _dateiversion(p.mp4),
                    # Geplant heisst: live vermerkt, Startzeit noch voraus.
                    "youtube_geplant": (
                        yt.seit if yt and yt.live and yt.seit and yt.seit > datetime.now()
                        else None
                    ),
                    # Im Posteingang, in der App noch nicht gepostet.
                    "tiktok_entwurf": bool(
                        tt and tt.video_id and tt.sichtbarkeit == "ENTWURF" and not tt.live
                    ),
                    # Wann der Autopilot den TikTok-Entwurf schickt -- am
                    # YouTube-Tag. Nur fuer Vorgemerkte, die noch keinen haben.
                    "tiktok_ab": _tiktok_ab(zustand),
                    # Wartet auf die Nacht: freigegeben, Bilder fehlen noch.
                    "bilder_fehlen": (
                        fehlen if zustand.approved and not zustand.done("render") else 0
                    ),
                    # Nur dann "heute Nacht": Projekte mit Bildern eines anderen
                    # Modells nimmt die Nachtwache nicht.
                    "nachts": fehlen > 0 and nachtlauf_passt(p),
                    "rueckblick": rueckblicke,
                    "gruppe": _gruppe(zustand, fehlen, hat_skript),
                    # Warum Stufe 2 scheiterte, von stages/script.py vermerkt.
                    "skript_fehler": zustand.notes.get("skript_fehler"),
                    # Aus dem Zustand; aeltere Projekte ohne Zeitstempel
                    # tragen das Datum im Ordnernamen.
                    "erstellt": (
                        zustand.created_at.strftime("%d.%m.%Y")
                        if zustand.created_at
                        else f"{d.name[8:10]}.{d.name[5:7]}.{d.name[:4]}"
                    ),
                }
            )
        return eintraege

    def heute() -> dict:
        """Die Startseite nach dem, was ein Mensch tun muss -- und was nicht.

        Seit Klonstimme und Nachtlauf bleiben zwei Entscheidungen beim
        Menschen: Skripte freigeben und morgens auswaehlen, was hochgeht.
        Alles andere laeuft von selbst und bekommt nur eine Zeile.
        """
        from ..stages import fakten

        kurz = projekte()
        rueck = projekte(rueckblicke=True)
        out: dict = {
            "freigeben": [], "ohne_skript": [], "einsprechen": [], "auswaehlen": [], "geplant": [],
            "nachts": [], "bauen": [], "haengt": [],
            "archiviert": sum(1 for e in kurz if e["gruppe"] == "archiv"),
        }
        for e in kurz + rueck:
            g = e["gruppe"]
            if g == "freigabe" and not e["rueckblick"]:
                bericht = fakten.lesen(Project(ausgabe / e["name"]))
                e["befunde"] = len(bericht.sichtbar) if bericht else None
                e["blocker"] = bericht.blocker if bericht else 0
                out["freigeben"].append(e)
            elif g == "ohne_skript" and not e["rueckblick"]:
                out["ohne_skript"].append(e)
            elif e["rueckblick"] and not e["fertig"] and g != "archiv":
                out["einsprechen"].append(e)
            elif g == "hochladen":
                out["geplant" if e["vorgemerkt"] else "auswaehlen"].append(e)
            elif g == "bilder":
                out["nachts" if e["nachts"] else "haengt"].append(e)
            elif g == "bauen":
                # Fehlt nur das Video, baut es die Nacht. Fehlen Aufnahmen,
                # muss ein Mensch sprechen.
                bereit = arbeit.bereit_zum_bauen(Project(ausgabe / e["name"]), style)
                out["bauen" if bereit else "einsprechen"].append(e)
            # Hochgeladen, aber noch nicht draussen: ebenfalls "Geplant".
            if g == "archiv" and (e["youtube_geplant"] or e["tiktok_entwurf"]):
                out["geplant"].append(e)
        # Was zuerst online geht, steht oben; Vorgemerktes ohne Termin davor.
        out["geplant"].sort(key=lambda e: e["youtube_geplant"] or datetime.min)
        return out

    def projekt_oder_fehler(name: str) -> Project:
        p = Project(ausgabe / name)
        if not p.state_file.exists():
            raise ShortsError(f"Kein Projekt namens {name!r}.")
        return p

    def sprechtempo() -> float:
        """Woerter je Sekunde -- fuer das Laengenlineal beim Tippen."""
        from ..calibrate import gespeichertes_tempo

        gemessen = gespeichertes_tempo(style)
        if gemessen is not None:
            return gemessen
        # Ohne Messung aus dem Wortbudget ableiten: es ist selbst kalibriert.
        lo, hi = style.structure.word_budget
        pausen = _pausenbudget(style)
        nutzbar = max(style.structure.target_duration_s - pausen, 1.0)
        return ((lo + hi) / 2) / nutzbar

    def seite(request: Request, vorlage: str, **kontext) -> HTMLResponse:
        kontext.setdefault("kanal", style.channel.name or "goodnews-shorts")
        # Die Aenderungszeit haengt am Stylesheet-Link. Ohne sie zeigt der
        # Browser nach einer Aenderung an stil.css weiter die alte Fassung,
        # und man sucht den Fehler im Quelltext statt im Cache.
        kontext.setdefault("stil_version", _stil_version())
        kontext.setdefault("stufen_gesamt", len(STUFEN))
        kontext.setdefault("veraltet", _veraltet_seit(gestartet, style))
        kontext.setdefault("nachtstart", style.nachtlauf.start)
        # Vormerken gibt es nur, wenn der Autopilot auch danach hochlaedt.
        kontext.setdefault(
            "vormerken_an", style.autopilot.hochladen and style.autopilot.nur_vorgemerkte
        )
        # Scheitert ein Upload des Autopiloten, steht es oben auf jeder Seite --
        # in einer Zeile auf der Startseite ging es drei Tage lang unter.
        if "autopilot_fehler" not in kontext:
            from .. import autopilot

            fehler_ = autopilot.fehler_uebersicht(ausgabe) if style.autopilot.hochladen else {}
            kontext["autopilot_fehler"] = []
            for pl, st in fehler_.items():
                name = dict(PLATTFORMEN).get(pl, pl)
                # Die Meldung beginnt oft schon mit dem Plattformnamen.
                grund = st["grund"].removeprefix(f"{name}: ")
                kontext["autopilot_fehler"].append(
                    {"plattform": pl, "name": name, **st, "grund": grund}
                )
            kontext.setdefault("pfad", request.url.path)
        return vorlagen.TemplateResponse(request, vorlage, kontext)

    # ------------------------------------------------------------------
    # Startseite
    # ------------------------------------------------------------------

    def themenvorschlaege() -> dict:
        """Die letzte Vorschlagsliste, jeder Vorschlag mit seinem Projekt, falls
        es schon eins gibt -- sonst legt man es aus Versehen doppelt an."""
        from .. import themensuche

        liste = themensuche.letzte_liste(style)
        job = laeufe.get(THEMENSUCHE)
        ergebnis = {
            "liste": liste,
            "kandidaten": [],
            "verworfen": [],
            "job": job.als_dict() if job else None,
        }
        if liste is None:
            return ergebnis
        projekte_je_link = {}
        for d in ausgabe.glob("*"):
            if (d / "state.json").exists():
                link = Project(d).read_state().source_url
                if link:
                    projekte_je_link[themensuche._normal(link)] = d.name
        def projekt_zu(k) -> str | None:
            # Der Artikel kann nach einer Weiterleitung unter anderem Link
            # liegen; dann zaehlt, was die Themensuche selbst angelegt hat.
            if k.projekt and (ausgabe / k.projekt / "state.json").exists():
                return k.projekt
            return projekte_je_link.get(themensuche._normal(k.meldung.url))

        for k in liste.kandidaten:
            ergebnis["kandidaten"].append({"k": k, "projekt": projekt_zu(k)})
        ergebnis["verworfen"] = [
            {"v": v, "projekt": projekt_zu(v.kandidat)} for v in liste.verworfen
        ]
        return ergebnis

    @app.get("/", response_class=HTMLResponse)
    def start(request: Request, fehler: str = "", hinweis: str = ""):
        nacht = laeufe.get(NACHTLAUF)
        return seite(
            request,
            "start.html",
            heute=heute(),
            fehler=fehler,
            hinweis=hinweis,
            autopilot=_autopilot_stand(style),
            nachtlauf_job=nacht.als_dict() if nacht else None,
            themen_job=(
                laeufe.get(THEMENSUCHE).als_dict() if laeufe.get(THEMENSUCHE) else None
            ),
            hochlade_termin=_hochlade_termin(style, ausgabe),
        )

    @app.get("/themen", response_class=HTMLResponse)
    def themen_seite(request: Request):
        return seite(
            request,
            "themen.html",
            themen=themenvorschlaege(),
            autopilot=_autopilot_stand(style),
            mindestpunkte=style.themensuche.mindestpunkte,
            skripte_schreiben=style.themensuche.skripte_schreiben,
        )

    @app.get("/einstellungen", response_class=HTMLResponse)
    def einstellungen_seite(request: Request, fehler: str = "", hinweis: str = ""):
        from .. import autopilot

        return seite(
            request,
            "einstellungen.html",
            fehler=fehler,
            hinweis=hinweis,
            stimme=normiere(style.voice.engine),
            budget="{} bis {}".format(*style.structure.word_budget),
            verbindungen=_verbindungen(style, autopilot.fehler_uebersicht(ausgabe)),
            # Google und TikTok kennen nur diesen Rueckweg (docs/veroeffentlichen.md).
            fremde_adresse=request.url.hostname != "127.0.0.1",
        )

    @app.get("/archiv", response_class=HTMLResponse)
    def archiv(request: Request):
        return seite(
            request,
            "archiv.html",
            projekte=[e for e in projekte() if e["gruppe"] == "archiv"],
        )

    def themensuche_starten() -> bool:
        """Themensuche im Hintergrund -- vom Knopf oder vom Autopiloten.

        False, wenn schon eine laeuft.
        """
        from .. import themensuche

        def arbeit_(job):
            job.notiz("Feeds werden gelesen")
            liste = themensuche.suchen(style, ausgabe, fortschritt=job.notiz)
            themensuche.speichern(liste, style)
            satz = f"{len(liste.kandidaten)} Vorschläge aus {liste.bewertet} bewerteten Meldungen"
            if liste.verworfen:
                satz += f", {len(liste.verworfen)} übersprungen"
            return satz

        if laeufe.laeuft(THEMENSUCHE):
            return False
        laeufe.aufraeumen(THEMENSUCHE)
        laeufe.starten(THEMENSUCHE, "themen", arbeit_)
        return True

    @app.post("/themen/suchen")
    def themen_suchen():
        """Der Knopf: rund eine Minute, je nach Server."""
        themensuche_starten()
        return RedirectResponse("/themen", status_code=303)

    def hochladen_starten(kandidaten) -> bool:
        """Fuer den Autopiloten: alle Kandidaten in einem Lauf, nacheinander.

        Ein Lauf statt einem je Projekt, damit jeder YouTube-Termin den
        vorigen schon sieht -- sonst landeten zwei Videos auf demselben Tag.
        """
        from .. import autopilot

        if laeufe.laeuft(AUTOPILOT):
            return False
        laeufe.aufraeumen(AUTOPILOT)
        laeufe.starten(
            AUTOPILOT,
            "hochladen",
            lambda job: autopilot.hochladen(kandidaten, style, ausgabe, notiz=job.notiz),
        )
        return True

    def rueckblick_starten() -> bool:
        """Fuer den Autopiloten: Wochenrueckblick anlegen und, wenn alle
        Aufnahmen da sind, gleich bauen. False, wenn schon einer laeuft."""
        from .. import autopilot

        if laeufe.laeuft(RUECKBLICK):
            return False

        def arbeit_(job):
            job.notiz("Kurzvideos für den Rückblick werden ausgewählt")
            projekt = autopilot.rueckblick_anlegen(ausgabe, style)
            if projekt is None:
                return "zu wenig neue fertige Kurzvideos für einen Rückblick"
            if arbeit.bereit_zum_bauen(projekt, style):
                job.notiz(f"{projekt.path.name}: alle Aufnahmen da, Video wird gebaut")
                return f"{projekt.path.name}: " + arbeit.rendern(job, projekt, style, False)
            fehlen = arbeit.aufnahmen_fehlen(projekt, projekt.read_script(), style)
            autopilot.mitteilen(
                style, f"Der Rückblick wartet auf {len(fehlen)} Aufnahme(n)."
            )
            return f"{projekt.path.name}: wartet auf {len(fehlen)} Aufnahme(n)"

        laeufe.aufraeumen(RUECKBLICK)
        laeufe.starten(RUECKBLICK, "rueckblick", arbeit_)
        return True

    app.state.rueckblick_starten = rueckblick_starten
    app.state.themensuche_starten = themensuche_starten
    app.state.hochladen_starten = hochladen_starten

    @app.get("/themen/stand")
    def themen_stand():
        job = laeufe.get(THEMENSUCHE)
        return {"job": job.als_dict() if job else None}

    @app.post("/einstellungen")
    def einstellungen_setzen(engine: str = Form(...)):
        """Stimme umstellen. Geschrieben wird in style.yaml -- die bleibt die
        einzige Wahrheit, die Oberflaeche ist nur ein Formular davor."""
        from ..einstellungen import setze

        try:
            setze(style.path, "voice", "engine", engine)
        except ShortsError as exc:
            ziel = f"/einstellungen?fehler={_quote(exc.message)}"
            if exc.hint:
                ziel += f"&hinweis={_quote(exc.hint)}"
            return RedirectResponse(ziel, status_code=303)

        # Die Anwendung haelt Style im Speicher. Ohne Neuladen zeigte die Seite
        # den neuen Wert, gearbeitet wuerde aber mit dem alten.
        style.reload()
        return RedirectResponse("/einstellungen", status_code=303)

    @app.post("/neu")
    def neu(
        url: str = Form(...),
        ignore_robots: bool = Form(False),
        allow_paywall: bool = Form(False),
    ):
        from ..stages import extract as s_extract

        # Stufe 1 laeuft hier direkt: sie dauert Sekunden, und ihre Fehler --
        # Bezahlschranke, robots.txt -- gehoeren sofort ans Formular zurueck.
        try:
            artikel = s_extract.extract(
                url.strip(), ignore_robots=ignore_robots, allow_paywall=allow_paywall
            )
        except ShortsError as exc:
            ziel = f"/?fehler={_quote(exc.message)}"
            if exc.hint:
                ziel += f"&hinweis={_quote(exc.hint)}"
            return RedirectResponse(ziel, status_code=303)

        projekt = Project.create(ausgabe, slug=slugify(artikel.title), url=artikel.url)
        projekt.write_article(artikel)
        zustand = projekt.read_state()
        zustand.mark("extract")
        projekt.write_state(zustand)

        laeufe.starten(
            projekt.path.name, "make", lambda job: arbeit.skript_schreiben(job, projekt, style)
        )
        return RedirectResponse(f"/projekt/{projekt.path.name}", status_code=303)

    # ------------------------------------------------------------------
    # Nachtlauf: Bilder pruefen und nachrechnen, bis alle passen
    # ------------------------------------------------------------------

    def nachtlauf_projekte() -> list[dict]:
        from .. import bildpruefung as bp
        from .. import nachtlauf

        eintraege = []
        for p in nachtlauf.kandidaten(ausgabe):
            try:
                skript = p.read_script()
            except (FileNotFoundError, ValueError):
                continue
            stand = bp.Befunde(p).uebersicht(bp.nummern(skript))
            modell = nachtlauf.bildmodell(p)
            zaehlung = {k: sum(1 for s in stand.values() if s["stand"] == k)
                        for k in ("ok", "abgelehnt", "ungeprueft", "fehlt")}
            eintraege.append(
                {
                    "name": p.path.name,
                    "titel": skript.title,
                    "modell": modell,
                    # Bilder eines anderen Modells sehen anders aus. Wird dort
                    # ein einzelnes Bild mit FLUX nachgerechnet, passt es nicht
                    # mehr zu den uebrigen -- deshalb nicht vorgewaehlt.
                    "passt": nachtlauf.passt(p, style),
                    "zaehlung": zaehlung,
                }
            )
        return eintraege

    def nachtlauf_starten_(projekte: list[Project], bis=None) -> None:
        """Von Hand oder von der Nachtwache: derselbe Lauf, dieselbe Anzeige."""
        from .. import nachtlauf

        nachtlauf_stopp.clear()

        def arbeit_(job) -> str:
            from ..stages import images as s_images

            bilanz = nachtlauf.run(
                projekte,
                style,
                melde=job.notiz,
                stopp=nachtlauf_stopp,
                bis=bis,
                belegt=laeufe.laeuft,
                # ComfyUI nur hochfahren, wenn der Bildserver nicht antwortet.
                vorbereiten=lambda: (
                    None
                    if style.visual.quelle == "server"
                    and s_images.server_pruefen(style, frisch=True) is None
                    else nachtlauf.comfy_sicherstellen(style, job.notiz)
                ),
            )
            # Wo jetzt alles da ist -- Bilder von heute Nacht, Aufnahmen vom
            # Handy, oder die Stimme kommt ohnehin aus der Maschine --, gleich
            # das Video bauen. Morgens liegt es fertig da. Alle Kandidaten,
            # nicht nur die mit Bildarbeit: Ein Projekt, dessen Bilder schon
            # stehen, wartet sonst ewig. Erst nach den Bildern, weil ComfyUI
            # dann seinen Speicher freigegeben hat -- der Stimmklon braucht 8 GB.
            videos = []
            for p in nachtlauf.kandidaten(ausgabe):
                if laeufe.laeuft(p.path.name) or not arbeit.bereit_zum_bauen(p, style):
                    continue
                job.notiz(f"{p.path.name}: Video wird gebaut")
                try:
                    arbeit.rendern(job, p, style, False)
                    videos.append(p.path.name)
                except ShortsError as exc:
                    job.notiz(f"  {p.path.name}: Video nicht gebaut -- {exc.message}")
            satz = bilanz.als_satz()
            return f"{satz}; {len(videos)} Video(s) gebaut" if videos else satz

        laeufe.starten(NACHTLAUF, "nachtlauf", arbeit_)

    def nachtwache_starten(projekte: list[Project]) -> bool:
        """Fuer die Nachtwache: False, wenn schon ein Nachtlauf laeuft."""
        if laeufe.laeuft(NACHTLAUF):
            return False
        from .. import nachtlauf

        bis = nachtlauf._uhr(style.nachtlauf.bis) if style.nachtlauf.bis else None
        nachtlauf_starten_(projekte, bis)
        return True

    app.state.nachtwache_starten = nachtwache_starten
    app.state.ausgabe = ausgabe

    # ------------------------------------------------------------------
    # Wochenrueckblick: mehrere fertige Kurzvideos in einem langen
    # ------------------------------------------------------------------

    @app.get("/rueckblick", response_class=HTMLResponse)
    def rueckblick_seite(request: Request, fehler: str = ""):
        from .. import rueckblick

        eintraege = []
        schon = rueckblick.verwendet(ausgabe)
        for p in rueckblick.kandidaten(ausgabe, style):
            skript_ = p.read_script()
            try:
                dauer = p.read_timeline().video_duration_s
            except (FileNotFoundError, ValueError):
                dauer = 0.0
            eintraege.append(
                {
                    "name": p.path.name,
                    "titel": skript_.title,
                    "datum": p.path.name[:10],
                    "dauer": round(dauer, 1),
                    "live": p.read_state().live_plattformen(),
                    "kurz": rueckblick.kurzvorschlag(skript_, style),
                    # Schon in einem Rueckblick: Kalenderwoche aus dem Ordnernamen.
                    "verwendet": [
                        r.read_state().created_at.strftime("KW %V")
                        if r.read_state().created_at
                        else r.path.name
                        for r in schon.get(p.path.name, [])
                    ],
                }
            )
        cfg = style.rueckblick
        return seite(
            request,
            "rueckblick.html",
            projekte=eintraege,
            rueckblicke=projekte(rueckblicke=True),
            ansagen=[
                (n, rueckblick.gemerkte_platzaufnahme(n, style))
                for n in range(1, cfg.teile[1] + 1)
            ],
            ansagen_ordner=cfg.platz_aufnahmen,
            fehler=fehler,
            einleitung=cfg.einleitung.format(anzahl="Drei"),
            teile=cfg.teile,
            mindest_s=cfg.mindest_s,
        )

    @app.post("/rueckblick")
    async def rueckblick_anlegen(request: Request):
        from .. import rueckblick

        formular = await request.form()
        # Je Kurzvideo ein Feld "platz_<name>" mit 1, 2, 3 ... oder leer.
        plaetze: dict[int, str] = {}
        for schluessel, wert in formular.items():
            if not schluessel.startswith("platz_") or not str(wert).strip():
                continue
            platz = int(str(wert))
            if platz in plaetze:
                return RedirectResponse(
                    f"/rueckblick?fehler={_quote(f'Platz {platz} ist doppelt vergeben.')}",
                    status_code=303,
                )
            plaetze[platz] = schluessel.removeprefix("platz_")
        if sorted(plaetze) != list(range(1, len(plaetze) + 1)):
            meldung = "Die Plätze müssen bei 1 anfangen und lückenlos sein."
            return RedirectResponse(f"/rueckblick?fehler={_quote(meldung)}", status_code=303)
        kurz = {
            str(k).removeprefix("kurz_"): str(v)
            for k, v in formular.items()
            if str(k).startswith("kurz_")
        }
        gueltig = {p.path.name: p for p in rueckblick.kandidaten(ausgabe, style)}
        gewaehlt = [gueltig[plaetze[n]] for n in sorted(plaetze) if plaetze[n] in gueltig]
        try:
            projekt = rueckblick.anlegen(
                gewaehlt, str(formular.get("einleitung", "")), ausgabe, style, kurz=kurz
            )
        except ShortsError as exc:
            return RedirectResponse(f"/rueckblick?fehler={_quote(exc.message)}", status_code=303)
        return RedirectResponse(f"/projekt/{projekt.path.name}/aufnehmen", status_code=303)

    @app.get("/nachtlauf", response_class=HTMLResponse)
    def nachtlauf_seite(request: Request, fehler: str = "", hinweis: str = ""):
        job = laeufe.get(NACHTLAUF)
        return seite(
            request,
            "nachtlauf.html",
            projekte=nachtlauf_projekte(),
            job=job.als_dict() if job else None,
            fehler=fehler,
            hinweis=hinweis,
            bildmodell=" bzw. ".join(sorted(s_images_modelle(style))),
            max_versuche=style.bildpruefung.max_versuche,
            comfy_da=_comfy_erreichbar(style),
            nacht=style.nachtlauf,
        )

    @app.post("/nachtlauf")
    async def nachtlauf_starten(request: Request):
        from .. import nachtlauf

        formular = await request.form()
        namen = [str(n) for n in formular.getlist("projekte")]
        gueltig = {p.path.name: p for p in nachtlauf.kandidaten(ausgabe)}
        projekte = [gueltig[n] for n in namen if n in gueltig]
        if not projekte:
            return RedirectResponse(
                f"/nachtlauf?fehler={_quote('Kein Projekt ausgewählt.')}", status_code=303
            )
        bis = None
        if roh := str(formular.get("bis", "")).strip():
            try:
                bis = datetime.strptime(roh, "%H:%M").time()
            except ValueError:
                return RedirectResponse(
                    f"/nachtlauf?fehler={_quote('Uhrzeit bitte als HH:MM.')}", status_code=303
                )

        try:
            nachtlauf_starten_(projekte, bis)
        except ShortsError as exc:
            return RedirectResponse(f"/nachtlauf?fehler={_quote(exc.message)}", status_code=303)
        return RedirectResponse("/nachtlauf", status_code=303)

    @app.get("/nachtlauf/stand")
    def nachtlauf_stand():
        job = laeufe.get(NACHTLAUF)
        return {"job": job.als_dict() if job else None}

    @app.post("/nachtlauf/anhalten")
    def nachtlauf_anhalten():
        nachtlauf_stopp.set()
        return RedirectResponse("/nachtlauf", status_code=303)

    @app.post("/nachtlauf/verwerfen")
    def nachtlauf_verwerfen():
        laeufe.aufraeumen(NACHTLAUF)
        return RedirectResponse("/nachtlauf", status_code=303)

    @app.post("/projekt/{name}/bild/{nummer}/passt")
    def bild_passt(name: str, nummer: int):
        """Ein abgelehntes Bild von Hand freigeben. Der Nachtlauf laesst es dann stehen."""
        from .. import bildpruefung as bp

        projekt = projekt_oder_fehler(name)
        bp.Befunde(projekt).von_hand_freigeben(nummer)
        return RedirectResponse(f"/projekt/{name}", status_code=303)

    # ------------------------------------------------------------------
    # Handbetrieb: fertiges Skript als JSON herein
    # ------------------------------------------------------------------

    @app.get("/import", response_class=HTMLResponse)
    def import_seite(request: Request, fehler: str = "", hinweis: str = ""):
        lo, hi = style.structure.word_budget
        return seite(
            request,
            "import.html",
            fehler=fehler,
            hinweis=hinweis,
            budget=f"{lo} bis {hi}",
            comfy_da=_comfy_erreichbar(style),
        )

    @app.post("/import")
    async def importieren(
        datei: UploadFile | None = None,
        eingefuegt: str = Form(""),
        platzhalter_bilder: bool = Form(False),
        sofort: bool = Form(False),
    ):
        from .. import handbetrieb

        rohtext = eingefuegt
        if datei is not None and datei.filename:
            rohtext = (await datei.read()).decode("utf-8", errors="replace")

        try:
            skript, artikel = handbetrieb.aus_text(rohtext)
            skript, ergaenzt = handbetrieb.umlaute_ergaenzen(skript)
        except ShortsError as exc:
            ziel = f"/import?fehler={_quote(exc.message)}"
            if exc.hint:
                ziel += f"&hinweis={_quote(exc.hint)}"
            return RedirectResponse(ziel, status_code=303)

        # Ueber die Prompt-Seite geholt? Dann den ganzen Artikel ins Projekt,
        # nicht nur Titel und Link -- so laesst sich das Skript spaeter
        # gegen den Text pruefen.
        if (gemerkt := _gemerkter_artikel(ausgabe, artikel.url)) is not None:
            artikel = gemerkt
        projekt = handbetrieb.anlegen(
            skript, artikel, ausgabe, prompt_fassung=_handprompt_fassung(style.root)
        )

        hinweise = ergaenzt + handbetrieb.warnungen(skript, style.structure.word_budget)
        if hinweise:
            zustand = projekt.read_state()
            zustand.notes["import_warnungen"] = hinweise
            projekt.write_state(zustand)

        # Bilder rechnen nachts (Nachtwache). Sofort nur auf Wunsch -- und nur
        # die Bilder: Bei eigener Stimme fehlt beim Einlesen noch die Aufnahme,
        # ein voller Lauf brach dort ab, bevor ein Bild entstand.
        if sofort or platzhalter_bilder:
            laeufe.starten(
                projekt.path.name,
                "bilder",
                lambda job: arbeit.nur_bilder(job, projekt, style, platzhalter_bilder),
            )
        return RedirectResponse(f"/projekt/{projekt.path.name}", status_code=303)

    # ------------------------------------------------------------------
    # Projektseite
    # ------------------------------------------------------------------

    @app.get("/projekt/{name}", response_class=HTMLResponse)
    def projekt_seite(request: Request, name: str, fehler: str = "", hinweis: str = ""):
        try:
            projekt = projekt_oder_fehler(name)
        except ShortsError as exc:
            return RedirectResponse(f"/?fehler={_quote(exc.message)}", status_code=303)

        zustand = projekt.read_state()
        job = laeufe.get(name)

        skript = None
        if zustand.done("script"):
            try:
                skript = projekt.read_script()
            except (FileNotFoundError, ValueError):
                pass

        return seite(
            request,
            "projekt.html",
            name=name,
            projekt=projekt,
            zustand=zustand,
            fehler=fehler,
            hinweis=hinweis,
            stufen=[(s, label, zustand.done(s)) for s, label in STUFEN],
            skript=skript,
            artikel=projekt.read_article() if zustand.done("extract") else None,
            job=job.als_dict() if job else None,
            tempo=round(sprechtempo(), 3),
            pausen=round(_pausenbudget(style), 2),
            max_s=style.structure.max_duration_s,
            ziel_s=style.structure.target_duration_s,
            ist_rueckblick="rueckblick" in zustand.notes,
            schon_dran=(
                [] if "rueckblick" in zustand.notes
                else themen.schon_dran(projekt, ausgabe, style.wiederholung)
            ),
            rangliste=sorted(
                (
                    k for k in (zustand.notes.get("rueckblick") or {}).get("kapitel", [])
                    if isinstance(k, dict)
                ),
                key=lambda k: k["platz"],
            ),
            hat_video=projekt.mp4.exists(),
            video_version=_dateiversion(projekt.mp4),
            metadaten_text=_metadaten_text(projekt),
            hat_vorschau=projekt.preview_mp4.exists(),
            comfy_da=_comfy_erreichbar(style),
            stimme=normiere(style.voice.engine),
            eigene_stimme=normiere(style.voice.engine) == "aufnahmen",
            vorhandene_aufnahmen=_vorhandene_aufnahmen(projekt),
            aufnahmen=_aufnahmen_uebersicht(projekt),
            hat_bilder=zustand.done("images"),
            fehlende_bilder=(
                arbeit.fehlende_bilder(projekt, skript) if skript is not None else []
            ),
            vorhandene_bilder=_vorhandene_bilder(projekt, skript),
            bildliste=_bildliste(projekt, skript),
            pruefung=_pruefung(projekt, skript),
            fakten=_fakten(projekt, skript),
            # Fassung als Fragezeichen an der URL, sonst zeigt der Browser
            # nach dem Neuerzeugen das alte Vorschaubild.
            thumbnail=(
                _dateiversion(projekt.thumbnail) if projekt.thumbnail.exists() else None
            ),
            veroeffentlichung=_veroeffentlichung(zustand),
            verbindungen=_verbindungen(style),
            upload=style.upload,
            planen_vorschlag=_planen_vorschlag(
                (
                    "rueckblick" in zustand.notes
                    and style.upload.youtube_rueckblick_uhrzeit
                )
                or style.upload.youtube_planen_uhrzeit
            ),
            irgendwo_live=bool(zustand.live_plattformen()),
            vorgemerkt=autopilot_vorgemerkt(zustand),
            hochlade_termin=_hochlade_termin(style, ausgabe, zustand),
            # Der Zwischenstopp: Ein vom Sprachmodell geschriebenes Skript
            # braucht eine Freigabe. Im Handbetrieb ist das Projekt schon beim
            # Anlegen freigegeben -- der Mensch hat das Skript mitgebracht.
            braucht_freigabe=skript is not None and not zustand.approved,
            skript_fehler=zustand.notes.get("skript_fehler"),
        )

    @app.get("/projekt/{name}/stand")
    def stand(name: str):
        try:
            projekt = projekt_oder_fehler(name)
        except ShortsError as exc:
            return JSONResponse({"fehler": exc.message}, status_code=404)
        zustand = projekt.read_state()
        job = laeufe.get(name)
        return {
            "stufen": {s: zustand.done(s) for s, _ in STUFEN},
            "freigegeben": zustand.approved,
            "job": job.als_dict() if job else None,
            "hat_video": projekt.mp4.exists(),
        }

    # ------------------------------------------------------------------
    # Zwischenstopp
    # ------------------------------------------------------------------

    @app.post("/projekt/{name}/freigeben")
    async def freigeben(request: Request, name: str):
        projekt = projekt_oder_fehler(name)
        formular = await request.form()

        skript = projekt.read_script()
        texte = {}
        for seg in skript.segments:
            wert = formular.get(f"segment_{seg.index}")
            if wert is not None:
                texte[seg.index] = " ".join(str(wert).split())

        aktualisiert, geaendert = _texte_uebernehmen(skript, texte)
        if geaendert:
            projekt.write_script(aktualisiert)

        zustand = projekt.read_state()
        zustand.approved = True
        from datetime import datetime as _dt

        zustand.approved_at = _dt.now()
        if geaendert:
            zustand.notes["script_bearbeitet"] = geaendert
            zustand.text_geaendert()
        projekt.write_state(zustand)

        if formular.get("und_rendern") is not None:
            platzhalter = formular.get("platzhalter_bilder") is not None
            laeufe.starten(
                name, "render", lambda job: arbeit.rendern(job, projekt, style, platzhalter)
            )
        elif _bilder_gleich(projekt):
            laeufe.starten(
                name, "bilder", lambda job: arbeit.bilder_vom_server(job, projekt, style)
            )
        return RedirectResponse(f"/projekt/{name}", status_code=303)

    def _bilder_gleich(projekt: Project) -> bool:
        """Autopilot: nach der Freigabe sofort Bilder, wenn der Server antwortet.

        Nur der Server -- lokal braucht ein Bild zwoelf Minuten, das bleibt
        Sache des Nachtlaufs.
        """
        from ..stages import images as s_images

        if (
            not style.autopilot.bilder_nach_freigabe
            or style.visual.quelle != "server"
            or laeufe.laeuft(projekt.path.name)
        ):
            return False
        if not arbeit.fehlende_bilder(projekt, projekt.read_script()):
            return False
        return s_images.server_pruefen(style, frisch=True) is None

    @app.post("/projekt/{name}/fakten")
    def fakten_pruefen(name: str):
        """Skript erneut gegen den Artikel pruefen -- nach einer Textaenderung."""
        from ..stages import fakten

        projekt = projekt_oder_fehler(name)
        if not projekt.article_file.exists():
            return RedirectResponse(
                f"/projekt/{name}?fehler={_quote('Kein Artikeltext da -- nichts zum Abgleichen.')}",
                status_code=303,
            )
        try:
            bericht = fakten.pruefen(
                projekt.read_article(), projekt.read_script(), style, on_cost=projekt.add_cost
            )
        except ShortsError as exc:
            meldung = "Faktenprüfung fehlgeschlagen: " + exc.message
            ziel = f"/projekt/{name}?fehler={_quote(meldung)}"
            return RedirectResponse(ziel, status_code=303)
        fakten.ablegen(projekt, bericht)
        n = len(bericht.sichtbar)
        text = f"{n} Stellen markiert." if n else "Nichts markiert."
        ziel = f"/projekt/{name}?hinweis={_quote('Fakten geprüft: ' + text)}#fakten"
        return RedirectResponse(ziel, status_code=303)

    @app.post("/projekt/{name}/fakten/uebernehmen/{nummer}")
    def fakten_uebernehmen(name: str, nummer: int):
        """Den Vorschlag der Faktenpruefung fuer ein Segment einsetzen."""
        from ..stages import fakten

        projekt = projekt_oder_fehler(name)
        if laeufe.laeuft(name):
            return RedirectResponse(
                f"/projekt/{name}?fehler={_quote('Gerade läuft etwas -- danach übernehmen.')}",
                status_code=303,
            )
        grund = fakten.uebernehmen(projekt, style, nummer)
        if grund:
            return RedirectResponse(f"/projekt/{name}?fehler={_quote(grund)}#fakten",
                                    status_code=303)
        hinweis = f"Vorschlag für Segment {nummer} übernommen."
        return RedirectResponse(f"/projekt/{name}?hinweis={_quote(hinweis)}#fakten",
                                status_code=303)

    @app.post("/projekt/{name}/fakten/zuruecknehmen/{nummer}")
    def fakten_zuruecknehmen(name: str, nummer: int):
        from ..stages import fakten

        projekt = projekt_oder_fehler(name)
        if laeufe.laeuft(name) or not fakten.zuruecknehmen(projekt, nummer):
            meldung = "Nicht zurückgenommen -- der Text wurde inzwischen geändert."
            return RedirectResponse(f"/projekt/{name}?fehler={_quote(meldung)}#fakten",
                                    status_code=303)
        return RedirectResponse(
            f"/projekt/{name}?hinweis={_quote(f'Segment {nummer}: alter Text zurück.')}#fakten",
            status_code=303,
        )

    @app.post("/projekt/{name}/rangliste")
    async def rangliste_aendern(request: Request, name: str):
        """Die Texte der Rangliste eines Rueckblicks aendern und neu bauen.

        Nur die Montage laeuft neu: Die Rangliste ist eine Bildebene, Ton und
        Bilder bleiben, wie sie sind.
        """
        projekt = projekt_oder_fehler(name)
        formular = await request.form()
        zustand = projekt.read_state()
        angaben = zustand.notes.get("rueckblick") or {}
        for k in angaben.get("kapitel", []):
            if isinstance(k, dict):
                neu = " ".join(str(formular.get(f"kurz_{k['platz']}", "")).split())
                if neu:
                    k["kurz"] = neu
        zustand.notes["rueckblick"] = angaben
        # Die Sprecherspur gleich mit: Bei eigenen Aufnahmen kostet sie
        # Sekunden, und so greift eine geaenderte Pegelung auch hier.
        zustand.unmark("voice")
        zustand.unmark("render")
        projekt.write_state(zustand)
        if not laeufe.laeuft(name) and arbeit.bereit_zum_bauen(projekt, style):
            laeufe.starten(
                name, "render", lambda job: arbeit.rendern(job, projekt, style, False)
            )
        return RedirectResponse(f"/projekt/{name}", status_code=303)

    @app.post("/projekt/{name}/rendern")
    def rendern(name: str, platzhalter_bilder: bool = Form(False)):
        projekt = projekt_oder_fehler(name)
        if not projekt.read_state().approved:
            return RedirectResponse(
                f"/projekt/{name}?fehler={_quote('Erst freigeben, dann rendern.')}",
                status_code=303,
            )
        laeufe.starten(
            name, "render", lambda job: arbeit.rendern(job, projekt, style, platzhalter_bilder)
        )
        return RedirectResponse(f"/projekt/{name}", status_code=303)

    @app.get("/projekt/{name}/aufnahme/{nummer}")
    def aufnahme_anhoeren(name: str, nummer: int):
        """Die abgelegte Aufnahme ausliefern -- ungeschnitten, zum Anhoeren."""
        from ..tts.aufnahmen import ENDUNGEN, ORDNER

        projekt = projekt_oder_fehler(name)
        for pfad in sorted((projekt.path / ORDNER).glob(f"segment_{nummer:02d}.*")):
            if pfad.suffix.lower() in ENDUNGEN:
                return FileResponse(pfad)
        return JSONResponse({"fehler": "Keine Aufnahme fuer dieses Segment."}, status_code=404)

    @app.post("/projekt/{name}/zuschnitt")
    async def zuschnitt_setzen(request: Request, name: str):
        """Wie viel vorne und hinten weg soll. Die Dateien bleiben unberuehrt."""
        from ..tts.aufnahmen import ORDNER, stille_am_rand, zuschnitt_schreiben

        projekt = projekt_oder_fehler(name)
        ordner = projekt.path / ORDNER
        formular = await request.form()
        skript = projekt.read_script()

        automatisch = formular.get("automatisch") is not None
        werte: dict[int, tuple[float, float]] = {}
        for seg in skript.segments:
            if automatisch:
                quelle = _aufnahme_pfad(projekt, seg.index)
                werte[seg.index] = stille_am_rand(quelle) if quelle else (0.0, 0.0)
            else:
                werte[seg.index] = (
                    _sekunden(formular.get(f"vorne_{seg.index}")),
                    _sekunden(formular.get(f"hinten_{seg.index}")),
                )

        zuschnitt_schreiben(ordner, werte)
        zustand = projekt.read_state()
        zustand.text_geaendert()  # andere Laengen, also Ton und Montage neu
        projekt.write_state(zustand)

        if not automatisch:
            hinweis = "Zuschnitt gespeichert. Die Aufnahmen selbst bleiben unverändert."
        else:
            # Beim ersten Anlauf trug die Messung ueberall Nullen ein und sagte
            # nichts dazu -- man stand vor einer leeren Datei ohne Erklaerung.
            gefunden = sum(1 for v, h in werte.values() if v or h)
            ohne = sorted(n for n, (v, h) in werte.items() if not v and not h)
            hinweis = (
                f"Stille gemessen: bei {gefunden} von {len(werte)} Segmenten "
                "etwas gefunden und eingetragen."
            )
            if ohne:
                hinweis += (
                    f" Ohne Fund: Segment {', '.join(str(n) for n in ohne)} — dort ist"
                    " entweder keine Stille an den Rändern, oder der Raum ist zu laut,"
                    " um sie sicher von der Stimme zu trennen. Von Hand eintragen geht"
                    " weiterhin."
                )
        return RedirectResponse(f"/projekt/{name}?hinweis={_quote(hinweis)}", status_code=303)

    @app.post("/projekt/{name}/bilder")
    def bilder_erzeugen(
        name: str,
        platzhalter_bilder: bool = Form(False),
        nur_fehlende: bool = Form(False),
    ):
        """Nur Stufe 5. Bei eigener Stimme der Schritt vor dem Einsprechen."""
        projekt = projekt_oder_fehler(name)
        laeufe.starten(
            name,
            "render",
            lambda job: arbeit.nur_bilder(
                job, projekt, style, platzhalter_bilder, nur_fehlende
            ),
        )
        return RedirectResponse(f"/projekt/{name}", status_code=303)

    @app.post("/projekt/{name}/bild/{nummer}/neu")
    def bild_neu(
        name: str,
        nummer: int,
        prompt: str = Form(""),
        variante: str = Form(""),
    ):
        """Ein einzelnes Bild neu erzeugen, auf Wunsch mit geaendertem Prompt.

        Der Prompt wird vor dem Lauf gespeichert -- sonst rechnet die Maschine
        minutenlang und das Skript behaelt trotzdem den alten Text.

        ``variante`` entscheidet ueber den Seed. Ohne sie kommt bei
        unveraendertem Prompt byteweise dasselbe Bild heraus -- der Seed ist
        deterministisch. Wer etwas anderes sehen will, braucht einen anderen.
        """
        projekt = projekt_oder_fehler(name)
        try:
            geaendert = arbeit.prompt_setzen(projekt, nummer, prompt)
        except (StopIteration, ValueError):
            return projekt_seite(name, fehler=f"Bild {nummer} gibt es in diesem Skript nicht.")

        # Ein unveraenderter Prompt ohne neue Variante ergaebe dasselbe Bild.
        # Das waere kein Fehler, aber drei Minuten Rechenzeit fuer nichts.
        if (meldung := _comfy_fehlt()):
            return projekt_seite(name, fehler=meldung)

        nr = 0
        if variante == "weiter" or not geaendert:
            nr = arbeit.naechste_variante(projekt, style, nummer)

        laeufe.starten(
            name,
            "render",
            lambda job: arbeit.einzelbild(job, projekt, style, nummer, False, nr),
        )
        return RedirectResponse(f"/projekt/{name}", status_code=303)

    def _comfy_fehlt() -> str | None:
        """Meldung, wenn ComfyUI nicht antwortet -- sonst None.

        Fuer einen gezielten Auftrag ('dieses Bild neu', 'diese Varianten')
        ist ein Platzhalter nie das Gewollte: Er ueberschreibt ein echtes Bild
        mit einem Streifenmuster. Beim grossen Knopf 'Bilder erzeugen' gibt es
        dafuer ein sichtbares Kaestchen -- hier wird abgebrochen.
        """
        if _comfy_erreichbar(style):
            return None
        return (
            "Weder der Bildserver noch ComfyUI ist erreichbar — es entstuenden "
            "Platzhalterbilder, die die vorhandenen ueberschreiben. ComfyUI startest du mit:\n"
            "cd ~/ComfyUI && .venv/bin/python main.py --listen 127.0.0.1 --port 8188"
        )

    @app.post("/projekt/{name}/bilder/varianten")
    async def varianten_erzeugen(request: Request, name: str):
        """Von mehreren ausgewaehlten Bildern je eine neue Variante.

        Die Auswahl kommt als mehrfaches Feld 'auswahl' und wird direkt aus der
        Anfrage gelesen -- wie beim Zuschnitt der Aufnahmen auch.
        """
        projekt = projekt_oder_fehler(name)
        formular = await request.form()
        auswahl: list[int] = []
        for wert in formular.getlist("auswahl"):
            try:
                auswahl.append(int(wert))
            except (TypeError, ValueError):
                continue
        if not auswahl:
            return projekt_seite(name, hinweis="Kein Bild ausgewählt.")
        if (meldung := _comfy_fehlt()):
            return projekt_seite(name, fehler=meldung)

        laeufe.starten(
            name,
            "render",
            lambda job: arbeit.mehrere_varianten(job, projekt, style, auswahl, False),
        )
        return RedirectResponse(f"/projekt/{name}", status_code=303)

    @app.post("/projekt/{name}/bild/0/text")
    def thumbnail_text(name: str, thumbnail_text: str = Form("")):
        """Nur den Satz auf dem Vorschaubild aendern.

        Ohne ComfyUI: Das Motiv liegt als Rohbild in .work und wird nur neu
        beschriftet. Deshalb auch kein Hintergrundlauf -- das dauert Sekunden.
        """
        projekt = projekt_oder_fehler(name)
        geaendert = arbeit.thumbnail_text_setzen(projekt, thumbnail_text)
        if not arbeit.thumbnail_neu_beschriften(projekt, style):
            return projekt_seite(
                name,
                hinweis=(
                    "Der Satz ist gespeichert, aber es liegt noch kein Motiv vor. "
                    "Erzeuge das Vorschaubild einmal, dann wirkt er."
                    if geaendert
                    else "Es liegt noch kein Vorschaubild vor."
                ),
            )
        return RedirectResponse(f"/projekt/{name}", status_code=303)

    @app.post("/projekt/{name}/bild/{nummer}/loeschen")
    def bild_loeschen(name: str, nummer: int, prompt: str = Form("")):
        """Bild beiseitelegen. Der Prompt im Formular wird mitgespeichert,
        damit eine Aenderung nicht verlorengeht, wenn man erst loeschen will."""
        projekt = projekt_oder_fehler(name)
        try:
            arbeit.prompt_setzen(projekt, nummer, prompt)
        except (StopIteration, ValueError):
            return projekt_seite(name, fehler=f"Bild {nummer} gibt es in diesem Skript nicht.")
        if not arbeit.bild_loeschen(projekt, nummer):
            return projekt_seite(name, hinweis=f"Bild {nummer} lag gar nicht vor.")
        return RedirectResponse(f"/projekt/{name}", status_code=303)

    @app.post("/projekt/{name}/skript/schreiben")
    def skript_neu_schreiben(name: str, zurueck: str = Form("")):
        """Stufe 2 noch einmal -- fuer Projekte, deren Skript gescheitert ist.

        Der Artikel liegt schon da; neu geholt wird er nicht.
        """
        projekt = projekt_oder_fehler(name)
        ziel = zurueck if zurueck.startswith("/") else f"/projekt/{name}"
        if not projekt.article_file.exists():
            return RedirectResponse(
                f"{ziel}?fehler={_quote('Zu diesem Projekt liegt kein Artikel vor.')}",
                status_code=303,
            )
        try:
            laeufe.starten(name, "make", lambda job: arbeit.skript_schreiben(job, projekt, style))
        except ShortsError as exc:
            return RedirectResponse(f"{ziel}?fehler={_quote(exc.message)}", status_code=303)
        return RedirectResponse(ziel, status_code=303)

    @app.post("/projekt/{name}/skript")
    async def skript_ersetzen(request: Request, name: str):
        """Ein ueberarbeitetes Skript einlesen, ohne das Projekt neu anzulegen.

        Bilder bleiben liegen, wenn die Bildprompts unveraendert sind -- sonst
        kostet jede Textkorrektur wieder eine Viertelstunde Rechenzeit.
        """
        from .. import handbetrieb

        projekt = projekt_oder_fehler(name)
        formular = await request.form()
        datei = formular.get("datei")
        rohtext = str(formular.get("eingefuegt") or "")
        if datei is not None and getattr(datei, "filename", ""):
            rohtext = (await datei.read()).decode("utf-8", errors="replace")

        try:
            neu, _artikel = handbetrieb.aus_text(rohtext)
            neu, ergaenzt = handbetrieb.umlaute_ergaenzen(neu)
        except ShortsError as exc:
            ziel = f"/projekt/{name}?fehler={_quote(exc.message)}"
            if exc.hint:
                ziel += f"&hinweis={_quote(exc.hint)}"
            return RedirectResponse(ziel, status_code=303)

        alt = projekt.read_script()
        bilder_gleich = [s.image_prompt for s in alt.segments] == [
            s.image_prompt for s in neu.segments
        ]
        projekt.write_script(neu)

        zustand = projekt.read_state()
        zustand.text_geaendert()
        if not bilder_gleich:
            zustand.unmark("images")
        zustand.notes["import_warnungen"] = ergaenzt + handbetrieb.warnungen(
            neu, style.structure.word_budget
        )
        projekt.write_state(zustand)

        hinweis = "Skript ersetzt." + (
            " Bildprompts unverändert, die Bilder bleiben."
            if bilder_gleich
            else " Bildprompts geändert, die Bilder müssen neu."
        )
        return RedirectResponse(f"/projekt/{name}?hinweis={_quote(hinweis)}", status_code=303)

    @app.post("/projekt/{name}/vormerken")
    async def vormerken(request: Request, name: str):
        """Zum Hochladen vormerken: Der Autopilot nimmt es beim naechsten
        Nachsehen mit (autopilot.nur_vorgemerkte)."""
        from .. import autopilot

        projekt = projekt_oder_fehler(name)
        formular = await request.form()
        an = str(formular.get("an", "1")) == "1"
        zurueck = str(formular.get("zurueck") or f"/projekt/{name}")
        if not zurueck.startswith("/") or zurueck.startswith("//"):
            zurueck = f"/projekt/{name}"
        if an and not projekt.read_state().done("render"):
            return RedirectResponse(
                f"/projekt/{name}?fehler={_quote('Erst das Video bauen, dann vormerken.')}",
                status_code=303,
            )
        autopilot.vormerken(projekt, an)
        return RedirectResponse(zurueck, status_code=303)

    @app.post("/projekt/{name}/gepostet")
    def tiktok_gepostet(name: str):
        """Der TikTok-Entwurf ist in der App gepostet -- ein Klick statt des
        Formulars unter 'Veroeffentlicht'. Der Link bleibt, falls es einen gab."""
        projekt = projekt_oder_fehler(name)
        zustand = projekt.read_state()
        vorher = zustand.veroeffentlicht.get("tiktok")
        zustand.setze_veroeffentlicht("tiktok", True, url=vorher.url if vorher else "")
        projekt.write_state(zustand)
        return RedirectResponse("/#geplant", status_code=303)

    @app.post("/projekt/{name}/tiktok/neu")
    def tiktok_neu(name: str, zurueck: str = Form("")):
        """Der Entwurf ist in der TikTok-App geloescht -- noch einmal schicken.

        Der Vermerk "Entwurf im Posteingang" sperrt sonst jeden zweiten
        Versuch (gegen Duplikate). Ist das Video vorgemerkt, schickt der
        Autopilot es zu seiner Zeit -- am YouTube-Tag, ist der schon da, in
        der naechsten Minute. Sonst geht es gleich los.
        """
        from .. import autopilot
        from .. import veroeffentlichen as v

        projekt = projekt_oder_fehler(name)
        zustand = projekt.read_state()
        eintrag = zustand.veroeffentlicht.get("tiktok")
        ziel = zurueck if zurueck.startswith("/") and not zurueck.startswith("//") else ""
        if eintrag and eintrag.live:
            # Schon gepostet -- da gibt es nichts neu zu schicken.
            return RedirectResponse(ziel or f"/projekt/{name}", status_code=303)
        if eintrag and eintrag.sichtbarkeit == "ENTWURF":
            zustand.veroeffentlicht.pop("tiktok")
            projekt.write_state(zustand)
        autopilot._fehler_vergessen(projekt, "tiktok")
        if not (style.autopilot.hochladen and autopilot_vorgemerkt(zustand)):

            def arbeit_(job):
                v.tiktok_entwurf(projekt, style, notiz=job.notiz)
                return "TikTok-Entwurf im Posteingang"

            laeufe.starten(name, "tiktok", arbeit_)
        return RedirectResponse(ziel or f"/projekt/{name}", status_code=303)

    @app.post("/projekt/{name}/veroeffentlicht")
    async def veroeffentlicht_setzen(request: Request, name: str):
        """Festhalten, wo der Short online ist.

        Hochgeladen wird von Hand, die Anwendung kann es also nicht wissen --
        sie kann es nur behalten. Ein Haken je Plattform, dazu wahlweise der
        Link zum Beitrag.
        """
        projekt = projekt_oder_fehler(name)
        formular = await request.form()
        zustand = projekt.read_state()
        for schluessel, _label in PLATTFORMEN:
            zustand.setze_veroeffentlicht(
                schluessel,
                live=formular.get(f"live_{schluessel}") is not None,
                url=str(formular.get(f"url_{schluessel}") or ""),
            )
        projekt.write_state(zustand)

        live = zustand.live_plattformen()
        offen = [label for _s, label in PLATTFORMEN if label not in live]
        if not live:
            hinweis = "Als noch nicht veröffentlicht vermerkt."
        elif offen:
            hinweis = f"Live auf {' und '.join(live)}. Offen: {', '.join(offen)}."
        else:
            hinweis = f"Live auf {' und '.join(live)}."
        return RedirectResponse(f"/projekt/{name}?hinweis={_quote(hinweis)}", status_code=303)

    # ------------------------------------------------------------------
    # Direkt veroeffentlichen
    # ------------------------------------------------------------------

    # Laufende Anmeldungen: state -> (Plattform, PKCE-Verifier, Rueckweg,
    # Seite, auf die es danach zurueckgeht). Im Speicher reicht: Eine
    # Anmeldung dauert Sekunden, und nach einem Neustart meldet man sich neu an.
    anmeldungen: dict[str, tuple[str, str, str, str]] = {}

    def plattform_oder_fehler(plattform: str) -> str:
        if plattform not in dict(PLATTFORMEN):
            raise ShortsError(f"Unbekannte Plattform {plattform!r}.")
        return plattform

    @app.get("/verbinden/{plattform}")
    def verbinden(request: Request, plattform: str, zurueck: str = "/"):
        """Zur Anmeldeseite der Plattform. Sie schickt mit einem Code zurueck."""
        import secrets

        from ..veroeffentlichen import MODULE
        from ..veroeffentlichen.zugang import app_oder_fehler, pkce_paar

        plattform = plattform_oder_fehler(plattform)
        # Nur Pfade innerhalb der Oberflaeche -- kein Sprung auf fremde Seiten.
        if not zurueck.startswith("/") or zurueck.startswith("//"):
            zurueck = "/"
        try:
            zugang = app_oder_fehler(plattform)
        except ShortsError as exc:
            return RedirectResponse(
                f"{zurueck}?fehler={_quote(exc.message)}&hinweis={_quote(exc.hint or '')}",
                status_code=303,
            )
        # Der Rueckweg muss exakt so bei der Plattform eingetragen sein --
        # also mit genau dem Host, unter dem die Oberflaeche gerade laeuft.
        rueckweg = f"{request.url.scheme}://{request.url.netloc}/verbinden/{plattform}/zurueck"
        state = secrets.token_urlsafe(24)
        verifier, challenge = pkce_paar(hex_challenge=plattform == "tiktok")
        anmeldungen[state] = (plattform, verifier, rueckweg, zurueck)
        ziel = MODULE[plattform].anmelde_url(zugang, rueckweg, state, challenge)
        return RedirectResponse(ziel, status_code=303)

    @app.get("/verbinden/{plattform}/zurueck")
    def verbinden_zurueck(
        plattform: str, code: str = "", state: str = "", error: str = "",
        error_description: str = "",
    ):
        from ..veroeffentlichen import MODULE, neuer_client
        from ..veroeffentlichen.zugang import Tokenablage, app_oder_fehler

        plattform = plattform_oder_fehler(plattform)
        name = dict(PLATTFORMEN)[plattform]
        # Nur Anmeldungen annehmen, die diese Oberflaeche selbst begonnen hat.
        eintrag = anmeldungen.pop(state, None)
        if eintrag is None or eintrag[0] != plattform:
            # Haeufigster Grund: Der Dienst wurde zwischen Hin- und Rueckweg
            # neu gestartet, oder die Anmeldung begann an einer anderen Adresse.
            log.warning("Anmeldung ohne passenden Beginn", plattform=plattform, fehler=error)
            return RedirectResponse(
                f"/?fehler={_quote(f'Die Anmeldung bei {name} passt zu keiner laufenden.')}"
                f"&hinweis={_quote('Noch einmal auf „Verbinden“ klicken.')}",
                status_code=303,
            )
        _p, verifier, rueckweg, zurueck = eintrag
        if error or not code:
            grund = error_description or error or "ohne Code"
            log.warning("Anmeldung abgelehnt", plattform=plattform, grund=grund)
            return RedirectResponse(
                f"{zurueck}?fehler={_quote(f'{name} hat die Anmeldung abgelehnt: {grund}')}",
                status_code=303,
            )
        try:
            with neuer_client() as client:
                token = MODULE[plattform].code_tauschen(
                    client, app_oder_fehler(plattform), code, rueckweg, verifier
                )
        except ShortsError as exc:
            log.warning("Code-Tausch gescheitert", plattform=plattform, fehler=exc.message)
            return RedirectResponse(
                f"{zurueck}?fehler={_quote(exc.message)}&hinweis={_quote(exc.hint or '')}",
                status_code=303,
            )
        Tokenablage(style.root).schreiben(plattform, token, anmeldung=True)
        log.info("Verbunden", plattform=plattform, rechte=str(token.get("scope", "")))
        # Was der Autopilot wegen der abgelaufenen Anmeldung liegen liess,
        # gleich wieder versuchen -- nicht erst nach wiederholen_h.
        from .. import autopilot

        offen = autopilot.fehler_vergessen_alle(ausgabe, plattform)
        satz = f"Mit {name} verbunden."
        if offen:
            satz += (
                f" Der Autopilot lädt {offen} liegen gebliebene Videos"
                " in der nächsten Minute hoch."
            )
        return RedirectResponse(f"{zurueck}?hinweis={_quote(satz)}", status_code=303)

    @app.post("/verbinden/{plattform}/pruefen")
    async def verbindung_pruefen(request: Request, plattform: str):
        """Die Verbindung bei der Plattform ausprobieren -- fuer die Statusanzeige."""
        from ..veroeffentlichen import verbindung_pruefen as pruefen

        plattform = plattform_oder_fehler(plattform)
        zurueck = str((await request.form()).get("zurueck") or "/einstellungen")
        if not zurueck.startswith("/") or zurueck.startswith("//"):
            zurueck = "/einstellungen"
        try:
            satz = pruefen(plattform, style)
        except ShortsError as exc:
            return RedirectResponse(
                f"{zurueck}?fehler={_quote(exc.message)}&hinweis={_quote(exc.hint or '')}",
                status_code=303,
            )
        return RedirectResponse(f"{zurueck}?hinweis={_quote(satz)}", status_code=303)

    @app.post("/verbinden/{plattform}/trennen")
    async def verbindung_trennen(request: Request, plattform: str):
        from ..veroeffentlichen.zugang import Tokenablage

        plattform = plattform_oder_fehler(plattform)
        Tokenablage(style.root).loeschen(plattform)
        zurueck = str((await request.form()).get("zurueck") or "/")
        if not zurueck.startswith("/") or zurueck.startswith("//"):
            zurueck = "/"
        hinweis = f"Verbindung zu {dict(PLATTFORMEN)[plattform]} gelöscht."
        return RedirectResponse(f"{zurueck}?hinweis={_quote(hinweis)}", status_code=303)

    @app.post("/projekt/{name}/veroeffentlichen")
    async def veroeffentlichen(request: Request, name: str):
        """Der Knopf: short.mp4 auf die angehakten Plattformen laden."""
        from .. import veroeffentlichen as v

        projekt = projekt_oder_fehler(name)
        formular = await request.form()
        gewaehlt = [
            s
            for s in style.upload.plattformen
            if s in v.KNOPF and formular.get(f"auf_{s}") is not None
        ]
        if not gewaehlt:
            return RedirectResponse(
                f"/projekt/{name}?fehler={_quote('Keine Plattform angehakt.')}", status_code=303
            )
        erneut = formular.get("erneut") is not None
        geplant = None
        if formular.get("planen") is not None:
            try:
                geplant = datetime.strptime(str(formular.get("planen_um") or ""), "%Y-%m-%dT%H:%M")
            except ValueError:
                return RedirectResponse(
                    f"/projekt/{name}?fehler={_quote('Planen: Datum und Uhrzeit fehlen.')}",
                    status_code=303,
                )
            if geplant <= datetime.now():
                return RedirectResponse(
                    f"/projekt/{name}?fehler={_quote('Planen: Die Zeit ist schon vorbei.')}",
                    status_code=303,
                )

        def arbeit_(job):
            return v.zusammenfassung(
                v.veroeffentlichen(
                    projekt, style, gewaehlt, notiz=job.notiz, erneut=erneut, geplant=geplant
                )
            )

        laeufe.starten(name, "hochladen", arbeit_)
        return RedirectResponse(f"/projekt/{name}", status_code=303)

    @app.post("/projekt/{name}/tiktok/entwurf")
    def tiktok_entwurf(name: str):
        """Als Entwurf in den TikTok-Posteingang -- veroeffentlicht wird in der App."""
        from .. import veroeffentlichen as v

        projekt = projekt_oder_fehler(name)

        def arbeit_(job):
            v.tiktok_entwurf(projekt, style, notiz=job.notiz)
            job.notiz(
                "Fertig: In der TikTok-App auf die Benachrichtigung im Posteingang "
                "tippen, Text einfügen, Sound und Sichtbarkeit wählen, posten."
            )
            return "TikTok-Entwurf im Posteingang"

        laeufe.starten(name, "tiktok", arbeit_)
        return RedirectResponse(f"/projekt/{name}", status_code=303)

    @app.post("/projekt/{name}/vorschau")
    def vorschau(name: str):
        projekt = projekt_oder_fehler(name)
        laeufe.starten(name, "render", lambda job: arbeit.vorschau(job, projekt, style))
        return RedirectResponse(f"/projekt/{name}", status_code=303)

    @app.get("/projekt/{name}/aufnehmen", response_class=HTMLResponse)
    def aufnehmen_seite(request: Request, name: str):
        """Am Handy einsprechen: ein Satz, aufnehmen, anhoeren, behalten."""
        projekt = projekt_oder_fehler(name)
        skript = projekt.read_script()
        return seite(
            request,
            "aufnehmen.html",
            name=name,
            skript=skript,
            vorhanden={n: _dateiversion(projekt.path / "aufnahmen" / d)
                       for n, d in _vorhandene_aufnahmen(projekt).items()},
            fehlende_bilder=arbeit.fehlende_bilder(projekt, skript),
            job=(laeufe.get(name).als_dict() if laeufe.get(name) else None),
        )

    @app.post("/projekt/{name}/aufnahmen")
    async def aufnahmen_hochladen(request: Request, name: str):
        """Eigene Sprachaufnahmen ablegen. Zuordnung ueber die Segmentnummer."""
        import tempfile

        from ..tts.aufnahmen import (
            ORDNER,
            pruefe_aufnahme,
            stille_am_rand,
            unbrauchbar,
            zuschnitt_lesen,
            zuschnitt_schreiben,
        )

        projekt = projekt_oder_fehler(name)
        formular = await request.form()
        ziel = projekt.path / ORDNER
        ziel.mkdir(parents=True, exist_ok=True)

        abgelegt, meldungen, abgelehnt = [], [], []
        for schluessel, wert in formular.multi_items():
            if not schluessel.startswith("aufnahme_") or not getattr(wert, "filename", ""):
                continue
            nummer = int(schluessel.removeprefix("aufnahme_"))
            endung = Path(wert.filename).suffix.lower() or ".wav"
            # Erst pruefen, dann ablegen: Eine leere Aufnahme darf eine gute
            # nicht ersetzen -- und nicht als "vorhanden" das Video ausloesen.
            with tempfile.TemporaryDirectory() as tmp:
                probe = Path(tmp) / f"probe{endung}"
                probe.write_bytes(await wert.read())
                if (grund := unbrauchbar(probe)) is not None:
                    abgelehnt.append(nummer)
                    meldungen.append(f"Segment {nummer}: {grund} Nicht gespeichert.")
                    continue
                # Aeltere Fassungen in anderem Format wegraeumen, sonst gewinnt
                # beim Suchen die alphabetisch erste Endung.
                for alt in ziel.glob(f"segment_{nummer:02d}.*"):
                    alt.unlink()
                pfad = ziel / f"segment_{nummer:02d}{endung}"
                shutil.move(probe, pfad)
            abgelegt.append(nummer)
            meldungen.extend(f"Segment {nummer}: {m}" for m in pruefe_aufnahme(pfad))

        # Stille vorn und hinten gleich abschneiden -- sonst baut sich das
        # Video nach der letzten Aufnahme mit den Pausen. Ein alter Zuschnitt
        # gehoert zur alten Datei und wird ersetzt, nicht uebernommen.
        geschnitten: dict[int, list[float]] = {}
        if abgelegt:
            schnitte = zuschnitt_lesen(ziel)
            for nummer in abgelegt:
                if style.voice.stille_automatisch:
                    pfad = next(ziel.glob(f"segment_{nummer:02d}.*"))
                    try:
                        schnitte[nummer] = stille_am_rand(pfad)
                    except ShortsError:
                        schnitte[nummer] = (0.0, 0.0)
                    geschnitten[nummer] = list(schnitte[nummer])
                else:
                    schnitte.pop(nummer, None)
            zuschnitt_schreiben(ziel, schnitte)

        if abgelegt:
            zustand = projekt.read_state()
            # Zusammenfuehren: Am Handy kommt jede Aufnahme einzeln.
            bisher = set(zustand.notes.get("aufnahmen", []))
            zustand.notes["aufnahmen"] = sorted(bisher | set(abgelegt))
            zustand.notes["aufnahme_warnungen"] = meldungen
            # Ton und Montage neu -- die Laengen aendern sich. Die Bilder
            # haengen an den Bildbeschreibungen und bleiben.
            zustand.text_geaendert()
            projekt.write_state(zustand)
            log.info("Aufnahmen abgelegt", projekt=name, segmente=sorted(abgelegt))

            # Einstiegssatz und Platz-Ansagen eines Rueckblicks merken.
            from .. import rueckblick

            if rueckblick.ist_rueckblick(projekt):
                for nummer in abgelegt:
                    datei = next(ziel.glob(f"segment_{nummer:02d}.*"))
                    rueckblick.aufnahme_merken(projekt, nummer, datei, style)

        # Die letzte Aufnahme fehlte noch, die Bilder sind da: Video bauen.
        video = False
        if abgelegt and arbeit.bereit_zum_bauen(projekt, style) and not laeufe.laeuft(name):
            laeufe.starten(name, "render", lambda job: arbeit.rendern(job, projekt, style, False))
            video = True

        # Die Aufnahmeseite schickt jede Aufnahme im Hintergrund und will
        # nur wissen, ob es geklappt hat -- keine ganze Seite zurueck.
        if request.headers.get("x-aufnahme"):
            skript = projekt.read_script()
            return JSONResponse(
                {
                    "abgelegt": abgelegt,
                    "abgelehnt": abgelehnt,
                    "zuschnitt": geschnitten,
                    "warnungen": meldungen,
                    "fehlen": arbeit.aufnahmen_fehlen(projekt, skript, style),
                    "video": video,
                },
                status_code=422 if abgelehnt and not abgelegt else 200,
            )
        return RedirectResponse(f"/projekt/{name}", status_code=303)

    @app.post("/projekt/{name}/loeschen")
    def loeschen(name: str):
        """Ein Projekt wegraeumen. Verschoben, nicht geloescht."""
        from ..project import in_papierkorb

        ziel = (ausgabe / name).resolve()
        # Der Name kommt aus der URL. Ohne diese Pruefung liesse sich mit
        # '../..' auf jeden Ordner zeigen, der zufaellig eine state.json hat.
        if ziel.parent != ausgabe.resolve() or not (ziel / "state.json").exists():
            return RedirectResponse(
                f"/?fehler={_quote(f'Kein Projekt namens {name!r}.')}", status_code=303
            )
        if laeufe.laeuft(name):
            return RedirectResponse(
                f"/?fehler={_quote('Da läuft gerade etwas. Erst abwarten, dann löschen.')}",
                status_code=303,
            )

        korb = in_papierkorb(ziel, ausgabe)
        laeufe.aufraeumen(name)
        log.info("Projekt weggeraeumt", projekt=name, nach=str(korb))
        return RedirectResponse(
            f"/?hinweis={_quote(f'Weggeräumt in den Papierkorb: {korb.name}')}",
            status_code=303,
        )

    @app.post("/projekt/{name}/verwerfen")
    def verwerfen(name: str):
        laeufe.aufraeumen(name)
        return RedirectResponse(f"/projekt/{name}", status_code=303)

    # ------------------------------------------------------------------
    # Dateien
    # ------------------------------------------------------------------

    @app.get("/projekt/{name}/datei/{datei}")
    def datei(name: str, datei: str):
        if datei not in ERLAUBTE_DATEIEN:
            return JSONResponse({"fehler": "Diese Datei wird nicht ausgeliefert."}, status_code=404)
        projekt = projekt_oder_fehler(name)
        pfad = projekt.path / datei
        if not pfad.exists():
            return JSONResponse({"fehler": f"{datei} gibt es noch nicht."}, status_code=404)
        # Der Pfad bleibt gleich, der Inhalt aendert sich bei jedem Neubau.
        # Ohne diesen Kopf zeigt der Browser weiter das Video von vorhin --
        # man baut mit eigener Stimme neu und hoert die synthetische.
        return FileResponse(pfad, headers={"Cache-Control": "no-cache, must-revalidate"})

    @app.get("/projekt/{name}/bild/{nummer}")
    def bild(name: str, nummer: int):
        projekt = projekt_oder_fehler(name)
        pfad = projekt.segment_image(nummer)
        if not pfad.exists():
            return JSONResponse({"fehler": "Bild fehlt."}, status_code=404)
        return FileResponse(pfad, headers={"Cache-Control": "no-cache, must-revalidate"})

    return app


# ---------------------------------------------------------------------------
# Kleinkram
# ---------------------------------------------------------------------------


def _texte_uebernehmen(skript: Script, texte: dict[int, str]) -> tuple[Script, list[int]]:
    """Sprechtext ersetzen. Rollen, Bildbeschreibungen und Pointe bleiben."""
    geaendert: list[int] = []
    segmente = []
    for seg in skript.segments:
        neu = texte.get(seg.index, seg.text)
        if neu and neu != seg.text:
            geaendert.append(seg.index)
        segmente.append(
            Segment(
                index=seg.index,
                role=seg.role,
                text=neu or seg.text,
                image_prompt=seg.image_prompt,
                punchline=seg.punchline,
            )
        )
    if not geaendert:
        return skript, []
    return (
        Script(
            slug=skript.slug,
            title=skript.title,
            description=skript.description,
            hashtags=skript.hashtags,
            segments=segmente,
            source_url=skript.source_url,
            source_title=skript.source_title,
            generated_at=skript.generated_at,
            revision=skript.revision + 1,
        ),
        geaendert,
    )


def _hochlade_termin(style: Style, ausgabe: Path, zustand=None) -> str:
    """Wann ein jetzt vorgemerktes Video fruehestens auf YouTube geht.

    Ohne Zustand: fuer ein Kurzvideo."""
    from .. import autopilot

    if zustand is None:
        termin = autopilot.naechster_termin(
            ausgabe,
            style.upload.youtube_planen_uhrzeit,
            rueckblick=False if style.upload.youtube_rueckblick_uhrzeit else None,
        )
    else:
        termin = autopilot.youtube_termin(zustand, ausgabe, style)
    return f"{termin:%d.%m. um %H:%M}" if termin else ""


def _autopilot_stand(style: Style) -> dict:
    """Was der Autopilot tut -- eine Zeile auf der Startseite."""
    from .. import autopilot

    cfg = style.autopilot
    jetzt = datetime.now()
    tage = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")

    def wann(termin) -> str:
        return f"{tage[termin.weekday()]} {termin:%d.%m., %H:%M} Uhr" if termin else ""

    return {
        "naechste_suche": wann(autopilot.naechste_suche(cfg.themensuche, jetzt)),
        "naechster_rueckblick": wann(autopilot.naechste_suche(cfg.rueckblick, jetzt)),
        # Nur mit dem Bildserver -- lokal rechnet der Nachtlauf.
        "bilder": cfg.bilder_nach_freigabe and style.visual.quelle == "server",
        "hochladen": cfg.hochladen,
        "nur_vorgemerkte": cfg.nur_vorgemerkte,
        "uhrzeit": style.upload.youtube_planen_uhrzeit,
        "tiktok": "tiktok" in style.upload.plattformen,
        "tiktok_uhrzeit": style.upload.tiktok_entwurf_uhrzeit,
        "plattformen": list(style.upload.plattformen),
        "job": (laeufe.get(AUTOPILOT).als_dict() if laeufe.get(AUTOPILOT) else None),
    }


def _fakten(projekt: Project, skript) -> dict | None:
    """Der Faktenbericht fuer die Projektseite, None ohne Artikeltext.

    Ohne Artikel gibt es nichts abzugleichen -- im Handbetrieb bringt der
    Mensch das Skript mit.
    """
    from ..stages import fakten

    if skript is None or not projekt.article_file.exists():
        return None
    try:
        if projekt.read_article().word_count < 40:
            return None
    except (FileNotFoundError, ValueError):
        return None
    bericht = fakten.lesen(projekt)
    texte = {s.index: s.text for s in skript.segments}
    return {
        "bericht": bericht,
        "aktuell": bericht is not None and bericht.aktuell(skript),
        "je_segment": bericht.je_segment() if bericht else {},
        # Nur, was noch so im Skript steht -- selbst Umgeschriebenes nicht mehr.
        "geaendert": {
            a.segment_index: a
            for a in (bericht.uebernommen if bericht else [])
            if texte.get(a.segment_index) == a.nachher
        },
    }


def _pausenbudget(style: Style) -> float:
    """Pausen bei der maximal erlaubten Segmentzahl -- der ungünstigste Fall."""
    n = style.structure.segments[1]
    return (n - 2) * style.voice.pause_between_s + style.voice.pause_before_punchline_s


def _metadaten_text(projekt: Project) -> str:
    """Titel, Beschreibung und Hashtags zum Kopieren -- ohne die Checkliste."""
    if not projekt.metadata_file.exists():
        return ""
    import yaml

    try:
        daten = yaml.safe_load(projekt.metadata_file.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        return ""
    hashtags = " ".join(f"#{h}" for h in daten.get("hashtags", []))
    return "\n\n".join(
        teil for teil in (daten.get("titel", ""), daten.get("beschreibung", ""), hashtags) if teil
    )


def _dateiversion(pfad: Path) -> int:
    """Aenderungszeit als Anhaengsel an die URL.

    Der Cache-Control-Kopf allein genuegt nicht: Ein Video, das der Browser
    schon im Speicher hat, laedt er ohne Rueckfrage erneut ab. Eine andere URL
    laesst ihm die Wahl nicht.
    """
    try:
        return int(pfad.stat().st_mtime)
    except OSError:
        return 0


def _stil_version() -> int:
    """Aenderungszeit von stil.css -- haengt als Fragezeichen am Link."""
    try:
        return int((HIER / "static" / "stil.css").stat().st_mtime)
    except OSError:
        return 0


def _vorhandene_bilder(projekt: Project, skript) -> dict[int, int]:
    """{Segmentnummer: Aenderungszeit}. Die Zeit haengt an der Bild-URL --
    ohne sie zeigt der Browser nach dem Neuerzeugen das alte Bild."""
    if skript is None:
        return {}
    out: dict[int, int] = {}
    for seg in skript.segments:
        pfad = projekt.segment_image(seg.index)
        if pfad.exists():
            out[seg.index] = _dateiversion(pfad)
    return out


def _bildliste(projekt: Project, skript) -> list[dict]:
    """Alle Bilder zum einzelnen Nachbauen -- Vorschaubild zuerst, dann die
    Segmente. Traegt den Prompt mit, damit er im Formular steht."""
    if skript is None:
        return []
    eintraege = [
        {
            "nummer": arbeit.VORSCHAU,
            "titel": "Vorschaubild",
            "prompt": skript.thumbnail_prompt or "",
            "da": projekt.thumbnail.exists(),
            # Nur beim Vorschaubild: der Satz, der im Bild steht. Ohne eigenen
            # Satz zeigt das Feld leer und der Titel greift -- damit sichtbar
            # ist, dass hier nichts Eigenes gesetzt ist.
            "text": skript.thumbnail_text or "",
            "ersatztext": skript.title,
            "motiv_da": projekt.thumbnail_roh.exists(),
        }
    ]
    for seg in skript.segments:
        eintraege.append(
            {
                "nummer": seg.index,
                "titel": f"Bild {seg.index} — {seg.text[:52]}",
                "prompt": seg.image_prompt,
                "da": projekt.segment_image(seg.index).exists(),
            }
        )
    return eintraege


# Ab dieser Zeile beginnt in prompts/manuell.md der Teil, der in die KI gehoert.
# Davor stehen Hinweise fuer den Menschen.
PROMPT_MARKE = "## Ab hier kopieren"


def _artikelblock(artikel) -> str:
    """Der Artikel so, wie die KI ihn unter 'Der Artikel:' braucht."""
    kopf = [
        f"Titel: {artikel.title}",
        f"Quelle: {artikel.sitename or 'unbekannt'} -- {artikel.url}",
        f"Datum: {artikel.published.isoformat() if artikel.published else 'unbekannt'}",
    ]
    return "\n".join(kopf) + "\n\n" + artikel.text.strip() + "\n"


ARTIKELABLAGE = ".artikel"


def _artikelpfad(ausgabe: Path, url: str) -> Path:
    import hashlib

    return ausgabe / ARTIKELABLAGE / (hashlib.sha1(url.strip().encode()).hexdigest() + ".json")


def _artikel_merken(ausgabe: Path, artikel) -> None:
    """Den geholten Artikel ablegen -- das Einlesen nimmt ihn spaeter mit."""
    pfad = _artikelpfad(ausgabe, artikel.url)
    pfad.parent.mkdir(parents=True, exist_ok=True)
    pfad.write_text(artikel.model_dump_json(indent=2), encoding="utf-8")


def _gemerkter_artikel(ausgabe: Path, url: str):
    """Der Artikel zum Link, falls er ueber die Prompt-Seite geholt wurde."""
    import re

    from ..models import Article

    # Die KI schreibt den Link gern als Markdown: "[https://...](https://...)".
    treffer = re.search(r"https?://[^\s\[\]()]+", url or "")
    if treffer is None:
        return None
    url = treffer.group(0)
    pfad = _artikelpfad(ausgabe, url)
    if not pfad.exists():
        return None
    try:
        return Article.model_validate_json(pfad.read_text(encoding="utf-8"))
    except ValueError:
        return None


def _handprompt(root: Path) -> str:
    """Der kopierbare Teil von prompts/manuell.md -- bei jedem Aufruf frisch gelesen."""
    text = (root / "prompts" / "manuell.md").read_text(encoding="utf-8")
    _, marke, rest = text.partition(PROMPT_MARKE)
    return (rest if marke else text).strip() + "\n"


def _handprompt_fassung(root: Path) -> int | None:
    """Die Fassung von prompts/manuell.md -- sie steht im Kopf, vor der Kopiermarke."""
    from ..stages.script import prompt_fassung

    pfad = root / "prompts" / "manuell.md"
    return prompt_fassung(pfad.read_text(encoding="utf-8")) if pfad.exists() else None


def _pruefung(projekt: Project, skript) -> dict[int, dict]:
    """Was die Bildpruefung zu jedem Bild sagt -- leer, wenn nie geprueft wurde."""
    from .. import bildpruefung as bp

    if skript is None:
        return {}
    befunde = bp.Befunde(projekt)
    if not befunde.daten:
        return {}
    return befunde.uebersicht(bp.nummern(skript))


def _planen_vorschlag(uhrzeit: str, jetzt: datetime | None = None) -> str:
    """Die naechste Gelegenheit zur Uhrzeit aus style.yaml, fuer datetime-local.

    Heute, solange noch eine Viertelstunde Luft ist -- sonst morgen. Leer,
    wenn keine Uhrzeit eingestellt ist: Dann ist "Planen" nicht vorgewaehlt.
    """
    if not uhrzeit:
        return ""
    jetzt = jetzt or datetime.now()
    stunde, minute = (int(t) for t in uhrzeit.split(":"))
    ziel = jetzt.replace(hour=stunde, minute=minute, second=0, microsecond=0)
    if ziel < jetzt + timedelta(minutes=15):
        ziel += timedelta(days=1)
    return ziel.strftime("%Y-%m-%dT%H:%M")


def _veroeffentlichung(zustand) -> list[dict]:
    """Je Plattform: Name, Stand, Link -- in der Reihenfolge von PLATTFORMEN."""
    eintraege = []
    for schluessel, label in PLATTFORMEN:
        stand = zustand.veroeffentlicht.get(schluessel)
        eintraege.append(
            {
                "schluessel": schluessel,
                "label": label,
                "live": bool(stand and stand.live),
                "seit": stand.seit if stand else None,
                "url": stand.url if stand else "",
                "hochgeladen": bool(stand and stand.video_id),
                # Geplant und noch nicht erreicht -- danach ist es einfach live.
                "geplant_fuer": (
                    stand.seit
                    if stand and stand.sichtbarkeit == "geplant" and stand.seit
                    and stand.seit > datetime.now()
                    else None
                ),
                "sichtbarkeit": stand.sichtbarkeit if stand else "",
            }
        )
    return eintraege


# Unter dieser Restzeit warnt die Einstellungsseite, dass die Anmeldung
# bald neu noetig wird -- bei YouTube im Testmodus sind es sieben Tage.
BALD_AB_S = 2 * 24 * 3600


def _zeitpunkt(sekunden: float | None) -> str:
    if not sekunden:
        return ""
    return datetime.fromtimestamp(float(sekunden)).strftime("%d.%m.%Y, %H:%M")


def _verbindungen(style: Style, fehler: dict[str, dict] | None = None) -> list[dict]:
    """Je Plattform: Schluessel da? Verbunden? Wie lange noch? Gescheitert?

    ``zustand`` ist eins von: schluessel_fehlen, getrennt, abgelaufen,
    gescheitert, bald_ab, ok -- das Schlimmste gewinnt. ``fehler`` ist die
    Uebersicht des Autopiloten (autopilot.fehler_uebersicht).
    """
    from ..veroeffentlichen import KNOPF, youtube
    from ..veroeffentlichen.zugang import SCHLUESSEL, Tokenablage, app_schluessel

    ablage = Tokenablage(style.root)
    jetzt = time.time()
    eintraege = []
    for schluessel, label in PLATTFORMEN:
        if schluessel not in style.upload.plattformen:
            continue
        token = ablage.lesen(schluessel) or {}
        verbunden = ablage.verbunden(schluessel)
        app_da = app_schluessel(schluessel) is not None
        erneuerung = float(token.get("erneuerung_laeuft_ab") or 0)
        gescheitert = (fehler or {}).get(schluessel)

        if not app_da:
            zustand = "schluessel_fehlen"
        elif not verbunden:
            zustand = "getrennt"
        elif erneuerung and erneuerung < jetzt:
            zustand = "abgelaufen"
        elif gescheitert and gescheitert.get("neu_verbinden", True):
            zustand = "gescheitert"
        elif erneuerung and erneuerung - jetzt < BALD_AB_S:
            zustand = "bald_ab"
        else:
            zustand = "ok"

        eintraege.append(
            {
                "schluessel": schluessel,
                "label": label,
                "app_da": app_da,
                "verbunden": verbunden,
                "variablen": " und ".join(SCHLUESSEL[schluessel]),
                # TikTok nicht am Knopf: dort wird je Beitrag gewaehlt.
                "knopf": schluessel in KNOPF,
                "zustand": zustand,
                "konto": token.get("konto", ""),
                "rechte": str(token.get("scope", "")).replace(
                    "https://www.googleapis.com/auth/", ""
                ),
                # Aeltere Anmeldungen kennen nur youtube.upload. Hochladen
                # geht damit weiter; fuer die Zahlen einmal neu verbinden.
                "fehlende_rechte": (
                    youtube.fehlende_bereiche(str(token.get("scope", "")))
                    if schluessel == "youtube" and verbunden
                    else []
                ),
                "verbunden_am": _zeitpunkt(token.get("verbunden_am")),
                "geprueft_am": _zeitpunkt(token.get("geprueft_am")),
                "erneuerung_bis": _zeitpunkt(erneuerung),
                "fehler": gescheitert,
            }
        )
    return eintraege


def _vorhandene_aufnahmen(projekt: Project) -> dict[int, str]:
    """{Segmentnummer: Dateiname} der bereits abgelegten Aufnahmen."""
    from ..tts.aufnahmen import ENDUNGEN, ORDNER

    ordner = projekt.path / ORDNER
    if not ordner.is_dir():
        return {}
    gefunden: dict[int, str] = {}
    for pfad in sorted(ordner.glob("segment_*.*")):
        if pfad.suffix.lower() not in ENDUNGEN:
            continue
        try:
            nummer = int(pfad.stem.removeprefix("segment_"))
        except ValueError:
            continue
        gefunden[nummer] = pfad.name
    return gefunden


def _aufnahme_pfad(projekt: Project, nummer: int) -> Path | None:
    """Die abgelegte Aufnahme eines Segments, in beliebigem Format."""
    from ..tts.aufnahmen import ENDUNGEN, ORDNER

    for pfad in sorted((projekt.path / ORDNER).glob(f"segment_{nummer:02d}.*")):
        if pfad.suffix.lower() in ENDUNGEN:
            return pfad
    return None


def _sekunden(wert) -> float:
    """Formularwert als Sekunden. Komma statt Punkt ist erlaubt."""
    if wert is None:
        return 0.0
    text = str(wert).strip().replace(",", ".")
    if not text:
        return 0.0
    try:
        return max(0.0, float(text))
    except ValueError:
        return 0.0


def _aufnahmen_uebersicht(projekt: Project) -> dict[int, dict]:
    """Je Segment: Dateiname, gemessene Laenge, eingetragener Zuschnitt."""
    from ..ffmpeg_utils import probe_duration
    from ..tts.aufnahmen import ORDNER, zuschnitt_lesen

    schnitte = zuschnitt_lesen(projekt.path / ORDNER)
    uebersicht: dict[int, dict] = {}
    for nummer, dateiname in _vorhandene_aufnahmen(projekt).items():
        pfad = projekt.path / ORDNER / dateiname
        try:
            dauer = probe_duration(pfad)
        except Exception:  # noqa: BLE001 -- eine kaputte Datei faellt in Stufe 4 auf
            dauer = 0.0
        vorne, hinten = schnitte.get(nummer, (0.0, 0.0))
        uebersicht[nummer] = {
            "datei": dateiname,
            "dauer": round(dauer, 2),
            "vorne": vorne,
            "hinten": hinten,
            "rest": round(max(0.0, dauer - vorne - hinten), 2),
        }
    return uebersicht


def _veraltet_seit(gestartet: float, style: Style) -> str:
    """Meldung, wenn Quelltext oder style.yaml neuer sind als der Prozess.

    Gibt die aelteste betroffene Aenderung als lesbaren Satz zurueck, sonst
    einen leeren String. Ein laufender Auftrag darf davon nicht sterben --
    deshalb ein Hinweis und kein Neustart.
    """
    quellen = Path(__file__).resolve().parents[1]
    neuer: list[str] = []
    for pfad in [*quellen.rglob("*.py"), *quellen.rglob("*.html"), style.path]:
        if "__pycache__" in pfad.parts:
            continue
        try:
            if pfad.stat().st_mtime > gestartet:
                neuer.append(pfad.name)
        except OSError:
            continue
    if not neuer:
        return ""
    zeit = datetime.fromtimestamp(gestartet).strftime("%d.%m. %H:%M")
    beispiele = ", ".join(sorted(set(neuer))[:3])
    mehr = f" und {len(set(neuer)) - 3} weitere" if len(set(neuer)) > 3 else ""
    return (
        f"Diese Oberfläche läuft seit {zeit} und kennt neuere Änderungen nicht "
        f"({beispiele}{mehr}). Was du hier baust, benutzt den alten Stand. "
        # Seit 19.11.2026 laeuft sie als Hintergrunddienst (docs/bedienung.md).
        f"'shorts web' neu starten, im Terminal: launchctl kickstart -k gui/$(id -u)/{DIENST}"
    )


# Name des LaunchAgents unter ~/Library/LaunchAgents (docs/bedienung.md).
DIENST = "local.goodnews-shorts.web"


def s_images_modelle(style: Style) -> set[str]:
    from ..stages.images import aktuelle_modelle

    return aktuelle_modelle(style)


def _comfy_erreichbar(style: Style) -> bool:
    """Kann gerade irgendeine Bildquelle rechnen -- Server oder ComfyUI?

    Der Name ist geblieben, weil die Vorlagen ihn als 'comfy_da' fuehren;
    gemeint ist seit dem 10.11.2026 jede Bildquelle.
    """
    from ..stages.images import bildquelle_erreichbar

    return bildquelle_erreichbar(style) is not None


def _quote(text: str) -> str:
    from urllib.parse import quote

    return quote(text)


def starte_server(
    style: Style,
    host: str = "127.0.0.1",
    port: int = 8765,
    wlan_zugang=None,
    wlan_port: int = 8443,
    autopilot: bool = True,
) -> None:
    """Der Server auf dem Mac -- und mit ``wlan_zugang`` ein zweiter fuers Handy.

    Beide teilen sich eine App: dieselben Laeufe, dieselbe Nachtwache. Der
    zweite lauscht im ganzen WLAN, spricht nur HTTPS und verlangt den
    Schluessel. Der erste bleibt auf 127.0.0.1 -- dorthin leiten YouTube und
    TikTok nach der Anmeldung zurueck.
    """
    import asyncio

    import uvicorn

    from ..autopilot import Autopilot
    from ..nachtlauf import Nachtwache, kandidaten

    load_env(style.root)
    app = erstelle_app(style)
    server = [uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning"))]
    if wlan_zugang is not None:
        app.state.wlan = wlan_zugang
        app.state.wlan_port = wlan_port
        server.append(
            uvicorn.Server(
                uvicorn.Config(
                    app, host="0.0.0.0", port=wlan_port, log_level="warning",
                    ssl_certfile=str(wlan_zugang.zertifikat),
                    ssl_keyfile=str(wlan_zugang.privat),
                )
            )
        )
    # Die Nachtwache nur hier, nicht in erstelle_app: Tests bauen die App
    # dutzendfach und sollen dabei keinen Faden und kein caffeinate starten.
    wache = Nachtwache(
        style,
        app.state.ausgabe,
        app.state.nachtwache_starten,
        zu_bauen=lambda: [
            p for p in kandidaten(app.state.ausgabe) if arbeit.bereit_zum_bauen(p, style)
        ],
    )
    wache.anfangen()
    pilot = Autopilot(
        style,
        app.state.ausgabe,
        app.state.themensuche_starten,
        app.state.hochladen_starten,
        belegt=laeufe.laeuft,
        rueckblick_starten=app.state.rueckblick_starten,
    )
    if autopilot:
        pilot.anfangen()

    async def beide() -> None:
        await asyncio.gather(*(s.serve() for s in server))

    try:
        asyncio.run(beide())
    finally:
        wache.aufhoeren()
        pilot.aufhoeren()
