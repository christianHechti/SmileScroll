"""Stufe 5 -- Bildgenerierung.

ComfyUI im API-Modus. Der Workflow liegt als JSON im Repo und wird pro Bild
gepatcht: Prompt, negativer Prompt, Seed, Aufloesung. Alles andere -- Modell,
Sampler, Schrittzahl -- bleibt so, wie der Workflow es vorgibt.

Der Seed ist deterministisch aus dem Basis-Seed abgeleitet. Damit ergibt
derselbe Kanal bei denselben Prompts dieselben Bilder, und ein einzelnes Bild
laesst sich nachziehen, ohne die anderen zu veraendern.
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

import httpx

from .. import speicher
from ..config import Style
from ..errors import ImageError
from ..log import get
from ..models import RenderedImage, Script
from ..project import Project

log = get(__name__)

POLL_INTERVAL_S = 1.0

# Wie lange auf ein einzelnes Bild gewartet wird. Bei knappem Speicher dauert
# ein Bild statt vier Minuten auch sieben -- die Grenze steht deshalb in
# style.yaml und nicht hier.
QUEUE_TIMEOUT_S = 600.0

# Nach diesen Titeln bzw. Knotentypen wird im Workflow gesucht.
POSITIVE_TITLES = ("positive", "positive prompt", "prompt")
NEGATIVE_TITLES = ("negative", "negative prompt")
TEXT_NODES = ("CLIPTextEncode", "CLIPTextEncodeFlux", "T5TextEncode")
SAMPLER_NODES = (
    "KSampler",
    "KSamplerAdvanced",
    "SamplerCustom",
    "SamplerCustomAdvanced",
    "RandomNoise",  # traegt bei den Flux-Workflows den Seed
)

# Knoten, die auf das *Ausgabeformat* bringen. Sie bekommen die Videoauflösung;
# jeder andere Knoten mit Breite und Hoehe das Rechenformat (siehe patch).
SCALE_NODES = ("ImageScale", "ImageScaleBy", "LatentUpscale")

LORA_NODES = ("LoraLoader", "LoraLoaderModelOnly")


# ---------------------------------------------------------------------------
# Workflow patchen
# ---------------------------------------------------------------------------


def _title(node: dict) -> str:
    return str(node.get("_meta", {}).get("title", "")).strip().lower()


def _nodes(wf: dict):
    """Nur die echten Knoten. Exportierte Workflows tragen mitunter Zusatzfelder."""
    return ((k, v) for k, v in wf.items() if isinstance(v, dict) and "class_type" in v)


def _find_text_nodes(wf: dict) -> tuple[str | None, str | None]:
    """(Knoten-ID positiv, Knoten-ID negativ) im Workflow finden."""
    positive = negative = None
    kandidaten = []
    for node_id, node in _nodes(wf):
        if node.get("class_type") not in TEXT_NODES:
            continue
        t = _title(node)
        if any(t == x or t.startswith(x) for x in NEGATIVE_TITLES):
            negative = node_id
        elif any(t == x or t.startswith(x) for x in POSITIVE_TITLES):
            positive = node_id
        else:
            kandidaten.append(node_id)

    # Ohne sprechende Titel: der erste Textknoten ist positiv, der zweite negativ.
    if positive is None and kandidaten:
        positive = kandidaten.pop(0)
    if negative is None and kandidaten:
        negative = kandidaten.pop(0)
    return positive, negative


def patch_workflow(workflow: dict, *, prompt: str, negative: str, seed: int, style: Style) -> dict:
    """Eine Kopie des Workflows mit den Werten fuer genau dieses Bild."""
    wf = json.loads(json.dumps(workflow))  # tief kopieren

    pos_id, neg_id = _find_text_nodes(wf)
    if pos_id is None:
        raise ImageError(
            "Im Workflow ist kein Textknoten fuer den Prompt zu finden.",
            hint=(
                "Benenne den Knoten in ComfyUI mit Rechtsklick -> Title in 'positive' "
                "bzw. 'negative' um und exportiere den Workflow erneut (Save (API Format))."
            ),
        )
    wf[pos_id]["inputs"]["text"] = prompt
    if neg_id is not None:
        wf[neg_id]["inputs"]["text"] = negative

    gepatcht = {
        "prompt": pos_id, "negative": neg_id,
        "seed": [], "size": [], "lora": [], "steps": [],
    }

    for node_id, node in _nodes(wf):
        cls = node.get("class_type", "")
        inputs = node.setdefault("inputs", {})
        if cls in SAMPLER_NODES:
            for key in ("seed", "noise_seed"):
                if key in inputs:
                    inputs[key] = seed
                    gepatcht["seed"].append(node_id)
            if style.visual.steps and "steps" in inputs:
                inputs["steps"] = style.visual.steps
                gepatcht["steps"].append(node_id)

        if cls in LORA_NODES and style.visual.lora:
            inputs["lora_name"] = style.visual.lora
            for feld in ("strength_model", "strength_clip"):
                if feld in inputs:
                    inputs[feld] = style.visual.lora_strength
            gepatcht["lora"].append(node_id)

        # Die Bildgroesse steckt je nach Modell in verschiedenen Knoten. Welche
        # Groesse hineingehoert, haengt davon ab, wo im Ablauf der Knoten sitzt:
        # vor dem Rechnen das Rechenformat, danach das Ausgabeformat. Die
        # beiden sind nicht dasselbe: SDXL ist auf rund ein Megapixel
        # trainiert, 1080x1920 sind 2,07 MP. Dort verdoppelt es Gliedmassen
        # und verliert die Bildaufteilung -- also kleiner rechnen, dann
        # hochrechnen.
        if isinstance(inputs.get("width"), int | float) and isinstance(
            inputs.get("height"), int | float
        ):
            if cls in SCALE_NODES:
                breite, hoehe = style.visual.width, style.visual.height
            else:
                breite, hoehe = style.visual.rechenformat
            inputs["width"] = breite
            inputs["height"] = hoehe
            gepatcht["size"].append(node_id)

    if style.visual.steps and not gepatcht["steps"]:
        log.warning(
            "visual.steps ist gesetzt, der Workflow hat aber kein Feld dafuer",
            steps=style.visual.steps,
        )
    if not gepatcht["seed"]:
        log.warning("Kein Seed-Feld im Workflow gefunden -- Bilder sind nicht reproduzierbar")
    if not gepatcht["size"]:
        log.warning("Keine Aufloesung im Workflow gefunden -- style.visual.resolution wirkt nicht")
    if style.visual.lora and not gepatcht["lora"]:
        log.warning(
            "visual.lora ist gesetzt, der Workflow hat aber keinen LoRA-Knoten -- "
            "es wirkt nichts",
            lora=style.visual.lora,
            workflow=style.visual.workflow,
        )
    if neg_id is None and style.visual.negative_prompt:
        # Die destillierten Flux-Workflows nullen die negative Bedingung aus.
        log.warning(
            "Der Workflow hat keinen negativen Textknoten -- "
            "visual.negative_prompt aus style.yaml bleibt wirkungslos"
        )
    return wf


# ---------------------------------------------------------------------------
# ComfyUI-Backend
# ---------------------------------------------------------------------------


class ComfyBackend:
    """Schmaler Client fuer die ComfyUI-HTTP-API."""

    name = "comfyui"

    def __init__(self, style: Style):
        self.style = style
        self.base = style.comfy_url.rstrip("/")
        self.timeout_s = float(getattr(style.visual, "timeout_s", QUEUE_TIMEOUT_S))
        self.client_id = str(uuid.uuid4())
        self._workflow: dict | None = None

    def check(self) -> None:
        try:
            r = httpx.get(f"{self.base}/system_stats", timeout=5.0)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise ImageError(
                f"ComfyUI ist unter {self.base} nicht erreichbar.",
                hint=(
                    "Starte ComfyUI mit aktivierter API, oder erzeuge Platzhalterbilder "
                    "mit 'shorts render <projekt> --platzhalter-bilder', um die Montage "
                    "zu pruefen."
                ),
            ) from exc

    @property
    def workflow(self) -> dict:
        if self._workflow is None:
            path = self.style.asset(self.style.visual.workflow)
            if not path.exists():
                raise ImageError(
                    f"Workflow-Vorlage fehlt: {path}",
                    hint=(
                        "In ComfyUI den gewuenschten Workflow bauen und ueber "
                        "'Workflow -> Export (API)' dorthin speichern."
                    ),
                )
            try:
                self._workflow = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise ImageError(f"{path.name} ist kein gueltiges JSON: {exc}") from exc
            if "nodes" in self._workflow:
                raise ImageError(
                    f"{path.name} ist im UI-Format gespeichert, nicht im API-Format.",
                    hint="In ComfyUI 'Export (API)' verwenden, nicht 'Save'.",
                )
        return self._workflow

    def generate(self, *, prompt: str, negative: str, seed: int, out_path: Path) -> Path:
        wf = patch_workflow(
            self.workflow, prompt=prompt, negative=negative, seed=seed, style=self.style
        )
        prompt_id = self._queue(wf)
        history = self._await_result(prompt_id)
        data = self._first_image(history, prompt_id)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(data)
        return out_path

    def _queue(self, workflow: dict) -> str:
        try:
            r = httpx.post(
                f"{self.base}/prompt",
                json={"prompt": workflow, "client_id": self.client_id},
                timeout=30.0,
            )
        except httpx.HTTPError as exc:
            raise ImageError(f"ComfyUI nahm den Auftrag nicht an: {exc}") from exc
        if r.status_code >= 400:
            raise ImageError(
                f"ComfyUI lehnte den Workflow ab (HTTP {r.status_code}): {r.text[:400]}"
            )
        prompt_id = r.json().get("prompt_id")
        if not prompt_id:
            raise ImageError("ComfyUI lieferte keine prompt_id zurueck.")
        return prompt_id

    def _await_result(self, prompt_id: str) -> dict:
        deadline = time.monotonic() + self.timeout_s
        while time.monotonic() < deadline:
            try:
                r = httpx.get(f"{self.base}/history/{prompt_id}", timeout=15.0)
                r.raise_for_status()
            except httpx.HTTPError as exc:
                raise ImageError(f"ComfyUI-Status nicht abrufbar: {exc}") from exc
            data = r.json()
            if prompt_id in data:
                entry = data[prompt_id]
                status = entry.get("status", {})
                if status.get("status_str") == "error":
                    raise ImageError(f"ComfyUI meldet einen Fehler: {json.dumps(status)[:400]}")
                if entry.get("outputs"):
                    return entry
            time.sleep(POLL_INTERVAL_S)
        lage = speicher.lage()
        hinweis = (
            "Das liegt fast immer am Speicher, nicht am Prompt. "
            "Browser und andere Programme schliessen, dann erneut versuchen."
        )
        if lage is not None:
            hinweis = f"{lage.als_satz()}. " + hinweis
        raise ImageError(
            f"ComfyUI wurde bei diesem Bild nach {self.timeout_s:.0f} s nicht fertig.",
            hint=hinweis,
        )

    def _first_image(self, history: dict, prompt_id: str) -> bytes:
        for node_output in history.get("outputs", {}).values():
            for image in node_output.get("images", []):
                params = {
                    "filename": image["filename"],
                    "subfolder": image.get("subfolder", ""),
                    "type": image.get("type", "output"),
                }
                r = httpx.get(f"{self.base}/view", params=params, timeout=60.0)
                r.raise_for_status()
                return r.content
        raise ImageError(f"ComfyUI-Auftrag {prompt_id} lieferte kein Bild.")


# ---------------------------------------------------------------------------
# Platzhalter-Backend
# ---------------------------------------------------------------------------


class ServerBackend:
    """Der eigene Modellserver ueber die OpenAI-Bildschnittstelle.

    Adresse und Schluessel teilt er mit dem Sprachmodell (llm.basis_url,
    LLM_API_KEY). Gemessen am 10.11.2026 mit sw-flux3-klein: rund 8 s je
    Bild statt rund 12 min mit Z-Image auf dem Mac. Ob der Server den Seed
    beachtet, ist nicht geprueft.
    """

    name = "server"

    def __init__(self, style: Style):
        self.style = style
        self.modell = style.visual.server_modell
        self.basis = style.llm.basis_url.rstrip("/")

    def _kopf(self) -> dict:
        from .. import llm

        return {"Authorization": f"Bearer {llm._openai_schluessel()}"}

    def check(self, timeout: float = 20.0) -> None:
        if not self.modell:
            raise ImageError(
                "visual.server_modell ist leer.",
                hint="In style.yaml eintragen, z. B. openai/sw-flux3-klein.",
            )
        if not self.basis:
            raise ImageError("llm.basis_url ist leer -- der Bildserver teilt sie.")
        try:
            r = httpx.get(f"{self.basis}/models", headers=self._kopf(), timeout=timeout)
        except httpx.HTTPError as exc:
            raise ImageError(f"Bildserver nicht erreichbar: {exc}") from exc
        if r.status_code != 200:
            raise ImageError(f"Bildserver antwortet mit HTTP {r.status_code}")
        namen = [m.get("id") for m in r.json().get("data", [])]
        if self.modell not in namen:
            raise ImageError(
                f"Der Server bietet {self.modell!r} nicht an.",
                hint="Angeboten: " + ", ".join(str(n) for n in namen),
            )

    def generate(self, *, prompt: str, negative: str, seed: int, out_path: Path) -> Path:
        import base64
        import io

        from PIL import Image, ImageOps

        try:
            r = httpx.post(
                f"{self.basis}/images/generations",
                headers=self._kopf(),
                timeout=self.style.visual.timeout_s,
                json={
                    "model": self.modell,
                    "prompt": prompt,
                    "size": self.style.visual.server_groesse,
                    "n": 1,
                    "response_format": "b64_json",
                    "seed": seed,
                },
            )
        except httpx.HTTPError as exc:
            raise ImageError(f"Bildserver: {type(exc).__name__}: {exc}") from exc
        if r.status_code != 200:
            raise ImageError(f"Bildserver: HTTP {r.status_code}: {r.text[:200]}")
        try:
            roh = base64.b64decode(r.json()["data"][0]["b64_json"])
            bild = Image.open(io.BytesIO(roh)).convert("RGB")
        except (KeyError, IndexError, ValueError, OSError) as exc:
            raise ImageError(f"Bildserver: Antwort ohne lesbares Bild ({exc})") from exc
        # Auf das Kanalformat: mittig zuschneiden statt verzerren.
        ziel = (self.style.visual.width, self.style.visual.height)
        bild = ImageOps.fit(bild, ziel, method=Image.LANCZOS)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        bild.save(out_path)
        return out_path


class PlaceholderBackend:
    """Deutlich als Platzhalter erkennbare Bilder.

    Kein Ersatz fuer Stufe 5, sondern ein Werkzeug fuer Stufe 6: damit laesst
    sich die Montage samt Sicherheitszonen pruefen, ohne dass eine GPU laeuft.
    Die Bilder sind bewusst haesslich -- sie sollen nie versehentlich in einem
    fertigen Video landen.
    """

    name = "platzhalter"

    def __init__(self, style: Style):
        self.style = style

    def check(self) -> None:
        log.warning("Platzhalterbilder -- nicht zur Veroeffentlichung geeignet")

    def generate(self, *, prompt: str, negative: str, seed: int, out_path: Path) -> Path:
        from PIL import Image, ImageDraw

        from ..render_text import load_font

        w, h = self.style.visual.width, self.style.visual.height
        # Farbe deterministisch aus dem Seed, damit die Segmente unterscheidbar sind.
        base = (
            60 + (seed * 37) % 120,
            60 + (seed * 61) % 120,
            60 + (seed * 89) % 120,
        )
        img = Image.new("RGB", (w, h), base)
        draw = ImageDraw.Draw(img)

        # Diagonale Schraffur -- auf einen Blick als Platzhalter erkennbar.
        for x in range(-h, w, 60):
            draw.line([(x, 0), (x + h, h)], fill=tuple(min(255, c + 25) for c in base), width=14)

        font = load_font(self.style, 46)
        klein = load_font(self.style, 34)
        draw.text((60, 80), "PLATZHALTER", font=font, fill=(255, 255, 255))
        draw.text((60, 150), f"seed {seed}", font=klein, fill=(235, 235, 235))

        y = h // 2 - 100
        for line in _wrap_plain(prompt, 34):
            draw.text((60, y), line, font=klein, fill=(245, 245, 245))
            y += 46

        out_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(out_path)
        return out_path


def _wrap_plain(text: str, width: int) -> list[str]:
    lines, current = [], ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and len(candidate) > width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines[:12]


# ---------------------------------------------------------------------------
# Stufe
# ---------------------------------------------------------------------------


# Ergebnis der letzten Serverpruefung je (Adresse, Modell): (Zeitpunkt, Grund).
# Die Oberflaeche fragt bei jedem Seitenaufruf; ohne Zwischenspeicher hinge
# jede Seite bei einem toten Server an der Wartezeit.
_SERVERSTAND: dict[tuple[str, str], tuple[float, str | None]] = {}
SERVERSTAND_GUELTIG_S = 60.0


def server_pruefen(style: Style, *, timeout: float = 3.0, frisch: bool = False) -> str | None:
    """None, wenn der Bildserver das Modell anbietet -- sonst der Grund."""
    from ..errors import ShortsError

    schluessel = (style.llm.basis_url, style.visual.server_modell)
    jetzt = time.monotonic()
    alt = _SERVERSTAND.get(schluessel)
    if alt and not frisch and jetzt - alt[0] < SERVERSTAND_GUELTIG_S:
        return alt[1]
    backend = ServerBackend(style)
    try:
        backend.check(timeout=timeout)
        grund = None
    except ShortsError as exc:  # auch ConfigError: kein Schluessel
        grund = exc.message
    _SERVERSTAND[schluessel] = (jetzt, grund)
    return grund


def get_backend(style: Style, *, placeholder: bool = False, quelle: str | None = None):
    """Die Bildquelle. Mit ``visual.quelle: server`` der eigene Modellserver,
    und wenn der nicht antwortet, ComfyUI auf dem Mac.

    Wer ``quelle="server"`` ausdruecklich verlangt, bekommt keinen Rueckfall,
    sondern den Fehler -- dann ist genau dieser Server gemeint.
    """
    if placeholder:
        return PlaceholderBackend(style)
    if (quelle or style.visual.quelle) == "server":
        grund = server_pruefen(style)
        if grund is None:
            return ServerBackend(style)
        if quelle == "server":
            raise ImageError(f"Bildserver nicht nutzbar: {grund}")
        log.warning("Bildserver nicht erreichbar -- Rueckfall auf ComfyUI", grund=grund)
    return ComfyBackend(style)


def aktuelle_modelle(style: Style) -> set[str]:
    """Bilder dieser Modelle gelten als aktuell (Nachtlauf, Oberflaeche)."""
    modelle = {style.visual.model}
    if style.visual.quelle == "server" and style.visual.server_modell:
        modelle.add(style.visual.server_modell)
    return modelle


def bildquelle_erreichbar(style: Style) -> str | None:
    """Name der Quelle, die jetzt Bilder machen kann -- None, wenn keine."""
    if style.visual.quelle == "server" and server_pruefen(style) is None:
        return "Server"
    try:
        r = httpx.get(f"{style.comfy_url.rstrip('/')}/system_stats", timeout=1.0)
        if r.status_code < 400:
            return "ComfyUI"
    except httpx.HTTPError:
        pass
    return None


def modell_von(backend, style: Style) -> str:
    """Welches Modell die Bilder dieses Backends macht -- fuer images.json.

    Der Nachtlauf vergleicht diesen Namen mit visual.model und laesst
    Projekte mit fremdem Modell in Ruhe; der Name muss also stimmen.
    """
    return getattr(backend, "modell", None) or style.visual.model


# ---------------------------------------------------------------------------
# Vorschaubild
# ---------------------------------------------------------------------------

# Der Seed des Vorschaubilds. Segmente belegen 1..n, deshalb liegt es auf 0 --
# so aendert eine andere Segmentzahl das Vorschaubild nicht.
THUMBNAIL_SEGMENT = 0


def _umbrechen(text: str, max_zeichen: int) -> list[str]:
    """Gierig auf Wortgrenzen umbrechen. Ein einzelnes zu langes Wort bleibt."""
    zeilen: list[str] = []
    aktuell = ""
    for wort in text.split():
        versuch = f"{aktuell} {wort}".strip()
        if aktuell and len(versuch) > max_zeichen:
            zeilen.append(aktuell)
            aktuell = wort
        else:
            aktuell = versuch
    if aktuell:
        zeilen.append(aktuell)
    return zeilen


def text_aufsetzen(
    motiv, text: str, style: Style, *, groesse: float | None = None, hoehe: float | None = None
):
    """Die gute Nachricht als Zeile ins obere Bilddrittel.

    Oben, weil das Logo unten sitzt. Farben und Kontur kommen aus der
    Typografie des Kanals -- der Satz soll aussehen wie die Untertitel im
    Video, nur groesser.

    ``groesse`` und ``hoehe`` ersetzen ``thumbnail_text_groesse`` und
    ``thumbnail_text_oben`` -- fuer kurze Tafeln wie "Platz 1", die groesser
    und tiefer stehen duerfen als ein ganzer Satz.
    """
    from PIL import ImageDraw

    from ..render_text import _text_size, load_font

    b = style.branding
    typo = style.typography
    zeichen = load_font(style, round(motiv.width * (groesse or b.thumbnail_text_groesse)))
    draw = ImageDraw.Draw(motiv, "RGBA")

    zeilen = _umbrechen(" ".join(text.split()), b.thumbnail_text_max_zeichen)
    groessen = [_text_size(draw, z, zeichen) for z in zeilen]
    zeilenhoehe = round(max(h for _, h in groessen) * 1.30)
    polster = round(zeilenhoehe * 0.22)
    # Der Kasten -- nicht die Schrift -- muss unter der Sicherheitszone
    # beginnen. Sonst schneidet YouTube die erste Zeile an.
    _, zone_oben, _, _ = style.safe_zones.box_px(motiv.width, motiv.height)
    oben = max(round(motiv.height * (hoehe or b.thumbnail_text_oben)), zone_oben + polster)

    if b.thumbnail_text_box_deckkraft > 0:
        breiteste = max(w for w, _ in groessen)
        draw.rounded_rectangle(
            [
                motiv.width // 2 - breiteste // 2 - polster,
                oben - polster,
                motiv.width // 2 + breiteste // 2 + polster,
                oben + zeilenhoehe * len(zeilen) + polster,
            ],
            radius=round(polster * 1.2),
            fill=(*typo.rgb("box"), round(b.thumbnail_text_box_deckkraft * 255)),
        )

    for n, (zeile, (breite, _)) in enumerate(zip(zeilen, groessen, strict=True)):
        draw.text(
            (motiv.width // 2 - breite // 2, oben + n * zeilenhoehe),
            zeile,
            font=zeichen,
            fill=(*typo.rgb("overlay"), 255),
            stroke_width=max(2, round(motiv.width * 0.004)),
            stroke_fill=(*typo.rgb("outline"), 255),
        )
    return motiv


def vorschaubild_bauen(bild_pfad: Path, ziel: Path, style: Style, text: str | None = None) -> Path:
    """Motiv beschriften und das Kanallogo in eine Ecke setzen.

    Groesse, Rand, Ecke und Schriftwerte stehen in style.yaml. Ohne
    hinterlegtes Logo entsteht das Bild trotzdem -- ein fehlendes Logo ist
    kein Grund, kein Vorschaubild zu haben.
    """
    from PIL import Image, ImageFilter

    motiv = Image.open(bild_pfad).convert("RGBA")
    if text:
        motiv = text_aufsetzen(motiv, text, style)
    logo = (
        style.asset_if_exists(style.branding.logo) if style.branding.thumbnail_logo else None
    )
    if logo is None:
        if style.branding.thumbnail_logo:
            log.warning(
                "Kein Logo hinterlegt -- Vorschaubild bleibt ohne Marke",
                erwartet=style.branding.logo,
            )
        ziel.parent.mkdir(parents=True, exist_ok=True)
        motiv.convert("RGB").save(ziel)
        return ziel

    marke = Image.open(logo).convert("RGBA")
    breite = round(motiv.width * style.branding.thumbnail_logo_breite)
    hoehe = round(marke.height * breite / marke.width)
    marke = marke.resize((breite, hoehe), Image.LANCZOS)

    # Die Ecke der *Sicherheitszone*, nicht die des Bildes. Das Vorschaubild
    # wird genauso ueberlagert wie das Video: unten Titel und Beschreibung,
    # rechts die Buttonleiste. Am Bildrand ausgerichtet lag das Logo 437 px
    # unter der Zone und verschwand dort.
    x0, y0, x1, y1 = style.safe_zones.box_px(motiv.width, motiv.height)
    rand = round(motiv.width * style.branding.thumbnail_logo_rand)
    ecke = style.branding.thumbnail_logo_ecke
    x = x0 + rand if ecke.endswith("links") else x1 - breite - rand
    y = y0 + rand if ecke.startswith("oben") else y1 - hoehe - rand
    x = max(0, min(x, motiv.width - breite))
    y = max(0, min(y, motiv.height - hoehe))

    # Kontur hinter dem Logo. Das Motiv kann jede Farbe haben -- ohne sie
    # verschwindet der dunkelgruene Schriftzug im Laub. Sie waechst nach
    # aussen, der sichtbare Rand zum Bildrand bleibt deshalb gleich.
    kontur = round(breite * style.branding.thumbnail_logo_kontur)
    if kontur > 0:
        gepolstert = Image.new("RGBA", (breite + 2 * kontur, hoehe + 2 * kontur), (0, 0, 0, 0))
        gepolstert.alpha_composite(marke, (kontur, kontur))
        rings = gepolstert.getchannel("A").filter(ImageFilter.MaxFilter(2 * kontur + 1))
        rings = rings.filter(ImageFilter.GaussianBlur(kontur / 2))
        halo = Image.new("RGBA", gepolstert.size, (*style.branding.kontur_rgb(), 255))
        halo.putalpha(rings)
        halo.alpha_composite(gepolstert)
        marke, x, y = halo, x - kontur, y - kontur

    motiv.alpha_composite(marke, (x, y))
    ziel.parent.mkdir(parents=True, exist_ok=True)
    motiv.convert("RGB").save(ziel)
    return ziel


def eintrag_merken(project: Project, eintrag: RenderedImage) -> None:
    """Einen einzelnen Eintrag in images.json einfuegen oder ersetzen.

    Auch das Vorschaubild wird verzeichnet (Segmentnummer 0). Sonst waere es
    das einzige Bild, dessen Seed nirgends steht -- und damit das einzige, das
    sich nicht gezielt wiederherstellen laesst.
    """
    bestehend: dict[int, RenderedImage] = {}
    if project.images_file.exists():
        bestehend = {i.segment_index: i for i in project.read_images()}
    bestehend[eintrag.segment_index] = eintrag
    project.write_images([bestehend[k] for k in sorted(bestehend)])


def thumbnail(
    script: Script,
    project: Project,
    style: Style,
    *,
    placeholder: bool = False,
    variante: int = 0,
    backend=None,
) -> Path:
    """Das Vorschaubild erzeugen, beschriften und das Logo daraufsetzen."""
    # Rueckfall auf das Motiv des Hooks. Skripte aus der Zeit vor dem Feld
    # haetten sonst nie ein Vorschaubild -- und ein Video ohne ist im Feed
    # schlechter dran als eines mit einem nur zweitbesten Motiv. Der Hook ist
    # dafuer die naheliegende Wahl: Sein Bild soll ohnehin Aufmerksamkeit
    # holen.
    motiv = script.thumbnail_prompt
    if not motiv:
        motiv = script.segments[0].image_prompt
        log.warning(
            "Kein thumbnail_prompt im Skript -- Motiv des ersten Segments genommen",
            hinweis="Ein eigener Prompt wirkt besser: Feld im Skript ergaenzen",
            ersatz=motiv,
        )

    if backend is None:
        backend = get_backend(style, placeholder=placeholder)
        backend.check()

    prompt = style.visual.full_prompt(motiv)
    seed = style.visual.seed_for(THUMBNAIL_SEGMENT, variante)
    log.info("Vorschaubild", seed=seed, variante=variante)
    backend.generate(
        prompt=prompt,
        negative=style.visual.negative_prompt,
        seed=seed,
        out_path=project.thumbnail_roh,
    )
    eintrag_merken(
        project,
        RenderedImage(
            segment_index=THUMBNAIL_SEGMENT,
            path=str(project.thumbnail.relative_to(project.path)),
            prompt=prompt,
            seed=seed,
            model=modell_von(backend, style),
            backend=backend.name,
        ),
    )
    # Ohne eigenen Satz der Titel: Er ist fuer genau diesen Zweck geschrieben.
    satz = script.thumbnail_text or script.title
    ziel = vorschaubild_bauen(project.thumbnail_roh, project.thumbnail, style, text=satz)
    log.info("Vorschaubild fertig", datei=ziel.name, text=satz)
    return ziel


def run(
    script: Script,
    project: Project,
    style: Style,
    *,
    placeholder: bool = False,
    only: list[int] | None = None,
    mit_thumbnail: bool | None = None,
    variante: int = 0,
    on_cost=None,
    backend=None,
) -> list[RenderedImage]:
    """Stufe 5. ``only`` erlaubt, einzelne Bilder nachzuziehen.

    Das Vorschaubild entsteht im vollen Durchlauf mit. Beim Nachziehen
    einzelner Segmente bleibt es unberuehrt -- sonst kostet jede Korrektur an
    einem Segment ein zusaetzliches Bild. ``mit_thumbnail`` erzwingt beides.
    """
    if backend is None:
        backend = get_backend(style, placeholder=placeholder)
        backend.check()
    if mit_thumbnail is None:
        mit_thumbnail = only is None

    ziel = [s for s in script.segments if only is None or s.index in only]
    log.info("Stufe 5: Bildgenerierung", backend=backend.name, bilder=len(ziel))

    # Einmal hinsehen, bevor es lange dauert. Ein Lauf mit vollem Swap braucht
    # 440 statt 280 Sekunden je Bild und laeuft danach in den Zeitueberlauf --
    # der meldet dann, ComfyUI habe nicht geantwortet, was am eigentlichen
    # Grund vorbeizeigt.
    if backend.name == "comfyui":
        speicher.warne_wenn_knapp("Die Bildgenerierung")

    # Vorhandene Eintraege behalten, wenn nur einzelne Bilder erneuert werden.
    bestehend: dict[int, RenderedImage] = {}
    if only is not None and project.images_file.exists():
        bestehend = {i.segment_index: i for i in project.read_images()}

    ergebnis: dict[int, RenderedImage] = dict(bestehend)

    for seg in ziel:
        prompt = style.visual.full_prompt(seg.image_prompt)
        out_path = project.segment_image(seg.index)
        letzter: Exception | None = None

        for versuch in range(1, style.visual.retries + 1):
            # Bei einem Fehlschlag den Seed variieren -- oft haengt es genau daran.
            seed = style.visual.seed_for(seg.index, variante) + (versuch - 1) * 1000
            t0 = time.monotonic()
            try:
                backend.generate(
                    prompt=prompt,
                    negative=style.visual.negative_prompt,
                    seed=seed,
                    out_path=out_path,
                )
            except ImageError as exc:
                letzter = exc
                log.warning(
                    "Bild fehlgeschlagen", segment=seg.index, versuch=versuch, grund=str(exc)
                )
                continue

            dauer = time.monotonic() - t0
            if on_cost is not None:
                from datetime import datetime

                from ..models import CostEntry

                on_cost(
                    CostEntry(
                        stage="images",
                        kind="gpu",
                        detail=f"{backend.name}/{modell_von(backend, style)}",
                        seconds=dauer,
                        at=datetime.now(),
                    )
                )
            ergebnis[seg.index] = RenderedImage(
                segment_index=seg.index,
                path=str(out_path.relative_to(project.path)),
                prompt=prompt,
                seed=seed,
                model=modell_von(backend, style),
                backend=backend.name,
                attempts=versuch,
            )
            log.debug("Bild erzeugt", segment=seg.index, seed=seed, sekunden=round(dauer, 1))
            break
        else:
            # Was schon da ist, ist nicht verloren -- es liegt auf der Platte.
            # Der Hinweis nennt deshalb den Befehl, der nur den Rest nachholt:
            # Ein voller Durchlauf wuerde vier bis fuenf Minuten je bereits
            # fertigem Bild verschenken.
            fertig = [i for i in sorted(ergebnis) if i != THUMBNAIL_SEGMENT]
            offen = [s.index for s in ziel if s.index not in ergebnis]
            hinweis = (
                "Pruefe den ComfyUI-Log. Der Workflow oder das Modell passt womoeglich nicht."
            )
            if fertig:
                hinweis = (
                    f"{len(fertig)} von {len(ziel)} Bildern liegen schon vor und bleiben. "
                    f"Nur den Rest nachholen mit:\n"
                    f"  shorts redo-images {project.path.name} "
                    f"--segmente {','.join(str(i) for i in offen)}"
                )
            raise ImageError(
                f"Bild fuer Segment {seg.index} auch nach {style.visual.retries} Versuchen "
                f"nicht erzeugt: {letzter}",
                hint=hinweis,
            )

    # Der Eintrag des Vorschaubilds (Nummer 0) steht in derselben Datei und
    # bleibt erhalten, zaehlt aber nicht als Segmentbild.
    alle = [ergebnis[i] for i in sorted(ergebnis)]
    project.write_images(alle)
    bilder = [b for b in alle if b.segment_index != THUMBNAIL_SEGMENT]

    # Nach dem Schreiben, nicht davor: Das Vorschaubild traegt sich selbst in
    # dieselbe Datei ein, und write_images wuerde den Eintrag sonst gleich
    # wieder ueberschreiben.
    if mit_thumbnail:
        thumbnail(script, project, style, variante=variante, backend=backend)

    log.info("Stufe 5 fertig", bilder=len(bilder), backend=backend.name)
    return bilder
