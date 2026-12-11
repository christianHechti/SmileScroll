"""Die Weiche zur eigenen Stimme.

Wichtig ist hier nur eines: Die Pipeline darf nicht merken, woher das Audio
kommt. Timecodes entstehen aus gemessenen Laengen, nicht aus der Maschine --
also muss eine uebernommene Aufnahme genauso durchlaufen wie eine erzeugte.
"""

from __future__ import annotations

import pytest

from goodnews_shorts.errors import VoiceError
from goodnews_shorts.ffmpeg_utils import measure_loudness, probe_stream, run
from goodnews_shorts.tts import get_engine
from goodnews_shorts.tts.aufnahmen import RecordingsEngine, pruefe_aufnahme


def _ton(pfad, *, sekunden=1.0, rate=44100, pegel=1.0):
    """Eine kurze Testaufnahme erzeugen -- Stereo, damit das Umrechnen zaehlt."""
    pfad.parent.mkdir(parents=True, exist_ok=True)
    run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", f"sine=frequency=220:duration={sekunden}:sample_rate={rate}",
         "-af", f"volume={pegel}", "-ac", "2", str(pfad)],
        what="ffmpeg",
    )
    return pfad


def test_weiche_liefert_die_richtige_maschine(style):
    style.voice.engine = "aufnahmen"
    assert isinstance(get_engine(style), RecordingsEngine)

    style.voice.engine = "piper"
    with pytest.raises(VoiceError) as exc:
        get_engine(style)
    assert "klon" in (exc.value.hint or ""), "eine alte style.yaml braucht den Weg nach vorn"


def test_aufnahme_wird_uebernommen_und_umgerechnet(style, tmp_path):
    """Egal in welchem Format herein -- heraus kommt, was die Montage erwartet."""
    projekt = tmp_path / "2026-01-01-test"
    _ton(projekt / "aufnahmen" / "segment_01.m4a", sekunden=1.5, rate=44100)

    style.voice.engine = "aufnahmen"
    ziel = get_engine(style).synthesize("egal", projekt / "audio" / "segment_01.wav")

    assert ziel.exists()
    strom = probe_stream(ziel)
    assert int(strom["sample_rate"]) == 22050, "Abtastrate muss zur Montage passen"
    assert int(strom["channels"]) == 1, "Mono, sonst stolpert das Aneinanderfuegen"


def test_endung_ist_egal(style, tmp_path):
    projekt = tmp_path / "2026-01-01-test"
    _ton(projekt / "aufnahmen" / "segment_02.wav")

    style.voice.engine = "aufnahmen"
    ziel = get_engine(style).synthesize("egal", projekt / "audio" / "segment_02.wav")
    assert ziel.exists()


def test_fehlende_aufnahme_sagt_welche_datei_fehlt(style, tmp_path):
    projekt = tmp_path / "2026-01-01-test"
    (projekt / "aufnahmen").mkdir(parents=True)

    style.voice.engine = "aufnahmen"
    with pytest.raises(VoiceError) as exc:
        get_engine(style).synthesize("egal", projekt / "audio" / "segment_03.wav")

    assert "segment_03" in exc.value.message, "ohne Dateinamen sucht man lange"
    assert exc.value.hint and "klon" in exc.value.hint, "der Rueckweg gehoert in den Hinweis"


def test_schmalbandige_aufnahme_wird_bemaengelt(tmp_path):
    """Bluetooth-Mikrofone im Freisprechmodus landen bei 16 kHz oder darunter."""
    telefon = _ton(tmp_path / "telefon.wav", rate=16000)
    gut = _ton(tmp_path / "gut.wav", rate=44100)

    assert any("Telefon" in m for m in pruefe_aufnahme(telefon))
    assert pruefe_aufnahme(gut) == []


def test_eigene_aufnahmen_loesen_keinen_kuerzungsdurchlauf_aus(style, tmp_path, monkeypatch):
    """Zu lange Aufnahmen duerfen nicht am Skript kuerzen lassen.

    Der Kuerzungsdurchlauf braucht ein Sprachmodell -- und wuerde danach vor
    derselben Aufnahme stehen, weil die Laenge in der Datei liegt und nicht im
    Text. Gefunden beim ersten echten Durchlauf: die Pipeline verlangte einen
    API-Schluessel, obwohl gar nichts zu synthetisieren war.
    """
    from goodnews_shorts.errors import TooLongError
    from goodnews_shorts.project import Project
    from goodnews_shorts.stages import script as s_script
    from goodnews_shorts.stages import voice as s_voice

    from .conftest import make_script

    projekt = Project(tmp_path / "2026-01-01-lang")
    projekt.ensure_dirs()
    skript = make_script()
    for seg in skript.segments:
        _ton(projekt.path / "aufnahmen" / f"segment_{seg.index:02d}.wav", sekunden=9.0)

    style.voice.engine = "aufnahmen"

    def nicht_aufrufen(*a, **k):  # pragma: no cover -- soll nie passieren
        raise AssertionError("das Sprachmodell darf hier nicht bemueht werden")

    monkeypatch.setattr(s_script, "shorten", nicht_aufrufen)

    with pytest.raises(TooLongError) as exc:
        s_voice.run(skript, projekt, style)

    assert "Aufnahme" in (exc.value.hint or ""), "der Hinweis muss aufs Neueinsprechen zeigen"
    assert "Segment" in (exc.value.hint or ""), "welches Segment, sonst raet man"


def _mit_stille(pfad, vorne=1.2, mitte=1.5, hinten=0.8, rate=22050):
    """Eine Aufnahme mit Stille an beiden Raendern -- wie ein echter Mitschnitt."""
    from goodnews_shorts.ffmpeg_utils import run

    pfad.parent.mkdir(parents=True, exist_ok=True)
    teile = []
    for n, (art, dauer) in enumerate(
        (("still", vorne), ("ton", mitte), ("still", hinten))
    ):
        teil = pfad.parent / f"_teil{n}.wav"
        quelle = (
            f"anullsrc=r={rate}:cl=mono"
            if art == "still"
            else f"sine=frequency=300:sample_rate={rate}"
        )
        run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", quelle,
             "-t", str(dauer), "-ac", "1", str(teil)], what="ffmpeg")
        teile.append(teil)
    run(["ffmpeg", "-y", "-v", "error",
         *sum((["-i", str(t)] for t in teile), []),
         "-filter_complex", "[0][1][2]concat=n=3:v=0:a=1", str(pfad)], what="ffmpeg")
    return pfad


def test_gemessene_werte_lassen_sich_auch_eintragen(tmp_path):
    """Die Messung muss auf die Schrittweite der Formularfelder passen.

    Gemeldeter Fehler: 'Stille automatisch messen' trug 1.154 ein, das Feld
    hatte step="0.05" -- der Browser wies den Wert ab, und das Formular liess
    sich nicht mehr abschicken. Kein Fehler war zu sehen, es passierte nur
    nichts.
    """
    from goodnews_shorts.tts.aufnahmen import SCHRITT_S, stille_am_rand

    datei = _mit_stille(tmp_path / "rede.wav", vorne=1.2, mitte=1.5, hinten=0.8)
    for wert in stille_am_rand(datei):
        schritte = wert / SCHRITT_S
        assert abs(schritte - round(schritte)) < 1e-6, f"{wert} liegt nicht auf dem Raster"


def test_nichts_von_der_stimme_wird_abgeschnitten(tmp_path):
    """Der harte Test: Nach dem Zuschnitt muss der Ton vollstaendig da sein.

    Gemessen statt zugesichert -- die Restlaenge wird gegen die tatsaechliche
    Tondauer gehalten. Faellt auch nur ein Bruchteil des Tons weg, schlaegt
    das hier zu.
    """
    from goodnews_shorts.ffmpeg_utils import probe_duration
    from goodnews_shorts.tts.aufnahmen import stille_am_rand

    ton_s = 1.5
    for vorne_s, hinten_s in ((1.2, 0.8), (0.3, 0.3), (2.0, 0.0), (0.0, 1.4)):
        datei = _mit_stille(
            tmp_path / f"r_{vorne_s}_{hinten_s}.wav",
            vorne=vorne_s, mitte=ton_s, hinten=hinten_s,
        )
        gesamt = probe_duration(datei)
        vorne, hinten = stille_am_rand(datei)
        rest = gesamt - vorne - hinten

        assert rest >= ton_s, (
            f"Zuschnitt {vorne:.2f}/{hinten:.2f} laesst {rest:.2f}s uebrig, "
            f"der Ton ist aber {ton_s}s lang -- da faellt Stimme weg"
        )


def test_stille_an_den_raendern_wird_gemessen(tmp_path):
    """Der Rand zaehlt, die Pause mitten im Satz nicht.

    ffmpeg meldet auch am Dateiende ein silence_end -- die Randstille ist also
    nicht daran zu erkennen, dass das Ende fehlt, sondern daran, dass es mit
    der Dateilaenge zusammenfaellt. Genau daran ist die erste Fassung
    gescheitert und hat hinten 0,00 s gemeldet.
    """
    from goodnews_shorts.tts.aufnahmen import LUFT_S, stille_am_rand

    datei = _mit_stille(tmp_path / "rede.wav", vorne=1.2, mitte=1.5, hinten=0.8)
    vorne, hinten = stille_am_rand(datei)

    assert abs(vorne - (1.2 - LUFT_S)) < 0.15, f"vorne {vorne}"
    assert abs(hinten - (0.8 - LUFT_S)) < 0.15, f"hinten {hinten}"


def test_durchgehend_stille_aufnahme_schlaegt_nichts_vor(tmp_path):
    """Das ist ein Aufnahmefehler, kein Zuschnittfall -- und ein Vorschlag,
    der alles wegschneidet, waere schlimmer als keiner."""
    from goodnews_shorts.ffmpeg_utils import run
    from goodnews_shorts.tts.aufnahmen import stille_am_rand

    leer = tmp_path / "leer.wav"
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "anullsrc=r=22050:cl=mono", "-t", "2", "-ac", "1", str(leer)], what="ffmpeg")

    assert stille_am_rand(leer) == (0.0, 0.0)


def test_zuschnitt_wirkt_beim_uebernehmen(style, tmp_path):
    """Die Quelldatei bleibt, das Ergebnis ist kuerzer."""
    from goodnews_shorts.ffmpeg_utils import probe_duration
    from goodnews_shorts.tts.aufnahmen import zuschnitt_schreiben

    projekt = tmp_path / "2026-01-01-schnitt"
    quelle = _mit_stille(projekt / "aufnahmen" / "segment_01.wav", 1.0, 2.0, 1.0)
    vorher = probe_duration(quelle)

    zuschnitt_schreiben(projekt / "aufnahmen", {1: (1.0, 1.0)})
    style.voice.engine = "aufnahmen"
    ziel = get_engine(style).synthesize("egal", projekt / "audio" / "segment_01.wav")

    assert abs(probe_duration(ziel) - 2.0) < 0.15, "zwei Sekunden sollten uebrig sein"
    assert abs(probe_duration(quelle) - vorher) < 0.01, "die Aufnahme selbst bleibt"


def test_zuschnitt_der_alles_wegnimmt_wird_abgelehnt(style, tmp_path):
    from goodnews_shorts.tts.aufnahmen import zuschnitt_schreiben

    projekt = tmp_path / "2026-01-01-zuviel"
    _ton(projekt / "aufnahmen" / "segment_01.wav", sekunden=2.0)
    zuschnitt_schreiben(projekt / "aufnahmen", {1: (1.5, 1.5)})

    style.voice.engine = "aufnahmen"
    with pytest.raises(VoiceError) as exc:
        get_engine(style).synthesize("egal", projekt / "audio" / "segment_01.wav")
    assert "nichts uebrig" in exc.value.message


def test_nullwerte_landen_nicht_in_der_datei(tmp_path):
    """'kein Zuschnitt' soll am Fehlen erkennbar sein, nicht an Nullen."""
    from goodnews_shorts.tts.aufnahmen import zuschnitt_lesen, zuschnitt_schreiben

    zuschnitt_schreiben(tmp_path, {1: (0.0, 0.0), 2: (0.4, 0.0)})
    gelesen = zuschnitt_lesen(tmp_path)

    assert 1 not in gelesen
    assert gelesen[2] == (0.4, 0.0)


def _rauschen(pfad, *, vorne=0.9, mitte=1.5, hinten=0.6, grundrauschen_db=-45, rate=22050):
    """Eine Aufnahme mit *echtem* Grundrauschen statt digitaler Stille.

    Genau daran ist die feste Schwelle gescheitert: Ein Mikrofon nimmt immer
    Raumton auf, und der lag ueber -50 dB. Die Messung fand dann gar nichts
    und trug ueberall Nullen ein.
    """
    from goodnews_shorts.ffmpeg_utils import run

    pfad.parent.mkdir(parents=True, exist_ok=True)
    # Der Pegel wird ueber das volume-Filter gesetzt, nicht ueber amplitude:
    # anoisesrc liefert damit nicht den Pegel, den man erwartet -- gemessen kam
    # bei amplitude=0.0056 ein Rauschen von -18 dB heraus statt -45. Die Dauer
    # gehoert an die Quelle, nicht ans Filter dahinter.
    def rauschteil(dauer):
        return (
            f"anoisesrc=r={rate}:amplitude=1:duration={dauer},"
            f"volume={grundrauschen_db}dB"
        )

    run(["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i", rauschteil(vorne),
         "-f", "lavfi", "-i", f"sine=frequency=300:sample_rate={rate}:duration={mitte}",
         "-f", "lavfi", "-i", rauschteil(hinten),
         "-filter_complex", "[0][1][2]concat=n=3:v=0:a=1",
         "-ac", "1", "-ar", str(rate), str(pfad)], what="ffmpeg")
    return pfad


def test_grundrauschen_verhindert_die_messung_nicht(tmp_path):
    """Echte Aufnahmen haben Raumton. Eine feste Schwelle uebersieht die Raender."""
    from goodnews_shorts.tts.aufnahmen import stille_am_rand

    datei = _rauschen(tmp_path / "raum.wav", vorne=0.9, mitte=1.5, hinten=0.6)
    vorne, hinten = stille_am_rand(datei)

    assert vorne > 0.3, f"vorne nichts gefunden ({vorne})"
    assert hinten > 0.1, f"hinten nichts gefunden ({hinten})"


def test_auch_mit_rauschen_faellt_keine_stimme_weg(tmp_path):
    from goodnews_shorts.ffmpeg_utils import probe_duration
    from goodnews_shorts.tts.aufnahmen import stille_am_rand

    ton_s = 1.5
    for pegel in (-60, -50, -45, -40):
        datei = _rauschen(tmp_path / f"r{pegel}.wav", mitte=ton_s, grundrauschen_db=pegel)
        vorne, hinten = stille_am_rand(datei)
        rest = probe_duration(datei) - vorne - hinten
        assert rest >= ton_s, f"bei {pegel} dB Rauschen faellt Stimme weg ({rest:.2f}s)"


def test_schwelle_haengt_am_pegel_der_aufnahme(tmp_path):
    """Eine leise Aufnahme bekommt eine tiefere Grenze als eine laute."""
    from goodnews_shorts.tts.aufnahmen import SCHWELLE_MAX_DB, SCHWELLE_MIN_DB, stillegrenze_db

    laut = _rauschen(tmp_path / "laut.wav", grundrauschen_db=-45)
    grenze = stillegrenze_db(laut)

    assert SCHWELLE_MIN_DB <= grenze <= SCHWELLE_MAX_DB


def test_leise_und_laute_aufnahme_kommen_gleich_laut_heraus(style, tmp_path):
    """Rueckblick KW 44: Platz-Ansagen und uebernommene Segmente lagen 20 dB auseinander."""
    projekt = tmp_path / "2026-01-01-test"
    _ton(projekt / "aufnahmen" / "segment_01.wav", sekunden=2.0, pegel=0.05)
    _ton(projekt / "aufnahmen" / "segment_02.wav", sekunden=2.0, pegel=4.0)

    style.voice.engine = "aufnahmen"
    style.audio.aufnahmen_lufs = -23.0
    engine = get_engine(style)
    leise = engine.synthesize("egal", projekt / "audio" / "segment_01.wav")
    laut = engine.synthesize("egal", projekt / "audio" / "segment_02.wav")

    a = float(measure_loudness(leise)["input_i"])
    b = float(measure_loudness(laut)["input_i"])
    assert abs(a - b) < 1.0, f"{a} gegen {b} LUFS"
    assert abs(a + 23.0) < 1.0


def test_angleichen_hebt_die_spitze_nicht_ueber_die_grenze(style, tmp_path):
    """Lieber leiser als uebersteuert: Ein Sinus hat kaum Abstand zwischen Spitze und Lautheit."""
    projekt = tmp_path / "2026-01-01-test"
    _ton(projekt / "aufnahmen" / "segment_01.wav", sekunden=2.0, pegel=0.05)

    style.voice.engine = "aufnahmen"
    style.audio.aufnahmen_lufs = 0.0
    ziel = get_engine(style).synthesize("egal", projekt / "audio" / "segment_01.wav")
    assert float(measure_loudness(ziel)["input_tp"]) <= -0.5


def test_angleichen_laesst_sich_abschalten(style, tmp_path):
    projekt = tmp_path / "2026-01-01-test"
    _ton(projekt / "aufnahmen" / "segment_01.wav", sekunden=2.0, pegel=0.05)

    style.voice.engine = "aufnahmen"
    style.audio.aufnahmen_lufs = None
    ziel = get_engine(style).synthesize("egal", projekt / "audio" / "segment_01.wav")
    assert float(measure_loudness(ziel)["input_i"]) < -35.0
