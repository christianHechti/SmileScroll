"""style.yaml -- die einzige Quelle des Kanalcharakters.

Alles, was den Stil bestimmt, wird hier eingelesen und validiert. Der Rest des
Codes liest nur noch aus diesem Objekt. Wenn irgendwo im Code eine Farbe, eine
Schriftgroesse oder eine Zoomstufe als Literal auftaucht, ist das ein Fehler.
"""

from __future__ import annotations

import os
from datetime import date
from functools import cached_property
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

DEFAULT_STYLE_FILE = "style.yaml"


class ChannelCfg(BaseModel):
    name: str = ""
    language: str = "de"
    # Ein Satz, der unter jeder Beschreibung steht -- etwa der Hinweis auf die
    # Website. Leer laesst ihn weg.
    unterstuetzung: str = ""
    # Hashtags, die unter jedem Video stehen, vor denen des Skripts. Ohne '#'.
    hashtags: list[str] = []

    @field_validator("hashtags")
    @classmethod
    def _ohne_raute(cls, v: list[str]) -> list[str]:
        return [h.strip().lstrip("#") for h in v if h.strip().lstrip("#")]


class VoiceCfg(BaseModel):
    # Ohne Angabe: selbst sprechen -- das geht auf jedem Rechner ohne Zutun.
    engine: str = "aufnahmen"
    # Nur fuer engine 'macos_say': der Name der Systemstimme. Leer: Anna.
    model: str = ""
    speed: float = Field(default=1.0, gt=0)
    pause_between_segments_ms: int = Field(default=250, ge=0)
    pause_before_punchline_ms: int = Field(default=700, ge=0)
    # Tempo nur fuer die Pointe, 1.0 laesst sie, wie sie ist. Gedehnt wird die
    # fertige Aufnahme (ffmpeg atempo, Tonhoehe bleibt) -- auch die geklonte
    # Stimme, die selbst kein Tempo kennt. Gemessen wird danach, die Timecodes
    # stammen also weiter aus der echten Laenge.
    pointe_tempo: float = Field(default=1.0, ge=0.5, le=2.0)
    # Nur fuer engine 'aufnahmen': ein fester Ordner statt <projekt>/aufnahmen/.
    # Leer lassen, wenn die Aufnahmen beim jeweiligen Projekt liegen sollen.
    recordings_dir: str = ""
    # Stille vorn und hinten bei jeder neuen Aufnahme messen und als
    # Zuschnitt eintragen -- bevor das Video von selbst gebaut wird.
    stille_automatisch: bool = True
    # Nur fuer engine 'klon': Qwen3-TTS ueber mlx-audio in eigenem Python
    # (werkzeuge/stimmklon.py). Referenz ist eine eigene Aufnahme, der Text
    # ihr Wortlaut -- Wort fuer Wort, sonst stolpert der Klon.
    klon_python: str = "~/stimmklon/.venv/bin/python"
    klon_modell: str = "mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit"
    klon_referenz: str = "assets/stimme/referenz.wav"
    klon_referenz_text: str = ""
    klon_sprache: str = "german"
    klon_seed: int = 0
    # Streuung beim Sprechen. Leer: der Wert des Modells (0,9 laut
    # generation_config.json). Hoeher heisst mehr Bewegung in der Betonung,
    # aber auch mehr Versprecher -- nur nach Hoervergleich aendern.
    klon_temperatur: float | None = Field(default=None, gt=0, le=2)
    # Eine eigene Referenz nur fuer die Pointe. Der Klon ahmt die Sprechweise
    # seiner Referenz nach -- aus getragen gesprochenen Schlusssaetzen wird
    # ein getragener Schlusssatz. Leer: dieselbe Referenz wie alle Segmente.
    klon_pointe_referenz: str = ""
    klon_pointe_referenz_text: str = ""

    @property
    def pause_between_s(self) -> float:
        return self.pause_between_segments_ms / 1000.0

    @property
    def pause_before_punchline_s(self) -> float:
        return self.pause_before_punchline_ms / 1000.0


# Abstand zwischen zwei Varianten desselben Bildes im Seed-Raum. Kein
# Stilmerkmal, sondern eine technische Groesse: Er muss groesser sein als der
# Sprung bei Wiederholungen (1000) und groesser als die Zahl der Segmente,
# damit sich Varianten und Nachbarsegmente nicht in die Quere kommen.
VARIANTEN_ABSTAND = 10_000


class VisualCfg(BaseModel):
    model: str = "flux2-klein-4b-distilled"
    comfy_url: str = "http://127.0.0.1:8188"
    workflow: str = "workflows/flux2_klein_4b_distilled.json"
    base_seed: int = 0
    resolution: tuple[int, int] = (1080, 1920)
    # In welcher Groesse das Modell rechnet. Leer lassen (0, 0) heisst: dieselbe
    # wie resolution. SDXL braucht hier etwas anderes -- es ist auf rund ein
    # Megapixel trainiert, 1080x1920 sind 2,07 MP. Ausserhalb seines Bereichs
    # verdoppelt es Gliedmassen und verliert die Bildaufteilung. Der Workflow
    # rechnet dann klein und skaliert am Ende auf resolution hoch.
    generate_resolution: tuple[int, int] = (0, 0)
    # Stil-LoRA und seine Staerke. Beides sind Stilmerkmale und gehoeren
    # deshalb hierher, nicht in den Workflow.
    lora: str = ""
    lora_strength: float = Field(default=0.8, ge=0, le=2)
    # Schrittzahl und CFG haengen am Modell und stehen deshalb im Workflow.
    retries: int = Field(default=3, ge=1)
    # Wie lange auf ein einzelnes Bild gewartet wird. Auf 16 GB dauert ein
    # Bild rund vier Minuten -- bei knappem Speicher auch sieben.
    timeout_s: float = Field(default=600.0, gt=0)
    # Steht vor der Bildbeschreibung. Z-Image gewichtet den Anfang des
    # Prompts: Mit dem Stil nur hinten malte es Autos als Foto.
    style_prefix: str = ""
    style_suffix: str = ""
    negative_prompt: str = ""
    # Woher die Bilder kommen: 'comfyui' rechnet lokal (Workflow oben),
    # 'server' fragt den eigenen Modellserver (dieselbe Adresse und derselbe
    # Schluessel wie llm.basis_url / LLM_API_KEY, OpenAI-Bildschnittstelle).
    quelle: Literal["comfyui", "server"] = "comfyui"
    server_modell: str = ""
    # Was der Server liefert; danach wird auf 'resolution' zugeschnitten.
    server_groesse: str = "1024x1792"

    @field_validator("style_prefix", "style_suffix", "negative_prompt")
    @classmethod
    def _collapse(cls, v: str) -> str:
        return " ".join(v.split())

    @property
    def rechenformat(self) -> tuple[int, int]:
        """Die Groesse, in der gerechnet wird -- ohne eigene Angabe die Ausgabe."""
        breite, hoehe = self.generate_resolution
        return (breite, hoehe) if breite > 0 and hoehe > 0 else self.resolution

    @property
    def width(self) -> int:
        return self.resolution[0]

    @property
    def height(self) -> int:
        return self.resolution[1]

    # Wie viele Rauschabbau-Schritte der Sampler rechnet. Ein Qualitaets- und
    # damit Kanalmerkmal, deshalb hier und nicht in der Workflow-Datei -- die
    # ist ein Export aus ComfyUI und wird ohnehin gepatcht. 0 laesst den Wert
    # aus dem Workflow stehen.
    steps: int = Field(default=0, ge=0)

    def seed_for(self, segment_index: int, variante: int = 0) -> int:
        """Deterministisch je Bild -- reproduzierbar und stilnah.

        ``variante`` holt ein anderes Bild zum selben Prompt. Ohne sie liefert
        ein zweiter Lauf byteweise dasselbe Bild: Gleicher Seed, gleicher
        Prompt, gleiches Ergebnis. Das ist der Sinn des festen Seeds -- aber
        wer 'neu bauen' drueckt, will meist etwas anderes sehen.

        Der Abstand ist gross genug, dass er nicht mit den Wiederholungen
        kollidiert: Die variieren den Seed bei Fehlschlaegen um 1000.
        """
        return self.base_seed + segment_index + variante * VARIANTEN_ABSTAND

    def full_prompt(self, image_prompt: str) -> str:
        parts = [" ".join(image_prompt.split())]
        if self.style_suffix:
            parts.append(self.style_suffix)
        voll = ", ".join(parts)
        return f"{self.style_prefix} {voll}" if self.style_prefix else voll


class TypographyCfg(BaseModel):
    font: str = "assets/fonts/kanal.ttf"
    font_name: str = "Kanal"
    # Greift nur, solange die Kanalschrift nicht hinterlegt ist. Der Kanal
    # bekommt seinen Charakter erst mit einer eigenen Schrift.
    font_fallbacks: list[str] = Field(
        default_factory=lambda: [
            "/System/Library/Fonts/Avenir Next.ttc",
            "/System/Library/Fonts/HelveticaNeue.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
    )
    size_px: int = Field(default=64, gt=0)
    overlay_color: str = "#F2E8D5"
    outline_color: str = "#1A1A1A"
    box_color: str = "#000000"
    box_opacity: float = Field(default=0.45, ge=0, le=1)
    shadow: bool = True
    max_lines: int = Field(default=2, ge=1)
    max_chars_per_line: int = Field(default=30, gt=0)
    position: str = "middle_band"
    # Farbe des gerade gesprochenen Wortes, wenn wort_hervorhebung an ist.
    akzent_color: str = "#FACB02"
    # Wort-fuer-Wort-Hervorhebung in den eingebrannten Untertiteln. Der Blick
    # folgt dann dem aktiven Wort, statt einen Block zu ueberfliegen.
    #
    # ACHTUNG: Die Wortzeiten sind geschaetzt, nicht gemessen -- innerhalb
    # einer Einblendung nach Wortlaenge aufgeteilt. Siehe subtitles.wort_cues.
    # SRT und ASS bleiben grob, nur die eingebrannte Ebene wird fein.
    wort_hervorhebung: bool = False

    @field_validator("overlay_color", "outline_color", "box_color", "akzent_color")
    @classmethod
    def _hex(cls, v: str) -> str:
        s = v.strip()
        if not s.startswith("#") or len(s) != 7:
            raise ValueError(f"Farbe muss als #RRGGBB angegeben sein, ist {v!r}")
        int(s[1:], 16)
        return s.upper()

    def rgb(self, which: str = "overlay") -> tuple[int, int, int]:
        c = {
            "overlay": self.overlay_color,
            "outline": self.outline_color,
            "box": self.box_color,
            "akzent": self.akzent_color,
        }[which]
        return (int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16))


class SafeZonesCfg(BaseModel):
    """Anteile der Bildkanten. Der wichtigste Block der ganzen Datei.

    TikTok legt rechts die Buttonleiste und unten Beschreibung plus Nutzername
    ueber das Video, YouTube unten Fortschrittsbalken und Kanalnamen.
    """

    top: float = Field(default=0.10, ge=0, lt=1)
    bottom: float = Field(default=0.75, gt=0, le=1)
    right: float = Field(default=0.82, gt=0, le=1)
    left: float = Field(default=0.05, ge=0, lt=1)
    debug_overlay: bool = False

    @model_validator(mode="after")
    def _sane(self) -> SafeZonesCfg:
        if self.top >= self.bottom:
            raise ValueError("safe_zones.top muss kleiner als bottom sein")
        if self.left >= self.right:
            raise ValueError("safe_zones.left muss kleiner als right sein")
        return self

    def box_px(self, width: int, height: int) -> tuple[int, int, int, int]:
        """(x0, y0, x1, y1) des erlaubten Textbereichs in Pixeln."""
        return (
            round(self.left * width),
            round(self.top * height),
            round(self.right * width),
            round(self.bottom * height),
        )


class RenderCfg(BaseModel):
    fps: int = Field(default=30, gt=0)
    kenburns_zoom: tuple[float, float] = (1.0, 1.08)
    transition_ms: int = Field(default=250, ge=0)
    punchline_hard_cut: bool = True
    codec: str = "libx264"
    crf: int = Field(default=20, ge=0, le=51)
    preset: str = "medium"
    endcard_duration_s: float = Field(default=2.0, ge=0)
    # Wie viele Einstellungen aus *einem* Bild geschnitten werden. 1 laesst
    # alles wie bisher. 2 halbiert die Standzeit je Einstellung, ohne dass ein
    # zusaetzliches Bild gerechnet werden muss -- dasselbe Motiv, anderer
    # Ausschnitt, harter Schnitt dazwischen.
    einstellungen_je_bild: int = Field(default=1, ge=1, le=4)
    # Ob die Zoomrichtung von Einstellung zu Einstellung wechselt. True war
    # die urspruengliche Annahme -- gegen Monotonie. Herauszoomen wirkt aber
    # wie ein Rueckzug aus dem Bild; False laesst jede Einstellung
    # hineinfahren, der Schnitt setzt sie zurueck.
    kenburns_wechselt: bool = True
    # Ob die Endcard ein eigenes Standbild ist. False laesst den Abspann ueber
    # dem letzten Bild laufen: gleiche Laenge, gleicher gesprochener Satz,
    # gleiches Logo -- aber Bewegung statt Standbild. Gemessen sind das 9 bis
    # 10 Prozent der Laufzeit, und genau dort wischen die meisten weg.
    endcard_als_standbild: bool = True
    # Luft nach dem letzten gesprochenen Wort, wenn es keinen Abspann gibt.
    # Nach dem letzten Segment ist die Pause 0, das Video endete sonst exakt
    # beim letzten Audio-Sample -- bei eng zugeschnittenen Aufnahmen klingt
    # der Schlusskonsonant dann abgerissen. Das ist keine Standzeit, sondern
    # der Unterschied zwischen einem Schnitt und einem Abriss. 0 schaltet es ab.
    ausklang_s: float = Field(default=0.25, ge=0)
    # Kuerzer als das wird nicht geteilt. Unter rund zwei Sekunden erkennt
    # niemand mehr, was auf dem Bild ist -- dann wirkt der Schnitt hektisch
    # statt lebendig.
    mindestlaenge_einstellung_s: float = Field(default=2.0, gt=0)
    # Ein harter Schnitt im ersten Bild nach so vielen Sekunden: gleiches
    # Bild, danach eine Nahaufnahme. 0 schaltet es ab. Gilt nur fuer das
    # erste Segment und geht dort einstellungen_je_bild vor.
    erster_schnitt_s: float = Field(default=0.0, ge=0)
    # Zoomfahrt der Nahaufnahme nach dem ersten Schnitt. Beginnt sie ueber
    # dem Ende der ersten Einstellung, springt der Schnitt nach vorn statt
    # zurueck -- der Ruck zurueck war der Grund, einstellungen_je_bild
    # wieder auf 1 zu stellen.
    erster_schnitt_zoom: tuple[float, float] = (1.30, 1.45)
    # So lange muss die Nahaufnahme mindestens stehen, sonst kein Schnitt.
    # Kuerzer als mindestlaenge_einstellung_s erlaubt: Das Motiv ist schon
    # erkannt, die Nahaufnahme zeigt dasselbe.
    erster_schnitt_rest_min_s: float = Field(default=1.0, gt=0)
    # Was zwischen zwei Bildern passiert.
    #
    #   blende  Kreuzblende, beide Bilder liegen kurz uebereinander
    #   wisch   das neue Bild schiebt das alte aus dem Rahmen
    #   hart    Schnitt ohne Uebergang; transition_ms wird dann nicht benutzt
    #
    # Die Kreuzblende hat einen Nebeneffekt, der am Zoom haengt: Jedes Bild
    # faehrt von kenburns_zoom[0] auf [1] und das naechste beginnt wieder
    # vorn. Waehrend einer Blende sieht man beide Groessen uebereinander, das
    # wirkt wie ein Ruck zurueck. Beim Wisch liegt nichts uebereinander.
    uebergang: Literal["blende", "wisch", "hart"] = "blende"
    # Die Richtung des Wischers. 'slide' schiebt beide Bilder, 'wipe' laesst
    # nur die Kante wandern. Senkrecht (up/down) sieht der Wischgeste im Feed
    # zum Verwechseln aehnlich -- deshalb waagerecht als Vorgabe.
    wisch_art: Literal[
        "slideleft", "slideright", "slideup", "slidedown",
        "wipeleft", "wiperight", "wipeup", "wipedown",
    ] = "slideleft"

    @property
    def transition_s(self) -> float:
        """Die Dauer des Uebergangs. Beim harten Schnitt gibt es keine."""
        if self.uebergang == "hart":
            return 0.0
        return self.transition_ms / 1000.0

    @property
    def xfade_name(self) -> str:
        """Der ffmpeg-Name des Uebergangs fuer den xfade-Filter."""
        return "fade" if self.uebergang == "blende" else self.wisch_art

    @model_validator(mode="after")
    def _zoom(self) -> RenderCfg:
        lo, hi = self.kenburns_zoom
        if lo <= 0 or hi < lo:
            raise ValueError(
                f"render.kenburns_zoom muss aufsteigend und positiv sein, ist {(lo, hi)}"
            )
        return self


class AudioCfg(BaseModel):
    music_bed: str = "assets/music/bed_01.wav"
    music_gain_db: float = -12.0
    ducking: bool = True
    target_lufs: float = -14.0
    music_stops_at_punchline: bool = True
    # Hochpass auf dem Musikbett. Unter der Sprechstimme erzeugt Bass ein
    # Brummen, und Ducking hilft nicht -- es senkt alle Baender gleich.
    music_highpass_hz: int = Field(default=180, ge=0)
    # Namensnennung fuer das Musikstueck. CC-BY verlangt sie, und sie faellt
    # sonst genau dann hinten runter, wenn es darauf ankommt -- beim Upload.
    # Landet in metadata.yaml, direkt in der fertigen Beschreibung.
    music_credit: str = ""
    intro_sting_gain_db: float = -6.0
    # Jede eigene Aufnahme wird vor dem Zusammenfuegen auf diese Lautheit
    # gebracht -- ein fester Verstaerkungsfaktor je Datei, keine Kompression.
    # Sonst springt die Lautstaerke, wo Aufnahmen aus verschiedenen Sitzungen
    # aufeinandertreffen. None schaltet es ab.
    aufnahmen_lufs: float | None = -23.0
    # Der gesprochene Satz auf der Endcard.
    endcard_stimme_gain_db: float = 0.0
    # Luft vor und nach ihm. Der Satz soll nicht auf dem harten Schnitt
    # liegen, und die Endcard soll nicht im selben Moment enden, in dem das
    # letzte Wort verklingt. Der Wert zaehlt zweimal: einmal davor, einmal
    # danach -- und bestimmt damit mit, wie lang die Endcard wird.
    endcard_stimme_versatz_s: float = Field(default=0.25, ge=0)
    # Ein kurzes Geraeusch auf jedem Bildwechsel. Gehoert zum Wischer: Ohne
    # Ton wirkt die Bewegung wie ein Fehler in der Datei, mit Ton wie ein
    # Schnitt. Leer laesst die Schnitte stumm.
    wisch_sound: str = ""
    # Wie laut. Die Endmischung normalisiert auf target_lufs, der Wert wirkt
    # also relativ zum Rest. Leise genug, dass er unter der Stimme bleibt.
    wisch_gain_db: float = -18.0


class StructureCfg(BaseModel):
    target_duration_s: float = Field(default=30.0, gt=0)
    max_duration_s: float = Field(default=32.0, gt=0)
    word_budget: tuple[int, int] = (75, 85)
    segments: tuple[int, int] = (5, 7)

    @model_validator(mode="after")
    def _ranges(self) -> StructureCfg:
        if self.max_duration_s < self.target_duration_s:
            raise ValueError("structure.max_duration_s darf nicht unter target_duration_s liegen")
        if self.word_budget[0] > self.word_budget[1]:
            raise ValueError("structure.word_budget muss aufsteigend sein")
        if self.segments[0] > self.segments[1]:
            raise ValueError("structure.segments muss aufsteigend sein")
        return self


class BrandingCfg(BaseModel):
    intro_sting: str = ""
    endcard_template: str = ""
    # Ein fester Satz, der auf der Endcard gesprochen wird -- jedes Video
    # derselbe. Die Endcard wird so lang, wie die Aufnahme braucht; gemessen
    # per ffprobe, nicht geschaetzt.
    endcard_stimme: str = ""
    # Das Kanallogo, moeglichst als PNG mit Transparenz. Es erscheint zu
    # Beginn ueber dem ersten Bild und auf der Endcard.
    logo: str = ""
    # Wie lange das Logo am Anfang steht, mit einer halben Sekunde Ausblende
    # am Ende. 0 blendet es am Anfang gar nicht ein.
    #
    # Bewusst eine Ueberblendung und keine eigene Logotafel: Bei einem Short
    # entscheidet die erste Sekunde, ob jemand bleibt. Drei Sekunden Logo
    # davor kosten ein Zehntel der Laufzeit, bevor die Nachricht anfaengt.
    logo_intro_s: float = Field(default=3.0, ge=0)
    # Ab wann das Logo am Anfang erscheint, mit kurzer Einblende. Zusammen mit
    # logo_intro_s ergibt das ein Fenster: von logo_start_s bis logo_intro_s.
    # 0 heisst wie bisher: ab dem ersten Bild.
    logo_start_s: float = Field(default=0.0, ge=0)
    # Wie lange der Satz vom Vorschaubild gross im ersten Bild steht.
    # Hoechstens bis zum ersten Bildwechsel -- dessen Zeit kommt aus der
    # gemessenen Timeline. 0 laesst ihn weg.
    erstbild_text_s: float = Field(default=0.0, ge=0)
    # Anteil der Bildbreite, den das Logo einnimmt.
    logo_breite: float = Field(default=0.42, gt=0, le=1)
    # Wo das Logo sitzt. Bei 'mitte' waagerecht zentriert und senkrecht auf
    # logo_hoehe; in einer Ecke zaehlt stattdessen logo_rand. Das Eckenmodell
    # rechnet vom Bildrand aus, nicht von der Sicherheitszone -- es ist die
    # Ecke gemeint, und der Rand ist der Hebel dafuer.
    logo_ecke: Literal[
        "mitte", "oben_links", "oben_rechts", "unten_links", "unten_rechts"
    ] = "mitte"
    # Abstand zum Bildrand in einer Ecke, als Anteil der Bildbreite.
    logo_rand: float = Field(default=0.03, ge=0, lt=0.5)
    # Nur bei 'mitte': Mitte des Logos als Anteil der Bildhoehe. In einer Ecke
    # wirkungslos -- dort ergibt sich die Hoehe aus Rand und Logogroesse.
    logo_hoehe: float = Field(default=0.18, gt=0, lt=1)

    # Das Logo auf dem Vorschaubild -- klein und aus dem Weg, das Motiv soll
    # wirken. Eigene Werte, weil im Video ganz andere Groessen gelten.
    # Aus, und das Vorschaubild bleibt ohne Logo; die Werte darunter gelten
    # dann nicht.
    thumbnail_logo: bool = True
    thumbnail_logo_breite: float = Field(default=0.20, gt=0, le=1)
    # Abstand zum Bildrand, als Anteil der Bildbreite.
    thumbnail_logo_rand: float = Field(default=0.04, ge=0, lt=0.5)
    thumbnail_logo_ecke: Literal[
        "oben_links", "oben_rechts", "unten_links", "unten_rechts"
    ] = "unten_links"
    # Helle Kontur hinter dem Logo, als Anteil der Logobreite. Das Vorschaubild
    # kann jede Farbe haben; ohne Kontur verschwindet dunkles Gruen im Laub.
    # Gemessen an einem Regenwaldmotiv: Kontrast 1.58:1, noetig sind 3:1.
    # 0 schaltet sie ab.
    thumbnail_logo_kontur: float = Field(default=0.025, ge=0, le=0.2)
    thumbnail_logo_kontur_farbe: str = "#FFFFFF"

    # Der Satz auf dem Vorschaubild. Schriftgroesse als Anteil der Bildbreite --
    # deutlich groesser als die Untertitel, weil das Bild als Daumennagel
    # gelesen wird. Oberkante als Anteil der Bildhoehe; das Logo sitzt unten.
    thumbnail_text_groesse: float = Field(default=0.085, gt=0, le=0.3)
    thumbnail_text_oben: float = Field(default=0.06, ge=0, lt=1)
    thumbnail_text_max_zeichen: int = Field(default=16, ge=6)
    thumbnail_text_box_deckkraft: float = Field(default=0.55, ge=0, le=1)

    @model_validator(mode="after")
    def _logo_fenster(self) -> BrandingCfg:
        if self.logo_intro_s > 0 and self.logo_start_s >= self.logo_intro_s:
            raise ValueError(
                "branding.logo_start_s muss kleiner als logo_intro_s sein -- "
                "sonst steht das Logo nie im Bild"
            )
        return self

    def kontur_rgb(self) -> tuple[int, int, int]:
        c = self.thumbnail_logo_kontur_farbe
        return (int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16))


class LlmCfg(BaseModel):
    # anthropic: die Claude-API. openai: jeder Server mit OpenAI-kompatibler
    # Schnittstelle (/v1/chat/completions), etwa ein selbst gehostetes vLLM.
    anbieter: Literal["anthropic", "openai"] = "anthropic"
    # Nur fuer anbieter openai: Adresse bis einschliesslich /v1.
    basis_url: str = ""
    model: str = "claude-opus-5"
    max_tokens: int = 4000
    # Eigenes Modell nur fuer Stufe 2 (Skript schreiben und kuerzen). Leer:
    # wie model. Faktenpruefung und Themensuche bleiben bei model -- ein
    # denkendes Modell braucht dort Minuten statt Sekunden (23.11.2026).
    skript_modell: str = ""
    # 0: wie max_tokens. Ein denkendes Modell verbraucht den Grossteil davon
    # fuer seine Ueberlegung, bevor das erste Zeichen JSON kommt.
    skript_max_tokens: int = Field(default=0, ge=0)
    # Sekunden je Anfrage. Ein eigener Server rechnet ein Skript womoeglich
    # deutlich langsamer als die Claude-API.
    timeout_s: float = Field(default=300.0, gt=0)

    @property
    def skript_model(self) -> str:
        return self.skript_modell.strip() or self.model

    @property
    def skript_tokens(self) -> int:
        return self.skript_max_tokens or self.max_tokens

    @model_validator(mode="after")
    def _basis_url_noetig(self) -> LlmCfg:
        if self.anbieter == "openai" and not self.basis_url.strip():
            raise ValueError("llm.anbieter openai braucht llm.basis_url, z. B. https://host/v1")
        return self


class UploadCfg(BaseModel):
    """Was beim direkten Veroeffentlichen in die Plattformfelder kommt.

    Die Zugangsdaten stehen nicht hier, sondern in .env -- diese Datei liegt
    im Git.
    """

    # Welche Plattformen die Oberflaeche anbietet. YouTube ueber den Knopf,
    # TikTok ueber eine eigene Seite. Ohne Audit der TikTok-App muss das
    # ganze Konto privat sein -- eingeschaltet also nur zum Testen mit einem
    # privaten Testkonto (siehe docs/veroeffentlichen.md).
    plattformen: list[Literal["youtube", "tiktok"]] = ["youtube"]
    # public, unlisted oder private. Ohne Audit des Google-Cloud-Projekts
    # setzt YouTube jeden API-Upload trotzdem auf privat.
    youtube_sichtbarkeit: Literal["public", "unlisted", "private"] = "public"
    # 25 ist "Nachrichten & Politik", 22 "Menschen & Blogs".
    youtube_kategorie: str = "25"
    # Hashtags, die nur auf YouTube hinten an den Titel kommen. Ohne '#'.
    youtube_titel_hashtags: list[str] = []
    # Uhrzeit HH:MM, mit der das Feld "Planen" vorbelegt ist -- heute, oder
    # morgen, wenn sie schon vorbei ist. Leer: sofort veroeffentlichen.
    youtube_planen_uhrzeit: str = ""
    # Eigene Uhrzeit HH:MM fuer Rueckblicke. Gesetzt: Sie haben einen eigenen
    # Platz je Tag und gehen zusaetzlich zu den Kurzvideos hoch, statt einem
    # den Tag wegzunehmen. Leer: ein gemeinsamer Platz je Tag.
    youtube_rueckblick_uhrzeit: str = ""
    # An welchen Wochentagen (Mo bis So) angelegte Rueckblicke auch auf YouTube
    # gehen. Die uebrigen gehen nur als TikTok-Entwurf raus. Leer: alle.
    youtube_rueckblick_tage: list[str] = []
    # Wie viele noch nicht gepostete TikTok-Entwuerfe je 24 Stunden der
    # Autopilot hochlaedt. TikTok selbst nimmt hoechstens fuenf an.
    tiktok_entwuerfe_je_tag: int = 5
    # Uhrzeit HH:MM: Der Autopilot schickt den TikTok-Entwurf erst am Tag des
    # YouTube-Termins ab dieser Uhrzeit. Leer: gleich nach dem Vormerken.
    tiktok_entwurf_uhrzeit: str = ""

    @field_validator("youtube_rueckblick_tage")
    @classmethod
    def _rueckblick_tage(cls, v: list[str]) -> list[str]:
        for tag in v:
            if tag not in _TAGE:
                raise ValueError(f"{tag!r}: erwartet einen Tag aus {_TAGE}")
        return v

    @field_validator(
        "youtube_planen_uhrzeit", "youtube_rueckblick_uhrzeit", "tiktok_entwurf_uhrzeit"
    )
    @classmethod
    def _planen_uhrzeit(cls, v: str) -> str:
        v = v.strip()
        if v:
            from datetime import datetime

            datetime.strptime(v, "%H:%M")
        return v
    selbst_fuer_kinder: bool = False
    # Keine TikTok-Sichtbarkeit hier: TikTok verlangt, dass sie je Beitrag
    # gewaehlt wird, ohne Voreinstellung. Das passiert auf der TikTok-Seite.
    # Setzt containsSyntheticMedia (YouTube) und is_aigc (TikTok) -- das
    # Kennzeichen, das metadata.yaml bisher als Checkliste fuehrte.
    ki_kennzeichnung: bool = True


class BildpruefungCfg(BaseModel):
    """Die naechtliche Pruefung der Bilder (bildpruefung.py, nachtlauf.py)."""

    # Wie oft ein Bild in einer Nacht hoechstens neu gerechnet wird. Danach
    # bleibt es stehen und wartet auf ein Auge.
    max_versuche: int = Field(default=5, ge=1)
    # Die Handregel: eine erkannte Hand, die in keiner erkannten Person liegt,
    # ist eine Hand ohne Koerper. Laeuft mit dem Python von ComfyUI
    # (werkzeuge/haende.py). Leerer Interpreter schaltet sie ab.
    haende_python: str = "~/ComfyUI/.venv/bin/python"
    handmodell: str = "~/ComfyUI/models/ultralytics/bbox/hand_yolov8s.pt"
    personenmodell: str = "~/ComfyUI/models/ultralytics/bbox/person_yolov8m.pt"
    hand_schwelle: float = Field(default=0.55, ge=0, le=1)


class WiederholungCfg(BaseModel):
    """Wann die Projektseite vor einem schon behandelten Thema warnt (themen.py)."""

    # Wie weit zurueck verglichen wird, in Tagen. 0 schaltet den Hinweis ab.
    tage: int = 30
    # Ab so vielen gemeinsamen Stichwoertern gilt ein Thema als dasselbe.
    gemeinsame_stichwoerter: int = 2


class FeedCfg(BaseModel):
    name: str
    url: str
    sprache: Literal["de", "en"] = "de"
    # Ein Eintrag buendelt mehrere Meldungen (Squirrel News): Die Seite des
    # Eintrags wird geladen und in ihre Einzelmeldungen zerlegt, jede mit
    # dem Link auf ihre Originalquelle.
    sammelausgabe: bool = False


class ThemensucheCfg(BaseModel):
    """Woher Themen kommen und wie viele vorgeschlagen werden (themensuche.py)."""

    feeds: list[FeedCfg] = Field(default_factory=list)
    # Aeltere Meldungen fallen weg. Gerechnet ab Veroeffentlichung im Feed.
    alter_tage: int = Field(default=4, ge=1)
    # So viele Vorschlaege am Ende.
    kandidaten: int = Field(default=5, ge=1)
    # Hoechstens so viele Vorschlaege aus derselben Quelle.
    je_quelle: int = Field(default=2, ge=1)
    # Fuer die Vorschlaege gleich Projekt und Skript anlegen (Stufen 1 und 2).
    # Scheitert ein Artikel -- Bezahlschranke, robots.txt, Abruf --, rueckt
    # der naechste aus der Rangliste nach. Freigabe und Bilder bleiben beim
    # Menschen.
    skripte_schreiben: bool = True
    # Hoechstens so viele Artikel werden versucht, bevor die Suche aufgibt.
    max_versuche: int = Field(default=15, ge=1)
    # Darunter wird nichts vorgeschlagen, auch wenn die Liste kuerzer bleibt.
    mindestpunkte: int = Field(default=6, ge=0, le=10)
    # Schlagzeilen je Anfrage an das Sprachmodell.
    stapel: int = Field(default=20, ge=1)
    # Eigene Grenze fuer die Antwort: Die Begruendungen je Schlagzeile
    # summieren sich, 4000 Tokens reichten am 09.11.2026 fuer 25 nicht.
    max_tokens: int = Field(default=8000, ge=500)
    timeout_s: float = Field(default=20.0, gt=0)
    prompt: str = "prompts/themen_bewertung.md"
    # Ablage der Vorschlagslisten, relativ zum Projektstamm.
    ablage: str = ".themen"


class FaktenCfg(BaseModel):
    """Die Faktenpruefung (stages/fakten.py)."""

    # Vorschlaege der Pruefung gleich ins frisch geschriebene Skript
    # einsetzen -- vor der Freigabe, sichtbar und zuruecknehmbar.
    vorschlaege_uebernehmen: bool = False
    # Welche Befunde: blocker (ungedeckt), warning (zugespitzt).
    schweren: list[Literal["blocker", "warning"]] = ["blocker", "warning"]


_TAGE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")


class AutopilotCfg(BaseModel):
    """Was ohne Knopfdruck passiert (autopilot.py). Greift nur, solange
    'shorts web' laeuft. Freigabe und Einsprechen bleiben beim Menschen."""

    # Themensuche zu festen Zeiten, je Eintrag "Tag HH:MM", Tag Mo bis So.
    # Leer: nur ueber den Knopf.
    themensuche: list[str] = []
    # Nach der Freigabe gleich die fehlenden Bilder rechnen -- nur, wenn der
    # Bildserver antwortet. Lokal mit ComfyUI bleibt es beim Nachtlauf.
    bilder_nach_freigabe: bool = False
    # Fertige Kurzvideos selbst hochladen: YouTube geplant zur Uhrzeit
    # upload.youtube_planen_uhrzeit, ein Video je Tag; TikTok als Entwurf in
    # den Posteingang. Rueckblicke nicht.
    hochladen: bool = False
    # Nur, was ein Mensch vorgemerkt hat (Knopf "Zum Hochladen vormerken"),
    # in der Reihenfolge des Vormerkens. Dann gilt hochladen_ab nicht, und
    # auch Rueckblicke brauchen die Vormerkung.
    nur_vorgemerkte: bool = False
    # Nur Projekte, die an oder nach diesem Tag angelegt wurden. Schuetzt
    # liegen gebliebene alte Videos davor, beim Einschalten hochzugehen.
    hochladen_ab: date | None = None
    # Nach einem fehlgeschlagenen Upload fruehestens nach so vielen Stunden
    # erneut -- sonst versuchte er es jede Minute.
    wiederholen_h: float = Field(default=6.0, gt=0)
    # Rueckblick zu festen Zeiten ("Tag HH:MM"), leer: nur von Hand.
    # Er nimmt die besten Kurzvideos der letzten rueckblick_tage, die noch in
    # keinem Rueckblick stecken; liegen Einstieg und Platz-Ansagen schon als
    # Aufnahme vor, wird er gleich gebaut und hochgeladen.
    rueckblick: list[str] = []
    # Wie viele Kurzvideos hinein (innerhalb rueckblick.teile).
    rueckblick_teile: int = Field(default=3, ge=2)
    # Nur Kurzvideos, die in so vielen Tagen fertig wurden. Mehr als sieben,
    # damit eins, das knapp nach dem letzten Rueckblick fertig wurde, nicht
    # durchfaellt -- was schon in einem steckt, kommt ohnehin nicht wieder.
    rueckblick_tage: int = Field(default=14, ge=1)
    # Mitteilung auf dem Mac (Mitteilungszentrale), wenn ein Upload scheitert
    # oder ein Rueckblick auf eine Aufnahme wartet.
    mitteilung: bool = False

    @field_validator("themensuche", "rueckblick")
    @classmethod
    def _zeitplan(cls, v: list[str]) -> list[str]:
        from datetime import datetime

        for eintrag in v:
            teile = eintrag.split()
            if len(teile) != 2 or teile[0] not in _TAGE:
                raise ValueError(f"{eintrag!r}: erwartet 'Tag HH:MM', Tag einer von {_TAGE}")
            datetime.strptime(teile[1], "%H:%M")
        return v


class NachtlaufCfg(BaseModel):
    """Wann der Nachtlauf von selbst startet (nachtlauf.Nachtwache)."""

    # Uhrzeit HH:MM; leer schaltet den automatischen Start ab. Er greift nur,
    # solange die Oberflaeche ('shorts web') laeuft.
    start: str = ""
    # Spaetestens dann hoert er auf.
    bis: str = "07:00"
    # Womit ComfyUI gestartet wird, wenn es nachts nicht laeuft. Leer: nicht
    # starten, dann bricht der Lauf mit "nicht erreichbar" ab.
    comfy_start: list[str] = []

    @field_validator("start", "bis")
    @classmethod
    def _uhrzeit(cls, v: str) -> str:
        v = v.strip()
        if v:
            from datetime import datetime

            datetime.strptime(v, "%H:%M")
        return v


class RanglisteCfg(BaseModel):
    """Die Rangliste oben im Rueckblick: welcher Platz gerade dran ist."""

    an: bool = True
    # Schrift als Anteil der Bildbreite; oberer Rand als Anteil der Bildhoehe
    # (nie ueber der Sicherheitszone).
    schrift: float = Field(default=0.042, gt=0)
    oben: float = Field(default=0.11, ge=0, le=1)
    zeilenabstand: float = Field(default=1.35, gt=0)
    box_deckkraft: float = Field(default=0.45, ge=0, le=1)
    # Farbe der Ziffer je Platz, ab Platz 1. Fehlt einer, gilt overlay_color.
    platz_farben: list[str] = ["#F5C518", "#C9CED6", "#D08A4E"]
    # Vorschlag fuer den Kurztext: so viele Woerter vom Vorschaubild-Satz.
    kurz_woerter: int = Field(default=4, gt=0)


class RueckblickCfg(BaseModel):
    """Mehrere fertige Kurzvideos in einem langen (rueckblick.py)."""

    # Satz im ersten Bild. {anzahl} wird ersetzt.
    titel: str = "{anzahl} gute Nachrichten der Woche"
    # Titel beim Hochladen. {aufmacher} ist der Kurztext der Nachricht, die im
    # Video zuerst kommt, {anzahl} wie oben. Leer: derselbe Satz wie `titel`.
    upload_titel: str = ""
    # Der Einstiegssatz, der eingesprochen wird. Vorschlag im Formular.
    einleitung: str = "{anzahl} Dinge, die diese Woche besser geworden sind."
    # Die Tafel auf der Platzkarte. {platz}, {anzahl}, {satz}.
    kapitel: str = "Platz {platz}"
    # Fuer Rueckblicke von vor dem Countdown. {nummer}, {anzahl}, {satz}.
    kapitel_alt: str = "Nr. {nummer}: {satz}"
    kapitel_s: float = Field(default=2.5, ge=0)
    # Der gesprochene Satz vor jeder Nachricht.
    platz_text: str = "Platz {platz}."
    # Wo die einmal eingesprochenen Ansagen liegen (platz_1.m4a ...).
    platz_aufnahmen: str = "assets/rueckblick"
    # Unschaerfe der Platzkarte (Gauss-Radius in Pixeln).
    platz_unschaerfe: float = Field(default=40.0, ge=0)
    # Schrift der Tafel auf der Platzkarte, Anteil der Bildbreite, und ihre
    # Hoehe als Anteil der Bildhoehe (oberer Rand des Kastens).
    platz_schrift: float = Field(default=0.17, gt=0)
    platz_hoehe: float = Field(default=0.36, ge=0, le=1)
    # Die Ansage nicht noch einmal als Untertitel.
    platz_ohne_untertitel: bool = True
    rangliste: RanglisteCfg = Field(default_factory=RanglisteCfg)
    # Senkrechte Lage der Streifen im Einstiegsbild: 0 oben, 1 unten.
    einstieg_fokus: float = Field(default=0.75, ge=0, le=1)
    # Wie viele Kurzvideos hineinduerfen.
    teile: tuple[int, int] = (2, 5)
    # Grenze fuer Stufe 4 statt structure.max_duration_s.
    max_dauer_s: float = Field(default=180.0, gt=0)
    # Darunter warnt die Oberflaeche nach dem Bauen.
    mindest_s: float = Field(default=61.0, ge=0)
    # Hashtags des Rueckblicks, zusaetzlich zu channel.hashtags.
    hashtags: list[str] = []


class Style(BaseModel):
    """Die geladene style.yaml plus Wissen ueber ihren eigenen Ort."""

    channel: ChannelCfg = Field(default_factory=ChannelCfg)
    voice: VoiceCfg = Field(default_factory=VoiceCfg)
    visual: VisualCfg = Field(default_factory=VisualCfg)
    typography: TypographyCfg = Field(default_factory=TypographyCfg)
    safe_zones: SafeZonesCfg = Field(default_factory=SafeZonesCfg)
    render: RenderCfg = Field(default_factory=RenderCfg)
    audio: AudioCfg = Field(default_factory=AudioCfg)
    structure: StructureCfg = Field(default_factory=StructureCfg)
    branding: BrandingCfg = Field(default_factory=BrandingCfg)
    llm: LlmCfg = Field(default_factory=LlmCfg)
    upload: UploadCfg = Field(default_factory=UploadCfg)
    bildpruefung: BildpruefungCfg = Field(default_factory=BildpruefungCfg)
    nachtlauf: NachtlaufCfg = Field(default_factory=NachtlaufCfg)
    autopilot: AutopilotCfg = Field(default_factory=AutopilotCfg)
    fakten: FaktenCfg = Field(default_factory=FaktenCfg)
    wiederholung: WiederholungCfg = Field(default_factory=WiederholungCfg)
    rueckblick: RueckblickCfg = Field(default_factory=RueckblickCfg)
    themensuche: ThemensucheCfg = Field(default_factory=ThemensucheCfg)

    root: Path = Field(default_factory=Path.cwd, exclude=True)
    # Woher diese Einstellungen kamen -- damit sie sich zurueckschreiben und
    # neu einlesen lassen, ohne dass der Aufrufer den Pfad mitfuehren muss.
    path: Path = Field(default_factory=Path, exclude=True)

    model_config = {"arbitrary_types_allowed": True}

    @classmethod
    def load(cls, path: str | Path | None = None) -> Style:
        p = Path(path) if path else _find_style_file()
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        style = cls.model_validate(data)
        object.__setattr__(style, "root", p.parent.resolve())
        object.__setattr__(style, "path", p.resolve())
        return style

    def reload(self) -> None:
        """Die Datei erneut lesen und die eigenen Felder ersetzen.

        Die Weboberflaeche haelt genau ein Style-Objekt und reicht es an alle
        Stufen weiter. Wird style.yaml von aussen geaendert -- etwa ueber das
        Einstellungsformular --, muss dieses Objekt mitziehen. Sonst zeigt die
        Seite den neuen Wert an und gearbeitet wird mit dem alten.
        """
        frisch = Style.load(self.path)
        for feld in type(self).model_fields:
            object.__setattr__(self, feld, getattr(frisch, feld))

    def asset(self, relative: str) -> Path:
        """Pfad relativ zum Projektstamm, damit style.yaml von ueberall aus stimmt."""
        if not relative:
            return Path()
        p = Path(relative)
        return p if p.is_absolute() else (self.root / p)

    def asset_if_exists(self, relative: str) -> Path | None:
        p = self.asset(relative)
        return p if relative and p.exists() else None

    @cached_property
    def comfy_url(self) -> str:
        return os.environ.get("COMFY_URL") or self.visual.comfy_url


def _find_style_file(start: Path | None = None) -> Path:
    """style.yaml im Arbeitsverzeichnis oder darueber suchen."""
    if env := os.environ.get("SHORTS_STYLE"):
        return Path(env)
    here = (start or Path.cwd()).resolve()
    for d in [here, *here.parents]:
        candidate = d / DEFAULT_STYLE_FILE
        if candidate.exists():
            return candidate
    raise FileNotFoundError(
        f"{DEFAULT_STYLE_FILE} nicht gefunden -- weder in {here} "
        "noch in einem uebergeordneten Ordner"
    )
