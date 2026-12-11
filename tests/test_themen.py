"""Hinweis auf ein schon behandeltes Thema."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from goodnews_shorts.config import WiederholungCfg
from goodnews_shorts.project import Project
from goodnews_shorts.themen import schon_dran, stichwoerter
from goodnews_shorts.web.app import erstelle_app


def _projekt(ausgabe, slug, titel, artikel="", live_seit=None):
    p = Project.create(ausgabe, slug=slug, url="https://example.org/x")
    p.script_file.write_text(json.dumps({"title": titel}), encoding="utf-8")
    if artikel:
        p.article_file.write_text(json.dumps({"title": artikel}), encoding="utf-8")
    if live_seit is not None:
        zustand = p.read_state()
        zustand.setze_veroeffentlicht("youtube", True)
        zustand.veroeffentlicht["youtube"].seit = live_seit
        p.write_state(zustand)
    return p


def test_stichwoerter_treffen_sich_ueber_zusammensetzungen():
    a = stichwoerter("Abholzung im Amazonas sinkt auf Rekordtief")
    b = stichwoerter("Amazonas-Abholzung auf historischem Tiefstand")
    assert {"abholz", "amazon"} <= a & b


def test_fuellwoerter_machen_kein_gemeinsames_thema():
    a = stichwoerter("Deutlich weniger Tote durch Herzinfarkt")
    b = stichwoerter("Deutlich weniger Kinder ohne Schule weltweit")
    assert not a & b


def test_wiederholtes_thema_wird_gefunden(tmp_path):
    jetzt = datetime(2026, 11, 5, 12)
    alt = _projekt(tmp_path, "amazonas-alt", "Amazonas-Abholzung auf historischem Tiefstand",
                   live_seit=jetzt - timedelta(days=11))
    _projekt(tmp_path, "koala", "Weltweit erster Koala-Nationalpark entsteht",
             live_seit=jetzt - timedelta(days=5))
    neu = _projekt(tmp_path, "amazonas-neu", "Abholzung im Amazonas sinkt auf Rekordtief")

    treffer = schon_dran(neu, tmp_path, WiederholungCfg(), jetzt=jetzt)

    assert [t.name for t in treffer] == [alt.path.name]
    assert treffer[0].veroeffentlicht
    assert treffer[0].gemeinsam == ["abholz", "amazon"]


def test_artikeltitel_zaehlt_mit(tmp_path):
    jetzt = datetime(2026, 11, 5)
    _projekt(tmp_path, "nerz-a", "Dänemark stoppt Nerzzucht", live_seit=jetzt)
    neu = _projekt(tmp_path, "nerz-b", "Nur noch sieben Farmen",
                   artikel="Dänemark: Nerzzucht vor dem Aus")
    assert len(schon_dran(neu, tmp_path, WiederholungCfg(), jetzt=jetzt)) == 1


def test_alte_themen_und_abgeschalteter_hinweis(tmp_path):
    jetzt = datetime(2026, 11, 5)
    _projekt(tmp_path, "alt", "Amazonas-Abholzung auf Tiefstand",
             live_seit=jetzt - timedelta(days=60))
    neu = _projekt(tmp_path, "neu", "Abholzung im Amazonas sinkt")
    assert schon_dran(neu, tmp_path, WiederholungCfg(tage=30), jetzt=jetzt) == []
    assert schon_dran(neu, tmp_path, WiederholungCfg(tage=0), jetzt=jetzt) == []
    assert len(schon_dran(neu, tmp_path, WiederholungCfg(tage=90), jetzt=jetzt)) == 1


def test_rueckblicke_zaehlen_nicht(tmp_path):
    jetzt = datetime.now()
    rb = _projekt(tmp_path, "rueckblick", "Amazonas-Abholzung und Koalas", live_seit=jetzt)
    zustand = rb.read_state()
    zustand.notes["rueckblick"] = {}
    rb.write_state(zustand)
    neu = _projekt(tmp_path, "neu", "Abholzung im Amazonas sinkt")
    assert schon_dran(neu, tmp_path, WiederholungCfg()) == []


def test_projektseite_zeigt_den_hinweis(style, tmp_path):
    object.__setattr__(style, "root", tmp_path)
    ausgabe = tmp_path / "output"
    ausgabe.mkdir()
    _projekt(ausgabe, "amazonas-alt", "Amazonas-Abholzung auf Tiefstand",
             live_seit=datetime.now() - timedelta(days=3))
    neu = _projekt(ausgabe, "amazonas-neu", "Abholzung im Amazonas sinkt")
    client = TestClient(erstelle_app(style), follow_redirects=False)

    seite = client.get(f"/projekt/{neu.path.name}").text

    assert "Das Thema war schon dran" in seite
    assert "Amazonas-Abholzung auf Tiefstand" in seite
