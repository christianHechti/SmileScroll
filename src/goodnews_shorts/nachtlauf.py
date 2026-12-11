"""Der Nachtlauf: Bilder pruefen und nachrechnen, bis alle passen.

Abends einmal gedrueckt, morgens fertig. In Runden:

1. Pruefen: Jedes Bild jedes gewaehlten Projekts geht durch die Bildpruefung
   -- aber nur, wenn es seit der letzten Pruefung neu ist. Fehlende Bilder
   werden vorgemerkt.
2. Nachrechnen: Jedes abgelehnte oder fehlende Bild bekommt eine neue
   Variante (anderer Seed, derselbe Prompt). Das alte Bild wandert nach
   ``.work/bildpruefung/`` -- nichts wird geloescht.
3. Wieder von vorn, bis nichts mehr offen ist, jedes offene Bild
   ``max_versuche`` neue Varianten bekommen hat oder die Uhrzeit erreicht ist.

Pruefen und Rechnen laufen getrennt in Bloecken, nicht Bild fuer Bild im
Wechsel. Das stammt aus der Zeit der Motivpruefung, deren Sprachmodell nicht
neben FLUX in 16 GB passte; die Handregel laedt ihre Modelle je Bild selbst
und wieder ab.

Der Prompt bleibt, wie er ist. Scheitert ein Motiv fuenfmal, liegt es meist
am Motiv (Ringer im Clinch, eine klatschende Menge) -- das ist eine Frage an
den Menschen, nicht an den Zufall.
"""

from __future__ import annotations

import shutil
import subprocess
import threading
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, time
from pathlib import Path

import httpx

from . import bildpruefung as bp
from .config import Style
from .errors import ImageError
from .log import get
from .project import Project

log = get(__name__)

# So viele Fehlschlaege von ComfyUI hintereinander, dann ist es kein einzelnes
# Bild mehr, sondern ComfyUI selbst -- weiterzumachen haette keinen Sinn.
COMFY_FEHLER_GRENZE = 3


def veroeffentlicht(zustand) -> bool:
    """Irgendwo hochgeladen -- oeffentlich oder privat, per Knopf oder von Hand."""
    return any(e.live or e.video_id for e in zustand.veroeffentlicht.values())


def kandidaten(ausgabe: Path) -> list[Project]:
    """Freigegebene Projekte ohne fertiges Video, die nirgends veroeffentlicht sind.

    Ein veroeffentlichtes Video ist draussen; ein nachgerechnetes Bild aenderte
    daran nichts mehr, es braechte nur das Projekt aus dem Tritt.
    """
    out = []
    for d in sorted(ausgabe.glob("*"), reverse=True):
        if not (d / "state.json").exists() or not (d / "script.json").exists():
            continue
        p = Project(d)
        zustand = p.read_state()
        # Ein Rueckblick traegt fertige, schon gepruefte Bilder der Kurzvideos.
        if "rueckblick" in zustand.notes:
            continue
        if zustand.approved and not zustand.done("render") and not veroeffentlicht(zustand):
            out.append(p)
    return out


def bildmodell(projekt: Project) -> str:
    """Mit welchem Modell die vorhandenen Bilder entstanden sind, leer ohne Bilder."""
    if not projekt.images_file.exists():
        return ""
    modelle = {b.model for b in projekt.read_images()}
    return ", ".join(sorted(modelle))


@contextmanager
def wach_bleiben():
    """Den Mac nicht einschlafen lassen, solange gerechnet wird.

    ``caffeinate -i`` verhindert den Ruhezustand bei Untaetigkeit; der
    Bildschirm darf trotzdem ausgehen. Gegen einen zugeklappten Deckel ohne
    Netzteil hilft es nicht.
    """
    prozess = None
    if shutil.which("caffeinate"):
        prozess = subprocess.Popen(["caffeinate", "-i"])
    try:
        yield
    finally:
        if prozess is not None:
            prozess.terminate()


def comfy_freigeben(style: Style) -> None:
    """ComfyUI bitten, seine Modelle aus dem Speicher zu nehmen."""
    try:
        httpx.post(
            f"{style.comfy_url.rstrip('/')}/free",
            json={"unload_models": True, "free_memory": True},
            timeout=30.0,
        )
    except httpx.HTTPError as exc:
        log.warning("ComfyUI liess seine Modelle nicht los", grund=str(exc))


@dataclass
class Bilanz:
    geprueft: int = 0
    abgelehnt: int = 0
    neu_gerechnet: int = 0
    # (Projekt, Nummer) -> wie oft in dieser Nacht neu gerechnet
    versuche: dict[tuple[str, int], int] = field(default_factory=dict)
    offen: list[tuple[str, int]] = field(default_factory=list)
    # Warum der Lauf vorzeitig aufhoerte -- dann ist nicht alles geprueft.
    abbruch: str = ""

    def als_satz(self) -> str:
        satz = (
            f"{self.geprueft} Bilder geprüft, {self.abgelehnt} abgelehnt, "
            f"{self.neu_gerechnet} neu gerechnet"
        )
        if self.offen:
            if len(self.offen) == 1:
                satz += "; 1 bleibt offen und braucht ein Auge"
            else:
                satz += f"; {len(self.offen)} bleiben offen und brauchen ein Auge"
        elif self.abbruch:
            satz += f"; vorzeitig beendet ({self.abbruch}), nicht alles erledigt"
        else:
            satz += "; alle Bilder passen"
        return satz


def _name(nummer: int) -> str:
    return "Vorschaubild" if nummer == bp.VORSCHAU else f"Bild {nummer}"


def _beiseitelegen(projekt: Project, nummer: int) -> None:
    """Das abgelehnte Bild aufheben, bevor es ueberschrieben wird."""
    pfad = bp.pruefpfad(projekt, nummer)
    if not pfad.exists():
        return
    ziel = projekt.work_dir / "bildpruefung"
    ziel.mkdir(parents=True, exist_ok=True)
    shutil.copy2(pfad, ziel / f"{nummer:02d}_{bp.fingerabdruck(pfad)}{pfad.suffix}")


def _nachrechnen(projekt: Project, style: Style, nummer: int) -> None:
    from .stages import images as s_images
    from .web.arbeit import naechste_variante

    skript = projekt.read_script()
    variante = naechste_variante(projekt, style, nummer)
    if nummer == bp.VORSCHAU:
        s_images.thumbnail(skript, projekt, style, variante=variante)
    else:
        s_images.run(
            skript,
            projekt,
            style,
            only=[nummer],
            mit_thumbnail=False,
            variante=variante,
            on_cost=projekt.add_cost,
        )


def _zustand_nachziehen(projekt: Project) -> None:
    skript = projekt.read_script()
    zustand = projekt.read_state()
    if all(projekt.segment_image(s.index).exists() for s in skript.segments):
        zustand.mark("images")
    zustand.unmark("render")
    projekt.write_state(zustand)


def run(
    projekte: list[Project],
    style: Style,
    *,
    melde: Callable[[str], None] = lambda text: None,
    stopp: threading.Event | None = None,
    bis: time | None = None,
    belegt: Callable[[str], bool] = lambda name: False,
    pruefer: bp.Pruefer | None = None,
    nachrechnen: Callable[[Project, Style, int], None] = _nachrechnen,
    nur_pruefen: bool = False,
    vorbereiten: Callable[[], None] | None = None,
) -> Bilanz:
    """Der ganze Nachtlauf. ``belegt`` meldet Projekte, an denen gerade jemand arbeitet.

    ``vorbereiten`` laeuft einmal vor dem ersten Nachrechnen -- etwa um
    ComfyUI zu starten. Gibt es nichts zu rechnen, laeuft es gar nicht.
    """
    stopp = stopp or threading.Event()
    pruefer = pruefer or bp.Pruefer(style)
    pruefer.check()
    bilanz = Bilanz()

    ende = ende_ab(datetime.now(), bis) if bis is not None else None

    def schluss() -> str | None:
        if stopp.is_set():
            return "angehalten"
        if ende is not None and datetime.now() >= ende:
            return f"{ende:%H:%M} Uhr erreicht"
        return None

    with wach_bleiben():
        runde = 0
        while True:
            runde += 1
            # --- Pruefen --------------------------------------------------
            offen: list[tuple[Project, int]] = []
            for projekt in projekte:
                if belegt(projekt.path.name):
                    melde(f"{projekt.path.name}: übersprungen, dort läuft gerade etwas")
                    continue
                befunde = bp.Befunde(projekt)
                skript = projekt.read_script()
                for nummer in bp.nummern(skript):
                    if (grund := schluss()) is not None:
                        break
                    pfad = bp.pruefpfad(projekt, nummer)
                    if not pfad.exists():
                        offen.append((projekt, nummer))
                        continue
                    befund = befunde.aktuell(nummer)
                    if befund is None:
                        melde(f"Runde {runde}: prüfe {projekt.path.name}, {_name(nummer)}")
                        befund = pruefer.pruefe(pfad)
                        befunde.eintragen(nummer, befund)
                        bilanz.geprueft += 1
                        if not befund.ok:
                            bilanz.abgelehnt += 1
                            melde(f"  abgelehnt: {befund.grund}")
                    if not befund.ok:
                        offen.append((projekt, nummer))

            noch = [
                (p, n)
                for p, n in offen
                if bilanz.versuche.get((p.path.name, n), 0) < style.bildpruefung.max_versuche
            ]
            bilanz.offen = [(p.path.name, n) for p, n in offen]
            if not noch or nur_pruefen:
                break
            if (grund := schluss()) is not None:
                melde(f"Schluss: {grund}")
                bilanz.abbruch = grund
                break

            # --- Nachrechnen ----------------------------------------------
            if vorbereiten is not None:
                vorbereiten()
                vorbereiten = None
            fehler_folge = 0
            for projekt, nummer in noch:
                if (grund := schluss()) is not None:
                    break
                schluessel = (projekt.path.name, nummer)
                bilanz.versuche[schluessel] = bilanz.versuche.get(schluessel, 0) + 1
                melde(
                    f"Runde {runde}: rechne {projekt.path.name}, {_name(nummer)} "
                    f"(Versuch {bilanz.versuche[schluessel]} "
                    f"von {style.bildpruefung.max_versuche})"
                )
                _beiseitelegen(projekt, nummer)
                try:
                    nachrechnen(projekt, style, nummer)
                except ImageError as exc:
                    fehler_folge += 1
                    melde(f"  ComfyUI: {exc.message}")
                    if fehler_folge >= COMFY_FEHLER_GRENZE:
                        raise
                    continue
                fehler_folge = 0
                bilanz.neu_gerechnet += 1
                _zustand_nachziehen(projekt)
            comfy_freigeben(style)

            if (grund := schluss()) is not None:
                melde(f"Schluss: {grund}")
                bilanz.abbruch = grund
                break

    melde(bilanz.als_satz())
    return bilanz


# ---------------------------------------------------------------------------
# Die Nachtwache: tagsueber anlegen, nachts rechnen
# ---------------------------------------------------------------------------


def passt(projekt: Project, style: Style) -> bool:
    """Bilder fehlen ganz oder stammen vom aktuellen Bildmodell.

    Ein mit einem anderen Modell nachgerechnetes Bild saehe anders aus als
    seine Nachbarn. Solche Projekte nimmt der Nachtlauf nur, wenn man sie
    von Hand auswaehlt.
    """
    from .stages.images import aktuelle_modelle

    # Gemischte Modelle ergeben "a, b" und passen damit bewusst nicht.
    return bildmodell(projekt) in {"", *aktuelle_modelle(style)}


def hat_arbeit(projekt: Project) -> bool:
    """Fehlt ein Bild, ist eines ungeprueft oder abgelehnt?"""
    try:
        skript = projekt.read_script()
    except (FileNotFoundError, ValueError):
        return False
    stand = bp.Befunde(projekt).uebersicht(bp.nummern(skript))
    return any(s["stand"] != "ok" for s in stand.values())


def nachtauswahl(ausgabe: Path, style: Style) -> list[Project]:
    """Was der automatische Nachtlauf nimmt."""
    return [p for p in kandidaten(ausgabe) if passt(p, style) and hat_arbeit(p)]


def ende_ab(start: datetime, bis: time) -> datetime:
    """Das naechste ``bis`` nach ``start``: heute, oder morgen, wenn es vorbei ist.

    Wer um 23 Uhr "bis 7 Uhr" startet, meint den Morgen -- und wer um 11 Uhr
    vormittags startet, auch. Frueher galt "7 Uhr erreicht" fuer jede Uhrzeit
    zwischen 7 und 12, und ein Start am Vormittag hielt sofort wieder an.
    """
    from datetime import timedelta

    ende = datetime.combine(start.date(), bis)
    return ende if ende > start else ende + timedelta(days=1)


def _uhr(text: str) -> time:
    return datetime.strptime(text, "%H:%M").time()


def nacht_von(jetzt: datetime, start: str, bis: str) -> str | None:
    """Zu welcher Nacht ``jetzt`` gehoert -- das Datum des Abends --, oder None tagsueber.

    Um 2 Uhr frueh ist es noch die Nacht vom Vortag: Sonst liefe ein Lauf,
    der um 23 Uhr fertig war, nach Mitternacht gleich noch einmal an.
    """
    from datetime import timedelta

    beginn, ende = _uhr(start), _uhr(bis)
    t = jetzt.time()
    if beginn <= ende:
        return jetzt.date().isoformat() if beginn <= t < ende else None
    if t >= beginn:
        return jetzt.date().isoformat()
    if t < ende:
        return (jetzt.date() - timedelta(days=1)).isoformat()
    return None


def comfy_erreichbar(style: Style) -> bool:
    try:
        httpx.get(f"{style.comfy_url.rstrip('/')}/system_stats", timeout=5.0).raise_for_status()
        return True
    except httpx.HTTPError:
        return False


def comfy_sicherstellen(
    style: Style, melde: Callable[[str], None] = lambda t: None, warten_s: float = 300
) -> None:
    """ComfyUI starten, falls es nicht laeuft -- und warten, bis es antwortet.

    Abends vergessen, ComfyUI zu starten, kostete sonst die ganze Nacht.
    """
    import time as _zeit
    from pathlib import Path as _Pfad

    if comfy_erreichbar(style):
        return
    befehl = [str(_Pfad(t).expanduser()) for t in style.nachtlauf.comfy_start]
    if not befehl:
        raise ImageError(
            f"ComfyUI ist unter {style.comfy_url} nicht erreichbar.",
            hint="ComfyUI starten, oder nachtlauf.comfy_start in style.yaml eintragen.",
        )
    melde("ComfyUI läuft nicht -- wird gestartet")
    protokoll = (style.root / "output" / "comfyui_nachtlauf.log").open("a")
    subprocess.Popen(
        befehl,
        cwd=_Pfad(befehl[1]).parent if len(befehl) > 1 else None,
        stdout=protokoll,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    ende = _zeit.monotonic() + warten_s
    while _zeit.monotonic() < ende:
        if comfy_erreichbar(style):
            melde("ComfyUI ist bereit")
            return
        _zeit.sleep(5)
    raise ImageError(
        f"ComfyUI antwortete auch {warten_s:.0f} s nach dem Start nicht.",
        hint="Protokoll: output/comfyui_nachtlauf.log",
    )


class Nachtwache:
    """Startet den Nachtlauf um ``nachtlauf.start`` von selbst.

    Laeuft als Faden in der Oberflaeche und sieht einmal je Minute nach. Wie
    der Lauf gestartet wird, entscheidet die Oberflaeche (``starten``): Sie
    fuehrt die Lauf-Liste und den Anhalte-Knopf.

    Solange fuer die kommende Nacht Arbeit wartet, haelt sie den Mac mit
    ``caffeinate -i`` wach. Ohne das schliefe er um 23 Uhr laengst -- und
    niemand waere da, um den Lauf zu starten.
    """

    TAKT_S = 60

    def __init__(
        self,
        style: Style,
        ausgabe: Path,
        starten: Callable[[list[Project]], bool],
        zu_bauen: Callable[[], list[Project]] = lambda: [],
    ):
        self.style = style
        self.ausgabe = ausgabe
        self.starten = starten
        # Projekte, denen nur noch das Video fehlt -- alle Bilder da, die
        # Stimme synthetisch oder eingesprochen. Ohne sie startete die Nacht
        # nur, wenn Bilder fehlen, und ein fertig bebildertes Projekt bliebe
        # liegen. Weiss die Oberflaeche (arbeit.bereit_zum_bauen).
        self.zu_bauen = zu_bauen
        self.merker = ausgabe / ".nachtlauf.json"
        self._wach: subprocess.Popen | None = None
        self._ende = threading.Event()

    def letzte_nacht(self) -> str:
        import json

        try:
            return json.loads(self.merker.read_text(encoding="utf-8")).get("nacht", "")
        except (OSError, ValueError):
            return ""

    def merken(self, nacht: str) -> None:
        import json

        self.merker.write_text(json.dumps({"nacht": nacht}), encoding="utf-8")

    def schritt(self, jetzt: datetime | None = None) -> str:
        """Einmal nachsehen. Gibt zurueck, was passiert ist (fuer Tests und Log)."""
        cfg = self.style.nachtlauf
        if not cfg.start:
            self._wach_halten(False)
            return "aus"
        auswahl = nachtauswahl(self.ausgabe, self.style)
        bauen = self.zu_bauen()
        self._wach_halten(bool(auswahl or bauen))
        nacht = nacht_von(jetzt or datetime.now(), cfg.start, cfg.bis)
        if nacht is None:
            return "tagsueber"
        if nacht == self.letzte_nacht():
            return "schon gelaufen"
        if not auswahl and not bauen:
            return "nichts zu tun"
        if not self.starten(auswahl):
            return "belegt"
        self.merken(nacht)
        log.info("Nachtlauf automatisch gestartet", projekte=len(auswahl), nacht=nacht)
        return "gestartet"

    def _wach_halten(self, an: bool) -> None:
        if an and self._wach is None and shutil.which("caffeinate"):
            self._wach = subprocess.Popen(["caffeinate", "-i"])
        elif not an and self._wach is not None:
            self._wach.terminate()
            self._wach = None

    def _schleife(self) -> None:
        while not self._ende.wait(self.TAKT_S):
            try:
                self.schritt()
            except Exception as exc:  # noqa: BLE001 -- die Wache darf nicht sterben
                log.warning("Nachtwache: Fehler beim Nachsehen", grund=str(exc))

    def anfangen(self) -> None:
        threading.Thread(target=self._schleife, daemon=True, name="nachtwache").start()

    def aufhoeren(self) -> None:
        self._ende.set()
        self._wach_halten(False)
