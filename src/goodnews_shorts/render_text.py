"""Text als Bild: Schriftauflösung und Untertitel-Overlays.

Warum nicht libass: Homebrews ffmpeg wird ohne libass und ohne libfreetype
gebaut -- die Filter ``subtitles``, ``ass`` und ``drawtext`` fehlen dort
schlicht. Statt einen Stundenbau aus Quellen zu erzwingen, werden die
Untertitel hier mit Pillow gerendert und als transparente PNG-Ebenen
einkopiert.

Das Ergebnis ist dasselbe -- eingebrannt, in der Kanalschrift, pixelgenau in
den Sicherheitszonen -- und sogar praeziser als eine ASS-Positionierung.
Liegt ein ffmpeg mit libass vor, nutzt Stufe 6 stattdessen die ASS-Datei;
geschrieben wird sie in jedem Fall.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from .config import Style
from .errors import ConfigError
from .log import get
from .subtitles import Cue

log = get(__name__)

_warned_fallback = False


@lru_cache(maxsize=32)
def _load(path: str, size: int):
    from PIL import ImageFont

    return ImageFont.truetype(path, size)


def resolve_font_path(style: Style) -> tuple[str, bool]:
    """(Pfad, ist_kanalschrift). Faellt auf eine Systemschrift zurueck."""
    global _warned_fallback

    eigen = style.asset_if_exists(style.typography.font)
    if eigen is not None:
        return str(eigen), True

    for candidate in style.typography.font_fallbacks:
        if Path(candidate).exists():
            if not _warned_fallback:
                log.warning(
                    "Kanalschrift fehlt -- Ausweichschrift in Benutzung",
                    erwartet=style.typography.font,
                    benutzt=candidate,
                )
                _warned_fallback = True
            return candidate, False

    raise ConfigError(
        f"Keine Schrift gefunden: weder {style.typography.font} noch eine der "
        f"Ausweichschriften aus typography.font_fallbacks.",
        hint="Lege die Kanalschrift unter assets/fonts/ ab.",
    )


def load_font(style: Style, size: int | None = None):
    path, _ = resolve_font_path(style)
    return _load(path, size or style.typography.size_px)


# Rand fuer Kastenpolsterung und Kontur, damit der Text die Zone nicht streift.
_TEXT_PADDING_PX = 80

# Polsterung des halbtransparenten Kastens um den Text (x, y).
_BOX_PADDING = (28, 18)


def pixel_measure(style: Style):
    """(Messfunktion, Grenze) in Pixeln fuer den Zeilenumbruch.

    Ein Zeichenlimit ist immer geraten: 30 Zeichen sind bei 64 px Schrift rund
    1000 px breit, die Sicherheitszone gibt aber nur gut 800 her. Gemessen wird
    deshalb die tatsaechliche Breite in der Kanalschrift.
    """
    from PIL import Image, ImageDraw

    font = load_font(style)
    draw = ImageDraw.Draw(Image.new("RGB", (1, 1)))

    def measure(text: str) -> float:
        box = draw.textbbox((0, 0), text, font=font)
        return float(box[2] - box[0])

    x0, _, x1, _ = style.safe_zones.box_px(style.visual.width, style.visual.height)
    limit = float(max(x1 - x0 - _TEXT_PADDING_PX, style.typography.size_px * 4))
    return measure, limit


# ---------------------------------------------------------------------------
# Untertitel-Ebenen
# ---------------------------------------------------------------------------


def _text_size(draw, text: str, font) -> tuple[int, int]:
    box = draw.textbbox((0, 0), text, font=font)
    return box[2] - box[0], box[3] - box[1]


def render_cue(cue: Cue, style: Style, out_path: Path) -> Path:
    """Eine Einblendung als bildschirmfuellendes RGBA-PNG.

    Bildschirmfuellend, damit die Montage die Ebene ohne Koordinatenrechnung
    bei (0,0) einkopieren kann -- die Position steckt schon im Bild.
    """
    from PIL import Image, ImageDraw

    typo = style.typography
    w, h = style.visual.width, style.visual.height
    x0, y0, x1, y1 = style.safe_zones.box_px(w, h)

    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font = load_font(style)

    zeilenhoehe = round(typo.size_px * 1.25)
    block_h = zeilenhoehe * len(cue.lines)

    # Unten im erlaubten Band verankert: der Text waechst nach oben, statt in
    # die Bedienleisten zu laufen. Verankert wird die *Kastenkante*, nicht die
    # Textkante -- sonst ragt die Polsterung unter die Sicherheitszone.
    polster_x, polster_y = _BOX_PADDING
    unterkante = y1 - (polster_y if typo.box_opacity > 0 else 0)
    block_top = unterkante - block_h
    if block_top < y0:  # zur Not oben abschneiden statt unten ueberlaufen
        block_top = y0

    # Waagerecht in der Mitte des *Bildes*, nicht in der Mitte der
    # Sicherheitszone. Letztere ist wegen der TikTok-Buttonleiste (right 0.82)
    # nach links versetzt -- wer darin zentriert, setzt den Text bei diesen
    # Werten sichtbar 70 px zu weit links. Die Sicherheitszone begrenzt die
    # Breite, sie verschiebt nicht die Mitte.
    breiteste = max((_text_size(draw, z, font)[0] for z in cue.lines), default=0)
    halb = breiteste // 2 + (polster_x if typo.box_opacity > 0 else 0)
    mitte_x = w // 2
    if 2 * halb >= x1 - x0:
        # Breiter als das erlaubte Band: mittig im Band ist das kleinste Uebel.
        mitte_x = (x0 + x1) // 2
    elif mitte_x + halb > x1:
        # Text und Kasten ruecken gemeinsam -- getrennt zu klemmen hiesse,
        # den Text aus seinem Kasten zu schieben.
        mitte_x = x1 - halb
    elif mitte_x - halb < x0:
        mitte_x = x0 + halb

    if typo.box_opacity > 0:
        box = [
            mitte_x - breiteste // 2 - polster_x,
            block_top - polster_y,
            mitte_x + breiteste // 2 + polster_x,
            block_top + block_h + polster_y,
        ]
        draw.rounded_rectangle(
            box,
            radius=16,
            fill=(*typo.rgb("box"), round(typo.box_opacity * 255)),
        )

    # Ohne Hervorhebung die ganze Zeile am Stueck -- das ist der genauere
    # Satz, weil die Schrift ihre eigenen Abstaende setzen darf.
    gezaehlt = 0
    for n, line in enumerate(cue.lines):
        breite, _ = _text_size(draw, line, font)
        x = mitte_x - breite // 2
        y = block_top + n * zeilenhoehe

        if cue.betont is None:
            if typo.shadow:
                draw.text((x + 3, y + 3), line, font=font, fill=(0, 0, 0, 170))
            draw.text(
                (x, y),
                line,
                font=font,
                fill=(*typo.rgb("overlay"), 255),
                stroke_width=3,
                stroke_fill=(*typo.rgb("outline"), 255),
            )
            continue

        # Mit Hervorhebung Wort fuer Wort, damit eines eine andere Farbe
        # bekommen kann. Die Breiten kommen aus textlength, damit die Summe
        # der Woerter dieselbe Zeilenbreite ergibt wie die Zeile am Stueck.
        luecke = draw.textlength(" ", font=font)
        cursor = float(x)
        for wort in line.split():
            aktiv = gezaehlt == cue.betont
            farbe = typo.rgb("akzent") if aktiv else typo.rgb("overlay")
            if typo.shadow:
                draw.text((cursor + 3, y + 3), wort, font=font, fill=(0, 0, 0, 170))
            draw.text(
                (cursor, y),
                wort,
                font=font,
                fill=(*farbe, 255),
                stroke_width=3,
                stroke_fill=(*typo.rgb("outline"), 255),
            )
            cursor += draw.textlength(wort, font=font) + luecke
            gezaehlt += 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    return out_path


def render_all_cues(cues: list[Cue], style: Style, work_dir: Path) -> list[Path]:
    paths = []
    for n, cue in enumerate(cues, start=1):
        paths.append(render_cue(cue, style, work_dir / f"cue_{n:03d}.png"))
    log.debug("Untertitel-Ebenen gerendert", anzahl=len(paths))
    return paths


# ---------------------------------------------------------------------------
# Debug-Overlay der Sicherheitszonen
# ---------------------------------------------------------------------------


def render_safe_zone_overlay(style: Style, out_path: Path) -> Path:
    """Die Sicherheitszonen als farbige Rahmen.

    Der wichtigste Kontrollschritt aus Abschnitt 6 des Plans: in fuenf Sekunden
    pruefen, statt nach dem Upload zu merken, dass der Untertitel unter dem
    Kanalnamen liegt.
    """
    from PIL import Image, ImageDraw

    w, h = style.visual.width, style.visual.height
    x0, y0, x1, y1 = style.safe_zones.box_px(w, h)

    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font = load_font(style, 34)

    # Verbotene Bereiche rot abdunkeln.
    rot = (220, 40, 40, 60)
    draw.rectangle([0, 0, w, y0], fill=rot)  # oben
    draw.rectangle([0, y1, w, h], fill=rot)  # unten: Beschreibung, Fortschritt
    draw.rectangle([x1, y0, w, y1], fill=rot)  # rechts: TikTok-Buttonleiste
    draw.rectangle([0, y0, x0, y1], fill=rot)  # links

    draw.rectangle([x0, y0, x1, y1], outline=(60, 220, 90, 230), width=5)

    beschriftung = [
        (x0 + 12, y0 + 10, f"sicher ab {style.safe_zones.top:.0%} Hoehe"),
        (x0 + 12, y1 - 46, f"sicher bis {style.safe_zones.bottom:.0%} Hoehe"),
        (12, h - 60, "unten: Beschreibung, Nutzername, Fortschrittsbalken"),
    ]
    for x, y, text in beschriftung:
        draw.text((x + 2, y + 2), text, font=font, fill=(0, 0, 0, 200))
        draw.text((x, y), text, font=font, fill=(255, 255, 255, 240))

    # Rechte Spalte laengs beschriften, dort ist kein Platz fuer eine Zeile.
    hinweis = "TikTok-Buttons"
    for n, zeichen in enumerate(hinweis):
        draw.text((x1 + 14, y0 + 40 + n * 34), zeichen, font=font, fill=(255, 255, 255, 240))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    return out_path


def render_logo_ebene(style, ziel: Path) -> Path | None:
    """Das Kanallogo als volle Bildebene, an seinen Platz gesetzt.

    Eine fertige Ebene in Videogroesse statt eines ffmpeg-Overlays mit
    Positionsrechnung: Damit steht die Groesse in Pixeln fest, bevor der
    Renderlauf beginnt, und laesst sich vorher ansehen. Ausserdem behaelt
    Pillow die Transparenz zuverlaessiger als eine Filterkette.

    Gibt None zurueck, wenn kein Logo hinterlegt ist.
    """
    from PIL import Image

    quelle = style.asset_if_exists(style.branding.logo)
    if quelle is None:
        return None

    w, h = style.visual.width, style.visual.height
    logo = Image.open(quelle).convert("RGBA")

    breite = max(1, round(w * style.branding.logo_breite))
    hoehe = max(1, round(logo.height * breite / logo.width))
    logo = logo.resize((breite, hoehe), Image.LANCZOS)

    # In einer Ecke zaehlt der Abstand zum Bildrand, bei 'mitte' die alte
    # Rechnung aus Zentrierung und logo_hoehe.
    ecke = style.branding.logo_ecke
    if ecke == "mitte":
        x = (w - breite) // 2
        y = round(h * style.branding.logo_hoehe) - hoehe // 2
    else:
        rand = round(w * style.branding.logo_rand)
        x = rand if ecke.endswith("links") else w - breite - rand
        y = rand if ecke.startswith("oben") else h - hoehe - rand
    x = max(0, min(x, w - breite))
    y = max(0, min(y, h - hoehe))

    ebene = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ebene.paste(logo, (x, y), logo)
    ebene.save(ziel)
    return ziel
