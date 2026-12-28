"""Conexiones a PostgreSQL: una con permisos completos y otra de solo lectura."""

import psycopg
from pgvector.psycopg import register_vector

from app.config import get_settings


def conectar() -> psycopg.Connection:
    """Conexión de la aplicación (indexar documentos, cargar datos)."""
    con = psycopg.connect(get_settings().database_url, connect_timeout=5)
    register_vector(con)
    return con


def conectar_solo_lectura() -> psycopg.Connection:
    """Conexión con la que se ejecuta el SQL que escribe el LLM."""
    return psycopg.connect(
        get_settings().database_url_ro,
        connect_timeout=5,
        options="-c statement_timeout=5000 -c default_transaction_read_only=on",
    )
