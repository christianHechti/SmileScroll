"""Eigene Aufnahmen statt Synthese -- die Weiche zur echten Stimme.

Die Pipeline misst alle Timecodes per ``ffprobe`` aus den tatsaechlichen
Audiodateien. Woher die kommen, ist ihr gleichgueltig. Deshalb genuegt eine
Maschine, die vorhandene Aufnahmen findet und in das erwartete Format bringt --
Timeline, Untertitel, Ducking und Kuerzungsregel funktionieren unveraendert.

Erwartet werden Dateien je Segment im Ordner ``aufnahmen/`` des Projekts:

    output/<projekt>/aufnahmen/segment_01.m4a
    output/<projekt>/aufnahmen/segment_02.wav
    ...

Endung egal, solange ffmpeg sie lesen kann. Konvertiert wird auf Mono in der
Abtastrate, die die Montage erwartet -- damit die Segmente sich ohne
Neuberechnung aneinanderfuegen lassen.

Die Aufnahme wird *nicht* still verbessert. Wer eine dumpfe Bluetooth-Spur
liefert, bekommt eine Warnung mit Zahlen, keine heimliche Reparatur: Was am
Ende zu hoeren ist, soll dem entsprechen, was aufgenommen wurde. Angeglichen
wird nur der Pegel (``audio.aufnahmen_lufs``) -- ein Faktor je Datei, damit
Aufnahmen aus verschiedenen Sitzungen nebeneinander gleich laut sind.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from ..config import Style
from ..errors import VoiceError
from ..ffmpeg_utils import measure_loudness, probe_duration, probe_stream, run
from ..log import get

log = get(__name__)

ORDNER = "aufnahmen"

# Was ffmpeg zuverlaessig liest und was beim Sprechen ueblich ist.
# .webm: So nehmen Chrome und Android im Browser auf (Safari liefert .m4a).
ENDUNGEN = (".wav", ".m4a", ".mp3", ".aiff", ".aif", ".flac", ".caf", ".ogg", ".opus", ".webm")

# 22050 Hz -- so lieferte es frueher Piper, und dabei ist es geblieben.
# Darunter klingt es hoerbar nach Telefon --
# Bluetooth-Mikrofone landen im Freisprechmodus gern bei 16000 oder 8000.
ERWARTETE_RATE = 22050
WARNSCHWELLE_RATE = 22050


class RecordingsEngine:
    """Fertige Sprachaufnahmen einbinden, statt eine Stimme zu erzeugen."""

    name = "aufnahmen"

    # Die Laenge liegt in der Datei, nicht im Text. Stufe 4 laesst deshalb
    # keinen Kuerzungsdurchlauf am Skript laufen -- der wuerde das
    # Sprachmodell bemuehen und danach vor derselben Aufnahme stehen.
    text_bestimmt_laenge = False

    def __init__(self, style: Style):
        self.style = style
        # Ein fester Ordner ist moeglich, sonst liegt er beim Projekt.
        self.fester_ordner = getattr(style.voice, "recordings_dir", "") or ""

    # -- Suchen ------------------------------------------------------------

    def quelle_fuer(self, out_path: Path) -> Path | None:
        """Die Aufnahme, die zu ``segment_03.wav`` gehoert -- oder None."""
        for kandidat in sorted(self._ordner(out_path).glob(f"{out_path.stem}.*")):
            if kandidat.suffix.lower() in ENDUNGEN:
                return kandidat
        return None

    def _ordner(self, out_path: Path) -> Path:
        if self.fester_ordner:
            return self.style.asset(self.fester_ordner)
        # out_path ist <projekt>/audio/segment_01.wav
        return out_path.parent.parent / ORDNER

    # -- Uebernehmen -------------------------------------------------------

    def synthesize(self, text: str, out_path: Path) -> Path:
        """Nicht sprechen, sondern uebernehmen. ``text`` dient nur der Meldung."""
        quelle = self.quelle_fuer(out_path)
        if quelle is None:
            ordner = self._ordner(out_path)
            raise VoiceError(
                f"Keine Aufnahme fuer {out_path.stem} in {ordner}.",
                hint=(
                    f"Lege die Datei als {out_path.stem}.wav (oder .m4a) dort ab. "
                    "Der Sprechtext steht in script.md. Oder stelle voice.engine "
                    "in style.yaml auf 'klon'."
                ),
            )

        nummer = _nummer(out_path)
        vorne, hinten = zuschnitt_lesen(self._ordner(out_path)).get(nummer, (0.0, 0.0))

        # -ss und -t vor dem Ausgabepfad, damit ffmpeg beim Dekodieren schneidet
        # und nicht erst danach. Die Quelldatei bleibt unberuehrt -- der
        # Zuschnitt ist eine Angabe, keine Aenderung, und laesst sich jederzeit
        # zurueckdrehen.
        schnitt: list[str] = []
        if vorne > 0:
            schnitt += ["-ss", f"{vorne:.3f}"]
        if hinten > 0:
            rest = probe_duration(quelle) - vorne - hinten
            if rest <= 0.05:
                raise VoiceError(
                    f"Der Zuschnitt fuer Segment {nummer} laesst nichts uebrig.",
                    hint="Weniger abschneiden -- die Aufnahme ist kuerzer als die Summe.",
                )
            schnitt += ["-t", f"{rest:.3f}"]

        out_path.parent.mkdir(parents=True, exist_ok=True)
        run(
            [
                "ffmpeg", "-y", "-v", "error",
                *schnitt,
                "-i", str(quelle),
                "-ac", "1",
                "-ar", str(ERWARTETE_RATE),
                "-c:a", "pcm_s16le",
                str(out_path),
            ],
            what="ffmpeg",
        )
        if vorne or hinten:
            log.debug("Aufnahme zugeschnitten", segment=nummer, vorne=vorne, hinten=hinten)
        ziel = self.style.audio.aufnahmen_lufs
        if ziel is not None:
            angleichen(out_path, ziel)
        for meldung in pruefe_aufnahme(quelle):
            log.warning(meldung, datei=quelle.name)
        log.debug("Aufnahme uebernommen", quelle=quelle.name, ziel=out_path.name)
        return out_path


# Hoeher wird die Spitze beim Angleichen nicht gehoben. Die Endmischung
# begrenzt ohnehin, aber eine bereits uebersteuerte Zwischendatei waere nicht
# mehr zu retten.
SPITZE_DBFS = -1.0
# Darunter hoert niemand einen Unterschied -- die Datei bleibt, wie sie ist.
MIN_ANGLEICH_DB = 0.5


def angleichen(pfad: Path, ziel_lufs: float) -> float:
    """Eine Aufnahme mit einem festen Faktor auf ``ziel_lufs`` bringen.

    Gibt die angewandte Verstaerkung in dB zurueck, 0 wenn nichts geschah.
    Gemessen wird die Datei nach dem Zuschnitt -- abgeschnittene Stille soll
    die Messung nicht mitbestimmen.
    """
    messung = measure_loudness(pfad)
    try:
        ist = float(messung["input_i"])
        spitze = float(messung["input_tp"])
    except (KeyError, TypeError, ValueError):
        return 0.0
    if not (math.isfinite(ist) and math.isfinite(spitze)):
        # Zu kurz oder stumm fuer eine Messung -- dann lieber nichts anfassen.
        return 0.0
    faktor = min(ziel_lufs - ist, SPITZE_DBFS - spitze)
    if abs(faktor) < MIN_ANGLEICH_DB:
        return 0.0
    tmp = pfad.with_name(pfad.stem + ".angleich.wav")
    run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(pfad),
            "-af", f"volume={faktor:.2f}dB",
            "-c:a", "pcm_s16le",
            str(tmp),
        ],
        what="ffmpeg",
    )
    tmp.replace(pfad)
    log.debug("Aufnahme angeglichen", datei=pfad.name, lufs=round(ist, 1), db=round(faktor, 1))
    return faktor


# Kuerzer ist kein gesprochener Satz, sondern ein Fehlgriff oder eine leere
# Aufnahme. Safari lieferte am 08.10.2026 nach der ersten Aufnahme nur noch
# 0-Byte-Dateien; ffmpeg brach daran beim Messen mit "moov atom not found" ab.
MIN_DAUER_S = 0.3


def unbrauchbar(pfad: Path) -> str | None:
    """Warum eine Aufnahme nicht taugt -- oder None, wenn sie Ton enthaelt."""
    if not pfad.exists() or pfad.stat().st_size == 0:
        return "Die Aufnahme ist leer."
    try:
        dauer = probe_duration(pfad)
    except Exception:  # noqa: BLE001 -- jede Art von Unlesbarkeit heisst dasselbe
        return "Die Aufnahme ist beschädigt oder in keinem lesbaren Format."
    if dauer < MIN_DAUER_S:
        return f"Die Aufnahme ist zu kurz ({dauer:.1f} s)."
    return None


def pruefe_aufnahme(pfad: Path) -> list[str]:
    """Was an einer Aufnahme auffaellt. Warnungen, keine Fehler.

    Absichtlich sparsam: geprueft wird, was sich aus dem Datenstrom ablesen
    laesst und hoerbare Folgen hat. Ob jemand gut spricht, entscheidet kein
    Programm.
    """
    meldungen: list[str] = []
    try:
        strom = probe_stream(pfad)
    except Exception:  # noqa: BLE001 -- eine unlesbare Datei faellt spaeter ohnehin auf
        return [f"{pfad.name} liess sich nicht analysieren."]

    rate = int(strom.get("sample_rate") or 0)
    if 0 < rate < WARNSCHWELLE_RATE:
        meldungen.append(
            f"Abtastrate {rate} Hz liegt unter {WARNSCHWELLE_RATE} Hz -- das klingt "
            "nach Telefon. Typisch fuer Bluetooth-Mikrofone im Freisprechmodus: "
            "am Geraet aufnehmen statt ueber die Funkverbindung."
        )

    return meldungen


# ---------------------------------------------------------------------------
# Zuschnitt
# ---------------------------------------------------------------------------

# Neben den Aufnahmen, nicht im Projektzustand: Der Zuschnitt gehoert zur
# Datei. Wer den Ordner kopiert, nimmt ihn mit.
ZUSCHNITT = "zuschnitt.json"

# Unter dieser Schwelle lohnt kein Schnitt, und ffmpeg-Aufrufe mit
# Millisekundenwerten sind nur Rauschen in den Zahlen.
MINDESTSCHNITT_S = 0.05

# Wie nah an Dateianfang bzw. -ende eine Stille liegen muss, um als Rand zu
# gelten.
RAND_TOLERANZ_S = 0.05

# Die drei Werte, die zusammen dafuer sorgen, dass nichts von der Stimme
# abgeschnitten wird. Sie sind bewusst vorsichtig: Zu wenig zu schneiden
# kostet einen Sekundenbruchteil Stille, zu viel kostet den Wortanfang.
#
#   ABSTAND_DB    Wie weit unter dem Durchschnittspegel die Stillegrenze
#                 liegt. Siehe unten, warum das relativ gemessen wird.
#   MIN_STILLE_S  Kurze Luecken zwischen Silben sind keine Randstille.
#   LUFT_S        Was vom erkannten Rand ungeschnitten bleibt. Hart auf dem
#                 ersten Laut zu schneiden klingt abgehackt.
ABSTAND_DB = 12.0
MIN_STILLE_S = 0.2
LUFT_S = 0.15

# Eine feste Schwelle geht nicht. Eine echte Mikrofonaufnahme ist nie digital
# still -- Raumton, Atem und Elektronik liegen je nach Mikrofon und Zimmer
# irgendwo zwischen -60 und -30 dB. Mit fest -50 dB fand die Messung an echten
# Aufnahmen gar nichts und trug ueberall Nullen ein.
#
# Gemessen wird deshalb gegen den Durchschnittspegel der Datei, nicht gegen
# den lautesten Ausschlag: Der Durchschnitt folgt dem, was tatsaechlich
# gesprochen wird, waehrend der Spitzenwert schon an einem einzelnen harten
# "P" haengen kann. An echten Aufnahmen (Spitze -0,6 dB, Mittel -22,8 dB)
# ergibt das rund -35 dB, an leise ausgesteuerten ebenso -- waehrend
# "Spitze minus 35" dort auf -53 dB rutschte und nichts mehr fand.
#
# Die Grenzen fangen Ausreisser ab.
SCHWELLE_MIN_DB = -60.0
SCHWELLE_MAX_DB = -25.0

# Schrittweite der Eingabefelder. Die gemessenen Werte werden darauf
# *abgerundet* -- schon deshalb, weil ein Formularfeld mit step="0.01" einen
# Wert wie 1.154 als ungueltig abweist und sich dann nicht abschicken laesst.
# Abrunden statt runden ist zugleich die sichere Richtung: weniger schneiden.
SCHRITT_S = 0.01


def zuschnitt_lesen(ordner: Path) -> dict[int, tuple[float, float]]:
    """{Segmentnummer: (Sekunden vorne, Sekunden hinten)}."""
    pfad = ordner / ZUSCHNITT
    if not pfad.exists():
        return {}
    try:
        roh = json.loads(pfad.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        log.warning("Zuschnitt nicht lesbar -- wird ignoriert", datei=str(pfad))
        return {}
    out: dict[int, tuple[float, float]] = {}
    for schluessel, wert in roh.items():
        try:
            out[int(schluessel)] = (float(wert["vorne"]), float(wert["hinten"]))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def zuschnitt_schreiben(ordner: Path, werte: dict[int, tuple[float, float]]) -> Path:
    """Nur was tatsaechlich schneidet. Nullen wieder herauszunehmen haelt die
    Datei lesbar und macht 'kein Zuschnitt' am Fehlen erkennbar."""
    ordner.mkdir(parents=True, exist_ok=True)
    daten = {
        str(n): {"vorne": round(v, 2), "hinten": round(h, 2)}
        for n, (v, h) in sorted(werte.items())
        if v >= MINDESTSCHNITT_S or h >= MINDESTSCHNITT_S
    }
    pfad = ordner / ZUSCHNITT
    pfad.write_text(json.dumps(daten, indent=2) + "\n", encoding="utf-8")
    return pfad


def stillegrenze_db(pfad: Path) -> float:
    """Ab welchem Pegel diese Aufnahme als still gilt -- relativ zu ihr selbst."""
    ausgabe = run(
        ["ffmpeg", "-v", "info", "-i", str(pfad), "-af", "volumedetect", "-f", "null", "-"],
        what="ffmpeg",
        mit_stderr=True,
    )
    treffer = re.search(r"mean_volume:\s*(-?[\d.]+)\s*dB", ausgabe)
    if not treffer:
        return SCHWELLE_MAX_DB
    durchschnitt = float(treffer.group(1))
    return min(SCHWELLE_MAX_DB, max(SCHWELLE_MIN_DB, durchschnitt - ABSTAND_DB))


# Gemessen wird der Pegel in kurzen Fenstern, nicht Abtastwert fuer
# Abtastwert. ffmpegs silencedetect vergleicht jeden einzelnen Abtastwert mit
# der Schwelle -- an leisen iPhone-Aufnahmen (Mittel -44 dB, Schwelle -56 dB)
# lag das Rauschen in den Pausen im Mittel bei -65 dB, einzelne Spitzen aber
# darueber. silencedetect fand dann vorn und hinten nichts, obwohl jeder Satz
# eine halbe Sekunde Stille trug (09.10.2026). Im Fenstermittel liegt dieselbe
# Pause klar unter der Schwelle.
FENSTER_S = 0.05
FENSTER_RATE = 16000


def pegelverlauf(pfad: Path) -> list[float]:
    """RMS-Pegel in dB je Fenster von ``FENSTER_S``, mono. Digitale Stille: -120."""
    je_fenster = int(FENSTER_RATE * FENSTER_S)
    ausgabe = run(
        ["ffmpeg", "-v", "info", "-i", str(pfad), "-af",
         f"aformat=sample_rates={FENSTER_RATE}:channel_layouts=mono,"
         f"asetnsamples=n={je_fenster}:p=0,astats=metadata=1:reset=1,"
         "ametadata=print:key=lavfi.astats.Overall.RMS_level",
         "-f", "null", "-"],
        what="ffmpeg",
        mit_stderr=True,
    )
    werte = re.findall(r"RMS_level=(-?inf|-?[\d.]+)", ausgabe)
    return [-120.0 if "inf" in w else float(w) for w in werte]


def stille_am_rand(pfad: Path, schwelle_db: float | None = None) -> tuple[float, float]:
    """Wie viel Stille vorne und hinten liegt, in Sekunden.

    Gesucht sind nur die beiden Raender: eine Pause mitten im Satz ist
    Absicht und wird nicht angetastet.

    Die Rueckgabe ist bewusst zu klein statt zu gross -- sie laesst ``LUFT_S``
    stehen und rundet auf die Schrittweite *ab*. Was hier herauskommt, darf
    ungeprueft geschnitten werden, ohne dass ein Wortanfang verlorengeht.
    """
    if schwelle_db is None:
        schwelle_db = stillegrenze_db(pfad)

    gesamt = probe_duration(pfad)
    laut = [i for i, pegel in enumerate(pegelverlauf(pfad)) if pegel >= schwelle_db]

    # Eine durchgehend stille Aufnahme ist kein Zuschnittfall, sondern ein
    # Aufnahmefehler. Hier nichts vorschlagen und den Menschen hinsehen lassen.
    if not laut:
        return (0.0, 0.0)

    vorne = laut[0] * FENSTER_S
    hinten = max(0.0, gesamt - (laut[-1] + 1) * FENSTER_S)
    # Kurze Luecken sind keine Randstille.
    vorne = vorne if vorne >= MIN_STILLE_S else 0.0
    hinten = hinten if hinten >= MIN_STILLE_S else 0.0
    if vorne + hinten >= gesamt - RAND_TOLERANZ_S:
        return (0.0, 0.0)

    return (_abrunden(vorne - LUFT_S), _abrunden(hinten - LUFT_S))


def _abrunden(sekunden: float) -> float:
    """Auf die Schrittweite der Eingabefelder abrunden, nie unter null.

    Abgerundet, nicht gerundet: Der Rest eines Schrittes bleibt lieber stehen,
    als dass er von der Stimme abgeht.
    """
    if sekunden <= 0:
        return 0.0
    return math.floor(sekunden / SCHRITT_S) * SCHRITT_S


def _nummer(out_path: Path) -> int:
    """'segment_03.wav' -> 3."""
    try:
        return int(out_path.stem.removeprefix("segment_"))
    except ValueError:
        return 0
