"""Die Vorabpruefung vor Stufe 5.

Ausgeloest durch einen echten Fall: ComfyUI "reagierte nicht", tatsaechlich
stand der Swap bei 15,2 von 16 GB. Ein Bild brauchte 440 statt 280 Sekunden,
der naechste Lauf lief in den Zeitueberlauf -- und die Meldung zeigte auf
ComfyUI statt auf den Speicher.
"""

from __future__ import annotations

from goodnews_shorts import speicher


def test_lage_liefert_zahlen_oder_ehrlich_nichts():
    """Auf macOS Zahlen, anderswo None -- aber nie erfundene Werte."""
    jetzt = speicher.lage()
    if jetzt is None:
        return
    assert jetzt.swap_gesamt_gb >= 0
    assert jetzt.swap_frei_gb >= 0
    assert abs((jetzt.swap_benutzt_gb + jetzt.swap_frei_gb) - jetzt.swap_gesamt_gb) < 0.6


def test_knapp_haengt_an_der_schwelle():
    eng = speicher.Speicherlage(swap_frei_gb=0.5, swap_benutzt_gb=15.5, swap_gesamt_gb=16.0)
    luft = speicher.Speicherlage(swap_frei_gb=9.0, swap_benutzt_gb=7.0, swap_gesamt_gb=16.0)

    assert eng.knapp
    assert not luft.knapp


def test_der_satz_nennt_alle_drei_zahlen():
    """Die Meldung muss ohne Nachfragen verstaendlich sein."""
    satz = speicher.Speicherlage(
        swap_frei_gb=0.5, swap_benutzt_gb=15.5, swap_gesamt_gb=16.0
    ).als_satz()

    assert "15.5" in satz and "16.0" in satz and "0.5" in satz


def test_warnung_stuerzt_ohne_messwerte_nicht_ab(monkeypatch):
    """Auf einem System ohne sysctl darf die Vorabpruefung nichts kaputtmachen."""
    monkeypatch.setattr(speicher, "lage", lambda: None)
    assert speicher.warne_wenn_knapp() is None
