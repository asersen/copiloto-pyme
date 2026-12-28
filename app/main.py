"""API de Copiloto Pyme."""

import logging
from contextlib import asynccontextmanager
from typing import Annotated

import psycopg
from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.agent.graph import crear_grafo, responder
from app.config import get_settings
from app.db import conectar
from app.llm import ErrorLLM, modelos_disponibles, usar_modelo
from app.schemas import PeticionChat, RespuestaChat, ResultadoFactura
from app.tools import invoice_tool, rag_tool

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
log = logging.getLogger("copiloto.api")

MAX_BYTES_PDF = 10 * 1024 * 1024


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI):
    # La memoria de las conversaciones se guarda en PostgreSQL, separada por thread_id.
    with ConnectionPool(
        get_settings().database_url,
        min_size=1,
        max_size=5,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    ) as pool:
        memoria = PostgresSaver(pool)
        memoria.setup()
        app.state.grafo = crear_grafo(memoria)
        yield


app = FastAPI(
    title="Copiloto Pyme",
    description="Asistente de IA de una ferretería ficticia: datos, facturas y documentos.",
    version="0.1.0",
    lifespan=ciclo_de_vida,
)


@app.exception_handler(ErrorLLM)
def error_del_llm(_: Request, error: ErrorLLM) -> JSONResponse:
    log.warning("Error del LLM: %s (%s)", error, error.__cause__)
    return JSONResponse({"detail": str(error)}, status_code=error.codigo_http)


@app.exception_handler(Exception)
def error_inesperado(_: Request, error: Exception) -> JSONResponse:
    log.error("Error inesperado", exc_info=error)
    return JSONResponse(
        {"detail": "Error interno. Revisa los registros de la API."}, status_code=500
    )


@app.get("/modelos")
def modelos() -> list[dict]:
    """Modelos con clave configurada. El primero es el que se usa por defecto."""
    return [m.model_dump(include={"id", "nombre", "gratis"}) for m in modelos_disponibles()]


@app.post("/chat")
def chat(peticion: PeticionChat, request: Request) -> RespuestaChat:
    """Responde una pregunta. Usa el mismo `thread_id` para hacer preguntas de seguimiento."""
    return responder(
        peticion.pregunta, peticion.thread_id, request.app.state.grafo, peticion.modelo
    )


@app.post("/facturas/extraer")
def extraer(archivo: UploadFile, modelo: Annotated[str | None, Form()] = None) -> ResultadoFactura:
    """Convierte una factura en PDF en un JSON con sus comprobaciones."""
    pdf = archivo.file.read(MAX_BYTES_PDF + 1)
    if len(pdf) > MAX_BYTES_PDF:
        raise HTTPException(413, "El PDF supera los 10 MB")
    try:
        with usar_modelo(modelo or None):
            return invoice_tool.extraer_factura(pdf)
    except invoice_tool.PDFNoValido as e:
        raise HTTPException(422, str(e)) from e


@app.get("/documentos")
def documentos() -> list[dict]:
    """Documentos indexados."""
    return rag_tool.listar_documentos()


@app.post("/documentos/indexar")
def indexar() -> dict[str, int]:
    """Vuelve a indexar los PDF de data/docs."""
    return rag_tool.indexar()


@app.get("/health")
def health() -> JSONResponse:
    """Estado de la API y de la base de datos."""
    try:
        with conectar() as con:
            con.execute("SELECT 1")
        base_datos = True
    except psycopg.Error:
        base_datos = False
    cuerpo = {
        "estado": "ok" if base_datos else "error",
        "base_de_datos": base_datos,
        "modelos": [m.id for m in modelos_disponibles()],
    }
    return JSONResponse(cuerpo, status_code=200 if base_datos else 503)
