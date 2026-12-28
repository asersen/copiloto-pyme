"""Acceso al LLM: elección de proveedor, salida estructurada y recuento de tokens."""

import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel

from app.config import get_settings


class LLMNoConfigurado(RuntimeError):
    """Falta la clave del LLM."""


class RespuestaNoValida(ValueError):
    """El LLM no ha devuelto un objeto que cumpla el esquema pedido."""


def es_anthropic() -> bool:
    return get_settings().llm_model.startswith("claude")


@lru_cache
def get_llm() -> BaseChatModel:
    cfg = get_settings()
    if cfg.llm_api_key is None:
        raise LLMNoConfigurado("Falta LLM_API_KEY. Cópiala en el archivo .env.")
    comunes = {"model": cfg.llm_model, "api_key": cfg.llm_api_key, "timeout": 60, "max_retries": 3}
    if es_anthropic():
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(max_tokens=8000, **comunes)
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(**comunes)


# --- Recuento de tokens ---------------------------------------------------------------


@dataclass
class Uso:
    entrada: int = 0
    salida: int = 0
    llamadas: int = 0
    segundos: float = 0.0

    @property
    def coste_usd(self) -> float:
        return calcular_coste(self.entrada, self.salida)


def calcular_coste(entrada: int, salida: int) -> float:
    cfg = get_settings()
    return (entrada * cfg.llm_precio_entrada + salida * cfg.llm_precio_salida) / 1_000_000


_uso: ContextVar[Uso | None] = ContextVar("uso", default=None)


@contextmanager
def medir():
    """Suma los tokens de todas las llamadas al LLM hechas dentro del bloque."""
    uso, inicio = Uso(), time.perf_counter()
    token = _uso.set(uso)
    try:
        yield uso
    finally:
        uso.segundos = round(time.perf_counter() - inicio, 3)
        _uso.reset(token)


def registrar_uso(mensaje: BaseMessage) -> None:
    uso = _uso.get()
    if uso is not None and isinstance(mensaje, AIMessage):
        datos = mensaje.usage_metadata or {}
        uso.entrada += datos.get("input_tokens", 0)
        uso.salida += datos.get("output_tokens", 0)
        uso.llamadas += 1


def pedir_estructurado[T: BaseModel](esquema: type[T], mensajes: list) -> T:
    """Llama al LLM y devuelve un objeto Pydantic ya validado."""
    llm = get_llm().with_structured_output(esquema, method="json_schema", include_raw=True)
    salida = llm.invoke(mensajes)
    registrar_uso(salida["raw"])
    if salida["parsed"] is None:
        raise RespuestaNoValida(f"La respuesta no cumple el esquema: {salida['parsing_error']}")
    return salida["parsed"]
