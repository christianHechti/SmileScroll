"""Wochenrueckblick: fertige Kurzvideos zu einem langen zusammensetzen."""

from __future__ import annotations

from datetime import datetime

import pytest
from PIL import Image

from goodnews_shorts import nachtlauf, rueckblick
from goodnews_shorts.errors import ShortsError
from goodnews_shorts.models import Article, TimedSegment, Timeline
from goodnews_shorts.project import Project
from goodnews_shorts.stages import metadata as s_metadata
from goodnews_shorts.stages import render
from goodnews_shorts.tts.aufnahmen import ORDNER, zuschnitt_lesen, zuschnitt_schreiben
from goodnews_shorts.web.arbeit import aufnahmen_fehlen, bereit_zum_bauen

from .conftest import make_script


@pytest.fixture(autouse=True)
def _eigene_aufnahmen(style, tmp_path):
    style.voice.engine = "aufnahmen"
    # Die gemerkten Platz-Ansagen nicht aus assets/ des Projekts lesen.
    style.rueckblick.platz_aufnahmen = str(tmp_path / "platz")
    style.voice.stille_automatisch = False


def _kurzvideo(ausgabe, tag: str, slug: str, *, fertig: bool = True) -> Project:
    """Ein fertiges Kurzvideo: Skript, Bilder, Aufnahmen, Zuschnitt."""
    p = Project.create(ausgabe, slug=slug, url=f"https://example.org/{slug}",
                       on=datetime.fromisoformat(tag).date())
    skript = make_script(slug=slug, title=f"Titel {slug}", thumbnail_text=f"Satz {slug}",
                         source_url=f"https://example.org/{slug}")
    p.write_script(skript)
    ordner = p.path / ORDNER
    ordner.mkdir()
    for seg in skript.segments:
        Image.new("RGB", (108, 192), (seg.index * 40, 0, 0)).save(p.segment_image(seg.index))
        (ordner / f"segment_{seg.index:02d}.m4a").write_bytes(f"{slug}-{seg.index}".encode())
    zuschnitt_schreiben(ordner, {1: (0.4, 0.2), 5: (0.0, 0.3)})
    zustand = p.read_state()
    zustand.approved = True
    if fertig:
        zustand.mark("render")
    p.write_state(zustand)
    return p


@pytest.fixture
def drei(tmp_path):
    ausgabe = tmp_path / "output"
    return ausgabe, [
        _kurzvideo(ausgabe, "2026-10-10", "geisternetze"),
        _kurzvideo(ausgabe, "2026-10-11", "e-autos"),
        _kurzvideo(ausgabe, "2026-10-13", "mensen"),
    ]


# teile[0] ist Platz 1. Im Video: Einstieg (1), Platz 3 (2), mensen (3-7),
# Platz 2 (8), e-autos (9-13), Platz 1 (14), geisternetze (15-19).

def test_countdown_von_platz_drei_bis_platz_eins(style, drei):
    ausgabe, teile = drei
    p = rueckblick.anlegen(teile, "Drei Dinge, die diese Woche besser wurden.", ausgabe, style)
    skript = p.read_script()

    assert len(skript.segments) == 19
    assert skript.segments[0].text == "Drei Dinge, die diese Woche besser wurden."
    assert [skript.segments[i - 1].text for i in (2, 8, 14)] == [
        "Platz 3.", "Platz 2.", "Platz 1.",
    ]
    assert skript.segments[2].text == make_script().segments[0].text
    # Die Pointe von Platz 1 ist die Pointe des Ganzen.
    assert [s.index for s in skript.segments if s.punchline] == [19]
    # Der Titel nennt die Nachricht, die zuerst laeuft (Platz 3), nicht Platz 1.
    assert skript.title == "Satz mensen – 3 gute Nachrichten der Woche"
    assert skript.thumbnail_text == "3 gute Nachrichten der Woche"
    assert skript.description.startswith("Platz 3: Titel mensen\nPlatz 2: Titel e-autos")


def test_bilder_aufnahmen_und_zuschnitt_werden_umnummeriert(style, drei):
    ausgabe, teile = drei
    p = rueckblick.anlegen(teile, "Drei Dinge.", ausgabe, style)

    ordner = p.path / ORDNER
    assert (ordner / "segment_03.m4a").read_bytes() == b"mensen-1"
    assert (ordner / "segment_09.m4a").read_bytes() == b"e-autos-1"
    assert (ordner / "segment_19.m4a").read_bytes() == b"geisternetze-5"
    assert zuschnitt_lesen(ordner)[9] == (0.4, 0.2)
    assert zuschnitt_lesen(ordner)[13] == (0.0, 0.3)
    assert all(p.segment_image(n).exists() for n in range(1, 20))
    assert p.thumbnail.exists()


def test_ohne_upload_titel_bleibt_der_feste_titel(style, drei):
    ausgabe, teile = drei
    style.rueckblick.upload_titel = ""
    p = rueckblick.anlegen(teile, "Drei Dinge.", ausgabe, style)
    assert p.read_script().title == "3 gute Nachrichten der Woche"


def test_titel_nimmt_den_kurztext_aus_dem_formular(style, drei):
    ausgabe, teile = drei
    kurz = {teile[2].path.name: "Mensen kochen klimafreundlich"}
    p = rueckblick.anlegen(teile, "Drei Dinge.", ausgabe, style, kurz)
    titel = p.read_script().title
    assert titel == "Mensen kochen klimafreundlich – 3 gute Nachrichten der Woche"


def test_einstieg_und_platz_ansagen_fehlen_beim_ersten_mal(style, drei):
    ausgabe, teile = drei
    p = rueckblick.anlegen(teile, "Drei Dinge.", ausgabe, style)

    assert aufnahmen_fehlen(p, p.read_script(), style) == [1, 2, 8, 14]
    for n in (1, 2, 8, 14):
        (p.path / ORDNER / f"segment_{n:02d}.m4a").write_bytes(b"x")
    assert bereit_zum_bauen(p, style), "danach baut sich das Video von selbst"

    zustand = p.read_state()
    assert zustand.notes["max_dauer_s"] == style.rueckblick.max_dauer_s
    kapitel = zustand.notes["rueckblick"]["kapitel"]
    assert [(k["index"], k["platz"], k["satz"]) for k in kapitel] == [
        (2, 3, "Satz mensen"), (8, 2, "Satz e-autos"), (14, 1, "Satz geisternetze"),
    ]


def test_platz_ansagen_werden_gemerkt_und_beim_naechsten_mal_uebernommen(style, drei, tmp_path):
    ausgabe, teile = drei
    erster = rueckblick.anlegen(teile, "Drei Dinge.", ausgabe, style)
    for nummer, inhalt in ((2, b"drei"), (8, b"zwei"), (14, b"eins")):
        datei = erster.path / ORDNER / f"segment_{nummer:02d}.m4a"
        datei.write_bytes(inhalt)
        rueckblick.platzaufnahme_merken(erster, nummer, datei, style)
    # Satz 3 ist keine Ansage, sondern Teil einer Nachricht.
    assert rueckblick.platzaufnahme_merken(erster, 3, datei, style) is None

    zweiter = rueckblick.anlegen(teile[:2], "Zwei Dinge.", ausgabe, style)

    # Zwei Nachrichten: Platz 2 (Satz 2), Platz 1 (Satz 8).
    ordner = zweiter.path / ORDNER
    assert (ordner / "segment_02.m4a").read_bytes() == b"zwei"
    assert (ordner / "segment_08.m4a").read_bytes() == b"eins"
    assert aufnahmen_fehlen(zweiter, zweiter.read_script(), style) == [1]


def test_zu_wenige_kurzvideos_werden_abgelehnt(style, drei):
    ausgabe, teile = drei
    with pytest.raises(ShortsError, match="2 bis 5"):
        rueckblick.anlegen(teile[:1], "Ein Ding.", ausgabe, style)
    with pytest.raises(ShortsError, match="Einstiegssatz"):
        rueckblick.anlegen(teile, "   ", ausgabe, style)


def test_kandidaten_sind_fertige_kurzvideos_ohne_rueckblicke(style, drei):
    ausgabe, teile = drei
    offen = _kurzvideo(ausgabe, "2026-10-14", "offen", fertig=False)
    ohne_ton = _kurzvideo(ausgabe, "2026-10-14", "ohne-ton")
    (ohne_ton.path / ORDNER / "segment_03.m4a").unlink()
    p = rueckblick.anlegen(teile, "Drei Dinge.", ausgabe, style)

    namen = {k.path.name for k in rueckblick.kandidaten(ausgabe, style)}
    assert namen == {t.path.name for t in teile}
    assert offen.path.name not in namen and p.path.name not in namen


def test_nachtlauf_laesst_den_rueckblick_aus(style, drei):
    ausgabe, teile = drei
    p = rueckblick.anlegen(teile, "Drei Dinge.", ausgabe, style)
    assert p.path.name not in {k.path.name for k in nachtlauf.kandidaten(ausgabe)}


def _timeline() -> Timeline:
    segmente, start = [], 0.0
    for i in range(1, 20):
        segmente.append(TimedSegment(index=i, role="turn", text="x", punchline=False,
                                     audio_path="a.wav", audio_duration_s=2.0,
                                     pause_after_s=0.25, start_s=start))
        start += 2.25
    return Timeline(segments=segmente, voiceover_path="v.wav")


def test_tafeln_stehen_auf_den_platzkarten(style, drei):
    ausgabe, teile = drei
    p = rueckblick.anlegen(teile, "Drei Dinge.", ausgabe, style)
    style.rueckblick.kapitel_s = 5.0

    tafeln = rueckblick.tafeln(p, _timeline(), style)

    assert [round(t[0], 2) for t in tafeln] == [2.25, 15.75, 29.25]
    # Hoechstens bis zum Bildwechsel, nicht die gewuenschten 5 s.
    assert all(t[1] == pytest.approx(2.25) for t in tafeln)
    assert [t[2] for t in tafeln] == ["Platz 3", "Platz 2", "Platz 1"]
    assert rueckblick.tafeln(teile[0], _timeline(), style) == []


def test_alte_rueckblicke_behalten_ihre_tafeln(style, drei):
    ausgabe, teile = drei
    p = rueckblick.anlegen(teile, "Drei Dinge.", ausgabe, style)
    zustand = p.read_state()
    zustand.notes["rueckblick"]["kapitel"] = [[2, "Satz alt"], [7, "Satz älter"]]
    p.write_state(zustand)

    tafeln = rueckblick.tafeln(p, _timeline(), style)
    assert [t[2] for t in tafeln] == ["Nr. 1: Satz alt", "Nr. 2: Satz älter"]


def test_tafeln_landen_im_filtergraphen(style, tmp_path, monkeypatch):
    from .test_erstbild import _clips_aus

    style.audio.music_bed = ""
    style.branding.intro_sting = ""
    style.branding.endcard_stimme = ""
    style.branding.logo_intro_s = 0
    projekt = Project(tmp_path / "projekt")
    projekt.ensure_dirs()
    tl = _timeline()
    erfasst: dict = {}
    monkeypatch.setattr(render, "run", lambda args, **_: erfasst.setdefault("args", args))

    render.compose(tl, _clips_aus(tl, style), [], [], projekt, style,
                   out_path=tmp_path / "x.mp4", tafeln=[(13.5, 2.25, "Nr. 2: Satz")])

    args = erfasst["args"]
    graph = args[args.index("-filter_complex") + 1]
    assert "between(t,13.500,15.750)" in graph
    assert "fade=t=in:st=13.500" in graph
    assert (tmp_path / "projekt" / ".work" / "tafel_01.png").exists()


def test_beschreibung_ohne_eigenen_artikel_hat_keine_leere_quelle(style, script):
    artikel = Article(url="", title="3 gute Nachrichten", text="x", fetched_at=datetime.now())
    meta = s_metadata.build(script, artikel, _timeline(), style)
    assert "Quelle:" not in meta.description


def test_oberflaeche_legt_den_rueckblick_an_und_fuehrt_zum_einsprechen(style, tmp_path):
    from fastapi.testclient import TestClient

    from goodnews_shorts.web.app import erstelle_app

    object.__setattr__(style, "root", tmp_path)
    ausgabe = tmp_path / "output"
    teile = [
        _kurzvideo(ausgabe, "2026-10-13", "mensen"),
        _kurzvideo(ausgabe, "2026-10-10", "geisternetze"),
    ]
    client = TestClient(erstelle_app(style), follow_redirects=False)

    seite = client.get("/rueckblick")
    assert seite.status_code == 200
    assert "Titel mensen" in seite.text and "Titel geisternetze" in seite.text

    antwort = client.post(
        "/rueckblick",
        data={f"platz_{teile[0].path.name}": "2", f"platz_{teile[1].path.name}": "1",
              "einleitung": "Zwei Dinge."},
    )
    assert antwort.status_code == 303
    assert antwort.headers["location"].endswith("/aufnehmen")
    name = antwort.headers["location"].split("/")[2]
    kapitel = Project(ausgabe / name).read_state().notes["rueckblick"]["kapitel"]
    # Countdown: Platz 2 zuerst, Platz 1 zuletzt.
    assert [(k["platz"], k["satz"]) for k in kapitel] == [
        (2, "Satz mensen"), (1, "Satz geisternetze"),
    ]

    leer = client.post("/rueckblick", data={"einleitung": "Zwei Dinge."})
    assert "fehler=" in leer.headers["location"]
    doppelt = client.post("/rueckblick", data={
        f"platz_{teile[0].path.name}": "1", f"platz_{teile[1].path.name}": "1",
        "einleitung": "Zwei Dinge."})
    assert "doppelt" in doppelt.headers["location"] or "%20doppelt" in doppelt.headers["location"]
    luecke = client.post("/rueckblick", data={
        f"platz_{teile[0].path.name}": "1", f"platz_{teile[1].path.name}": "3",
        "einleitung": "Zwei Dinge."})
    assert "fehler=" in luecke.headers["location"]


def test_rueckblick_steht_auf_eigener_seite_und_wartend_unter_zu_tun(style, tmp_path):
    """Seit 16.11.2026: Solange er eine Aufnahme braucht, steht er auch auf
    der Startseite -- als eigene Gruppe. Draussen nur auf der Rueckblick-Seite."""
    from fastapi.testclient import TestClient

    from goodnews_shorts.web.app import erstelle_app

    object.__setattr__(style, "root", tmp_path)
    ausgabe = tmp_path / "output"
    teile = [
        _kurzvideo(ausgabe, "2026-10-10", "geisternetze"),
        _kurzvideo(ausgabe, "2026-10-13", "mensen"),
    ]
    p = rueckblick.anlegen(teile, "Zwei Dinge.", ausgabe, style)
    client = TestClient(erstelle_app(style))

    start = client.get("/").text
    assert "Wochenrückblick einsprechen" in start
    assert f"/projekt/{p.path.name}" in start
    assert "Titel mensen" in start


    seite = client.get("/rueckblick").text
    assert f"/projekt/{p.path.name}" in seite
    assert "Einstieg einsprechen" in seite
    # Das Erstellungsdatum steht in der Liste.
    assert p.read_state().created_at.strftime("%d.%m.%Y") in seite

    zustand = p.read_state()
    zustand.mark("render")
    zustand.setze_veroeffentlicht("youtube", True)
    p.write_state(zustand)
    assert f"/projekt/{p.path.name}" not in client.get("/").text


def test_platz_ansagen_ohne_untertitel_und_mit_grosser_tafel(style, drei):
    ausgabe, teile = drei
    p = rueckblick.anlegen(teile, "Drei Dinge.", ausgabe, style)

    assert rueckblick.ohne_untertitel(p, style) == {2, 8, 14}
    tafel = rueckblick.tafeln(p, _timeline(), style)[0]
    assert tafel[3:] == (style.rueckblick.platz_schrift, style.rueckblick.platz_hoehe)

    style.rueckblick.platz_ohne_untertitel = False
    assert rueckblick.ohne_untertitel(p, style) == set()
    assert rueckblick.ohne_untertitel(teile[0], style) == set()


def test_seite_zeigt_welche_platz_ansagen_gemerkt_sind(style, tmp_path):
    from fastapi.testclient import TestClient

    from goodnews_shorts.web.app import erstelle_app

    object.__setattr__(style, "root", tmp_path)
    ordner = tmp_path / "platz"
    ordner.mkdir()
    (ordner / "platz_1.m4a").write_bytes(b"eins")
    seite = TestClient(erstelle_app(style)).get("/rueckblick").text
    assert "Platz 1 ✓" in seite
    assert "Platz 2 fehlt" in seite


def test_auswahl_markiert_schon_verwendete_videos(style, tmp_path):
    from fastapi.testclient import TestClient

    from goodnews_shorts.web.app import erstelle_app

    object.__setattr__(style, "root", tmp_path)
    ausgabe = tmp_path / "output"
    teile = [
        _kurzvideo(ausgabe, "2026-10-10", "geisternetze"),
        _kurzvideo(ausgabe, "2026-10-13", "mensen"),
    ]
    frei = _kurzvideo(ausgabe, "2026-10-14", "korallen")
    p = rueckblick.anlegen(teile, "Zwei Dinge.", ausgabe, style)

    assert set(rueckblick.verwendet(ausgabe)) == {t.path.name for t in teile}
    seite = TestClient(erstelle_app(style)).get("/rueckblick").text
    kw = p.read_state().created_at.strftime("KW %V")
    assert seite.count(f"im Rückblick {kw}") == 2
    assert frei.path.name in seite


def test_ranking_titel_aus_dem_skript_wird_vorgeschlagen(style):
    skript = make_script(thumbnail_text="Korallen erholen sich durch Berührung")
    assert rueckblick.kurzvorschlag(skript, style) == "Korallen erholen sich durch"
    mit = skript.model_copy(update={"ranking_titel": "Berührung heilt Korallen"})
    assert rueckblick.kurzvorschlag(mit, style) == "Berührung heilt Korallen"


def test_derselbe_einstiegssatz_wird_wiederverwendet(style, tmp_path):
    ausgabe = tmp_path / "output"
    teile = [
        _kurzvideo(ausgabe, "2026-10-10", "geisternetze"),
        _kurzvideo(ausgabe, "2026-10-13", "mensen"),
    ]
    satz = "Zwei Dinge, die diese Woche besser geworden sind."
    erster = rueckblick.anlegen(teile, satz, ausgabe, style)
    # Eingesprochen, bevor gemerkt wurde: liegt nur im alten Rueckblick.
    (erster.path / ORDNER / "segment_01.m4a").write_bytes(b"einstieg")

    zweiter = rueckblick.anlegen(teile, satz, ausgabe, style)
    assert (zweiter.path / ORDNER / "segment_01.m4a").read_bytes() == b"einstieg"

    # Ein anderer Satz braucht eine eigene Aufnahme.
    dritter = rueckblick.anlegen(teile, "Zwei andere Dinge.", ausgabe, style)
    assert 1 in aufnahmen_fehlen(dritter, dritter.read_script(), style)


def test_neu_eingesprochener_einstieg_wird_gemerkt(style, tmp_path):
    ausgabe = tmp_path / "output"
    teile = [
        _kurzvideo(ausgabe, "2026-10-10", "geisternetze"),
        _kurzvideo(ausgabe, "2026-10-13", "mensen"),
    ]
    satz = "Zwei Dinge."
    p = rueckblick.anlegen(teile, satz, ausgabe, style)
    datei = p.path / ORDNER / "segment_01.m4a"
    datei.write_bytes(b"neu")
    assert rueckblick.aufnahme_merken(p, 1, datei, style) == "einleitung"
    assert rueckblick.gemerkte_einleitung(satz, tmp_path / "leer", style).read_bytes() == b"neu"
    assert rueckblick.aufnahme_merken(teile[0], 1, datei, style) is None


def test_projektseite_des_rueckblicks_ohne_laengengrenze(style, tmp_path):
    from fastapi.testclient import TestClient

    from goodnews_shorts.web.app import erstelle_app

    object.__setattr__(style, "root", tmp_path)
    ausgabe = tmp_path / "output"
    teile = [
        _kurzvideo(ausgabe, "2026-10-10", "geisternetze"),
        _kurzvideo(ausgabe, "2026-10-13", "mensen"),
    ]
    p = rueckblick.anlegen(teile, "Zwei Dinge.", ausgabe, style)
    zustand = teile[0].read_state()
    zustand.mark("script")
    teile[0].write_state(zustand)
    client = TestClient(erstelle_app(style))

    assert "s Grenze" not in client.get(f"/projekt/{p.path.name}").text
    assert "s Grenze" in client.get(f"/projekt/{teile[0].path.name}").text


def test_rangliste_nachtraeglich_aendern_baut_neu(style, tmp_path, monkeypatch):
    import time

    from fastapi.testclient import TestClient

    from goodnews_shorts.web import arbeit
    from goodnews_shorts.web.app import erstelle_app

    object.__setattr__(style, "root", tmp_path)
    ausgabe = tmp_path / "output"
    teile = [
        _kurzvideo(ausgabe, "2026-10-10", "geisternetze"),
        _kurzvideo(ausgabe, "2026-10-13", "mensen"),
    ]
    p = rueckblick.anlegen(teile, "Zwei Dinge.", ausgabe, style)
    for n in range(1, len(p.read_script().segments) + 1):
        (p.path / ORDNER / f"segment_{n:02d}.m4a").write_bytes(b"x")
    zustand = p.read_state()
    zustand.mark("render")
    p.write_state(zustand)
    gebaut = []
    monkeypatch.setattr(arbeit, "rendern", lambda job, projekt, *_: gebaut.append(projekt) or "ok")
    client = TestClient(erstelle_app(style), follow_redirects=False)

    assert 'name="kurz_1"' in client.get(f"/projekt/{p.path.name}").text
    client.post(f"/projekt/{p.path.name}/rangliste",
                data={"kurz_1": "Netze aus der Ostsee", "kurz_2": ""})

    kapitel = {k["platz"]: k["kurz"] for k in p.read_state().notes["rueckblick"]["kapitel"]}
    assert kapitel[1] == "Netze aus der Ostsee"
    assert kapitel[2] == rueckblick.kurzvorschlag(teile[1].read_script(), style), "leer = bleibt"
    assert not p.read_state().done("voice"), "die Sprecherspur wird neu gepegelt"
    for _ in range(50):
        if gebaut:
            break
        time.sleep(0.05)
    assert gebaut, "das Video wird neu gebaut"
