"""Ersatzschreibungen beim Einlesen durch Umlaute ersetzen."""

from __future__ import annotations

import pytest

from goodnews_shorts import handbetrieb
from goodnews_shorts.umlaute import ergaenzen

from .conftest import make_script


@pytest.mark.parametrize(
    "ascii_form, richtig",
    [
        # Das Amazonas-Skript vom 20.10.2026 -- keine davon stand auf der Liste.
        ("Waldflaeche", "Waldfläche"),
        ("Behoerden", "Behörden"),
        ("zerstoerte", "zerstörte"),
        ("Aerger", "Ärger"),
        ("Uebersicht", "Übersicht"),
        ("Oekostrom", "Ökostrom"),
        ("Duesseldorf", "Düsseldorf"),
    ],
)
def test_ersatz_wird_umlaut(ascii_form, richtig):
    assert ergaenzen(ascii_form)[0] == richtig


@pytest.mark.parametrize(
    "wort",
    ["neue", "Bauern", "Quelle", "Feuer", "Abenteuer", "zuerst", "aktuell", "Israel",
     "Michael", "Bluetooth", "Silhouette", "Influenza", "Puerto", "Aerosol", "Poesie"],
)
def test_echtes_ae_oe_ue_bleibt(wort):
    assert ergaenzen(wort) == (wort, [])


def test_einlesen_ergaenzt_text_aber_nicht_bildbeschreibung_und_slug():
    skript = make_script(title="Die Waldflaeche waechst")
    segmente = [s.model_copy() for s in skript.segments]
    segmente[1] = segmente[1].model_copy(
        update={"text": "Behoerden stoppen Rodungen.", "image_prompt": "aerial view of a forest"}
    )
    skript = skript.model_copy(update={"segments": segmente})

    neu, hinweise = handbetrieb.umlaute_ergaenzen(skript)

    assert neu.title == "Die Waldfläche wächst"
    assert neu.segments[1].text == "Behörden stoppen Rodungen."
    assert neu.segments[1].image_prompt == "aerial view of a forest"
    assert neu.slug == skript.slug
    assert "Behoerden → Behörden" in " ".join(hinweise)
