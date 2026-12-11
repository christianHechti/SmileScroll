"""Der Stimmklon -- ohne das echte Modell.

Gerechnet wird in einem fremden Python (werkzeuge/stimmklon.py). Hier steht
ein Ersatzskript an seiner Stelle, das dasselbe Zeilenprotokoll spricht und
einen Sinuston schreibt. Geprueft wird, was das Projekt selbst tut: Prozess
einmal starten, je Segment eine Datei, Fehler lesbar melden, Speicher
freigeben.
"""

from __future__ import annotations

import json
import sys
import textwrap

import pytest

from goodnews_shorts.calibrate import gespeichertes_tempo
from goodnews_shorts.errors import VoiceError
from goodnews_shorts.ffmpeg_utils import probe_duration
from goodnews_shorts.tts import get_engine, normiere, schliessen, stimm_kennung
from goodnews_shorts.tts import klon as klon_modul
from goodnews_shorts.tts.klon import KlonEngine


def _ersatz(tmp_path, monkeypatch, rumpf: str):
    skript = tmp_path / "ersatz_klon.py"
    skript.write_text(textwrap.dedent(rumpf), encoding="utf-8")
    monkeypatch.setattr(klon_modul, "KLON_SKRIPT", skript)
    return skript


GUT = '''
import json, math, os, struct, sys, wave
modell, referenz, text, sprache, seed = sys.argv[1:6]
if os.environ.get("KLON_ZAEHLER"):
    with open(os.environ["KLON_ZAEHLER"], "a") as f:
        f.write("start\\n")
print("Ladebalken", file=sys.stderr)
print(json.dumps({"bereit": True, "sprachen": ["auto", "german"]}), flush=True)
for zeile in sys.stdin:
    auftrag = json.loads(zeile)
    if auftrag["text"].startswith("KAPUTT"):
        print(json.dumps({"ok": False, "fehler": "RuntimeError: Unsinn"}), flush=True)
        continue
    rate = 24000
    n = int(rate * 0.1 * len(auftrag["text"].split()))
    with wave.open(auftrag["ziel"], "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 10))) for i in range(n)))
    print(json.dumps({"ok": True, "dauer_s": n / rate}), flush=True)
'''


@pytest.fixture
def klon_style(style, tmp_path):
    referenz = tmp_path / "referenz.wav"
    referenz.write_bytes(b"RIFF")
    style.voice.engine = "klon"
    style.voice.klon_python = sys.executable
    style.voice.klon_referenz = str(referenz)
    style.voice.klon_referenz_text = "Wanderer melden Sichtungen von der Ostsee bis Sachsen."
    style.voice.klon_sprache = "german"
    # Die echte Pointen-Referenz liegt nur auf Christians Rechner (gitignored);
    # Tests, die sie brauchen, setzen eine eigene.
    style.voice.klon_pointe_referenz = ""
    return style


def test_weiche_kennt_den_klon(klon_style):
    assert normiere("klon") == "klon"
    assert normiere("Stimmklon") == "klon"
    assert isinstance(get_engine(klon_style), KlonEngine)


def test_klon_spricht_alle_segmente_mit_einem_prozess(klon_style, tmp_path, monkeypatch):
    """Das Modell laedt einmal -- nicht je Segment noch einmal 5 s und 8 GB."""
    _ersatz(tmp_path, monkeypatch, GUT)
    zaehler = tmp_path / "starts.txt"
    monkeypatch.setenv("KLON_ZAEHLER", str(zaehler))

    engine = get_engine(klon_style)
    try:
        a = engine.synthesize("Elche kehren zurück.", tmp_path / "audio" / "segment_01.wav")
        b = engine.synthesize(
            "Wälder bieten neuen Lebensraum.", tmp_path / "audio" / "segment_02.wav"
        )
    finally:
        schliessen(engine)

    assert probe_duration(a) == pytest.approx(0.3, abs=0.01)
    assert probe_duration(b) == pytest.approx(0.4, abs=0.01)
    assert zaehler.read_text().count("start") == 1


def test_schliessen_beendet_den_prozess(klon_style, tmp_path, monkeypatch):
    _ersatz(tmp_path, monkeypatch, GUT)
    engine = get_engine(klon_style)
    engine.synthesize("Ein Satz.", tmp_path / "s.wav")
    prozess = engine._prozess
    assert prozess is not None and prozess.poll() is None

    schliessen(engine)

    assert prozess.poll() is not None, "Der Rechenprozess haelt sonst 8 GB fest"
    assert engine._prozess is None


def test_fehler_des_modells_wird_lesbar(klon_style, tmp_path, monkeypatch):
    _ersatz(tmp_path, monkeypatch, GUT)
    engine = get_engine(klon_style)
    try:
        with pytest.raises(VoiceError, match="Unsinn"):
            engine.synthesize("KAPUTT hier", tmp_path / "s.wav")
        # Ein gescheiterter Satz kippt nicht den Prozess fuer den naechsten.
        assert engine.synthesize("Weiter geht es.", tmp_path / "t.wav").exists()
    finally:
        schliessen(engine)


def test_absturz_beim_laden_zeigt_stderr(klon_style, tmp_path, monkeypatch):
    _ersatz(tmp_path, monkeypatch, '''
        import sys
        print("ModuleNotFoundError: No module named 'mlx_audio'", file=sys.stderr)
        sys.exit(1)
    ''')
    engine = get_engine(klon_style)
    with pytest.raises(VoiceError) as fehler:
        engine.synthesize("Ein Satz.", tmp_path / "s.wav")
    assert "mlx_audio" in (fehler.value.hint or "")


def test_unbekannte_sprache_bricht_ab(klon_style, tmp_path, monkeypatch):
    _ersatz(tmp_path, monkeypatch, GUT)
    klon_style.voice.klon_sprache = "klingonisch"
    engine = get_engine(klon_style)
    with pytest.raises(VoiceError, match="klingonisch"):
        engine.synthesize("Ein Satz.", tmp_path / "s.wav")


def test_fehlender_interpreter_sagt_wie_einrichten(klon_style, tmp_path):
    klon_style.voice.klon_python = str(tmp_path / "gibt-es-nicht" / "python")
    with pytest.raises(VoiceError) as fehler:
        get_engine(klon_style)
    assert "mlx-audio" in fehler.value.hint


def test_fehlende_referenz_bricht_frueh_ab(klon_style, tmp_path):
    klon_style.voice.klon_referenz = str(tmp_path / "fehlt.wav")
    with pytest.raises(VoiceError, match="Referenzaufnahme"):
        get_engine(klon_style)


def test_leerer_referenztext_bricht_frueh_ab(klon_style):
    klon_style.voice.klon_referenz_text = "  "
    with pytest.raises(VoiceError, match="klon_referenz_text"):
        get_engine(klon_style)


def test_gemerktes_tempo_haengt_am_klonmodell(klon_style, tmp_path, monkeypatch):
    """Nach einem Stimmwechsel zum Klon ist das alte Tempo wertlos -- und umgekehrt."""
    from goodnews_shorts import calibrate

    cache = tmp_path / ".tempo.json"
    monkeypatch.setattr(calibrate, "_cache_pfad", lambda style: cache)
    assert stimm_kennung(klon_style) == klon_style.voice.klon_modell

    cache.write_text(json.dumps({
        "engine": "macos_say/Anna", "speed": 1.0, "words_per_second": 2.5,
    }), encoding="utf-8")
    assert gespeichertes_tempo(klon_style) is None

    cache.write_text(json.dumps({
        "engine": f"klon/{klon_style.voice.klon_modell}", "speed": 1.0, "words_per_second": 2.1,
    }), encoding="utf-8")
    assert gespeichertes_tempo(klon_style) == pytest.approx(2.1)


def test_temperatur_geht_an_das_modell(klon_style, tmp_path, monkeypatch):
    """Leer heisst Modellwert; gesetzt kommt sie als sechstes Argument an."""
    protokoll = tmp_path / "argv.txt"
    _ersatz(tmp_path, monkeypatch, GUT.replace(
        "print(\"Ladebalken\"",
        f"open({str(protokoll)!r}, 'a').write(repr(sys.argv[6:]) + '\\n')\nprint(\"Ladebalken\"",
    ))
    for temperatur in (None, 1.1):
        klon_style.voice.klon_temperatur = temperatur
        engine = get_engine(klon_style)
        try:
            engine.synthesize("Elche kehren zurück.", tmp_path / "a.wav")
        finally:
            schliessen(engine)
    assert protokoll.read_text().splitlines() == ["['']", "['1.1']"]


def test_pointe_spricht_nach_eigener_referenz(klon_style, tmp_path, monkeypatch):
    """Nur der Auftrag fuer die Pointe bringt die zweite Referenz mit."""
    from goodnews_shorts.project import Project
    from goodnews_shorts.stages import voice

    from .conftest import make_script

    auftraege = tmp_path / "auftraege.txt"
    _ersatz(tmp_path, monkeypatch, GUT.replace(
        "    auftrag = json.loads(zeile)\n",
        f"    auftrag = json.loads(zeile)\n    open({str(auftraege)!r}, 'a').write(zeile)\n",
    ))
    pointe_ref = tmp_path / "referenz_pointe.wav"
    pointe_ref.write_bytes(b"RIFF")
    klon_style.voice.klon_pointe_referenz = str(pointe_ref)
    klon_style.voice.klon_pointe_referenz_text = "Der Park sichert die Zukunft der Koalas."
    projekt = Project(tmp_path / "p")
    projekt.ensure_dirs()
    skript = make_script()

    voice.synthesize_segments(skript, projekt, klon_style)

    gesendet = [json.loads(z) for z in auftraege.read_text().splitlines()]
    mit_eigener = [a["text"] for a in gesendet if a.get("referenz") == str(pointe_ref)]
    assert mit_eigener == [skript.segments[-1].text]
    assert all(a.get("referenz_text") in (None, "Der Park sichert die Zukunft der Koalas.")
               for a in gesendet)


def test_fehlende_pointen_referenz_faellt_vor_dem_laden_auf(klon_style, tmp_path):
    klon_style.voice.klon_pointe_referenz = str(tmp_path / "gibt-es-nicht.wav")
    klon_style.voice.klon_pointe_referenz_text = "Text."
    with pytest.raises(VoiceError, match="Pointe fehlt"):
        get_engine(klon_style)
