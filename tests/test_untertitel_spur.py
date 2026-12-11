"""Untertitel als eine Spur statt als 66 Ebenen.

Vorher war jede Einblendung eine eigene ffmpeg-Eingabe ueber die volle
Videolaenge. Gemessen an einem echten Projekt (30 s, 66 Ebenen bei wortweiser
Hervorhebung): 1,8 Bilder je Sekunde und 3,8 GB Speicher. Auf 16 GB treibt das
den Rechner in den Swap, und dann fiel die Leistung innerhalb weniger Laeufe
auf 0,58 Bilder je Sekunde -- ein Lauf riss das Zeitlimit von 1800 s.

Mit einer Spur: 31,8 Bilder je Sekunde und 1,6 GB.
"""

from __future__ import annotations

import pytest

from goodnews_shorts.stages.render import untertitel_spur
from goodnews_shorts.subtitles import Cue


def _cue(start: float, ende: float, text: str = "Wort") -> Cue:
    return Cue(start_s=start, end_s=ende, lines=[text], segment_index=1)


def _tafeln(tmp_path, anzahl: int):
    from PIL import Image

    pfade = []
    for n in range(anzahl):
        p = tmp_path / f"cue_{n:03d}.png"
        Image.new("RGBA", (60, 100), (255, 0, 0, 255)).save(p)
        pfade.append(p)
    return pfade


def _liste(pfad):
    """Die Abspielliste als Folge von (Dateiname, Dauer)."""
    eintraege, datei = [], None
    for zeile in pfad.read_text(encoding="utf-8").splitlines():
        if zeile.startswith("file "):
            datei = zeile.split("/")[-1].rstrip("'")
        elif zeile.startswith("duration "):
            eintraege.append((datei, float(zeile.split()[1])))
    return eintraege


def test_luecken_werden_durchsichtig_gefuellt(tmp_path):
    cues = [_cue(0.5, 1.0), _cue(2.0, 2.5)]
    pfade = _tafeln(tmp_path, 2)

    liste = untertitel_spur(cues, pfade, tmp_path, total_s=3.0, fps=30)

    assert liste is not None
    eintraege = _liste(liste)
    assert [d for d, _ in eintraege] == [
        "untertitel_leer.png", "cue_000.png",
        "untertitel_leer.png", "cue_001.png",
        "untertitel_leer.png",
    ]
    assert sum(dauer for _, dauer in eintraege) == pytest.approx(3.0, abs=0.02)


def test_zeiten_liegen_auf_dem_bildraster(tmp_path):
    """Sonst sitzt die Wort-Hervorhebung um ein Bild daneben -- gemessen an
    vier von 60 verglichenen Bildern, alle an einem Wortwechsel."""
    cues = [_cue(0.017, 0.317), _cue(0.317, 0.62)]
    liste = untertitel_spur(cues, _tafeln(tmp_path, 2), tmp_path, total_s=1.0, fps=30)

    for _, dauer in _liste(liste):
        bilder = dauer * 30
        assert bilder == pytest.approx(round(bilder), abs=1e-3), "krumme Dauer"


def test_letzter_eintrag_wird_wiederholt(tmp_path):
    """Der concat-Demuxer schneidet den letzten Eintrag sonst auf ein Bild."""
    liste = untertitel_spur([_cue(0.0, 1.0)], _tafeln(tmp_path, 1), tmp_path, 1.0, 30)
    zeilen = liste.read_text(encoding="utf-8").strip().splitlines()
    assert zeilen[-1].startswith("file "), "die Liste endet mit einer Datei ohne Dauer"


def test_ueberlappung_faellt_auf_den_alten_weg_zurueck(tmp_path):
    """Zwei gleichzeitige Einblendungen kann eine Spur nicht zeigen."""
    cues = [_cue(0.0, 1.0), _cue(0.5, 1.5)]
    assert untertitel_spur(cues, _tafeln(tmp_path, 2), tmp_path, 2.0, 30) is None


def test_ohne_einblendungen_keine_spur(tmp_path):
    assert untertitel_spur([], [], tmp_path, 5.0, 30) is None
