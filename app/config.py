"""Configuración leída de variables de entorno (o del archivo .env)."""

from datetime import date
from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

RAIZ = Path(__file__).resolve().parent.parent
DIR_FACTURAS = RAIZ / "data" / "invoices"
DIR_DIFICILES = RAIZ / "data" / "invoices_dificiles"
DIR_DOCUMENTOS = RAIZ / "data" / "docs"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=RAIZ / ".env", extra="ignore", env_ignore_empty=True)

    llm_model: str | None = None  # por defecto, el primero de modelos.yaml con clave
    gemini_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    ollama_model: str | None = None
    ollama_url: str = "http://localhost:11434/v1"

    database_url: str = "postgresql://copiloto:copiloto@localhost:5432/copiloto"
    database_url_ro: str = "postgresql://copiloto_ro:copiloto_ro@localhost:5432/copiloto"

    embeddings_model: str = "intfloat/multilingual-e5-small"
    fecha_referencia: date | None = None

    @property
    def hoy(self) -> date:
        return self.fecha_referencia or date.today()


@lru_cache
def get_settings() -> Settings:
    return Settings()
