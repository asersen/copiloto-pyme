"""Configuración leída de variables de entorno (o del archivo .env)."""

from datetime import date
from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

RAIZ = Path(__file__).resolve().parent.parent
DIR_FACTURAS = RAIZ / "data" / "invoices"
DIR_DOCUMENTOS = RAIZ / "data" / "docs"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=RAIZ / ".env", extra="ignore", env_ignore_empty=True)

    llm_model: str = "claude-haiku-5-5"
    llm_api_key: SecretStr | None = None
    llm_precio_entrada: float = 0.10  # dólares por millón de tokens
    llm_precio_salida: float = 0.50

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
