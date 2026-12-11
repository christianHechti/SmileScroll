"""Untertitel: Umbruch, Aufteilung, SRT und ASS.

Ein Segment ist typisch 15 bis 25 Woerter lang -- das passt nicht in zwei
Zeilen zu 30 Zeichen. Ein Segment wird deshalb in mehrere Einblendungen
geteilt, und die *gemessene* Sprechdauer des Segments wird anteilig auf sie
verteilt. Geschaetzt wird auch hier nichts: die Segmentgrenzen kommen aus
ffprobe, nur die Aufteilung innerhalb eines Segments ist proportional zur
Zeichenzahl.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .config import Style
from .models import Timeline

# Ein Mass fuer Textbreite: Zeichenzahl oder gerenderte Pixelbreite.
Measure = Callable[[str], float]

# Satzenden sind die besten Trennstellen, danach Kommata, dann Wortgrenzen.
_SENTENCE_END = re.compile(r"(?<=[.!?:])\s+")


@dataclass(frozen=True)
class Cue:
    """Eine Untertitel-Einblendung."""

    start_s: float
    end_s: float
    lines: list[str]
    segment_index: int
    punchline: bool = False
    # Welches Wort gerade gesprochen wird, gezaehlt ueber alle Zeilen dieser
    # Einblendung. None heisst: keine Hervorhebung, alles in einer Farbe.
    betont: int | None = None

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def woerter(self) -> list[str]:
        return [w for zeile in self.lines for w in zeile.split()]


def char_measure(style: Style) -> tuple[Measure, float]:
    """Zeichenbasiert -- der Notbehelf, wenn keine Schrift zur Hand ist."""
    return (len, float(style.typography.max_chars_per_line))


def _greedy_lines(text: str, measure: Measure, limit: float) -> list[str]:
    """Wortweise umbrechen. Ein einzelnes ueberlanges Wort bekommt eine eigene Zeile."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and measure(candidate) > limit:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def fits(text: str, measure: Measure, limit: float, max_lines: int) -> bool:
    """Passt der Text in das erlaubte Rechteck?

    Entscheidend ist das tatsaechliche Umbruchergebnis, nicht die Zeichenzahl:
    was rechnerisch in zwei Zeilen passt, braucht nach dem Umbruch an
    Wortgrenzen oft drei.
    """
    return len(_greedy_lines(text, measure, limit)) <= max_lines


def wrap(text: str, measure: Measure, limit: float, max_lines: int) -> list[str]:
    """Text auf hoechstens ``max_lines`` Zeilen umbrechen, moeglichst gleich lang."""
    lines = _greedy_lines(text, measure, limit)
    if not lines:
        return []
    if len(lines) <= max_lines:
        return _balance(lines, measure, limit, max_lines)
    return lines


def _balance(lines: list[str], measure: Measure, limit: float, max_lines: int) -> list[str]:
    """Zwei Zeilen mit stark ungleicher Laenge sehen schlecht aus."""
    if len(lines) != 2 or max_lines < 2:
        return lines
    words = " ".join(lines).split()
    if len(words) < 2:
        return lines
    best = None
    for cut in range(1, len(words)):
        a = " ".join(words[:cut])
        b = " ".join(words[cut:])
        ma, mb = measure(a), measure(b)
        if ma > limit or mb > limit:
            continue
        score = abs(ma - mb)
        if best is None or score < best[0]:
            best = (score, [a, b])
    return best[1] if best else lines


def split_for_display(text: str, measure: Measure, limit: float, max_lines: int) -> list[str]:
    """Einen Segmenttext in Stuecke teilen, die je in eine Einblendung passen."""
    text = " ".join(text.split())
    if fits(text, measure, limit, max_lines):
        return [text]

    # Erst an Satzenden versuchen -- das sind die natuerlichen Lesepausen.
    pieces: list[str] = []
    buffer = ""
    for sentence in _SENTENCE_END.split(text):
        candidate = f"{buffer} {sentence}".strip()
        if buffer and not fits(candidate, measure, limit, max_lines):
            pieces.append(buffer)
            buffer = sentence
        else:
            buffer = candidate
    if buffer:
        pieces.append(buffer)

    # Was danach immer noch nicht passt, moeglichst gleichmaessig weiter teilen.
    out: list[str] = []
    for piece in pieces:
        if fits(piece, measure, limit, max_lines):
            out.append(piece)
        else:
            out.extend(_split_evenly(piece, measure, limit, max_lines))
    return out or [text]


def _greedy_pack(words: list[str], measure: Measure, limit: float, max_lines: int) -> list[str]:
    """Maximal fuellen. Ergibt die kleinstmoegliche Stueckzahl."""
    pieces: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and not fits(candidate, measure, limit, max_lines):
            pieces.append(current)
            current = word
        else:
            current = candidate
    if current:
        pieces.append(current)
    return pieces


def _split_evenly(text: str, measure: Measure, limit: float, max_lines: int) -> list[str]:
    """In moeglichst wenige, moeglichst gleich lange Stuecke teilen.

    Gieriges Packen allein laesst Reste uebrig -- ein Waisenwort, das eine halbe
    Sekunde allein im Bild steht. Eine Zielgroesse allein zerschneidet den Text
    an ungluecklichen Stellen, sobald ein sehr langes Wort dazwischensteht.
    Deshalb wird zuerst die kleinstmoegliche Stueckzahl bestimmt und die
    Aufteilung darauf dann exakt optimiert.
    """
    words = text.split()
    if not words:
        return [text]

    n_min = max(len(_greedy_pack(words, measure, limit, max_lines)), 1)
    for n in range(n_min, len(words) + 1):
        beste = _best_split(words, n, measure, limit, max_lines)
        if beste is not None:
            return beste
    return [" ".join(words)]  # ein einzelnes ueberlanges Wort


def _best_split(
    words: list[str], n: int, measure: Measure, limit: float, max_lines: int
) -> list[str] | None:
    """Die gleichmaessigste Aufteilung in genau ``n`` passende Stuecke.

    Kleine Aufgabe -- ein paar Dutzend Woerter --, deshalb exakt geloest statt
    geraten: minimiert die quadratische Abweichung von der Durchschnittslaenge
    unter der Bedingung, dass jedes Stueck in seine Zeilen passt.
    """
    W = len(words)
    if n > W:
        return None
    ziel = len(" ".join(words)) / n
    INF = float("inf")

    # dp[k][i]: beste Kosten, um die ersten i Woerter auf k Stuecke zu verteilen.
    dp = [[INF] * (W + 1) for _ in range(n + 1)]
    zurueck = [[-1] * (W + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0

    for k in range(1, n + 1):
        for i in range(k, W + 1):
            for j in range(k - 1, i):
                if dp[k - 1][j] == INF:
                    continue
                stueck = " ".join(words[j:i])
                if not fits(stueck, measure, limit, max_lines):
                    continue
                kosten = dp[k - 1][j] + (len(stueck) - ziel) ** 2
                if kosten < dp[k][i]:
                    dp[k][i] = kosten
                    zurueck[k][i] = j

    if dp[n][W] == INF:
        return None

    pieces: list[str] = []
    i, k = W, n
    while k > 0:
        j = zurueck[k][i]
        pieces.append(" ".join(words[j:i]))
        i, k = j, k - 1
    return list(reversed(pieces))


def build_cues(
    timeline: Timeline,
    style: Style,
    measure: Measure | None = None,
    limit: float | None = None,
) -> list[Cue]:
    """Die Einblendungen aus der gemessenen Timeline.

    Ohne ``measure`` wird nach Zeichenzahl umgebrochen. Der Renderer reicht
    stattdessen ein Mass in Pixeln herein -- nur damit laesst sich sicherstellen,
    dass der Text die Sicherheitszone nicht verlaesst.
    """
    if measure is None:
        measure, limit = char_measure(style)
    if limit is None:
        limit = float(style.typography.max_chars_per_line)

    max_lines = style.typography.max_lines
    cues: list[Cue] = []

    for seg in timeline.segments:
        pieces = split_for_display(seg.text, measure, limit, max_lines)
        total_chars = sum(len(p) for p in pieces) or 1
        # Der Untertitel endet mit dem Sprechen, nicht mit dem Bild.
        cursor = seg.start_s
        for n, piece in enumerate(pieces):
            share = len(piece) / total_chars
            letztes = n == len(pieces) - 1
            end = seg.speech_end_s if letztes else cursor + seg.audio_duration_s * share
            cues.append(
                Cue(
                    start_s=cursor,
                    end_s=max(end, cursor + 0.3),
                    lines=wrap(piece, measure, limit, max_lines),
                    segment_index=seg.index,
                    punchline=seg.punchline,
                )
            )
            cursor = end
    return cues


def wort_cues(cues: list[Cue]) -> list[Cue]:
    """Jede Einblendung in eine Folge je Wort aufteilen.

    Gleicher Text, gleiche Zeilen -- nur wandert die Hervorhebung mit. Das
    ist die uebliche Karaoke-Darstellung auf Shorts: Der Blick folgt dem
    aktiven Wort, statt einen Block zu ueberfliegen.

    **Die Wortzeiten sind geschaetzt, nicht gemessen.** Das Projekt leitet
    Timecodes sonst ausschliesslich aus ffprobe-Messungen ab -- die messen
    aber Segmentlaengen, nicht einzelne Woerter. Innerhalb einer Einblendung
    wird deshalb nach Wortlaenge aufgeteilt, genau wie es build_cues schon
    fuer die Aufteilung eines Segments tut. Bei einer langen Einblendung kann
    die Hervorhebung dadurch merklich neben dem gesprochenen Wort liegen.
    Wer das genau haben will, braucht eine Zwangsausrichtung, etwa ueber
    Whisper-Zeitstempel.

    Nur fuer die eingebrannte Ebene. SRT und ASS bekommen weiter die groben
    Einblendungen -- 66 Eintraege je Video waeren in einem Uploadfeld unsinnig.
    """
    fein: list[Cue] = []
    for cue in cues:
        woerter = cue.woerter
        if len(woerter) < 2:
            fein.append(cue)
            continue

        gesamt = sum(len(w) for w in woerter) or 1
        dauer = cue.end_s - cue.start_s
        cursor = cue.start_s
        for i, wort in enumerate(woerter):
            letztes = i == len(woerter) - 1
            ende = cue.end_s if letztes else cursor + dauer * len(wort) / gesamt
            fein.append(
                Cue(
                    start_s=cursor,
                    end_s=max(ende, cursor + 0.05),
                    lines=cue.lines,
                    segment_index=cue.segment_index,
                    punchline=cue.punchline,
                    betont=i,
                )
            )
            cursor = ende
    return fein


# ---------------------------------------------------------------------------
# SRT -- fuer die Uploadfelder der Plattformen
# ---------------------------------------------------------------------------


def _srt_time(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(cues: list[Cue], path: Path) -> Path:
    blocks = []
    for n, cue in enumerate(cues, start=1):
        blocks.append(
            f"{n}\n{_srt_time(cue.start_s)} --> {_srt_time(cue.end_s)}\n{cue.text}\n"
        )
    path.write_text("\n".join(blocks), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# ASS -- fuer libass und fuer den Kdenlive-Export
# ---------------------------------------------------------------------------


def _ass_time(seconds: float) -> str:
    cs = int(round(seconds * 100))
    h, cs = divmod(cs, 360_000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


def _ass_color(hex_color: str, alpha: int = 0) -> str:
    """ASS erwartet &HAABBGGRR -- Alpha zuerst, Farbkanaele rueckwaerts."""
    r, g, b = hex_color[1:3], hex_color[3:5], hex_color[5:7]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def write_ass(cues: list[Cue], path: Path, style: Style) -> Path:
    """ASS-Datei mit der Kanalschrift und den Sicherheitszonen als Raendern."""
    typo = style.typography
    w, h = style.visual.width, style.visual.height
    x0, y0, x1, y1 = style.safe_zones.box_px(w, h)

    # Verankert unten-mittig im erlaubten Band: der Text waechst nach oben,
    # statt in die untere Bedienleiste zu laufen.
    margin_l = x0
    margin_r = w - x1
    margin_v = h - y1

    box_alpha = round((1.0 - typo.box_opacity) * 255)
    border_style = 3 if typo.box_opacity > 0 else 1

    # Die ASS-Formatzeilen muessen im Ergebnis auf je einer Zeile stehen; im
    # Quelltext werden sie zusammengesetzt, damit sie lesbar bleiben.
    style_format = (
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
        "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding"
    )
    event_format = (
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
    )
    style_line = (
        f"Style: Kanal,{typo.font_name},{typo.size_px},"
        f"{_ass_color(typo.overlay_color)},{_ass_color(typo.overlay_color)},"
        f"{_ass_color(typo.outline_color)},{_ass_color(typo.box_color, box_alpha)},"
        f"0,0,0,0,100,100,0,0,{border_style},3,{2 if typo.shadow else 0},2,"
        f"{margin_l},{margin_r},{margin_v},1"
    )

    header = "\n".join(
        [
            "[Script Info]",
            "; Erzeugt von goodnews-shorts. Aenderungen hier gehen beim naechsten",
            "; Rendern verloren -- der Stil steht in style.yaml.",
            "ScriptType: v4.00+",
            f"PlayResX: {w}",
            f"PlayResY: {h}",
            "WrapStyle: 2",
            "ScaledBorderAndShadow: yes",
            "",
            "[V4+ Styles]",
            style_format,
            style_line,
            "",
            "[Events]",
            event_format,
        ]
    )

    lines = [header]
    for cue in cues:
        text = r"\N".join(cue.lines)
        lines.append(
            f"Dialogue: 0,{_ass_time(cue.start_s)},{_ass_time(cue.end_s)},Kanal,,0,0,0,,{text}"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
