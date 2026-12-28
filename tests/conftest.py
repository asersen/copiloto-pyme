import os

import pytest
from langchain_core.messages import AIMessage

from app.config import Settings

# Los tests no usan el .env de quien los ejecuta ni descargan modelos.
Settings.model_config["env_file"] = None
os.environ.update(
    FECHA_REFERENCIA="2026-12-28", EMBEDDINGS_MODEL="pruebas", LLM_MODEL="claude-haiku-5-5",
    GEMINI_API_KEY="", GROQ_API_KEY="", OPENAI_API_KEY="", OLLAMA_MODEL="",
    ANTHROPIC_API_KEY="clave-de-prueba",
)  # fmt: skip
USO = {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}


class LLMFalso:
    """Devuelve respuestas preparadas y guarda los mensajes que recibe."""

    def __init__(self, *respuestas):
        self.respuestas = list(respuestas)
        self.recibido = []
        self.tool_choice = []

    def invoke(self, mensajes):
        self.recibido.append(list(mensajes))
        respuesta = self.respuestas.pop(0)
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta

    def bind_tools(self, _herramientas, tool_choice=None):
        self.tool_choice.append(tool_choice)
        return self

    def with_structured_output(self, _esquema, **_opciones):
        padre = self

        class Estructurado:
            def invoke(self, mensajes):
                objeto = padre.invoke(mensajes)
                return {
                    "raw": AIMessage("", usage_metadata=USO),
                    "parsed": objeto,
                    "parsing_error": None if objeto else "formato incorrecto",
                }

        return Estructurado()


@pytest.fixture
def llm_falso(monkeypatch):
    def preparar(*respuestas) -> LLMFalso:
        falso = LLMFalso(*respuestas)
        monkeypatch.setattr("app.llm.get_llm", lambda: falso)
        return falso

    return preparar
