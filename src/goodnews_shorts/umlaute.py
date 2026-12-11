"""ASCII-Ersatzschreibungen im Sprechtext erkennen.

Quelltext dieses Projekts schreibt `Woerter` und `laeuft` -- das ist Absicht.
Sprechtext darf das nicht: Die Stimme spricht vor, was dasteht, und aus `zurueck`
wird `zu-ru-eck`. Belegt ueber die Lautschrift:

    Rueckkehr -> rˈuːɛkˌeːɾ     Rückkehr -> rˈʏkeːɾ

Der Fehler ist zweimal aufgetreten -- einmal in der Testvorlage, einmal im
Skript eines echten Projekts. Beide Male fiel er erst beim Anhoeren auf, weil
keine Stufe ihn meldet: Die Buchstaben sind darstellbar, die Stimme also
unschuldig, und die damalige Lautpruefung der Stimme schwieg zu Recht.

Erkannt wird an einer Liste eindeutiger Formen, nicht an den blossen
Buchstabenfolgen. `Bauern` enthaelt voellig zu Recht ein `ue`, `muss` ein `ss`
-- eine Heuristik ueber `ue|ae|oe` allein wuerde dauernd falsch anschlagen.
Die Liste ist bewusst unvollstaendig: lieber ein paar Faelle uebersehen als
Warnungen erzeugen, die man sich abgewoehnt.
"""

from __future__ import annotations

import re

# Eindeutige Ersatzschreibungen. Jede Form hier hat keine gueltige deutsche
# Lesart, in der die Buchstabenfolge so gemeint ist.
ERSATZFORMEN = (
    "ueber",
    "zurueck",
    "fruehe",
    "moeglich",
    "gefaehrdet",
    "saeuge",
    "verbaende",
    "bestaende",
    "schaetz",
    "hoehe",
    "groess",
    "laeuft",
    "waehrend",
    "aehnlich",
    "natuerlich",
    "fuer ",
    "koennen",
    "muessen",
    # 07.10.2026: "guenstiger" und "endgueltig" rutschten im E-Auto-Skript durch.
    "guenstig",
    "gueltig",
    "naechst",
    "spaet",
    "waechst",
    "faellt",
    "kuerz",
    "wuerde",
    "haett",
    "koennt",
)


def ersatzschreibungen(text: str) -> list[str]:
    """Die gefundenen Ersatzformen, in der Reihenfolge der Liste.

    Leer heisst nicht "sauber" -- nur "keine der bekannten Formen".
    """
    klein = text.lower()
    return [form.strip() for form in ERSATZFORMEN if form in klein]


# --------------------------------------------------------------------------
# Ergaenzen statt nur warnen (seit 20.10.2026)
# --------------------------------------------------------------------------
#
# Die Liste oben verpasste im Amazonas-Skript vier von vier Formen
# ("Flaeche", "Behoerden", "zerstoerte", "baeume") -- die KI hatte das ganze
# Skript in Ersatzschreibung geliefert. Eine Liste wird nie vollstaendig.
# Deshalb hier die Gegenrichtung: Jedes ae/oe/ue gilt als Ersatz, ausser es
# steht in einer der Lagen, in denen Deutsch es wirklich schreibt (au-e,
# eu-e, qu-e) oder das Wort steht unten. Was ersetzt wird, meldet das
# Einlesen Wort fuer Wort -- ein Fehlgriff faellt also auf.

# Woerter (Anfaenge), in denen ae/oe/ue richtig ist. Kleinbuchstaben.
AUSNAHMEN = (
    "zuerst", "aktuell", "eventuell", "virtuell", "sexuell", "manuell",
    "individuell", "konzeptuell", "intellektuell", "duell", "statue",
    "poet", "poesie", "goethe", "oboe", "aloe", "koexist", "koeffizient",
    "israel", "michael", "raphael", "ismael", "manuel", "samuel", "joel",
    "noel", "zoe", "chloe", "phoenix", "suez", "aerosol", "aerob", "paella",
    "blue", "true", "issue", "value", "venue", "tuesday",
    "puerto", "guerill", "kongruen", "influen", "duet", "aero", "maestr",
    "poem", "boeing", "phoebe",
)

_WORT = re.compile(r"[A-Za-zÄÖÜäöüß]+")
_ERSATZ = {"ae": "ä", "oe": "ö", "ue": "ü"}


def _ergaenzt(wort: str) -> str:
    klein = wort.lower()
    if klein.startswith(AUSNAHMEN):
        return wort
    out = []
    i = 0
    while i < len(wort):
        paar = klein[i : i + 2]
        davor = klein[i - 1] if i else ""
        # au-e, eu-e, qu-e, ou-e: "Bauer", "neue", "Quelle", "Silhouette" --
        # dort ist ue echt.
        if paar in _ERSATZ and not (paar == "ue" and davor and davor in "aeqo"):
            zeichen = _ERSATZ[paar]
            out.append(zeichen.upper() if wort[i].isupper() else zeichen)
            i += 2
            continue
        out.append(wort[i])
        i += 1
    return "".join(out)


def ergaenzen(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Ersatzschreibungen durch Umlaute ersetzen. Gibt Text und (alt, neu) zurueck."""
    aenderungen: list[tuple[str, str]] = []

    def ersetze(treffer: re.Match) -> str:
        alt = treffer.group(0)
        neu = _ergaenzt(alt)
        if neu != alt:
            aenderungen.append((alt, neu))
        return neu

    return _WORT.sub(ersetze, text), aenderungen
