"""Acceso al LLM: elección de modelo, límites de uso, salida estructurada y tokens."""

import logging
import threading
import time
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

import anthropic
import openai
import yaml
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.rate_limiters import BaseRateLimiter
from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError
from pydantic import BaseModel

from app.config import get_settings

log = logging.getLogger("copiloto.llm")

URL_GROQ = "https://api.groq.com/openai/v1"
ERRORES_PROVEEDOR = (anthropic.APIError, openai.APIError, ChatGoogleGenerativeAIError)


class ErrorLLM(RuntimeError):
    """No se puede usar el modelo. El mensaje se le puede enseñar al usuario."""

    def __init__(self, mensaje: str, codigo_http: int = 502):
        super().__init__(mensaje)
        self.codigo_http = codigo_http


class RespuestaNoValida(ValueError):
    """El LLM no ha devuelto un objeto que cumpla el esquema pedido."""


# --- Modelos disponibles --------------------------------------------------------------


class Modelo(BaseModel):
    id: str
    nombre: str
    proveedor: Literal["gemini", "groq", "anthropic", "openai", "ollama"]
    gratis: bool = False
    precio_entrada: float = 0
    precio_salida: float = 0
    por_minuto: int | None = None

    @property
    def clave(self) -> str | None:
        """Clave del proveedor, o None si no está configurada."""
        if self.proveedor == "ollama":
            return "ollama"  # el cliente la exige, pero Ollama la ignora
        secreto = getattr(get_settings(), f"{self.proveedor}_api_key")
        return (secreto.get_secret_value().strip() or None) if secreto else None


@lru_cache
def _catalogo() -> list[Modelo]:
    texto = Path(__file__).with_name("modelos.yaml").read_text(encoding="utf-8")
    return [Modelo(**m) for m in yaml.safe_load(texto)]


def modelos_disponibles() -> list[Modelo]:
    """Modelos con clave configurada. El primero es el que se usa por defecto."""
    cfg = get_settings()
    modelos = [m for m in _catalogo() if m.clave]
    if cfg.ollama_model:
        nombre = f"{cfg.ollama_model} (Ollama)"
        modelos.append(Modelo(id=cfg.ollama_model, nombre=nombre, proveedor="ollama", gratis=True))
    return sorted(modelos, key=lambda m: m.id != cfg.llm_model)


def buscar_modelo(id_: str | None = None) -> Modelo:
    modelos = modelos_disponibles()
    if not modelos:
        raise ErrorLLM(
            "No hay ningún modelo configurado. Escribe una clave en el archivo .env, por ejemplo "
            "GEMINI_API_KEY (es gratuita), y reinicia.",
            503,
        )
    if id_ is None:
        return modelos[0]
    for modelo in modelos:
        if modelo.id == id_:
            return modelo
    raise ErrorLLM(f"El modelo {id_!r} no existe o no tiene clave.", 422)


_modelo: ContextVar[Modelo | None] = ContextVar("modelo", default=None)


@contextmanager
def usar_modelo(id_: str | None):
    """Todas las llamadas al LLM dentro del bloque usan este modelo."""
    token = _modelo.set(buscar_modelo(id_))
    try:
        yield _modelo.get()
    finally:
        _modelo.reset(token)


def modelo_actual() -> Modelo:
    return _modelo.get() or buscar_modelo()


# --- Clientes -------------------------------------------------------------------------


class LimitePorMinuto(BaseRateLimiter):
    """Espera lo justo para no pasar de `maximo` llamadas en 60 segundos.

    A diferencia del limitador de LangChain, no reparte las llamadas: una pregunta suelta
    hace todas las suyas seguidas, sin esperas.
    """

    def __init__(self, maximo: int, ventana: float = 60.0):
        self.maximo, self.ventana = maximo, ventana
        self._llamadas: deque[float] = deque()
        self._cerrojo = threading.Lock()

    def acquire(self, *, blocking: bool = True) -> bool:
        while True:
            with self._cerrojo:
                ahora = time.monotonic()
                while self._llamadas and ahora - self._llamadas[0] >= self.ventana:
                    self._llamadas.popleft()
                if len(self._llamadas) < self.maximo:
                    self._llamadas.append(ahora)
                    return True
                espera = self.ventana - (ahora - self._llamadas[0])
            if not blocking:
                return False
            time.sleep(espera)

    async def aacquire(self, *, blocking: bool = True) -> bool:
        raise NotImplementedError("El proyecto solo usa llamadas síncronas")


@lru_cache
def _cliente(id_: str) -> BaseChatModel:
    modelo = buscar_modelo(id_)
    comunes = {"model": modelo.id, "api_key": modelo.clave, "timeout": 90, "max_retries": 4}
    if modelo.por_minuto:
        comunes["rate_limiter"] = LimitePorMinuto(modelo.por_minuto)

    if modelo.proveedor == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(**comunes)
    if modelo.proveedor == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(max_tokens=16000, **comunes)

    from langchain_openai import ChatOpenAI

    if modelo.proveedor == "openai":
        return ChatOpenAI(use_responses_api=True, **comunes)
    # Groq y Ollama hablan el mismo protocolo que OpenAI (la versión clásica).
    url = URL_GROQ if modelo.proveedor == "groq" else get_settings().ollama_url
    return ChatOpenAI(base_url=url, use_responses_api=False, **comunes)


def get_llm() -> BaseChatModel:
    return _cliente(modelo_actual().id)


# --- Recuento de tokens ---------------------------------------------------------------


@dataclass
class Uso:
    entrada: int = 0
    salida: int = 0
    llamadas: int = 0
    segundos: float = 0.0


def calcular_coste(entrada: int, salida: int, modelo: Modelo) -> float:
    return (entrada * modelo.precio_entrada + salida * modelo.precio_salida) / 1_000_000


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


def _registrar_uso(mensaje: BaseMessage) -> None:
    uso = _uso.get()
    if uso is not None and isinstance(mensaje, AIMessage):
        datos = mensaje.usage_metadata or {}
        uso.entrada += datos.get("input_tokens", 0)
        uso.salida += datos.get("output_tokens", 0)
        uso.llamadas += 1


# --- Llamadas -------------------------------------------------------------------------


def _explicar(error: Exception) -> ErrorLLM:
    """Convierte el error de cualquier proveedor en un mensaje útil."""
    nombre = modelo_actual().nombre
    causa = error.__cause__
    codigo = getattr(error, "status_code", None) or getattr(causa, "code", None)
    texto = str(error)
    if codigo == 429 or "RESOURCE_EXHAUSTED" in texto:
        return ErrorLLM(
            f"{nombre} ha llegado a su límite de uso. Espera un poco o elige otro modelo.", 429
        )
    if codigo in (401, 403) or "api key" in texto.lower():
        variable = f"{modelo_actual().proveedor.upper()}_API_KEY"
        return ErrorLLM(
            f"{nombre} ha rechazado la clave. Revisa {variable} en el archivo .env o, si usas "
            "Codespaces, en sus secrets."
        )
    if isinstance(error, openai.APIConnectionError | anthropic.APIConnectionError):
        return ErrorLLM(f"No se puede conectar con {nombre}.")
    return ErrorLLM(f"{nombre} ha devuelto un error ({codigo or type(error).__name__}).")


def _invocar(llm, mensajes: list):
    try:
        return llm.invoke(mensajes)
    except ERRORES_PROVEEDOR as e:
        raise _explicar(e) from e


def pedir_con_herramientas(mensajes: list, herramientas: list, permitir: bool = True) -> AIMessage:
    """El LLM responde o pide herramientas. Con permitir=False, solo puede responder."""
    opciones = {}
    if not permitir:
        es_anthropic = modelo_actual().proveedor == "anthropic"
        opciones["tool_choice"] = {"type": "none"} if es_anthropic else "none"
    mensaje = _invocar(get_llm().bind_tools(herramientas, **opciones), mensajes)
    _registrar_uso(mensaje)
    return mensaje


def pedir_estructurado[T: BaseModel](esquema: type[T], mensajes: list) -> T:
    """Llama al LLM y devuelve un objeto Pydantic ya validado."""
    llm = get_llm().with_structured_output(esquema, method="json_schema", include_raw=True)
    salida = _invocar(llm, mensajes)
    _registrar_uso(salida["raw"])
    if salida["parsed"] is None:
        log.warning("%s: %s", esquema.__name__, salida["parsing_error"])
        raise RespuestaNoValida("El modelo no ha devuelto los datos con el formato correcto")
    return salida["parsed"]
