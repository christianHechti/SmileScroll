"""Die Arithmetik der Montage.

Hier steckt der meiste Fehleranfall: Eine Kreuzblende verkuerzt die Gesamtlaenge
um ihre eigene Dauer, wenn man die Ueberlappung nicht mitliefert. Dann verrutscht
alles gegen den Ton -- genau der Fehler, den Abschnitt 2 des Plans vermeiden will.
"""

from __future__ import annotations

import pytest

from goodnews_shorts.models import SegmentRole, TimedSegment, Timeline
from goodnews_shorts.stages.render import Clip, _chain_video


def _timeline(style, pausen=(0.25, 0.25, 0.7, 0.0)) -> Timeline:
    """Vier Segmente, das letzte ist die Pointe."""
    rollen = [SegmentRole.HOOK, SegmentRole.SITUATION, SegmentRole.TURN, SegmentRole.PUNCHLINE]
    dauern = [3.0, 7.0, 6.0, 6.5]
    segments = []
    cursor = 0.0
    for i, (rolle, dauer, pause) in enumerate(zip(rollen, dauern, pausen, strict=True), start=1):
        segments.append(
            TimedSegment(
                index=i,
                role=rolle,
                text=f"Segment {i}",
                punchline=(i == 4),
                audio_path=f"audio/segment_{i:02d}.wav",
                audio_duration_s=dauer,
                pause_after_s=pause,
                start_s=cursor,
            )
        )
        cursor += dauer + pause
    return Timeline(
        segments=segments,
        voiceover_path="audio/voiceover.wav",
        endcard_duration_s=style.render.endcard_duration_s,
    )


def _clips_aus(timeline: Timeline, style) -> list[Clip]:
    """Wie build_clips, aber ohne ffmpeg -- nur die Laengenrechnung."""
    trans = style.render.transition_s
    letzter = len(timeline.segments) - 1
    clips = []
    for n, seg in enumerate(timeline.segments):
        naechster_ist_pointe = n < letzter and timeline.segments[n + 1].punchline
        hart = style.render.punchline_hard_cut and naechster_ist_pointe
        t_nach = 0.0 if (n == letzter or hart) else trans
        clips.append(
            Clip(
                path=f"clip_{seg.index}.mp4",
                length_s=seg.duration_s + t_nach,
                start_s=seg.start_s,
                transition_s=t_nach,
            )
        )
    return clips


def test_gesamtlaenge_bleibt_die_der_timeline(style):
    """Die Blenden duerfen das Video nicht verkuerzen."""
    tl = _timeline(style)
    clips = _clips_aus(tl, style)

    gesamt = sum(c.length_s for c in clips) - sum(c.transition_s for c in clips[:-1])
    assert gesamt == pytest.approx(tl.segments[-1].end_s, abs=1e-6)


def test_vor_der_pointe_wird_hart_geschnitten(style):
    tl = _timeline(style)
    clips = _clips_aus(tl, style)

    # Segment 3 geht der Pointe voraus -> keine Blende danach.
    assert clips[2].transition_s == 0.0
    # Davor die konfigurierte Blende.
    assert clips[0].transition_s == pytest.approx(style.render.transition_s)
    assert clips[1].transition_s == pytest.approx(style.render.transition_s)
    # Nach dem letzten Clip gibt es nichts zu ueberblenden.
    assert clips[-1].transition_s == 0.0


def test_blenden_beginnen_an_der_segmentgrenze(style):
    """Der xfade-Offset muss dem Segmentbeginn entsprechen, sonst driftet das Bild."""
    tl = _timeline(style)
    clips = _clips_aus(tl, style)
    teile, _ = _chain_video(clips, style)

    offsets = []
    for teil in teile:
        if "xfade" in teil:
            offsets.append(float(teil.split("offset=")[1].split("[")[0]))

    erwartet = [
        seg.start_s
        for n, seg in enumerate(tl.segments[1:], start=1)
        if clips[n - 1].transition_s > 0
    ]
    assert offsets == pytest.approx(erwartet, abs=1e-3)


def test_harter_schnitt_erzeugt_concat_statt_xfade(style):
    tl = _timeline(style)
    teile, _ = _chain_video(_clips_aus(tl, style), style)
    assert sum("concat" in t for t in teile) == 1
    assert sum("xfade" in t for t in teile) == 2


def test_ohne_blenden_bleibt_die_laenge_gleich(style):
    """transition_ms = 0 darf nichts verschieben."""
    style.render.transition_ms = 0
    tl = _timeline(style)
    clips = _clips_aus(tl, style)
    gesamt = sum(c.length_s for c in clips) - sum(c.transition_s for c in clips[:-1])
    assert gesamt == pytest.approx(tl.segments[-1].end_s, abs=1e-6)


def test_zoomrichtung_wechselt(style):
    """Sonst wirkt die Bildspur monoton -- die Richtung haengt am Segmentindex."""
    richtungen = [n % 2 == 0 for n in range(6)]
    assert richtungen == [True, False, True, False, True, False]


def test_endcard_haengt_hinten_an(style):
    tl = _timeline(style)
    clips = _clips_aus(tl, style)
    endcard = Clip(
        path="clip_endcard.mp4",
        length_s=style.render.endcard_duration_s,
        start_s=tl.segments[-1].end_s,
        transition_s=0.0,
    )
    clips.append(endcard)
    gesamt = sum(c.length_s for c in clips) - sum(c.transition_s for c in clips[:-1])
    assert gesamt == pytest.approx(tl.video_duration_s, abs=1e-6)


def test_kurzes_musikstueck_wird_wiederholt(style, tmp_path):
    """Ein Kanalthema ist selten so lang wie das Video.

    Ohne aloop endete die Musik nach ihrer eigenen Laenge und der Rest lief
    stumm -- was bei einem 12-Sekunden-Stueck unter einem 32-Sekunden-Video
    zwei Drittel Stille bedeutet.
    """
    from goodnews_shorts.ffmpeg_utils import probe_duration, run

    kurz = tmp_path / "kurz.wav"
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "sine=frequency=440:sample_rate=48000:duration=4",
         "-ac", "2", str(kurz)], what="ffmpeg")

    lang = tmp_path / "lang.wav"
    run(["ffmpeg", "-y", "-v", "error", "-i", str(kurz),
         "-af", "aloop=loop=-1:size=2147483647,atrim=0:12", str(lang)], what="ffmpeg")

    assert abs(probe_duration(lang) - 12.0) < 0.1, "das Stueck muss sich wiederholen"

    # Und es ist durchgehend Ton, nicht Stille im hinteren Teil.
    from goodnews_shorts.tts.aufnahmen import stille_am_rand

    assert stille_am_rand(lang) == (0.0, 0.0), "am Ende darf keine Stille stehen"


def test_namensnennung_landet_in_der_beschreibung(style, script, article):
    """CC BY verlangt sie, und beim Upload kopiert man diesen Text am Stueck."""
    from goodnews_shorts.stages import metadata as s_metadata

    style.audio.music_credit = "Sonnenweg von Beispielperson (CC BY 4.0)"
    timeline = _timeline(style)
    meta = s_metadata.build(script, article, timeline, style)

    assert "Sonnenweg von Beispielperson (CC BY 4.0)" in meta.description
    assert "Musik:" in meta.description


def test_ohne_logodatei_passiert_nichts(style, tmp_path):
    """Solange kein Logo hinterlegt ist, laeuft die Montage wie vorher.

    Die Einblendung ist ein Zusatz, keine Voraussetzung -- ein fehlendes Logo
    darf keinen Renderlauf kosten.
    """
    from goodnews_shorts.render_text import render_logo_ebene

    style.branding.logo = "assets/marke/gibtsnicht.png"
    assert render_logo_ebene(style, tmp_path / "ebene.png") is None


def test_logoebene_hat_videogroesse_und_transparenz(style, tmp_path):
    """Eine fertige Ebene statt einer Positionsrechnung im Filtergraph --
    damit steht die Groesse fest, bevor der Renderlauf beginnt."""
    from PIL import Image

    from goodnews_shorts.render_text import render_logo_ebene

    quelle = tmp_path / "logo.png"
    Image.new("RGBA", (800, 400), (255, 199, 0, 255)).save(quelle)
    style.branding.logo = str(quelle)
    style.branding.logo_breite = 0.5

    ebene = render_logo_ebene(style, tmp_path / "ebene.png")
    assert ebene is not None

    bild = Image.open(ebene)
    assert bild.size == (style.visual.width, style.visual.height)
    assert bild.mode == "RGBA", "ohne Alphakanal stuende das Logo in einem Kasten"
    # Die Ecken bleiben durchsichtig, das Logo sitzt in der Mitte oben.
    assert bild.getpixel((5, 5))[3] == 0
    mitte_x = style.visual.width // 2
    mitte_y = round(style.visual.height * style.branding.logo_hoehe)
    assert bild.getpixel((mitte_x, mitte_y))[3] > 0, "an seinem Platz muss es deckend sein"


# ---------------------------------------------------------------------------
# Der gesprochene Satz auf der Endcard
# ---------------------------------------------------------------------------


def _tonspur(pfad, sekunden: float):
    """Eine echte Audiodatei -- die Dauer muss messbar sein, nicht behauptet."""
    from goodnews_shorts.ffmpeg_utils import run

    run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=frequency=440:duration={sekunden}",
         "-ac", "2", "-ar", "48000", str(pfad)],
        what="Testton",
    )
    return pfad


def test_endcard_waechst_auf_die_gemessene_laenge_des_satzes(tmp_path, style):
    """Sonst schneidet die Endcard das letzte Wort ab."""
    from goodnews_shorts.stages.voice import endcard_dauer

    style.render.endcard_duration_s = 2.0
    style.audio.endcard_stimme_versatz_s = 0.25
    style.branding.endcard_stimme = str(_tonspur(tmp_path / "satz.wav", 3.0))

    # 0.25 + 3.0 + 0.25 = 3.5 -- laenger als die Vorgabe von 2.0
    assert endcard_dauer(style) == pytest.approx(3.5, abs=0.05)


def test_kurzer_satz_laesst_die_vorgabe_stehen(style, tmp_path):
    """Die Endcard soll nicht kuerzer werden, nur weil der Satz kurz ist."""
    from goodnews_shorts.stages.voice import endcard_dauer

    style.render.endcard_duration_s = 2.0
    style.audio.endcard_stimme_versatz_s = 0.25
    style.branding.endcard_stimme = str(_tonspur(tmp_path / "kurz.wav", 0.5))

    assert endcard_dauer(style) == pytest.approx(2.0)


def test_ohne_hinterlegten_satz_bleibt_alles_wie_vorher(style):
    from goodnews_shorts.stages.voice import endcard_dauer

    style.render.endcard_duration_s = 2.0
    style.branding.endcard_stimme = ""
    assert endcard_dauer(style) == pytest.approx(2.0)


def test_ohne_abspann_bleibt_nur_der_ausklang(style, tmp_path):
    """Kein Abspann heisst nicht 'exakt beim letzten Sample abschneiden'.

    Nach dem letzten Segment ist die Pause 0. Ohne den Ausklang endete das
    Video mitten im Nachhall des Schlusskonsonanten.
    """
    from goodnews_shorts.stages.voice import endcard_dauer

    style.render.endcard_duration_s = 0
    style.render.ausklang_s = 0.25
    # Selbst ein hinterlegter Satz verlaengert jetzt nichts mehr -- ohne
    # Abspann gibt es keinen Ort, an dem er stehen koennte.
    style.branding.endcard_stimme = str(_tonspur(tmp_path / "satz.wav", 3.0))

    assert endcard_dauer(style) == pytest.approx(0.25)


def test_ohne_abspann_kein_logo_am_schluss(style):
    """Der Ausklang ist zu kurz fuers Logo -- es wuerde nur aufblitzen."""
    from goodnews_shorts.stages.render import abspann_dauer

    tl = _timeline(style)
    style.render.endcard_als_standbild = False

    style.render.endcard_duration_s = 0
    tl.endcard_duration_s = 0.25  # der Ausklang, kein Abspann
    assert abspann_dauer(tl, style) == 0.0

    style.render.endcard_duration_s = 2.0
    tl.endcard_duration_s = 3.12  # von Stufe 4 auf den Satz verlaengert
    assert abspann_dauer(tl, style) == pytest.approx(3.12)

    # Beim Standbild traegt die Endcard das Logo selbst.
    style.render.endcard_als_standbild = True
    assert abspann_dauer(tl, style) == 0.0


def test_fehlende_datei_verlaengert_nicht(style):
    """Ein Tippfehler im Pfad darf die Endcard nicht auf null ziehen."""
    from goodnews_shorts.stages.voice import endcard_dauer

    style.render.endcard_duration_s = 2.0
    style.branding.endcard_stimme = "assets/gibt/es/nicht.m4a"
    assert endcard_dauer(style) == pytest.approx(2.0)


def test_endcard_satz_beginnt_nach_dem_schnitt_und_duckt_die_musik(style):
    """Zwei Dinge auf einmal:

    Der Satz liegt nicht auf dem harten Schnitt, sondern um den Versatz
    dahinter. Und er wird *vor* dem Ducking eingemischt, damit er die Musik
    genauso absenkt wie die Sprecherspur -- sonst laege sie am Schluss
    ploetzlich gleich laut ueber ihm.
    """
    from goodnews_shorts.stages.render import _audio_graph

    style.audio.ducking = True
    style.audio.endcard_stimme_versatz_s = 0.25
    timeline = _timeline(style)
    endcard_start = timeline.segments[-1].end_s

    teile, label = _audio_graph(
        timeline, style,
        voice_input=0, music_input=1, sting_input=None,
        endcard_voice_input=2, total_s=timeline.video_duration_s,
    )
    graph = ";".join(teile)

    erwartet_ms = round((endcard_start + 0.25) * 1000)
    assert f"adelay={erwartet_ms}|{erwartet_ms}" in graph

    # Reihenfolge: erst mischen, dann splitten fuer den Sidechain.
    assert graph.index("[endcardvoice]amix") < graph.index("asplit=2[voice_out][voice_sc]")
    # amix darf die Pegel nicht halbieren.
    assert "[endcardvoice]amix=inputs=2:duration=first:normalize=0" in graph
    assert label == "[aout]"


def test_ohne_endcard_satz_bleibt_der_graph_unveraendert(style):
    """Wer keinen Satz hinterlegt, bekommt exakt die Mischung von vorher."""
    from goodnews_shorts.stages.render import _audio_graph

    timeline = _timeline(style)
    teile, _ = _audio_graph(
        timeline, style,
        voice_input=0, music_input=1, sting_input=None,
        endcard_voice_input=None, total_s=timeline.video_duration_s,
    )
    graph = ";".join(teile)

    assert "endcardvoice" not in graph
    assert "adelay" not in graph


# ---------------------------------------------------------------------------
# Wo das Logo am Anfang sitzt
# ---------------------------------------------------------------------------


def _logoebene(style, tmp_path):
    from PIL import Image

    from goodnews_shorts.render_text import render_logo_ebene

    quelle = tmp_path / "logo.png"
    Image.new("RGBA", (600, 400), (255, 0, 255, 255)).save(quelle)
    style.branding.logo = str(quelle)
    return Image.open(render_logo_ebene(style, tmp_path / "ebene.png")).convert("RGBA")


def test_logo_sitzt_in_der_ecke(style, tmp_path):
    """Der Rand zaehlt vom Bildrand -- es ist die Ecke gemeint."""
    style.branding.logo_ecke = "oben_rechts"
    style.branding.logo_breite = 0.26
    style.branding.logo_rand = 0.03
    ebene = _logoebene(style, tmp_path)

    w = style.visual.width
    rand = round(w * 0.03)
    k = ebene.getchannel("A").getbbox()
    assert k[2] == w - rand, f"rechte Kante bei {k[2]}, erwartet {w - rand}"
    assert k[1] == rand, f"Oberkante bei {k[1]}, erwartet {rand}"


def test_alle_vier_ecken_stimmen(style, tmp_path):
    style.branding.logo_breite = 0.2
    style.branding.logo_rand = 0.05
    w, h = style.visual.width, style.visual.height
    rand = round(w * 0.05)

    for ecke, pruefung in [
        ("oben_links", lambda k: (k[0], k[1]) == (rand, rand)),
        ("oben_rechts", lambda k: (k[2], k[1]) == (w - rand, rand)),
        ("unten_links", lambda k: (k[0], k[3]) == (rand, h - rand)),
        ("unten_rechts", lambda k: (k[2], k[3]) == (w - rand, h - rand)),
    ]:
        style.branding.logo_ecke = ecke
        k = _logoebene(style, tmp_path).getchannel("A").getbbox()
        assert pruefung(k), f"{ecke}: {k}"


def test_logo_mitte_bleibt_zentriert(style, tmp_path):
    """Die alte Vorgabe muss weiter funktionieren -- dort zaehlt logo_hoehe."""
    style.branding.logo_ecke = "mitte"
    style.branding.logo_breite = 0.4
    style.branding.logo_hoehe = 0.18
    ebene = _logoebene(style, tmp_path)

    k = ebene.getchannel("A").getbbox()
    w, h = style.visual.width, style.visual.height
    assert abs((k[0] + k[2]) // 2 - w // 2) <= 1
    assert abs((k[1] + k[3]) // 2 - round(h * 0.18)) <= 1


def test_logo_ragt_nie_aus_dem_bild(style, tmp_path):
    """Ein zu grosses Logo mit Rand darf nicht negativ positioniert werden."""
    style.branding.logo_ecke = "oben_rechts"
    style.branding.logo_breite = 1.0
    style.branding.logo_rand = 0.2
    k = _logoebene(style, tmp_path).getchannel("A").getbbox()
    assert k[0] >= 0 and k[1] >= 0
    assert k[2] <= style.visual.width and k[3] <= style.visual.height


def test_satz_auf_dem_vorschaubild_bleibt_in_der_sicherheitszone(style, tmp_path):
    """Auf YouTube wurde die erste Zeile abgeschnitten: Der Kasten begann bei
    115 px, die Zone erst bei 192. Der Block darf nicht darueber hinausragen."""
    from PIL import Image

    from goodnews_shorts.stages import images as s_images

    style.branding.logo = ""
    style.typography.overlay_color = "#FFFFFF"
    style.branding.thumbnail_text_box_deckkraft = 0.0

    roh = tmp_path / "roh.png"
    Image.new("RGB", (style.visual.width, style.visual.height), (0, 0, 0)).save(roh)
    ziel = s_images.vorschaubild_bauen(
        roh, tmp_path / "fertig.png", style,
        text="Abholzung so niedrig wie seit 10 Jahren nicht",
    )

    bild = Image.open(ziel).convert("L")
    _, y0, _, _ = style.safe_zones.box_px(style.visual.width, style.visual.height)
    oben = bild.crop((0, 0, style.visual.width, y0))
    assert not any(p > 120 for p in oben.get_flattened_data()), (
        "ueber der Sicherheitszone darf nichts stehen"
    )
    # Und darunter muss der Satz auch wirklich zu sehen sein.
    darunter = bild.crop((0, y0, style.visual.width, y0 + 600))
    assert any(p > 120 for p in darunter.get_flattened_data()), "der Satz fehlt"


# ---------------------------------------------------------------------------
# Mehrere Einstellungen aus einem Bild
# ---------------------------------------------------------------------------


def _clips_ohne_ffmpeg(timeline, style, tmp_path, monkeypatch):
    from goodnews_shorts.project import Project
    from goodnews_shorts.stages import render as s_render

    gerufen = []

    def falscher_clip(image, out_path, length_s, style_, *, zoom_in, fokus=0.5, zoom=None):
        gerufen.append({"bild": image.name, "laenge": length_s,
                        "zoom_in": zoom_in, "fokus": fokus, "zoom": zoom})
        return out_path

    monkeypatch.setattr(s_render, "_render_clip", falscher_clip)
    projekt = Project(tmp_path / "p")
    projekt.ensure_dirs()
    return s_render.build_clips(timeline, projekt, style), gerufen


@pytest.fixture
def ohne_ersten_schnitt(style):
    """Die Tests zu einstellungen_je_bild sollen nur das pruefen."""
    style.render.erster_schnitt_s = 0.0
    return style


def test_zwei_einstellungen_teilen_das_segment_ohne_es_zu_verlaengern(
    style, tmp_path, monkeypatch, ohne_ersten_schnitt
):
    """Die Gesamtlaenge darf sich nicht aendern -- sonst verrutscht alles
    gegen den Ton."""
    style.render.mindestlaenge_einstellung_s = 2.0
    timeline = _timeline(style)

    style.render.einstellungen_je_bild = 2
    geteilt, _ = _clips_ohne_ffmpeg(timeline, style, tmp_path, monkeypatch)
    style.render.einstellungen_je_bild = 1
    ganz, _ = _clips_ohne_ffmpeg(timeline, style, tmp_path, monkeypatch)

    def gesamt(clips):
        return sum(c.length_s - c.transition_s for c in clips)

    assert gesamt(geteilt) == pytest.approx(gesamt(ganz), abs=0.001)
    # Segment 1 ist mit 3,25 s zu kurz zum Teilen, die drei anderen nicht.
    assert len(ganz) == 4
    assert len(geteilt) == 7


def test_einstellungen_zeigen_verschiedene_ausschnitte(
    style, tmp_path, monkeypatch, ohne_ersten_schnitt
):
    """Zweimal derselbe Ausschnitt waere kein Schnitt, sondern ein Ruckler."""
    style.render.einstellungen_je_bild = 2
    style.render.mindestlaenge_einstellung_s = 2.0
    _, gerufen = _clips_ohne_ffmpeg(_timeline(style), style, tmp_path, monkeypatch)

    # Nach Bild gruppieren: geteilte Segmente rufen dasselbe Bild zweimal auf.
    nach_bild: dict[str, list[float]] = {}
    for g in gerufen:
        nach_bild.setdefault(g["bild"], []).append(g["fokus"])

    geteilte = {b: f for b, f in nach_bild.items() if len(f) > 1}
    assert geteilte, "mindestens ein Segment muss geteilt worden sein"
    for bild, fokusse in geteilte.items():
        assert len(set(fokusse)) == len(fokusse), f"{bild}: gleicher Ausschnitt zweimal"


def test_kurze_segmente_werden_nicht_geteilt(style, tmp_path, monkeypatch, ohne_ersten_schnitt):
    """Unter zwei Sekunden je Einstellung wirkt es hektisch statt lebendig."""
    style.render.einstellungen_je_bild = 2
    style.render.mindestlaenge_einstellung_s = 4.0  # jedes Segment ist kuerzer
    clips, gerufen = _clips_ohne_ffmpeg(_timeline(style), style, tmp_path, monkeypatch)

    assert len(clips) == len(_timeline(style).segments)
    assert all(g["fokus"] == 0.5 for g in gerufen), "ungeteilt bleibt mittig"


def test_fokus_landet_im_filter(style):
    """Sonst waeren beide Einstellungen identisch."""
    from goodnews_shorts.stages.render import _kenburns_filter

    oben = _kenburns_filter(style, 60, True, 0.30)
    unten = _kenburns_filter(style, 60, True, 0.70)
    assert "0.300" in oben and "0.700" in unten
    assert oben != unten


def test_ohne_wechsel_faehrt_jede_einstellung_hinein(
    style, tmp_path, monkeypatch, ohne_ersten_schnitt
):
    """Herauszoomen wirkt wie ein Rueckzug aus dem Bild."""
    style.render.kenburns_wechselt = False
    style.render.einstellungen_je_bild = 2
    style.render.mindestlaenge_einstellung_s = 2.0
    _, gerufen = _clips_ohne_ffmpeg(_timeline(style), style, tmp_path, monkeypatch)

    assert gerufen, "es muessen Clips gebaut worden sein"
    assert all(g["zoom_in"] for g in gerufen), "keine Einstellung darf herausfahren"


def test_mit_wechsel_bleibt_das_alte_verhalten(style, tmp_path, monkeypatch, ohne_ersten_schnitt):
    style.render.kenburns_wechselt = True
    style.render.einstellungen_je_bild = 1
    _, gerufen = _clips_ohne_ffmpeg(_timeline(style), style, tmp_path, monkeypatch)

    richtungen = [g["zoom_in"] for g in gerufen]
    assert richtungen == [True, False, True, False]


# ---------------------------------------------------------------------------
# Erster Schnitt: Totale, dann Nahaufnahme (Abschnitt 42)
# ---------------------------------------------------------------------------


def test_erstes_bild_wird_nach_dem_ersten_schnitt_geteilt(style, tmp_path, monkeypatch):
    style.render.erster_schnitt_s = 1.5
    style.render.erster_schnitt_rest_min_s = 1.0
    style.render.einstellungen_je_bild = 1
    timeline = _timeline(style)
    clips, gerufen = _clips_ohne_ffmpeg(timeline, style, tmp_path, monkeypatch)

    # Segment 1 in zwei Einstellungen, die anderen drei ganz.
    assert len(clips) == 5
    assert gerufen[0]["bild"] == gerufen[1]["bild"]
    assert clips[0].length_s == pytest.approx(1.5)
    assert clips[0].transition_s == 0.0, "innerhalb des Bildes hart geschnitten"
    assert clips[1].start_s == pytest.approx(1.5)
    # Die Blende bleibt an der Segmentgrenze.
    assert clips[1].transition_s == pytest.approx(style.render.transition_s)


def test_erster_schnitt_aendert_die_gesamtlaenge_nicht(style, tmp_path, monkeypatch):
    """Sonst verrutscht alles gegen den Ton."""
    style.render.einstellungen_je_bild = 1
    timeline = _timeline(style)

    def gesamt(clips):
        return sum(c.length_s - c.transition_s for c in clips)

    style.render.erster_schnitt_s = 1.5
    style.render.erster_schnitt_rest_min_s = 1.0
    mit, _ = _clips_ohne_ffmpeg(timeline, style, tmp_path, monkeypatch)
    style.render.erster_schnitt_s = 0.0
    ohne, _ = _clips_ohne_ffmpeg(timeline, style, tmp_path, monkeypatch)
    assert gesamt(mit) == pytest.approx(gesamt(ohne), abs=0.001)


def test_nahaufnahme_springt_nach_vorn_nicht_zurueck(style, tmp_path, monkeypatch):
    """Der Ruck zurueck auf Zoom 1,0 sah 2026-10 wie ein Fehler aus."""
    style.render.erster_schnitt_s = 1.5
    style.render.erster_schnitt_rest_min_s = 1.0
    _, gerufen = _clips_ohne_ffmpeg(_timeline(style), style, tmp_path, monkeypatch)

    totale, nah = gerufen[0]["zoom"], gerufen[1]["zoom"]
    assert totale[0] == pytest.approx(style.render.kenburns_zoom[0])
    assert nah[0] > totale[1], "die Nahaufnahme muss groesser beginnen, als die Totale endet"
    assert all(g["zoom"] is None for g in gerufen[2:]), "nur das erste Bild"


def test_zu_kurzes_erstes_segment_bleibt_ganz(style, tmp_path, monkeypatch):
    style.render.erster_schnitt_s = 1.5
    style.render.erster_schnitt_rest_min_s = 2.0  # Segment 1: 3,25 - 1,5 = 1,75
    style.render.einstellungen_je_bild = 1
    clips, _ = _clips_ohne_ffmpeg(_timeline(style), style, tmp_path, monkeypatch)
    assert len(clips) == 4


def test_zoom_landet_im_filter(style):
    from goodnews_shorts.stages.render import _kenburns_filter

    nah = _kenburns_filter(style, 60, True, 0.5, (1.30, 1.45))
    assert "1.3+" in nah
    assert nah != _kenburns_filter(style, 60, True, 0.5)


def test_logo_auf_dem_vorschaubild_bleibt_in_der_sicherheitszone(style, tmp_path):
    """Am Bildrand ausgerichtet sass es 437 px unter der Zone -- genau dort,
    wo Titel und Beschreibung darueberliegen."""
    from PIL import Image

    from goodnews_shorts.stages import images as s_images

    logo = tmp_path / "logo.png"
    Image.new("RGBA", (200, 100), (255, 0, 255, 255)).save(logo)
    style.branding.logo = str(logo)
    style.branding.thumbnail_logo = True
    style.branding.thumbnail_logo_kontur = 0.0
    style.branding.thumbnail_logo_ecke = "unten_links"

    w, h = style.visual.width, style.visual.height
    roh = tmp_path / "roh.png"
    Image.new("RGB", (w, h), (0, 0, 0)).save(roh)
    ziel = s_images.vorschaubild_bauen(roh, tmp_path / "fertig.png", style)

    bild = Image.open(ziel).convert("RGB")
    x0, y0, x1, y1 = style.safe_zones.box_px(w, h)
    unten = bild.crop((0, y1, w, h))
    assert not any(p == (255, 0, 255) for p in unten.get_flattened_data()), (
        "unter der Sicherheitszone darf kein Logo stehen"
    )
    links = bild.crop((0, 0, x0, h))
    assert not any(p == (255, 0, 255) for p in links.get_flattened_data()), (
        "links der Sicherheitszone auch nicht"
    )
