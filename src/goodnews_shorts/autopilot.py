"""Der Autopilot: was ohne Knopfdruck passiert, solange 'shorts web' laeuft.

Drei Dinge (Einstellungen unter ``autopilot`` in style.yaml):

1. Themensuche zu festen Zeiten (``faellige_suche``). Mit
   ``themensuche.skripte_schreiben`` entstehen dabei Skripte samt
   Faktenpruefung -- freigeben muss weiter ein Mensch.
2. Bilder gleich nach der Freigabe, wenn der Bildserver antwortet. Das
   passiert in der Oberflaeche beim Freigeben, nicht hier im Takt.
3. Fertige Kurzvideos hochladen (``upload_kandidaten``, ``hochladen``):
   YouTube geplant, ein Video je Tag zur Uhrzeit aus
   ``upload.youtube_planen_uhrzeit`` -- Rueckblicke mit
   ``upload.youtube_rueckblick_uhrzeit`` zusaetzlich auf eigenem Platz;
   TikTok als Entwurf in den Posteingang.
   Mit ``nur_vorgemerkte`` nur, was ein Mensch vorgemerkt hat (``vormerken``).
4. Rueckblick zu festen Zeiten (``rueckblick_anlegen``): die besten
   Kurzvideos der Woche. Liegen alle Aufnahmen vor, baut ihn die Oberflaeche
   und Punkt 3 laedt ihn hoch -- aber nur Rueckblicke, die der Autopilot selbst
   angelegt hat.

Scheitert ein Upload oder wartet ein Rueckblick auf eine Aufnahme, meldet er
sich auf dem Mac (``mitteilen``); die Oberflaeche zeigt es oben auf jeder
Seite (``fehler_uebersicht``).

Die Wache selbst (``Autopilot``) sieht einmal je Minute nach und startet die
Arbeit ueber Rueckrufe der Oberflaeche -- dort laufen Lauf-Liste und Anzeige.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

from .config import Style
from .errors import ShortsError
from .log import get
from .project import Project

log = get(__name__)

TAGE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
# Vermerk im Zustand eines Rueckblicks, den der Autopilot angelegt hat. Nur
# solche laedt er selbst hoch -- die von Hand gebauten bleiben beim Menschen.
AUTO_RUECKBLICK = "autopilot_rueckblick"
# Vermerk "zum Hochladen vorgemerkt" mit Zeitpunkt (autopilot.nur_vorgemerkte).
VORGEMERKT = "zum_hochladen"
ZAHLWOERTER = {2: "Zwei", 3: "Drei", 4: "Vier", 5: "Fünf"}


def mitteilen(style: Style, text: str) -> None:
    """Eine Mitteilung auf dem Mac. Ohne osascript oder abgeschaltet: nichts.

    Der Text geht als Argument an AppleScript, nicht in den Quelltext -- ein
    Anfuehrungszeichen im Projekttitel bricht so nichts auf.
    """
    if not style.autopilot.mitteilung or not shutil.which("osascript"):
        return
    try:
        subprocess.run(
            [
                "osascript",
                "-e", "on run argv",
                "-e", "display notification (item 1 of argv) with title (item 2 of argv)",
                "-e", "end run",
                text,
                style.channel.name or "goodnews-shorts",
            ],
            timeout=10,
            check=False,
            capture_output=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Mitteilung nicht gezeigt", grund=str(exc))


# ------------------------------------------------------------ Themensuche


def termine(zeitplan: list[str], jetzt: datetime) -> list[datetime]:
    """Die Termine der laufenden und der vorigen Woche, aufsteigend."""
    montag = (jetzt - timedelta(days=jetzt.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    out = []
    for woche in (-1, 0):
        for eintrag in zeitplan:
            tag, uhr = eintrag.split()
            stunde, minute = (int(t) for t in uhr.split(":"))
            out.append(
                montag
                + timedelta(weeks=woche, days=TAGE.index(tag), hours=stunde, minutes=minute)
            )
    return sorted(out)


def faellige_suche(
    zeitplan: list[str], jetzt: datetime, zuletzt: datetime | None
) -> datetime | None:
    """Der Termin, fuer den jetzt eine Suche faellig ist, sonst None.

    Faellig ist der juengste vergangene Termin, solange er hoechstens einen
    Tag zurueckliegt und fuer ihn noch keine Suche lief. War der Mac um 18 Uhr
    zu, holt er sie beim naechsten Nachsehen nach -- aber nicht die von
    letzter Woche.
    """
    vorbei = [t for t in termine(zeitplan, jetzt) if t <= jetzt]
    if not vorbei:
        return None
    termin = vorbei[-1]
    if jetzt - termin > timedelta(days=1):
        return None
    if zuletzt is not None and zuletzt >= termin:
        return None
    return termin


def naechste_suche(zeitplan: list[str], jetzt: datetime) -> datetime | None:
    if not zeitplan:
        return None
    kommend = [t + timedelta(weeks=1) for t in termine(zeitplan, jetzt)]
    return min(t for t in [*termine(zeitplan, jetzt), *kommend] if t > jetzt)


# --------------------------------------------------------------- Hochladen


def _angelegt(projekt: Project, zustand) -> date:
    if zustand.created_at:
        return zustand.created_at.date()
    try:
        return date.fromisoformat(projekt.path.name[:10])
    except ValueError:
        return date.min


def _kuerzlich_gescheitert(zustand, plattform: str, jetzt: datetime, stunden: float) -> bool:
    eintrag = (zustand.notes.get("autopilot_fehler") or {}).get(plattform)
    if not eintrag:
        return False
    try:
        return jetzt - datetime.fromisoformat(eintrag["um"]) < timedelta(hours=stunden)
    except (KeyError, TypeError, ValueError):
        return False


# Fehlercode der TikTok-API, wenn zu viele Entwuerfe ungepostet warten.
ZU_VIELE_ENTWUERFE = "spam_risk_too_many_pending_share"
ENTWUERFE_VOLL = (
    "TikTok nimmt keine weiteren Entwürfe an, solange zu viele ungepostet im "
    "Posteingang liegen. In der TikTok-App posten und hier „Auf TikTok "
    "gepostet“ tippen."
)


def upload_kandidaten(
    ausgabe: Path,
    style: Style,
    jetzt: datetime | None = None,
    belegt: Callable[[str], bool] = lambda _n: False,
) -> list[tuple[Project, list[str]]]:
    """Fertige Kurzvideos und die Plattformen, auf die sie noch muessen."""
    cfg = style.autopilot
    if not cfg.hochladen:
        return []
    jetzt = jetzt or datetime.now()
    plattformen = [p for p in ("youtube", "tiktok") if p in style.upload.plattformen]
    out = []
    for d in sorted(ausgabe.glob("*")):
        if not (d / "state.json").exists() or belegt(d.name):
            continue
        p = Project(d)
        zustand = p.read_state()
        if not zustand.approved or not zustand.done("render") or not p.mp4.exists():
            continue
        if cfg.nur_vorgemerkte:
            # Der Mensch hat gewaehlt -- Alter und Herkunft spielen keine Rolle.
            if not vorgemerkt(zustand):
                continue
        elif (
            "rueckblick" in zustand.notes and not zustand.notes.get(AUTO_RUECKBLICK)
        ) or (cfg.hochladen_ab and _angelegt(p, zustand) < cfg.hochladen_ab):
            continue
        offen = [
            pl
            for pl in plattformen
            # Von Hand als live vermerkt zaehlt auch: dann ist es schon draussen.
            if not zustand.hochgeladen_auf(pl)
            and not zustand.live_auf(pl)
            and not _kuerzlich_gescheitert(zustand, pl, jetzt, cfg.wiederholen_h)
        ]
        if "youtube" in offen and nicht_auf_youtube(p, zustand, style):
            offen.remove("youtube")
        if "tiktok" in offen:
            ab = tiktok_entwurf_ab(zustand, style, p)
            if ab is not None and (ab is WARTET or ab > jetzt):
                offen.remove("tiktok")
        if offen:
            out.append((p, offen))
    if cfg.nur_vorgemerkte:
        # Wer zuerst vorgemerkt wurde, bekommt den ersten freien YouTube-Tag.
        out.sort(key=lambda e: vorgemerkt(e[0].read_state()) or "")
    # TikTok nimmt nur wenige offene Entwuerfe je 24 Stunden an; der Rest
    # wartet, bis Platz ist -- sonst scheitert er und steht rot oben.
    frei = style.upload.tiktok_entwuerfe_je_tag - offene_tiktok_entwuerfe(ausgabe, jetzt)
    gebremst = []
    for p, offen in out:
        if "tiktok" in offen:
            if frei > 0:
                frei -= 1
            else:
                offen = [pl for pl in offen if pl != "tiktok"]
        if offen:
            gebremst.append((p, offen))
    return gebremst


class _Wartet:
    """Noch kein Termin: YouTube ist nicht hochgeladen."""

    def __repr__(self) -> str:
        return "WARTET"


WARTET = _Wartet()


def nicht_auf_youtube(projekt: Project, zustand, style: Style) -> bool:
    """Ein Rueckblick, der nur auf TikTok gehoert.

    Seit 11.12.2026 geht auf YouTube nur noch ein Rueckblick je Woche
    (``upload.youtube_rueckblick_tage``): Bei dreien je Woche mit gleichem
    Titel fielen sie dort von 1.456 auf 5 bis 58 Aufrufe (projektstand,
    Abschnitt 52). Auf TikTok laufen sie normal und bringen Follower.
    """
    tage = style.upload.youtube_rueckblick_tage
    if not tage or not ist_rueckblick(zustand):
        return False
    return TAGE[_angelegt(projekt, zustand).weekday()] not in tage


def tiktok_entwurf_ab(
    zustand, style: Style, projekt: Project | None = None
) -> datetime | _Wartet | None:
    """Ab wann der TikTok-Entwurf hochgehen soll.

    Am Tag des YouTube-Termins zur Uhrzeit ``tiktok_entwurf_uhrzeit`` --
    dann postet man ein Video am selben Tag auf beiden Plattformen, und es
    liegt nur ein Entwurf je Tag im Posteingang. ``None``: sofort (keine
    Uhrzeit eingestellt, oder YouTube gehoert nicht dazu). ``WARTET``: YouTube
    ist noch nicht hochgeladen, der Termin steht also noch nicht fest.
    """
    uhrzeit = style.upload.tiktok_entwurf_uhrzeit
    if not uhrzeit or "youtube" not in style.upload.plattformen:
        return None
    if projekt is not None and nicht_auf_youtube(projekt, zustand, style):
        # Kein YouTube-Termin, auf den er warten koennte.
        return None
    yt = zustand.veroeffentlicht.get("youtube")
    if not yt or not (yt.live or yt.video_id):
        return WARTET
    if not yt.seit:
        return None
    stunde, minute = (int(t) for t in uhrzeit.split(":"))
    return yt.seit.replace(hour=stunde, minute=minute, second=0, microsecond=0)


def offene_tiktok_entwuerfe(ausgabe: Path, jetzt: datetime | None = None) -> int:
    """TikTok-Entwuerfe der letzten 24 Stunden, die noch nicht gepostet sind.

    So zaehlt TikTok selbst: hoechstens fuenf "pending shares" je 24 Stunden
    (Content Posting API, Fehler ``spam_risk_too_many_pending_share``).
    Gepostet heisst hier: in der Oberflaeche als gepostet vermerkt.
    """
    jetzt = jetzt or datetime.now()
    n = 0
    for d in ausgabe.glob("*"):
        if not (d / "state.json").exists():
            continue
        eintrag = Project(d).read_state().veroeffentlicht.get("tiktok")
        if (
            eintrag
            and eintrag.sichtbarkeit == "ENTWURF"
            and not eintrag.live
            and eintrag.seit
            and jetzt - eintrag.seit < timedelta(hours=24)
        ):
            n += 1
    return n


def vorgemerkt(zustand) -> str | None:
    """Wann das Video zum Hochladen vorgemerkt wurde (ISO-Zeit), sonst None."""
    wert = zustand.notes.get(VORGEMERKT)
    return str(wert) if wert else None


def vormerken(projekt: Project, an: bool = True) -> None:
    """Zum Hochladen vormerken -- oder die Vormerkung zuruecknehmen.

    Ein zweites Vormerken behaelt den ersten Zeitpunkt, sonst rutschte das
    Video in der Reihe nach hinten.
    """
    zustand = projekt.read_state()
    if an:
        if not zustand.notes.get(VORGEMERKT):
            zustand.notes[VORGEMERKT] = datetime.now().isoformat(timespec="seconds")
    else:
        zustand.notes.pop(VORGEMERKT, None)
    projekt.write_state(zustand)


def ist_rueckblick(zustand) -> bool:
    return "rueckblick" in zustand.notes


def naechster_termin(
    ausgabe: Path,
    uhrzeit: str,
    jetzt: datetime | None = None,
    rueckblick: bool | None = None,
) -> datetime | None:
    """Der naechste freie Tag zur Uhrzeit -- ein YouTube-Video je Tag.

    Belegt ist ein Tag, an dem schon ein Video online ging oder geplant ist.
    Mit ``rueckblick`` zaehlen nur Videos derselben Art: Rueckblicke und
    Kurzvideos haben dann je einen eigenen Platz am Tag.
    Ohne Uhrzeit None: dann geht das Video sofort online.
    """
    if not uhrzeit:
        return None
    jetzt = jetzt or datetime.now()
    belegt = set()
    for d in ausgabe.glob("*"):
        if not (d / "state.json").exists():
            continue
        zustand = Project(d).read_state()
        if rueckblick is not None and ist_rueckblick(zustand) != rueckblick:
            continue
        eintrag = zustand.veroeffentlicht.get("youtube")
        if eintrag and eintrag.live and eintrag.seit:
            belegt.add(eintrag.seit.date())
    stunde, minute = (int(t) for t in uhrzeit.split(":"))
    termin = jetzt.replace(hour=stunde, minute=minute, second=0, microsecond=0)
    # Eine Viertelstunde Luft, wie beim Vorschlag auf der Projektseite.
    if termin < jetzt + timedelta(minutes=15):
        termin += timedelta(days=1)
    while termin.date() in belegt:
        termin += timedelta(days=1)
    return termin


def youtube_termin(
    zustand, ausgabe: Path, style: Style, jetzt: datetime | None = None
) -> datetime | None:
    """Der YouTube-Termin fuer dieses Video.

    Mit ``upload.youtube_rueckblick_uhrzeit`` bekommen Rueckblicke einen
    eigenen Platz je Tag und verdraengen kein Kurzvideo; ohne teilen sich
    beide einen.
    """
    up = style.upload
    if not up.youtube_rueckblick_uhrzeit:
        return naechster_termin(ausgabe, up.youtube_planen_uhrzeit, jetzt)
    rb = ist_rueckblick(zustand)
    uhrzeit = up.youtube_rueckblick_uhrzeit if rb else up.youtube_planen_uhrzeit
    return naechster_termin(ausgabe, uhrzeit, jetzt, rueckblick=rb)


def _fehler_merken(projekt: Project, plattform: str, grund: str) -> None:
    zustand = projekt.read_state()
    fehler = dict(zustand.notes.get("autopilot_fehler") or {})
    fehler[plattform] = {"um": datetime.now().isoformat(timespec="seconds"), "grund": grund}
    zustand.notes["autopilot_fehler"] = fehler
    projekt.write_state(zustand)


def _fehler_vergessen(projekt: Project, plattform: str) -> None:
    zustand = projekt.read_state()
    fehler = dict(zustand.notes.get("autopilot_fehler") or {})
    if fehler.pop(plattform, None) is not None:
        zustand.notes["autopilot_fehler"] = fehler
        projekt.write_state(zustand)


def hochladen(
    kandidaten: list[tuple[Project, list[str]]],
    style: Style,
    ausgabe: Path,
    notiz: Callable[[str], None] = lambda _t: None,
) -> str:
    """Nacheinander, damit jeder Termin den vorigen schon sieht."""
    from . import veroeffentlichen as v

    erledigt, gescheitert = [], []
    gemeldet: set[str] = set()
    for projekt, plattformen in kandidaten:
        name = projekt.path.name
        for plattform in plattformen:
            try:
                if plattform == "youtube":
                    termin = youtube_termin(projekt.read_state(), ausgabe, style)
                    notiz(
                        f"{name}: YouTube"
                        + (f", geplant für {termin:%d.%m. %H:%M}" if termin else "")
                    )
                    v.veroeffentlichen(
                        projekt, style, ["youtube"], notiz=notiz, geplant=termin
                    )
                else:
                    notiz(f"{name}: TikTok-Entwurf")
                    v.tiktok_entwurf(projekt, style, notiz=notiz)
            except ShortsError as exc:
                grund = exc.message
                if ZU_VIELE_ENTWUERFE in grund:
                    # Kein Verbindungsproblem -- Neuverbinden hilft hier nicht.
                    grund = ENTWUERFE_VOLL
                notiz(f"{name}: {plattform} nicht hochgeladen -- {grund}")
                log.warning("Autopilot: Upload gescheitert", projekt=name,
                            plattform=plattform, grund=exc.message)
                _fehler_merken(projekt, plattform, grund)
                gescheitert.append(f"{name} ({plattform})")
                if plattform not in gemeldet:
                    gemeldet.add(plattform)
                    mitteilen(style, f"Upload gescheitert: {exc.message}")
                continue
            _fehler_vergessen(projekt, plattform)
            erledigt.append(f"{name} ({plattform})")
    satz = f"{len(erledigt)} hochgeladen"
    if gescheitert:
        satz += f", {len(gescheitert)} gescheitert"
    return satz


def fehler_uebersicht(ausgabe: Path) -> dict[str, dict]:
    """Je Plattform: wie viele Projekte haengen, der juengste Grund.

    Fuer den Hinweis oben auf jeder Seite der Oberflaeche.
    """
    out: dict[str, dict] = {}
    for d in sorted(ausgabe.glob("*")):
        if not (d / "state.json").exists():
            continue
        zustand = Project(d).read_state()
        for plattform, eintrag in (zustand.notes.get("autopilot_fehler") or {}).items():
            if zustand.hochgeladen_auf(plattform):
                continue
            stand = out.setdefault(
                plattform, {"anzahl": 0, "grund": "", "um": "", "neu_verbinden": False}
            )
            stand["anzahl"] += 1
            if str(eintrag.get("um", "")) >= stand["um"]:
                stand["um"] = str(eintrag.get("um", ""))
                stand["grund"] = str(eintrag.get("grund", ""))
                # Neuverbinden hilft nur bei Zugangsproblemen, nicht bei vollem
                # Posteingang.
                stand["neu_verbinden"] = stand["grund"] != ENTWUERFE_VOLL and (
                    ZU_VIELE_ENTWUERFE not in stand["grund"]
                )
    return out


def fehler_vergessen_alle(ausgabe: Path, plattform: str) -> int:
    """Nach dem Neuverbinden: alle Fehlvermerke dieser Plattform weg, damit
    der Autopilot beim naechsten Nachsehen gleich wieder versucht -- nicht
    erst nach ``wiederholen_h``."""
    n = 0
    for d in sorted(ausgabe.glob("*")):
        if (d / "state.json").exists():
            p = Project(d)
            if plattform in (p.read_state().notes.get("autopilot_fehler") or {}):
                _fehler_vergessen(p, plattform)
                n += 1
    return n


# -------------------------------------------------------------- Rueckblick


def _punkte_je_link(style: Style) -> dict[str, int]:
    """Was die Themensuche je Artikel vergeben hat, ueber alle Listen."""
    from . import themensuche

    out: dict[str, int] = {}
    ablage = style.asset(style.themensuche.ablage)
    for datei in sorted(ablage.glob("*.json")):
        try:
            liste = themensuche.Themenliste.model_validate_json(datei.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for k in [*liste.kandidaten, *(v.kandidat for v in liste.verworfen)]:
            out[themensuche._normal(k.meldung.url)] = k.punkte
    return out


def rueckblick_auswahl(
    ausgabe: Path, style: Style, jetzt: datetime | None = None
) -> list[Project]:
    """Die Kurzvideos fuer den Rueckblick, Platz 1 zuerst.

    Kurzvideos, die in den letzten ``autopilot.rueckblick_tage`` fertig wurden (Zeitstempel
    von short.mp4 -- angelegt wird oft Tage vorher) und noch in keinem
    Rueckblick stecken. Rangfolge: die Punkte der Themensuche, bei Gleichstand (und ohne
    Punkte) das neuere vorn. Ein Notbehelf -- welche Nachricht am besten
    ankommt, ist nicht gemessen; die Rangliste laesst sich auf der
    Projektseite umstellen.
    """
    from . import rueckblick, themensuche

    jetzt = jetzt or datetime.now()
    schon = rueckblick.verwendet(ausgabe)
    punkte = _punkte_je_link(style)
    auswahl = []
    for p in rueckblick.kandidaten(ausgabe, style):
        zustand = p.read_state()
        if p.path.name in schon:
            continue
        fertig = (
            datetime.fromtimestamp(p.mp4.stat().st_mtime)
            if p.mp4.exists()
            else datetime.combine(_angelegt(p, zustand), datetime.min.time())
        )
        if jetzt - fertig > timedelta(days=style.autopilot.rueckblick_tage):
            continue
        wert = punkte.get(themensuche._normal(zustand.source_url or ""), -1)
        auswahl.append((wert, fertig, p.path.name, p))
    auswahl.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
    lo, hi = style.rueckblick.teile
    anzahl = max(lo, min(hi, style.autopilot.rueckblick_teile))
    return [t[3] for t in auswahl[:anzahl]]


def rueckblick_anlegen(ausgabe: Path, style: Style, jetzt: datetime | None = None):
    """Den Rueckblick der Woche anlegen. None, wenn es nicht genug Kurzvideos gibt.

    Der Einstiegssatz ist der aus style.yaml -- genau der, dessen Aufnahme
    sich ``rueckblick.gemerkte_einleitung`` merkt. So muss nur eingesprochen
    werden, was es noch nie gab.
    """
    from . import rueckblick

    teile = rueckblick_auswahl(ausgabe, style, jetzt)
    if len(teile) < style.rueckblick.teile[0]:
        log.info("Autopilot: zu wenig Kurzvideos fuer einen Rueckblick", anzahl=len(teile))
        return None
    einleitung = style.rueckblick.einleitung.format(
        anzahl=ZAHLWOERTER.get(len(teile), str(len(teile)))
    )
    projekt = rueckblick.anlegen(teile, einleitung, ausgabe, style)
    zustand = projekt.read_state()
    zustand.notes[AUTO_RUECKBLICK] = True
    projekt.write_state(zustand)
    return projekt


# -------------------------------------------------------------------- Wache


class Autopilot:
    """Sieht einmal je Minute nach. Die Arbeit startet die Oberflaeche."""

    TAKT_S = 60

    def __init__(
        self,
        style: Style,
        ausgabe: Path,
        themensuche_starten: Callable[[], bool],
        hochladen_starten: Callable[[list[tuple[Project, list[str]]]], bool],
        belegt: Callable[[str], bool] = lambda _n: False,
        rueckblick_starten: Callable[[], bool] = lambda: False,
    ):
        self.style = style
        self.ausgabe = ausgabe
        self.themensuche_starten = themensuche_starten
        self.hochladen_starten = hochladen_starten
        self.rueckblick_starten = rueckblick_starten
        self.belegt = belegt
        self.merker = ausgabe / ".autopilot.json"
        self._ende = threading.Event()

    def _gemerkt(self) -> dict:
        try:
            return json.loads(self.merker.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def letzte(self, was: str) -> datetime | None:
        wert = self._gemerkt().get(was)
        try:
            return datetime.fromisoformat(wert) if wert else None
        except ValueError:
            return None

    def letzte_suche(self) -> datetime | None:
        return self.letzte("themensuche")

    def _merken(self, termin: datetime, was: str = "themensuche") -> None:
        daten = self._gemerkt()
        daten[was] = termin.isoformat(timespec="minutes")
        self.merker.write_text(json.dumps(daten), encoding="utf-8")

    def schritt(self, jetzt: datetime | None = None) -> list[str]:
        """Einmal nachsehen. Gibt zurueck, was gestartet wurde (fuer Tests und Log)."""
        jetzt = jetzt or datetime.now()
        cfg = self.style.autopilot
        gestartet = []
        termin = faellige_suche(cfg.themensuche, jetzt, self.letzte_suche())
        if termin is not None and self.themensuche_starten():
            self._merken(termin)
            log.info("Autopilot: Themensuche gestartet", termin=termin.isoformat())
            gestartet.append("themensuche")
        termin = faellige_suche(cfg.rueckblick, jetzt, self.letzte("rueckblick"))
        if termin is not None and self.rueckblick_starten():
            self._merken(termin, "rueckblick")
            log.info("Autopilot: Rueckblick gestartet", termin=termin.isoformat())
            gestartet.append("rueckblick")
        kandidaten = upload_kandidaten(self.ausgabe, self.style, jetzt, self.belegt)
        if kandidaten and self.hochladen_starten(kandidaten):
            log.info("Autopilot: Hochladen gestartet", projekte=len(kandidaten))
            gestartet.append("hochladen")
        return gestartet

    def _schleife(self) -> None:
        while not self._ende.wait(self.TAKT_S):
            try:
                self.schritt()
            except Exception as exc:  # noqa: BLE001 -- die Wache darf nicht sterben
                log.warning("Autopilot: Fehler beim Nachsehen", grund=str(exc))

    def anfangen(self) -> bool:
        """Starten -- aber nur in einem Prozess. Laufen zwei Oberflaechen (etwa
        ein Pruefserver neben der eigentlichen), luden sonst beide hoch, und
        jedes Video ginge zweimal auf YouTube. Die Sperre haelt das
        Betriebssystem; sie faellt mit dem Prozess, auch nach einem Absturz."""
        import fcntl

        self._sperre = open(self.ausgabe / ".autopilot.lock", "w")  # noqa: SIM115
        try:
            fcntl.flock(self._sperre, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._sperre.close()
            self._sperre = None
            log.warning("Autopilot laeuft schon in einem anderen Prozess -- hier nicht")
            return False
        threading.Thread(target=self._schleife, daemon=True, name="autopilot").start()
        return True

    def aufhoeren(self) -> None:
        self._ende.set()
        if getattr(self, "_sperre", None) is not None:
            self._sperre.close()
            self._sperre = None
