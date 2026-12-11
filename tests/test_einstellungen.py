"""Umstellen aus der Oberflaeche, ohne style.yaml zu beschaedigen.

In style.yaml stehen die Begruendungen: warum GGUF, warum dieser Stil-Suffix,
warum das Wortbudget bei 70 gedeckelt ist. Ein Schreibvorgang, der diese
Kommentare frisst, waere schlimmer als gar keine Umschaltung -- deshalb pruefen
diese Tests vor allem, was *nicht* passiert.
"""

from __future__ import annotations

import pytest

from goodnews_shorts import einstellungen
from goodnews_shorts.config import Style
from goodnews_shorts.errors import ConfigError

# Bewusst eine eigene Datei statt einer Kopie der echten style.yaml: Die wird
# im Betrieb umgestellt -- auch waehrend die Tests laufen, wenn nebenher die
# Oberflaeche offen ist. Ein Test, der vom aktuellen Inhalt der Konfiguration
# abhaengt, faellt dann scheinbar grundlos um. Die Struktur ist nachgebildet,
# samt gleichnamiger Schluessel in mehreren Abschnitten.
VORLAGE = """\
# Der Kanalcharakter. Kein Stilmerkmal gehoert in den Code.

channel:
  name: "Gute Nachrichten"

voice:
  # Die Weiche zwischen synthetischer und eigener Stimme.
  #   klon       Qwen3-TTS ist Apache 2.0
  engine: klon
  model: Anna
  speed: 1.0

visual:
  # Nur FLUX.2 Klein *4B* ist Apache 2.0.
  model: flux2-klein-4b-gguf-q4
  base_seed: 20260729

llm:
  model: claude-opus-5
"""


@pytest.fixture
def datei(tmp_path):
    ziel = tmp_path / "style.yaml"
    ziel.write_text(VORLAGE, encoding="utf-8")
    return ziel


def test_stimme_umstellen_laesst_kommentare_stehen(datei):
    einstellungen.setze(datei, "voice", "engine", "aufnahmen")

    nachher = datei.read_text(encoding="utf-8")
    assert Style.load(datei).voice.engine == "aufnahmen"
    assert "# Die Weiche zwischen" in nachher, "die Begruendung darf nicht verschwinden"
    assert "Qwen3-TTS ist Apache 2.0" in nachher
    assert "Kein Stilmerkmal gehoert in den Code" in nachher, "auch die Kopfzeile bleibt"


def test_die_echte_style_yaml_ueberlebt_den_umlauf(tmp_path):
    """Gegenprobe an der echten Datei -- die traegt die meisten Kommentare."""
    from pathlib import Path

    echt = Path("style.yaml").read_text(encoding="utf-8")
    ziel = tmp_path / "style.yaml"
    ziel.write_text(echt, encoding="utf-8")
    kommentare_vorher = sum(1 for z in echt.splitlines() if z.strip().startswith("#"))

    einstellungen.setze(ziel, "voice", "engine", "macos_say")
    einstellungen.setze(ziel, "voice", "engine", "klon")

    nachher = ziel.read_text(encoding="utf-8")
    kommentare_nachher = sum(1 for z in nachher.splitlines() if z.strip().startswith("#"))
    assert kommentare_nachher == kommentare_vorher
    # Hin und zurueck muss byteweise dasselbe ergeben, sofern klon der
    # Ausgangswert war -- sonst unterscheidet sich genau diese eine Zeile.
    assert nachher.replace("engine: klon", "") == echt.replace(
        f"engine: {Style.load(Path('style.yaml')).voice.engine}", ""
    )


def test_nur_die_eine_zeile_aendert_sich(datei):
    vorher = datei.read_text(encoding="utf-8").splitlines()
    einstellungen.setze(datei, "voice", "engine", "macos_say")
    nachher = datei.read_text(encoding="utf-8").splitlines()

    assert len(vorher) == len(nachher), "keine Zeile darf dazukommen oder wegfallen"
    unterschiede = [i for i, (a, b) in enumerate(zip(vorher, nachher, strict=True)) if a != b]
    assert len(unterschiede) == 1, f"geaendert wurden Zeilen {unterschiede}"


def test_gleichnamiger_schluessel_in_anderem_abschnitt_bleibt_unberuehrt(datei):
    """'model' gibt es unter voice, visual und llm -- getroffen wird nur eines.

    Die Oberflaeche setzt voice.model nicht mehr, seit Piper weg ist; die
    Pruefung bleibt, weil _ersetze fuer jeden kuenftigen Schluessel gilt.
    """
    vorher = Style.load(datei)
    neu = einstellungen._ersetze(datei.read_text(encoding="utf-8"), "voice", "model", "Petra")
    datei.write_text(neu, encoding="utf-8")
    nachher = Style.load(datei)

    assert nachher.voice.model == "Petra"
    assert nachher.visual.model == vorher.visual.model
    assert nachher.llm.model == vorher.llm.model


def test_unerlaubter_wert_wird_abgelehnt(datei):
    with pytest.raises(ConfigError) as exc:
        einstellungen.setze(datei, "voice", "engine", "irgendwas; rm -rf /")
    assert "Erlaubt" in (exc.value.hint or ""), "die Meldung muss die Auswahl nennen"
    assert Style.load(datei).voice.engine == "klon", "die Datei bleibt unveraendert"


def test_unerlaubter_schluessel_wird_abgelehnt(datei):
    """Freitext aus einem Formular darf nicht ueberall hin."""
    with pytest.raises(ConfigError):
        einstellungen.setze(datei, "visual", "style_suffix", "irgendwas")


def test_piper_ist_nicht_mehr_waehlbar(datei):
    """Entfernt am 23.11.2026 -- piper-tts steht unter GPL-3.0."""
    with pytest.raises(ConfigError):
        einstellungen.setze(datei, "voice", "engine", "piper")
