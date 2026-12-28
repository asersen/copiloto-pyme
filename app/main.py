"""API de Copiloto Pyme."""

import logging
from contextlib import asynccontextmanager

import anthropic
import openai
import psycopg
from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.agent.graph import crear_grafo, responder
from app.config import get_settings
from app.db import conectar
from app.llm import LLMNoConfigurado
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


@app.exception_handler(LLMNoConfigurado)
def sin_clave(_: Request, error: LLMNoConfigurado) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=503)


@app.exception_handler(anthropic.APIError)
@app.exception_handler(openai.APIError)
def error_del_llm(_: Request, error: Exception) -> JSONResponse:
    log.error("Error del proveedor del LLM: %s", error)
    detalle = f"El proveedor del LLM ha devuelto un error ({type(error).__name__})."
    if isinstance(error, anthropic.AuthenticationError | openai.AuthenticationError):
        detalle += " Comprueba LLM_API_KEY."
    return JSONResponse({"detail": detalle}, status_code=502)


@app.exception_handler(Exception)
def error_inesperado(_: Request, error: Exception) -> JSONResponse:
    log.error("Error inesperado", exc_info=error)
    return JSONResponse(
        {"detail": "Error interno. Revisa los registros de la API."}, status_code=500
    )


@app.post("/chat")
def chat(peticion: PeticionChat, request: Request) -> RespuestaChat:
    """Responde una pregunta. Usa el mismo `thread_id` para hacer preguntas de seguimiento."""
    return responder(peticion.pregunta, peticion.thread_id, request.app.state.grafo)


@app.post("/facturas/extraer")
def extraer(archivo: UploadFile) -> ResultadoFactura:
    """Convierte una factura en PDF en un JSON con sus comprobaciones."""
    pdf = archivo.file.read(MAX_BYTES_PDF + 1)
    if len(pdf) > MAX_BYTES_PDF:
        raise HTTPException(413, "El PDF supera los 10 MB")
    try:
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
        "llm_configurado": get_settings().llm_api_key is not None,
        "modelo": get_settings().llm_model,
    }
    return JSONResponse(cuerpo, status_code=200 if base_datos else 503)
