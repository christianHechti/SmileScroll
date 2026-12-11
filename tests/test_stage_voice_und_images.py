"""Timecode-Regeln und das Patchen des ComfyUI-Workflows."""

from __future__ import annotations

import json

import pytest

from goodnews_shorts.errors import ImageError
from goodnews_shorts.stages.images import patch_workflow
from goodnews_shorts.stages.voice import _pause_after

from .conftest import make_script

# ---------------------------------------------------------------------------
# Pausen -- die Pause vor der Pointe traegt dramaturgisch
# ---------------------------------------------------------------------------


def test_pause_vor_der_pointe_ist_laenger(style):
    script = make_script()
    letzter = len(script.segments)

    # Nach Segment 4 folgt die Pointe -> der laengere Wert.
    assert _pause_after(script, letzter - 1, style) == pytest.approx(
        style.voice.pause_before_punchline_s
    )
    # Zwischen gewoehnlichen Segmenten der kurze Wert.
    assert _pause_after(script, 1, style) == pytest.approx(style.voice.pause_between_s)
    # Nach dem letzten Segment folgt die Endcard, keine Pause.
    assert _pause_after(script, letzter, style) == 0.0


def test_pausen_sind_konfigurierbar(style):
    script = make_script()
    style.voice.pause_before_punchline_ms = 1200
    style.voice.pause_between_segments_ms = 100
    assert _pause_after(script, len(script.segments) - 1, style) == pytest.approx(1.2)
    assert _pause_after(script, 1, style) == pytest.approx(0.1)


def test_nur_die_pointe_wird_gedehnt(style, tmp_path, monkeypatch):
    """Die Klonstimme kennt kein Tempo -- gedehnt wird die fertige Aufnahme."""
    from goodnews_shorts.ffmpeg_utils import probe_duration, silence
    from goodnews_shorts.project import Project
    from goodnews_shorts.stages import voice

    class Ersatz:
        name = "ersatz"

        def synthesize(self, text, ziel):
            silence(ziel, 1.0)

    monkeypatch.setattr(voice, "get_engine", lambda style: Ersatz())
    monkeypatch.setattr(voice, "schliessen", lambda engine: None)
    projekt = Project(tmp_path / "p")
    projekt.ensure_dirs()
    skript = make_script()
    style.voice.pointe_tempo = 0.8

    voice.synthesize_segments(skript, projekt, style)

    for seg in skript.segments:
        laenge = probe_duration(projekt.segment_audio(seg.index))
        # atempo 0.8 macht aus 1 s rund 1,25 s; die anderen bleiben bei 1 s.
        assert laenge == pytest.approx(1.25 if seg.punchline else 1.0, abs=0.05)


# ---------------------------------------------------------------------------
# ComfyUI-Workflow
# ---------------------------------------------------------------------------


def _workflow() -> dict:
    return {
        "1": {
            "class_type": "CheckpointLoaderSimple",
            "inputs": {"ckpt_name": "x.safetensors"},
        },
        "2": {
            "class_type": "CLIPTextEncode",
            "_meta": {"title": "positive"},
            "inputs": {"text": "PLATZHALTER", "clip": ["1", 1]},
        },
        "3": {
            "class_type": "CLIPTextEncode",
            "_meta": {"title": "negative"},
            "inputs": {"text": "PLATZHALTER", "clip": ["1", 1]},
        },
        "4": {
            "class_type": "EmptyLatentImage",
            "inputs": {"width": 512, "height": 512, "batch_size": 1},
        },
        "5": {
            "class_type": "KSampler",
            "inputs": {"seed": 0, "steps": 20, "cfg": 3.5, "latent_image": ["4", 0]},
        },
    }


def test_prompt_seed_und_format_werden_gesetzt(style):
    wf = patch_workflow(
        _workflow(),
        prompt="wide steppe at dawn",
        negative="text, watermark",
        seed=4242,
        style=style,
    )
    assert wf["2"]["inputs"]["text"] == "wide steppe at dawn"
    assert wf["3"]["inputs"]["text"] == "text, watermark"
    assert wf["5"]["inputs"]["seed"] == 4242
    # Der Latent-Knoten bekommt das *Rechenformat*, nicht die Videoaufloesung.
    assert wf["4"]["inputs"]["width"] == style.visual.rechenformat[0]
    assert wf["4"]["inputs"]["height"] == style.visual.rechenformat[1]


def test_vorlage_bleibt_unveraendert(style):
    """Sonst faerbt das erste Bild auf alle folgenden ab."""
    vorlage = _workflow()
    vor = json.dumps(vorlage, sort_keys=True)
    patch_workflow(vorlage, prompt="a", negative="b", seed=1, style=style)
    assert json.dumps(vorlage, sort_keys=True) == vor


def test_ohne_titel_gilt_der_erste_textknoten_als_positiv(style):
    wf = _workflow()
    del wf["2"]["_meta"]
    del wf["3"]["_meta"]
    gepatcht = patch_workflow(wf, prompt="motiv", negative="nicht", seed=7, style=style)
    assert gepatcht["2"]["inputs"]["text"] == "motiv"
    assert gepatcht["3"]["inputs"]["text"] == "nicht"


def test_workflow_ohne_textknoten_wird_abgelehnt(style):
    wf = {"1": {"class_type": "CheckpointLoaderSimple", "inputs": {}}}
    with pytest.raises(ImageError, match="kein Textknoten"):
        patch_workflow(wf, prompt="a", negative="b", seed=1, style=style)


def test_eintraege_ohne_knoten_stoeren_nicht(style):
    """Nicht jeder Eintrag im Workflow ist ein Knoten.

    Exportierte Workflows tragen mitunter Zusatzfelder -- eine Liste oder eine
    Zeichenkette auf oberster Ebene. Frueher lief das Patchen darueber in ein
    'list object has no attribute get'.
    """
    wf = _workflow()
    wf["_kommentar"] = ["irgendein", "Hinweis"]
    wf["_version"] = "3"

    gepatcht = patch_workflow(wf, prompt="motiv", negative="nicht", seed=99, style=style)

    assert gepatcht["2"]["inputs"]["text"] == "motiv"
    assert gepatcht["5"]["inputs"]["seed"] == 99
    # Die Zusatzfelder bleiben unangetastet stehen.
    assert gepatcht["_kommentar"] == ["irgendein", "Hinweis"]


def test_flux_knoten_werden_erkannt(style):
    """Flux nutzt andere Knotennamen als die SD-Workflows."""
    wf = {
        "1": {
            "class_type": "CLIPTextEncode",
            "_meta": {"title": "positive"},
            "inputs": {"text": "alt", "clip": ["9", 0]},
        },
        "2": {
            "class_type": "EmptyFlux2LatentImage",
            "inputs": {"width": 512, "height": 512, "batch_size": 1},
        },
        "3": {"class_type": "Flux2Scheduler", "inputs": {"steps": 4, "width": 512, "height": 512}},
        "4": {"class_type": "RandomNoise", "inputs": {"noise_seed": 0}},
    }
    gepatcht = patch_workflow(wf, prompt="motiv", negative="", seed=7, style=style)

    assert gepatcht["4"]["inputs"]["noise_seed"] == 7, "RandomNoise traegt bei Flux den Seed"
    # Beide sind Latent-Knoten und bekommen das Rechenformat, nicht die
    # Videoaufloesung -- beim FLUX-Workflow ist das dieselbe Zahl, solange
    # visual.generate_resolution leer bleibt.
    for knoten in ("2", "3"):
        assert gepatcht[knoten]["inputs"]["width"] == style.visual.rechenformat[0]
        assert gepatcht[knoten]["inputs"]["height"] == style.visual.rechenformat[1]


def test_seeds_sind_deterministisch_und_je_segment_verschieden(style):
    seeds = [style.visual.seed_for(i) for i in range(1, 7)]
    assert seeds == [style.visual.base_seed + i for i in range(1, 7)]
    assert len(set(seeds)) == 6
    # Zweimal gefragt, zweimal dasselbe -- sonst waere nichts reproduzierbar.
    assert style.visual.seed_for(3) == style.visual.seed_for(3)


def test_stil_suffix_haengt_an_jedem_prompt(style):
    voll = style.visual.full_prompt("wide steppe at dawn")
    assert style.visual.style_suffix in voll
    # Der Stilsatz steht vorn, dann das Motiv: Z-Image gewichtet den Anfang.
    assert voll.startswith(f"{style.visual.style_prefix} wide steppe at dawn")
    style.visual.style_prefix = ""
    assert style.visual.full_prompt("wide steppe at dawn").startswith("wide steppe at dawn")


def test_rechenformat_und_ausgabeformat_gehen_an_verschiedene_knoten(style):
    """Der Kern der SDXL-Umstellung.

    SDXL ist auf rund ein Megapixel trainiert. 1080x1920 sind 2,07 MP -- dort
    verdoppelt es Gliedmassen und verliert die Bildaufteilung. Gerechnet wird
    deshalb in 768x1344, und erst der Skalierknoten bringt auf Videogroesse.
    Wuerde beiden dieselbe Zahl zugewiesen, waere die Umstellung wirkungslos.
    """
    from goodnews_shorts.stages.images import patch_workflow

    style.visual.resolution = (1080, 1920)
    style.visual.generate_resolution = (768, 1344)

    wf = patch_workflow(
        {
            "1": {"class_type": "CLIPTextEncode", "_meta": {"title": "positive"},
                  "inputs": {"text": ""}},
            "2": {"class_type": "EmptyLatentImage", "inputs": {"width": 0, "height": 0}},
            "3": {"class_type": "ImageScale", "inputs": {"width": 0, "height": 0}},
        },
        prompt="ein Motiv", negative="", seed=1, style=style,
    )

    assert (wf["2"]["inputs"]["width"], wf["2"]["inputs"]["height"]) == (768, 1344)
    assert (wf["3"]["inputs"]["width"], wf["3"]["inputs"]["height"]) == (1080, 1920)


def test_ohne_eigenes_rechenformat_bleibt_alles_wie_vorher(style):
    """Der FLUX-Workflow rechnet in Videogroesse -- das muss so bleiben."""
    style.visual.resolution = (1080, 1920)
    style.visual.generate_resolution = (0, 0)
    assert style.visual.rechenformat == (1080, 1920)


def test_lora_name_und_staerke_kommen_aus_style_yaml(style):
    """Beides sind Stilmerkmale und gehoeren nicht in den Workflow."""
    from goodnews_shorts.stages.images import patch_workflow

    style.visual.lora = "Flat_Cel_Shading_Style-000007.safetensors"
    style.visual.lora_strength = 0.65

    wf = patch_workflow(
        {
            "1": {"class_type": "CLIPTextEncode", "_meta": {"title": "positive"},
                  "inputs": {"text": ""}},
            "2": {"class_type": "LoraLoader",
                  "inputs": {"lora_name": "alt.safetensors",
                             "strength_model": 1.0, "strength_clip": 1.0}},
        },
        prompt="ein Motiv", negative="", seed=1, style=style,
    )

    assert wf["2"]["inputs"]["lora_name"] == "Flat_Cel_Shading_Style-000007.safetensors"
    assert wf["2"]["inputs"]["strength_model"] == 0.65
    assert wf["2"]["inputs"]["strength_clip"] == 0.65


# ---------------------------------------------------------------------------
# Vorschaubild
# ---------------------------------------------------------------------------


class _Attrappe:
    """Backend-Ersatz: schreibt ein einfarbiges Bild und merkt sich den Auftrag."""

    name = "attrappe"

    def __init__(self, groesse=(1080, 1920)):
        self.groesse = groesse
        self.auftraege = []

    def check(self):
        pass

    def generate(self, *, prompt, negative, seed, out_path):
        from PIL import Image

        self.auftraege.append({"prompt": prompt, "seed": seed, "pfad": out_path})
        out_path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", self.groesse, (20, 60, 120)).save(out_path)
        return out_path


def _projekt(tmp_path):
    from goodnews_shorts.project import Project

    p = Project.create(tmp_path, slug="test-projekt", url="https://example.org/x")
    p.ensure_dirs()
    return p


def test_vorschaubild_benutzt_eigenen_seed_und_den_stil(tmp_path, style):
    """Seed 0 -- die Segmente belegen 1..n, sonst verschoebe sie eine
    andere Segmentzahl."""
    from goodnews_shorts.stages import images as s_images

    style.branding.logo = ""
    skript = make_script(thumbnail_prompt="a solar canopy over a parking lot")
    backend = _Attrappe()

    ziel = s_images.thumbnail(skript, _projekt(tmp_path), style, backend=backend)

    assert ziel is not None and ziel.exists()
    assert ziel.name == "thumbnail.png"
    (auftrag,) = backend.auftraege
    assert auftrag["seed"] == style.visual.seed_for(0)
    assert auftrag["seed"] not in [style.visual.seed_for(s.index) for s in skript.segments]
    assert "a solar canopy over a parking lot" in auftrag["prompt"]
    assert style.visual.style_suffix.split(",")[0].strip() in auftrag["prompt"]


def test_ohne_thumbnail_prompt_greift_das_motiv_des_hooks(tmp_path, style):
    """Aeltere Skripte kennen das Feld nicht. Ein Video ohne Vorschaubild ist
    im Feed schlechter dran als eines mit einem zweitbesten Motiv."""
    from goodnews_shorts.stages import images as s_images

    style.branding.logo = ""
    skript = make_script()  # ohne thumbnail_prompt
    projekt = _projekt(tmp_path)
    backend = _Attrappe()

    ziel = s_images.thumbnail(skript, projekt, style, backend=backend)

    assert ziel is not None and projekt.thumbnail.exists()
    (auftrag,) = backend.auftraege
    assert skript.segments[0].image_prompt in auftrag["prompt"]


def test_logo_sitzt_in_der_konfigurierten_ecke(tmp_path, style):
    """Groesse, Rand und Ecke sind Stilmerkmale und stehen in style.yaml."""
    from PIL import Image

    from goodnews_shorts.stages import images as s_images

    logo = tmp_path / "logo.png"
    Image.new("RGBA", (200, 100), (255, 0, 255, 255)).save(logo)
    style.branding.logo = str(logo)
    style.branding.thumbnail_logo = True
    style.branding.thumbnail_logo_breite = 0.25
    style.branding.thumbnail_logo_rand = 0.05
    style.branding.thumbnail_logo_ecke = "unten_links"

    roh = tmp_path / "roh.png"
    Image.new("RGB", (1000, 2000), (10, 10, 10)).save(roh)
    ziel = s_images.vorschaubild_bauen(roh, tmp_path / "fertig.png", style)

    bild = Image.open(ziel).convert("RGB")
    breite = round(1000 * 0.25)  # 250
    hoehe = round(100 * breite / 200)  # 125
    rand = round(1000 * 0.05)  # 50
    # Gerechnet wird ab der *Sicherheitszone*, nicht ab dem Bildrand: Das
    # Vorschaubild wird genauso ueberlagert wie das Video.
    x0, _, _, y1 = style.safe_zones.box_px(1000, 2000)
    # Mitte des Logos: links unten in der Zone
    assert bild.getpixel((x0 + rand + breite // 2, y1 - rand - hoehe // 2)) == (255, 0, 255)
    # Gegenprobe unter der Zone -- dort darf nichts mehr liegen
    assert bild.getpixel((x0 + rand + breite // 2, y1 + 40)) == (10, 10, 10)


def test_logo_laesst_sich_vom_vorschaubild_abschalten(tmp_path, style):
    """thumbnail_logo: false -- das Logo ist hinterlegt, landet aber nicht im Bild."""
    from PIL import Image

    from goodnews_shorts.stages import images as s_images

    logo = tmp_path / "logo.png"
    Image.new("RGBA", (200, 100), (255, 0, 255, 255)).save(logo)
    style.branding.logo = str(logo)
    style.branding.thumbnail_logo = False

    roh = tmp_path / "roh.png"
    Image.new("RGB", (1000, 2000), (10, 10, 10)).save(roh)
    ziel = s_images.vorschaubild_bauen(roh, tmp_path / "fertig.png", style)
    farben = Image.open(ziel).convert("RGB").getcolors()
    assert farben == [(1000 * 2000, (10, 10, 10))]


def test_ohne_logo_entsteht_trotzdem_ein_vorschaubild(tmp_path, style):
    """Ein fehlendes Logo ist kein Grund, kein Vorschaubild zu haben."""
    from PIL import Image

    from goodnews_shorts.stages import images as s_images

    style.branding.logo = "gibt/es/nicht.png"
    roh = tmp_path / "roh.png"
    Image.new("RGB", (400, 800), (7, 7, 7)).save(roh)

    ziel = s_images.vorschaubild_bauen(roh, tmp_path / "fertig.png", style)
    assert Image.open(ziel).size == (400, 800)


def test_nachziehen_einzelner_segmente_laesst_das_vorschaubild_in_ruhe(
    tmp_path, style, monkeypatch
):
    """Sonst kostet jede Korrektur an einem Segment ein zusaetzliches Bild."""
    from goodnews_shorts.stages import images as s_images

    style.branding.logo = ""
    skript = make_script(thumbnail_prompt="a solar canopy")
    projekt = _projekt(tmp_path)
    backend = _Attrappe()
    monkeypatch.setattr(s_images, "get_backend", lambda *a, **k: backend)

    s_images.run(skript, projekt, style, only=[2])

    assert not projekt.thumbnail.exists()
    assert [a["seed"] for a in backend.auftraege] == [style.visual.seed_for(2)]


def test_voller_durchlauf_erzeugt_das_vorschaubild_mit(tmp_path, style, monkeypatch):
    """Ohne --segmente gehoert es dazu, sonst vergisst man es bei jedem Video."""
    from goodnews_shorts.stages import images as s_images

    style.branding.logo = ""
    skript = make_script(thumbnail_prompt="a solar canopy")
    projekt = _projekt(tmp_path)
    backend = _Attrappe()
    monkeypatch.setattr(s_images, "get_backend", lambda *a, **k: backend)

    s_images.run(skript, projekt, style)

    assert projekt.thumbnail.exists()
    seeds = [a["seed"] for a in backend.auftraege]
    assert seeds[-1] == style.visual.seed_for(0), "das Vorschaubild kommt zuletzt"
    assert len(seeds) == len(skript.segments) + 1


def test_kontur_hebt_das_logo_vom_hintergrund_ab(tmp_path, style):
    """Ohne sie verschwindet dunkles Gruen im Laub -- gemessen 1,58:1."""
    from PIL import Image

    from goodnews_shorts.stages import images as s_images

    logo = tmp_path / "logo.png"
    Image.new("RGBA", (200, 100), (0x0E, 0x5B, 0x2F, 255)).save(logo)
    style.branding.logo = str(logo)
    style.branding.thumbnail_logo = True
    style.branding.thumbnail_logo_breite = 0.25
    style.branding.thumbnail_logo_rand = 0.05
    style.branding.thumbnail_logo_ecke = "unten_links"
    style.branding.thumbnail_logo_kontur = 0.05
    style.branding.thumbnail_logo_kontur_farbe = "#FFFFFF"

    roh = tmp_path / "roh.png"
    Image.new("RGB", (1000, 2000), (0x0F, 0x7D, 0x41)).save(roh)  # Laubgruen
    fertig = s_images.vorschaubild_bauen(roh, tmp_path / "fertig.png", style)
    bild = Image.open(fertig).convert("RGB")

    breite, hoehe = 250, 125
    rand, kontur = 50, round(250 * 0.05)
    # Position ab der Sicherheitszone, nicht ab dem Bildrand.
    x0, _, _, y1 = style.safe_zones.box_px(1000, 2000)
    mitte_y = y1 - rand - hoehe // 2
    # Direkt ausserhalb der Logokante liegt jetzt die Kontur, nicht das Laub.
    r, g, b = bild.getpixel((x0 + rand - kontur // 2, mitte_y))
    assert r > 200 and g > 200 and b > 200, f"Kontur fehlt, dort steht #{r:02X}{g:02X}{b:02X}"
    # Das Logo selbst bleibt unveraendert.
    assert bild.getpixel((x0 + rand + breite // 2, mitte_y)) == (0x0E, 0x5B, 0x2F)


def test_kontur_laesst_sich_abschalten(tmp_path, style):
    """0 heisst aus -- wer ein Logo mit eigener Kontur hat, will sie nicht doppelt."""
    from PIL import Image

    from goodnews_shorts.stages import images as s_images

    logo = tmp_path / "logo.png"
    Image.new("RGBA", (200, 100), (0x0E, 0x5B, 0x2F, 255)).save(logo)
    style.branding.logo = str(logo)
    style.branding.thumbnail_logo = True
    style.branding.thumbnail_logo_breite = 0.25
    style.branding.thumbnail_logo_rand = 0.05
    style.branding.thumbnail_logo_ecke = "unten_links"
    style.branding.thumbnail_logo_kontur = 0.0

    roh = tmp_path / "roh.png"
    Image.new("RGB", (1000, 2000), (0x0F, 0x7D, 0x41)).save(roh)
    fertig = s_images.vorschaubild_bauen(roh, tmp_path / "fertig.png", style)
    bild = Image.open(fertig).convert("RGB")

    x0, _, _, y1 = style.safe_zones.box_px(1000, 2000)
    # Knapp ausserhalb der Logokante: ohne Kontur steht dort das Laub.
    assert bild.getpixel((x0 + 40, y1 - 50 - 60)) == (0x0F, 0x7D, 0x41), "dort gehoert Laub hin"


def test_satz_steht_oben_und_das_logo_unten(tmp_path, style):
    """Beide duerfen sich nicht ins Gehege kommen."""
    from PIL import Image

    from goodnews_shorts.stages import images as s_images

    logo = tmp_path / "logo.png"
    Image.new("RGBA", (200, 100), (255, 0, 255, 255)).save(logo)
    style.branding.logo = str(logo)
    style.branding.thumbnail_logo = True
    style.branding.thumbnail_logo_kontur = 0.0
    style.branding.thumbnail_text_box_deckkraft = 0.0
    style.typography.overlay_color = "#FFFFFF"

    roh = tmp_path / "roh.png"
    Image.new("RGB", (1080, 1920), (0, 0, 0)).save(roh)
    ziel = s_images.vorschaubild_bauen(
        roh, tmp_path / "fertig.png", style, text="Abholzung halbiert"
    )
    bild = Image.open(ziel).convert("RGB")

    obere_haelfte = bild.crop((0, 0, 1080, 960))
    untere = bild.crop((0, 960, 1080, 1920))
    hell = lambda im: sum(1 for p in im.get_flattened_data() if sum(p) > 600)  # noqa: E731
    assert hell(obere_haelfte) > 0, "der Satz fehlt oben"
    magenta = sum(1 for p in untere.get_flattened_data() if p == (255, 0, 255))
    assert magenta > 0, "das Logo fehlt unten"


def test_ohne_eigenen_satz_wird_der_titel_genommen(tmp_path, style, monkeypatch):
    """Der Titel ist fuer diesen Zweck geschrieben und ein brauchbarer Rueckfall."""
    from goodnews_shorts.stages import images as s_images

    style.branding.logo = ""
    skript = make_script(thumbnail_prompt="a canopy")
    gesehen = {}

    def merken(pfad, ziel, st, text=None):
        gesehen["text"] = text
        ziel.parent.mkdir(parents=True, exist_ok=True)
        ziel.write_bytes(b"x")
        return ziel

    monkeypatch.setattr(s_images, "vorschaubild_bauen", merken)
    s_images.thumbnail(skript, _projekt(tmp_path), style, backend=_Attrappe())

    assert gesehen["text"] == skript.title


def test_langer_satz_wird_umbrochen(style):
    from goodnews_shorts.stages.images import _umbrechen

    zeilen = _umbrechen("Abholzung so niedrig wie seit zehn Jahren nicht", 16)
    assert all(len(z) <= 16 for z in zeilen if " " in z)
    assert " ".join(zeilen) == "Abholzung so niedrig wie seit zehn Jahren nicht"


# ---------------------------------------------------------------------------
# Varianten -- warum 'neu bauen' sonst dasselbe Bild liefert
# ---------------------------------------------------------------------------


def test_variante_null_liefert_denselben_seed(style):
    """Der feste Seed ist Absicht: derselbe Kanal, dieselben Prompts, dieselben
    Bilder."""
    assert style.visual.seed_for(3) == style.visual.seed_for(3, 0)


def test_varianten_kollidieren_weder_untereinander_noch_mit_nachbarn(style):
    """Der Abstand muss groesser sein als die Zahl der Segmente und als der
    Sprung bei Wiederholungen (1000)."""
    seeds = {style.visual.seed_for(i, v) for i in range(0, 8) for v in range(0, 5)}
    assert len(seeds) == 8 * 5

    # Und keine Variante trifft einen Wiederholungs-Seed eines anderen Bildes.
    wiederholungen = {style.visual.seed_for(i) + n * 1000 for i in range(0, 8) for n in range(3)}
    varianten = {style.visual.seed_for(i, v) for i in range(0, 8) for v in range(1, 5)}
    assert not (wiederholungen & varianten)


def test_variante_geht_bis_in_den_auftrag(tmp_path, style, monkeypatch):
    from goodnews_shorts.stages import images as s_images

    style.branding.logo = ""
    backend = _Attrappe()
    monkeypatch.setattr(s_images, "get_backend", lambda *a, **k: backend)

    s_images.run(make_script(), _projekt(tmp_path), style, only=[2], variante=3)

    (auftrag,) = backend.auftraege
    assert auftrag["seed"] == style.visual.seed_for(2, 3)
    assert auftrag["seed"] != style.visual.seed_for(2)


def test_vorschaubild_wird_in_images_json_verzeichnet(tmp_path, style):
    """Sonst waere es das einzige Bild, dessen Seed nirgends steht."""
    from goodnews_shorts.stages import images as s_images

    style.branding.logo = ""
    projekt = _projekt(tmp_path)
    skript = make_script(thumbnail_prompt="a canopy over a lot")

    s_images.thumbnail(skript, projekt, style, variante=2, backend=_Attrappe())

    eintraege = {e.segment_index: e for e in projekt.read_images()}
    assert eintraege[0].seed == style.visual.seed_for(0, 2)


def test_vorschaubild_verdraengt_die_segmentbilder_nicht(tmp_path, style, monkeypatch):
    """Beide stehen in derselben Datei -- die Reihenfolge des Schreibens
    entscheidet, ob eins das andere ueberbuegelt."""
    from goodnews_shorts.stages import images as s_images

    style.branding.logo = ""
    projekt = _projekt(tmp_path)
    skript = make_script(thumbnail_prompt="a canopy over a lot")
    monkeypatch.setattr(s_images, "get_backend", lambda *a, **k: _Attrappe())

    bilder = s_images.run(skript, projekt, style)

    eintraege = {e.segment_index for e in projekt.read_images()}
    assert eintraege == {0} | {s.index for s in skript.segments}
    # Der Rueckgabewert zaehlt nur die Segmentbilder.
    assert [b.segment_index for b in bilder] == [s.index for s in skript.segments]
