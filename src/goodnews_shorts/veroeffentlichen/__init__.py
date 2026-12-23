"""Einen fertigen Short auf YouTube und TikTok veroeffentlichen.

Zwei Wege, weil die Plattformen Verschiedenes verlangen:

- **YouTube** ueber den Knopf: ein Klick, Felder aus metadata.yaml,
  Sichtbarkeit aus style.yaml. Seit 24.09.2026 live erprobt.
- **TikTok** als Entwurf in den Posteingang der App (``tiktok_entwurf``);
  gepostet wird dort von Hand. Direct Post ist am 23.11.2026 entfernt
  worden, der Audit dafuer war abgelehnt.

Was hochgeladen ist, wird sofort vermerkt; die Video-ID ist die Sperre gegen
Duplikate.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

import httpx

from ..config import Style
from ..errors import UploadError
from ..log import get
from ..project import PLATTFORMEN, Project
from . import tiktok, youtube
from .felder import Ergebnis, Felder
from .zugang import Tokenablage, app_oder_fehler

log = get(__name__)

MODULE = {"youtube": youtube, "tiktok": tiktok}

# Was der Ein-Klick-Knopf bedient. TikTok nie: Es bekommt einen Entwurf
# (siehe tiktok_entwurf), gepostet wird in der App.
KNOPF = ("youtube",)

# Ein Upload von 20 MB ueber eine maessige Leitung darf dauern.
ZEITGRENZE = httpx.Timeout(30.0, read=300.0, write=300.0)


def neuer_client() -> httpx.Client:
    return httpx.Client(timeout=ZEITGRENZE)


def gueltiges_token(plattform: str, ablage: Tokenablage, client: httpx.Client) -> str:
    """Ein Access-Token, das noch eine Weile haelt -- notfalls erneuert."""
    token = ablage.lesen(plattform)
    name = dict(PLATTFORMEN)[plattform]
    if not token or not token.get("refresh_token"):
        raise UploadError(
            f"Nicht mit {name} verbunden.",
            hint="In der Oberfläche auf „Verbinden“ klicken und dort anmelden.",
        )
    if Tokenablage.frisch(token):
        return token["access_token"]
    neu = MODULE[plattform].erneuern(client, app_oder_fehler(plattform), token["refresh_token"])
    ablage.schreiben(plattform, neu)
    return neu["access_token"]


def verbindung_pruefen(
    plattform: str, style: Style, client: httpx.Client | None = None
) -> str:
    """Die Verbindung wirklich ausprobieren, nicht nur die Datei ansehen.

    Erneuert den Zugang bei der Plattform. Genau das scheitert, wenn die
    Anmeldung abgelaufen oder widerrufen ist -- bei YouTube im Testmodus
    nach sieben Tagen (Abschnitt 35). Bei TikTok kommt der Kontoname dazu,
    damit sichtbar ist, *welches* Konto verbunden ist. YouTube verraet ihn
    mit dem Recht ``youtube.upload`` nicht.
    """
    import time

    ablage = Tokenablage(style.root)
    token = ablage.lesen(plattform)
    name = dict(PLATTFORMEN)[plattform]
    if not token or not token.get("refresh_token"):
        raise UploadError(
            f"Nicht mit {name} verbunden.",
            hint="Auf „Verbinden“ klicken und dort anmelden.",
        )
    eigener = client is None
    client = client or neuer_client()
    try:
        neu = MODULE[plattform].erneuern(client, app_oder_fehler(plattform), token["refresh_token"])
        ablage.schreiben(plattform, neu)
        konto = ""
        if plattform == "tiktok":
            k = tiktok.konto(client, neu["access_token"])
            konto = f"{k.nickname} (@{k.benutzername})" if k.benutzername else k.nickname
    finally:
        if eigener:
            client.close()
    ablage.vermerken(plattform, geprueft_am=time.time(), **({"konto": konto} if konto else {}))
    return f"{name} antwortet, die Verbindung steht" + (f": {konto}." if konto else ".")


def veroeffentlichen(
    projekt: Project,
    style: Style,
    plattformen: list[str] | None = None,
    notiz: Callable[[str], None] = lambda _t: None,
    client: httpx.Client | None = None,
    erneut: bool = False,
    geplant: datetime | None = None,
) -> list[Ergebnis]:
    """short.mp4 auf die gewuenschten Plattformen laden und das Ergebnis vermerken.

    Plattformen, auf die diese Anwendung schon hochgeladen hat, werden
    uebersprungen -- es sei denn, ``erneut`` ist gesetzt. Mit ``geplant``
    geht das Video erst zu dieser Zeit online.
    """
    if geplant is not None and geplant <= datetime.now(geplant.tzinfo):
        raise UploadError(
            "Die geplante Zeit ist schon vorbei.",
            hint="Eine Zeit in der Zukunft wählen oder das Häkchen bei „Planen“ entfernen.",
        )
    plattformen = plattformen or [p for p in style.upload.plattformen if p in KNOPF]
    if "tiktok" in plattformen:
        raise UploadError(
            "TikTok geht nicht über den Knopf.",
            hint="TikTok bekommt einen Entwurf -- über die Projektseite, gepostet wird in der App.",
        )
    abgeschaltet = [p for p in plattformen if p not in style.upload.plattformen]
    if abgeschaltet:
        namen = ", ".join(dict(PLATTFORMEN)[p] for p in abgeschaltet)
        raise UploadError(
            f"{namen} ist für den Knopf nicht eingeschaltet.",
            hint="Einstellung upload.plattformen in style.yaml; Gründe in "
            "docs/veroeffentlichen.md.",
        )
    zustand = _fertig_oder_fehler(projekt)
    felder = Felder.aus_datei(projekt.metadata_file)
    ablage = Tokenablage(style.root)

    eigener_client = client is None
    client = client or neuer_client()
    ergebnisse: list[Ergebnis] = []
    fehler: list[tuple[str, UploadError]] = []
    try:
        for plattform in plattformen:
            name = dict(PLATTFORMEN)[plattform]
            if zustand.hochgeladen_auf(plattform) and not erneut:
                notiz(f"{name}: schon hochgeladen, übersprungen")
                continue
            try:
                notiz(f"{name}: Zugang prüfen")
                token = gueltiges_token(plattform, ablage, client)
                notiz(f"{name}: Video wird hochgeladen")
                ergebnis = youtube.hochladen(
                    client, token, projekt.mp4, felder, style.upload, geplant,
                    sprache=style.channel.language,
                )
            except UploadError as exc:
                notiz(f"{name}: {exc.message}")
                fehler.append((name, exc))
                continue

            # Sofort schreiben, nicht erst am Ende: Scheitert die naechste
            # Plattform, ist dieser Upload trotzdem festgehalten.
            _vermerken(projekt, ergebnis)
            ergebnisse.append(ergebnis)
            if ergebnis.sichtbarkeit == youtube.GEPLANT and ergebnis.seit:
                stand = f"geht am {ergebnis.seit:%d.%m. um %H:%M} online"
            elif ergebnis.oeffentlich:
                stand = "öffentlich"
            else:
                stand = f"als {ergebnis.sichtbarkeit}"
            notiz(f"{name}: hochgeladen, {stand}")
            log.info("Veroeffentlicht", plattform=plattform, video_id=ergebnis.video_id)
    finally:
        if eigener_client:
            client.close()

    if fehler:
        namen = " und ".join(n for n, _ in fehler)
        erster = fehler[0][1]
        geschafft = ", ".join(dict(PLATTFORMEN)[e.plattform] for e in ergebnisse)
        raise UploadError(
            f"{namen}: {erster.message}" + (f" ({geschafft} hat geklappt.)" if geschafft else ""),
            hint=erster.hint,
        )
    return ergebnisse


def _fertig_oder_fehler(projekt: Project):
    zustand = projekt.read_state()
    if not zustand.done("render") or not projekt.mp4.exists():
        raise UploadError(
            "Es gibt noch kein fertiges Video.", hint="Erst montieren, dann veröffentlichen."
        )
    return zustand


def _vermerken(projekt: Project, ergebnis: Ergebnis) -> None:
    zustand = projekt.read_state()
    zustand.vermerke_upload(
        ergebnis.plattform,
        video_id=ergebnis.video_id,
        url=ergebnis.url,
        sichtbarkeit=ergebnis.sichtbarkeit,
        oeffentlich=ergebnis.oeffentlich,
        seit=ergebnis.seit,
    )
    projekt.write_state(zustand)


def _tiktok_eingeschaltet(style: Style) -> None:
    if "tiktok" not in style.upload.plattformen:
        raise UploadError(
            "TikTok ist nicht eingeschaltet.",
            hint="Einstellung upload.plattformen in style.yaml; Gründe in "
            "docs/veroeffentlichen.md.",
        )


def tiktok_entwurf(
    projekt: Project,
    style: Style,
    notiz: Callable[[str], None] = lambda _t: None,
    client: httpx.Client | None = None,
    erneut: bool = False,
    warte: Callable[[float], None] | None = None,
) -> Ergebnis:
    """Das Video als Entwurf in den TikTok-Posteingang -- veroeffentlicht wird in der App.

    Der Weg ohne Direct-Post-Audit (abgelehnt am 05.10.2026). Vermerkt wird
    der Entwurf als hochgeladen, aber nicht live: Live ist er erst, wenn er
    in der App gepostet ist, und das traegt man auf der Projektseite ein.
    """
    _tiktok_eingeschaltet(style)
    zustand = _fertig_oder_fehler(projekt)
    if zustand.hochgeladen_auf("tiktok") and not erneut:
        raise UploadError(
            "Dieses Video ist schon an TikTok gegangen.",
            hint="Ein zweiter Entwurf wäre ein Duplikat -- erst im Posteingang nachsehen.",
        )
    eigener = client is None
    client = client or neuer_client()
    try:
        notiz("TikTok: Zugang prüfen")
        token = gueltiges_token("tiktok", Tokenablage(style.root), client)
        notiz("TikTok: Video wird als Entwurf hochgeladen")

        def vermerken(publish_id: str) -> None:
            # Sofort, nicht erst nach dem Warten: Liegt die Datei bei TikTok,
            # waere ein zweiter Klick ein Duplikat.
            _vermerken(projekt, _entwurf(publish_id))
            log.info("TikTok-Entwurf hochgeladen", publish_id=publish_id)

        publish_id, status = tiktok.als_entwurf(
            client, token, projekt.mp4, notiz=notiz, warte=warte, hochgeladen=vermerken
        )
    finally:
        if eigener:
            client.close()
    log.info("TikTok-Entwurf", publish_id=publish_id, stand=status)
    return _entwurf(publish_id)


def _entwurf(publish_id: str) -> Ergebnis:
    return Ergebnis(
        plattform="tiktok",
        video_id=publish_id,
        url="",
        sichtbarkeit="ENTWURF",
        oeffentlich=False,
    )


def zusammenfassung(ergebnisse: list[Ergebnis]) -> str:
    """Eine Zeile fuer die Oberflaeche -- mit dem Hinweis, wenn etwas privat blieb."""
    if not ergebnisse:
        return "nichts hochgeladen"
    teile = []
    for e in ergebnisse:
        name = dict(PLATTFORMEN)[e.plattform]
        teile.append(f"{name} öffentlich" if e.oeffentlich else f"{name} als {e.sichtbarkeit}")
    return ", ".join(teile)
