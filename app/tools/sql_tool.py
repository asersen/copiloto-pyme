"""Funcionalidad 1: preguntas en lenguaje natural sobre la base de datos."""

from datetime import date, datetime, timedelta
from decimal import Decimal

import psycopg

from app.agent.prompts import prompt_sql
from app.config import get_settings
from app.db import conectar_solo_lectura
from app.llm import RespuestaNoValida, pedir_estructurado
from app.schemas import ConsultaSQL, ResultadoSQL
from app.tools.sql_validator import SQLNoPermitido, validar_sql

MAX_REINTENTOS = 2


def _a_json(valor):
    if isinstance(valor, Decimal):
        return float(valor)
    if isinstance(valor, datetime) and valor.time() == datetime.min.time():
        return valor.date().isoformat()
    if isinstance(valor, date | datetime):
        return valor.isoformat()
    if isinstance(valor, timedelta):
        return str(valor)
    return valor


def ejecutar_sql(sql_validado: str) -> tuple[list[str], list[list]]:
    """Ejecuta una consulta ya validada con el usuario de solo lectura."""
    with conectar_solo_lectura() as con, con.cursor() as cur:
        cur.execute(sql_validado)
        columnas = [c.name for c in cur.description]
        return columnas, [[_a_json(v) for v in fila] for fila in cur.fetchall()]


def consultar_base_datos(pregunta: str) -> ResultadoSQL:
    """Traduce la pregunta a SQL, la valida, la ejecuta y corrige los errores."""
    mensajes = [("system", prompt_sql(get_settings().hoy)), ("human", pregunta)]
    sql, error = "", None
    for intento in range(1, MAX_REINTENTOS + 2):
        try:
            consulta = pedir_estructurado(ConsultaSQL, mensajes)
        except RespuestaNoValida as e:
            error = str(e)
            continue
        if not consulta.sql.strip():
            return ResultadoSQL(
                ok=False, explicacion=consulta.explicacion, error=consulta.explicacion,
                intentos=intento,
            )  # fmt: skip
        sql = consulta.sql
        try:
            sql = validar_sql(consulta.sql)
            columnas, filas = ejecutar_sql(sql)
            return ResultadoSQL(
                ok=True, sql=sql, explicacion=consulta.explicacion, columnas=columnas, filas=filas,
                intentos=intento,
            )  # fmt: skip
        except SQLNoPermitido as e:
            error = str(e)
            if not e.corregible:
                break
        except psycopg.OperationalError as e:
            # Tiempo agotado: se puede simplificar la consulta. Sin conexión: no hay nada que hacer.
            if not isinstance(e, psycopg.errors.QueryCanceled):
                raise
            error = "La consulta ha tardado más de 5 segundos"
        except psycopg.Error as e:
            error = str(e).strip()
        mensajes += [
            ("ai", consulta.model_dump_json()),
            ("human", f"La consulta ha fallado con este error:\n{error}\nCorrígela."),
        ]
    return ResultadoSQL(ok=False, sql=sql, error=error, intentos=intento)
