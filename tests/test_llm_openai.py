"""Der Weg ueber einen OpenAI-kompatiblen Server (selbst gehostetes vLLM).

Der Server selbst wird hier nicht angesprochen -- httpx.post ist ersetzt.
Geprueft wird, was hinausgeht (Adresse, Schluessel, Schema) und wie die
Antwort gelesen wird.
"""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import BaseModel, ValidationError

from goodnews_shorts import llm
from goodnews_shorts.config import LlmCfg
from goodnews_shorts.errors import ConfigError, ShortsError

CFG = LlmCfg(anbieter="openai", basis_url="https://modelle.test/v1/", model="mein-modell")


class Probe(BaseModel):
    stadt: str
    zahl: int


def _antwort(inhalt: str, finish: str = "stop", usage=None) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": inhalt}, "finish_reason": finish}],
            "usage": usage or {"prompt_tokens": 120, "completion_tokens": 30},
        },
    )


@pytest.fixture
def gesendet(monkeypatch):
    monkeypatch.setenv(llm.OPENAI_SCHLUESSEL, "test-schluessel")
    calls: list[dict] = []
    antworten: list[httpx.Response] = []

    def post(url, json=None, headers=None, timeout=None):
        calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        return antworten.pop(0)

    monkeypatch.setattr(httpx, "post", post)
    return calls, antworten


def _frage(**extra):
    return llm.structured(
        schema=Probe, system="S", user="U", model=CFG.model, max_tokens=500,
        stage="script", cfg=CFG, **extra,
    )


def test_anfrage_geht_an_den_eigenen_server_mit_schema(gesendet):
    calls, antworten = gesendet
    antworten.append(_antwort('{"stadt": "Wien", "zahl": 2}'))

    ergebnis = _frage()

    assert ergebnis == Probe(stadt="Wien", zahl=2)
    (c,) = calls
    assert c["url"] == "https://modelle.test/v1/chat/completions", "doppelter Schraegstrich"
    assert c["headers"]["Authorization"] == "Bearer test-schluessel"
    assert c["json"]["model"] == "mein-modell"
    assert c["json"]["messages"][0] == {"role": "system", "content": "S"}
    schema = c["json"]["response_format"]["json_schema"]["schema"]
    assert set(schema["properties"]) == {"stadt", "zahl"}
    assert c["timeout"] == CFG.timeout_s


@pytest.mark.parametrize(
    "inhalt",
    [
        '<think>erst nachdenken {"x": 1}</think>\n{"stadt": "Wien", "zahl": 2}',
        '```json\n{"stadt": "Wien", "zahl": 2}\n```',
        'Hier das Ergebnis: {"stadt": "Wien", "zahl": 2}',
    ],
)
def test_denkblock_und_codezaun_stoeren_nicht(gesendet, inhalt):
    _, antworten = gesendet
    antworten.append(_antwort(inhalt))
    assert _frage().stadt == "Wien"


def test_kosten_null_aber_tokens_gezaehlt(gesendet):
    _, antworten = gesendet
    antworten.append(_antwort('{"stadt": "Wien", "zahl": 2}'))
    eintraege = []
    _frage(on_cost=eintraege.append)
    (e,) = eintraege
    assert (e.input_tokens, e.output_tokens, e.usd) == (120, 30, 0.0)


def test_abgeschnittene_antwort_sagt_was_zu_tun_ist(gesendet):
    _, antworten = gesendet
    antworten.append(_antwort('{"stadt": "Wi', finish="length"))
    with pytest.raises(ShortsError) as exc:
        _frage()
    assert "max_tokens" in (exc.value.hint or "")


def test_falsches_schema_wird_nicht_durchgewunken(gesendet):
    _, antworten = gesendet
    antworten.append(_antwort('{"stadt": "Wien"}'))
    with pytest.raises(ShortsError) as exc:
        _frage()
    assert "json_schema" in (exc.value.hint or "")


def test_serverfehler_wird_gemeldet(gesendet):
    _, antworten = gesendet
    antworten.append(httpx.Response(401, text="invalid api key"))
    with pytest.raises(ShortsError) as exc:
        _frage()
    assert "401" in exc.value.message


def test_ohne_modellname_kein_anruf(gesendet):
    calls, _ = gesendet
    leer = CFG.model_copy(update={"model": ""})
    with pytest.raises(ConfigError) as exc:
        llm.structured(schema=Probe, system="S", user="U", model="", cfg=leer)
    assert "llm-test" in (exc.value.hint or "")
    assert calls == []


def test_ohne_schluessel_klare_meldung(monkeypatch):
    monkeypatch.delenv(llm.OPENAI_SCHLUESSEL, raising=False)
    with pytest.raises(ConfigError) as exc:
        _frage()
    assert llm.OPENAI_SCHLUESSEL in exc.value.message


def test_schluessel_je_anbieter(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", llm.OPENAI_SCHLUESSEL):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    assert llm.hat_schluessel(LlmCfg()) is True
    # Ein Anthropic-Schluessel gilt nicht fuer den eigenen Server.
    assert llm.hat_schluessel(CFG) is False
    monkeypatch.setenv(llm.OPENAI_SCHLUESSEL, "abc")
    assert llm.hat_schluessel(CFG) is True


def test_openai_ohne_adresse_wird_abgelehnt():
    with pytest.raises(ValidationError):
        LlmCfg(anbieter="openai", basis_url="")


def test_kanaleinstellung_zeigt_auf_den_eigenen_server(style):
    """style.yaml im Projekt: der eigene Server, nicht die Claude-API."""
    assert style.llm.anbieter == "openai"
    assert style.llm.basis_url.endswith("/v1")


def test_stufe_2_reicht_die_einstellung_durch(style, monkeypatch):
    from goodnews_shorts.stages import script as s_script

    gesehen = {}

    def fake(**kwargs):
        gesehen.update(kwargs)
        raise ShortsError("genug gesehen")

    monkeypatch.setattr(s_script, "structured", fake)
    from datetime import datetime

    from goodnews_shorts.models import Article

    artikel = Article(
        url="https://beispiel.test/a", title="T", text="Text " * 50, fetched_at=datetime.now()
    )
    with pytest.raises(ShortsError):
        s_script.generate(artikel, style)
    assert gesehen["cfg"] is style.llm


def test_json_aus_ohne_klammern_bleibt_text():
    assert llm._json_aus("kein json") == "kein json"
    assert json.loads(llm._json_aus('{"a": 1}')) == {"a": 1}
