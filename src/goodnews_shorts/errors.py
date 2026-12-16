"""Fehler, die der Nutzer lesen soll -- nicht der Debugger.

Jeder dieser Fehler bricht die Pipeline mit einer Meldung ab, aus der hervorgeht,
was zu tun ist. Alles andere ist ein Programmfehler und darf durchschlagen.
"""

from __future__ import annotations


class ShortsError(Exception):
    """Basis fuer alle erwartbaren Abbrueche."""

    exit_code = 1

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.message = message
        self.hint = hint


class UngueltigeAntwortError(ShortsError):
    """Das Modell hat geantwortet, aber kein schema-konformes JSON geliefert.

    sw-coder-medium liefert so mitunter einen leeren Inhalt, obwohl es fertig
    gedacht hat (2 von 8 Skripten, 23.11.2026). Ein neuer Versuch hilft meist.
    """


class AbgeschnittenError(UngueltigeAntwortError):
    """Das Modell hat bis zur Token-Grenze gedacht und nichts ausgegeben.

    Gemessen am 11.12.2026: sw-coder-medium und -low brauchen fuer ein Skript
    14.000 bis 29.000 Tokens, einzelne Laeufe denken endlos (Tiger-Artikel:
    auch bei 60.000 noch kein Ende). Derselbe Artikel geht beim naechsten
    Anlauf meist durch -- darum wie eine unbrauchbare Antwort behandeln.
    """


class ExtractionError(ShortsError):
    """Stufe 1: Artikel nicht erreichbar oder nicht verwertbar."""


class PaywallError(ExtractionError):
    """Stufe 1: Artikel steckt hinter einer Bezahlschranke."""

    exit_code = 3


class RobotsDisallowed(ExtractionError):
    """Stufe 1: robots.txt untersagt das Abrufen."""

    exit_code = 4


class ScriptError(ShortsError):
    """Stufe 2: Das Sprachmodell hat kein verwertbares Skript geliefert."""


class NotApprovedError(ShortsError):
    """Der Zwischenstopp wurde nicht durchlaufen."""

    exit_code = 6


class VoiceError(ShortsError):
    """Stufe 4: Sprachsynthese fehlgeschlagen."""


class TooLongError(ShortsError):
    """Stufe 4: Auch nach dem Kuerzungsdurchlauf zu lang."""


class ImageError(ShortsError):
    """Stufe 5: Bildgenerierung fehlgeschlagen."""


class RenderError(ShortsError):
    """Stufe 6: ffmpeg-Montage fehlgeschlagen."""


class ConfigError(ShortsError):
    """style.yaml, .env oder eine Asset-Datei stimmt nicht."""

    exit_code = 2


class UploadError(ShortsError):
    """Eine Plattform hat den Upload abgelehnt oder ist nicht erreichbar."""
