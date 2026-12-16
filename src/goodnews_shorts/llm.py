"""Sprachmodell mit strukturierter Ausgabe und Kostenprotokoll.

Alle Modellanfragen laufen ueber ``structured()``. Zwei Anbieter:

- ``anthropic``: ``client.messages.parse()`` gegen ein Pydantic-Schema.
- ``openai``: jeder Server mit OpenAI-kompatibler Schnittstelle, etwa ein
  selbst gehostetes vLLM. Das Schema geht als ``response_format`` mit; vLLM
  erzwingt es beim Erzeugen. Validiert wird hier trotzdem noch einmal, weil
  nicht jeder Server (oder Proxy davor) das Feld beachtet.

In beiden Faellen ist die Antwort geparst und validiert, wenn sie
zurueckkommt, statt als JSON-String, der irgendwo spaeter zerbricht.
"""

from __future__ import annotations

import os
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel

from .errors import AbgeschnittenError, ConfigError, ShortsError, UngueltigeAntwortError
from .log import get
from .models import CostEntry

if TYPE_CHECKING:
    from .config import LlmCfg

log = get(__name__)


# USD je 1 Mio. Tokens (Eingabe, Ausgabe). Stand Juli 2026.
_PRICING: dict[str, tuple[float, float]] = {
    "claude-fable-5": (10.00, 50.00),
    "claude-mythos-5": (10.00, 50.00),
    "claude-opus-5": (5.00, 25.00),
    "claude-opus-4-8": (5.00, 25.00),
    "claude-opus-4-7": (5.00, 25.00),
    "claude-opus-4-6": (5.00, 25.00),
    "claude-sonnet-5": (3.00, 15.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-haiku-4-5": (1.00, 5.00),
}

# Einfuehrungspreis fuer Sonnet 5, laeuft am 31.08.2026 aus.
_SONNET5_INTRO_UNTIL = date(2026, 8, 31)
_SONNET5_INTRO = (2.00, 10.00)


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    rates = _PRICING.get(model)
    if model == "claude-sonnet-5" and date.today() <= _SONNET5_INTRO_UNTIL:
        rates = _SONNET5_INTRO
    if rates is None:
        return 0.0
    return (input_tokens / 1_000_000) * rates[0] + (output_tokens / 1_000_000) * rates[1]


def load_env(root: Path | None = None) -> None:
    """.env aus dem Projektstamm laden, ohne bestehende Variablen zu ueberschreiben."""
    from dotenv import load_dotenv

    if root is not None:
        candidate = root / ".env"
        if candidate.exists():
            load_dotenv(candidate, override=False)
            return
    load_dotenv(override=False)


# Umgebungsvariable fuer den Schluessel eines OpenAI-kompatiblen Servers.
OPENAI_SCHLUESSEL = "LLM_API_KEY"


def _anthropic_schluessel() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def hat_schluessel(cfg: LlmCfg | None = None) -> bool:
    """Ist fuer den eingestellten Anbieter ueberhaupt ein Schluessel da?

    Damit Aufrufer *vorher* entscheiden koennen, statt mitten in einer Stufe
    ueber eine ConfigError zu stolpern. Der Handbetrieb lebt ohne API, und
    'Kein Schluessel gefunden' ist dort keine hilfreiche Antwort auf die
    Frage, warum ein Video nicht gebaut wird. Ohne ``cfg``: irgendeiner.
    """
    if cfg is None:
        return _anthropic_schluessel() or bool(os.environ.get(OPENAI_SCHLUESSEL))
    if cfg.anbieter == "openai":
        return bool(os.environ.get(OPENAI_SCHLUESSEL))
    return _anthropic_schluessel()


def client():
    """Anthropic-Client. Der Schluessel kommt aus .env oder der Umgebung."""
    import anthropic

    if not _anthropic_schluessel():
        raise ConfigError(
            "Kein ANTHROPIC_API_KEY gefunden.",
            hint="Lege .env aus .env.example an und trage den Schluessel ein.",
        )
    return anthropic.Anthropic()


def _openai_schluessel() -> str:
    schluessel = os.environ.get(OPENAI_SCHLUESSEL, "").strip()
    if not schluessel:
        raise ConfigError(
            f"Kein {OPENAI_SCHLUESSEL} gefunden.",
            hint=f"In .env eintragen: {OPENAI_SCHLUESSEL}=... (Schluessel des eigenen Servers).",
        )
    return schluessel


def openai_modelle(cfg: LlmCfg) -> list[str]:
    """Die Modelle, die der Server anbietet (GET /models)."""
    import httpx

    url = cfg.basis_url.rstrip("/") + "/models"
    try:
        antwort = httpx.get(
            url, headers={"Authorization": f"Bearer {_openai_schluessel()}"}, timeout=15.0
        )
    except httpx.HTTPError as exc:
        raise ShortsError(f"Keine Verbindung zu {cfg.basis_url}: {exc}") from exc
    if antwort.status_code != 200:
        raise ShortsError(f"{url} hat mit {antwort.status_code} geantwortet: {antwort.text[:200]}")
    return [m.get("id", "") for m in antwort.json().get("data", [])]


class RefusalError(ShortsError):
    """Das Modell hat die Anfrage abgelehnt. Kein Fehler, sondern eine Antwort."""

    exit_code = 7


def structured[T: BaseModel](
    *,
    schema: type[T],
    system: str,
    user: str,
    model: str,
    max_tokens: int = 4000,
    effort: str = "high",
    stage: str = "",
    on_cost=None,
    cfg: LlmCfg | None = None,
) -> T:
    """Eine Anfrage, validiert gegen ``schema``.

    ``cfg`` waehlt den Anbieter; ohne ``cfg`` die Claude-API. ``effort`` wirkt
    nur dort. ``on_cost`` bekommt einen CostEntry, falls das Kostenprotokoll
    gefuehrt wird.
    """
    if cfg is not None and cfg.anbieter == "openai":
        return _structured_openai(
            schema=schema,
            system=system,
            user=user,
            model=model,
            max_tokens=max_tokens,
            stage=stage,
            on_cost=on_cost,
            cfg=cfg,
        )

    import anthropic

    cl = client()
    log.debug("LLM-Anfrage", modell=model, stufe=stage, effort=effort)

    try:
        response = cl.messages.parse(
            model=model,
            max_tokens=max_tokens,
            output_config={"effort": effort},
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=schema,
        )
    except anthropic.APIStatusError as exc:
        raise ShortsError(
            f"Die Anthropic-API hat mit {exc.status_code} geantwortet: {exc.message}"
        ) from exc
    except anthropic.APIConnectionError as exc:
        raise ShortsError(f"Keine Verbindung zur Anthropic-API: {exc}") from exc

    if on_cost is not None:
        usage = response.usage
        entry = CostEntry(
            stage=stage,
            kind="llm",
            detail=model,
            input_tokens=usage.input_tokens or 0,
            output_tokens=usage.output_tokens or 0,
            usd=estimate_cost_usd(model, usage.input_tokens or 0, usage.output_tokens or 0),
            at=datetime.now(),
        )
        on_cost(entry)
        log.debug(
            "Tokenverbrauch",
            stufe=stage,
            ein=entry.input_tokens,
            aus=entry.output_tokens,
            usd=round(entry.usd, 4),
        )

    # Auf eine Ablehnung pruefen, bevor auf den Inhalt zugegriffen wird.
    if response.stop_reason == "refusal":
        detail = getattr(response, "stop_details", None)
        grund = getattr(detail, "explanation", None) or "kein Grund angegeben"
        raise RefusalError(
            f"Das Modell hat die Anfrage abgelehnt ({grund}).",
            hint="Bei einem Nachrichtenthema meist ein Fehlalarm. Andere Quelle probieren.",
        )
    if response.stop_reason == "max_tokens":
        raise AbgeschnittenError(
            f"Die Antwort wurde bei {max_tokens} Tokens abgeschnitten.",
            hint="llm.max_tokens in style.yaml erhoehen.",
        )

    parsed = response.parsed_output
    if parsed is None:
        raise ShortsError("Das Modell hat keine schema-konforme Antwort geliefert.")
    return parsed


def _structured_openai[T: BaseModel](
    *,
    schema: type[T],
    system: str,
    user: str,
    model: str,
    max_tokens: int,
    stage: str,
    on_cost,
    cfg: LlmCfg,
) -> T:
    """Dieselbe Anfrage an einen OpenAI-kompatiblen Server (/chat/completions)."""
    import httpx
    from pydantic import ValidationError

    if not model.strip():
        raise ConfigError(
            "In style.yaml ist kein Modell eingetragen (llm.model).",
            hint="'uv run shorts llm-test' zeigt, welche Modelle der Server anbietet.",
        )

    url = cfg.basis_url.rstrip("/") + "/chat/completions"
    log.debug("LLM-Anfrage", anbieter="openai", modell=model, stufe=stage, url=url)
    nutzlast = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()},
        },
    }
    try:
        antwort = httpx.post(
            url,
            json=nutzlast,
            headers={"Authorization": f"Bearer {_openai_schluessel()}"},
            timeout=cfg.timeout_s,
        )
    except httpx.TimeoutException as exc:
        raise ShortsError(
            f"{cfg.basis_url} hat nicht innerhalb von {cfg.timeout_s:.0f} s geantwortet.",
            hint="llm.timeout_s in style.yaml erhoehen oder die Last auf dem Server pruefen.",
        ) from exc
    except httpx.HTTPError as exc:
        raise ShortsError(f"Keine Verbindung zu {cfg.basis_url}: {exc}") from exc
    if antwort.status_code != 200:
        raise ShortsError(
            f"Der Sprachmodell-Server hat mit {antwort.status_code} geantwortet: "
            f"{antwort.text[:300]}"
        )

    daten = antwort.json()
    nutzung = daten.get("usage") or {}
    if on_cost is not None:
        entry = CostEntry(
            stage=stage,
            kind="llm",
            detail=model,
            input_tokens=int(nutzung.get("prompt_tokens") or 0),
            output_tokens=int(nutzung.get("completion_tokens") or 0),
            usd=0.0,  # eigener Server: keine Kosten je Token
            at=datetime.now(),
        )
        on_cost(entry)
        log.debug("Tokenverbrauch", stufe=stage, ein=entry.input_tokens, aus=entry.output_tokens)

    wahl = (daten.get("choices") or [{}])[0]
    nachricht = wahl.get("message") or {}
    if nachricht.get("refusal"):
        raise RefusalError(
            f"Das Modell hat die Anfrage abgelehnt ({nachricht['refusal']}).",
            hint="Bei einem Nachrichtenthema meist ein Fehlalarm. Andere Quelle probieren.",
        )
    if wahl.get("finish_reason") == "length":
        raise AbgeschnittenError(
            f"Die Antwort wurde bei {max_tokens} Tokens abgeschnitten.",
            hint="llm.max_tokens in style.yaml erhoehen.",
        )

    inhalt = _json_aus(nachricht.get("content") or "")
    try:
        return schema.model_validate_json(inhalt)
    except ValidationError as exc:
        log.warning("Antwort passt nicht zum Schema", stufe=stage, anfang=inhalt[:200])
        raise UngueltigeAntwortError(
            "Das Modell hat keine schema-konforme Antwort geliefert.",
            hint=(
                "Beachtet der Server response_format/json_schema? Bei vLLM ist das "
                "eingebaut; ein Proxy davor muss das Feld durchreichen."
            ),
        ) from exc


def _json_aus(text: str) -> str:
    """Das JSON aus einer Antwort holen.

    Denkende Modelle schicken mitunter einen <think>-Block voraus, andere
    packen das JSON in einen Codezaun. Beides ist kein Grund zu scheitern.
    """
    text = text.strip()
    if "</think>" in text:
        text = text.rsplit("</think>", 1)[1].strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        text = text.rsplit("```", 1)[0]
    anfang, ende = text.find("{"), text.rfind("}")
    if anfang != -1 and ende > anfang:
        text = text[anfang : ende + 1]
    return text
