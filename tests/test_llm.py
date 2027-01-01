import httpx
import openai
import pytest
from pydantic import SecretStr

from app.config import get_settings
from app.llm import (
    ErrorLLM,
    LimitePorMinuto,
    buscar_modelo,
    calcular_coste,
    modelos_disponibles,
    pedir_con_herramientas,
    usar_modelo,
)  # fmt: skip


@pytest.fixture
def claves(monkeypatch):
    def poner(**valores):
        for nombre in ("gemini", "groq", "anthropic", "openai"):
            valor = valores.get(nombre)
            monkeypatch.setattr(get_settings(), f"{nombre}_api_key", valor and SecretStr(valor))
        monkeypatch.setattr(get_settings(), "llm_model", valores.get("modelo"))
        monkeypatch.setattr(get_settings(), "ollama_model", valores.get("ollama"))

    return poner


def ids() -> list[str]:
    return [m.id for m in modelos_disponibles()]


def test_solo_aparecen_los_modelos_con_clave(claves):
    claves(anthropic="x", gemini="y")
    assert ids()[0] == "gemini-3.5-flash-lite"  # primero el gratuito
    assert "claude-haiku-5-5" in ids()
    assert "gpt-6-luna" not in ids()
    claves(anthropic="x", gemini="y", modelo="claude-haiku-5-5")
    assert ids()[0] == "claude-haiku-5-5"
    claves(ollama="qwen3")
    assert ids() == ["qwen3"]


def test_errores_de_configuracion(claves):
    claves()
    with pytest.raises(ErrorLLM, match="GEMINI_API_KEY"):
        buscar_modelo()
    claves(gemini="x")
    with pytest.raises(ErrorLLM, match="no tiene clave"):
        buscar_modelo("gpt-6-luna")


def test_la_clave_ignora_espacios(claves):
    claves(gemini=" abc\n")
    assert buscar_modelo().clave == "abc"
    claves(gemini="  ")
    assert ids() == []


def test_coste(claves):
    claves(gemini="x", anthropic="y")
    assert calcular_coste(1000, 1000, buscar_modelo("gemini-3.5-flash-lite")) == 0
    assert calcular_coste(1_000_000, 0, buscar_modelo("claude-haiku-5-5")) == pytest.approx(0.10)


def test_limite_por_minuto():
    limite = LimitePorMinuto(2, ventana=0.2)
    assert limite.acquire(blocking=False)
    assert limite.acquire(blocking=False)
    assert not limite.acquire(blocking=False)
    assert limite.acquire()  # espera a que quede un hueco


def test_cuota_agotada_se_explica(claves, llm_falso):
    claves(groq="x")
    respuesta = httpx.Response(429, request=httpx.Request("POST", "http://x"))
    llm_falso(openai.RateLimitError("rate limit", response=respuesta, body=None))
    with usar_modelo(None), pytest.raises(ErrorLLM, match="límite de uso") as e:
        pedir_con_herramientas([], [])
    assert e.value.codigo_http == 429
