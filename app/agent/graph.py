"""Agente con LangGraph, hecho a mano para que se vea cada pieza.

inicio -> agente -> (¿pide herramientas?) -> herramientas -> agente -> ... -> fin
"""

import json
import logging
import operator
import uuid
from functools import lru_cache
from typing import Annotated, TypedDict

from langchain_core.messages import (
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)  # fmt: skip
from langchain_core.tools import tool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Overwrite

from app.agent.prompts import AVISO_LIMITE, prompt_agente
from app.config import get_settings
from app.llm import ErrorLLM, calcular_coste, medir, pedir_con_herramientas, usar_modelo
from app.schemas import Cita, Paso, RespuestaChat, ResultadoFactura, ResultadoSQL
from app.tools import invoice_tool, rag_tool, sql_tool

log = logging.getLogger("copiloto.agente")

LIMITE_PASOS = 4  # veces que el agente puede pedir herramientas en cada pregunta
PREGUNTAS_EN_MEMORIA = 6
FILAS_PARA_EL_LLM = 50


# --- Herramientas ---------------------------------------------------------------------
# Cada una devuelve (texto para el LLM, datos completos para la API).


@tool(response_format="content_and_artifact")
def consultar_base_datos(pregunta: str) -> tuple[str, dict]:
    """Responde preguntas sobre clientes, productos, pedidos, facturas emitidas y cobros.
    La pregunta debe entenderse por sí sola, con fechas y nombres completos."""
    r = sql_tool.consultar_base_datos(pregunta)
    if not r.ok:
        return f"No se ha podido responder: {r.error}", r.model_dump(mode="json")
    texto = {
        "columnas": r.columnas,
        "filas": r.filas[:FILAS_PARA_EL_LLM],
        "total_filas": len(r.filas),
    }
    return json.dumps(texto, ensure_ascii=False), r.model_dump(mode="json")


@tool(response_format="content_and_artifact")
def consultar_documentos(pregunta: str) -> tuple[str, dict]:
    """Busca en contratos, políticas y procedimientos internos: devoluciones, garantías, alta y
    condiciones de pago de clientes, proveedores, vacaciones, teletrabajo y seguridad."""
    r = rag_tool.consultar_documentos(pregunta)
    citas = " ".join(dict.fromkeys(map(str, r.citas)))
    return f"{r.respuesta} {citas}".strip(), r.model_dump(mode="json", exclude={"fragmentos"})


@tool(response_format="content_and_artifact")
def extraer_factura(archivo: str) -> tuple[str, dict]:
    """Lee una factura de proveedor en PDF, por ejemplo 'factura_001.pdf', y comprueba sus datos."""
    r = invoice_tool.extraer_factura_guardada(archivo)
    return r.model_dump_json(exclude={"comprobaciones"}), r.model_dump(mode="json")


HERRAMIENTAS = {t.name: t for t in (consultar_base_datos, consultar_documentos, extraer_factura)}


# --- Grafo ----------------------------------------------------------------------------


class Estado(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]  # memoria de la conversación
    vueltas: int  # herramientas pedidas en la pregunta actual
    pasos: Annotated[list[dict], operator.add]  # registro de la pregunta actual


def _recientes(mensajes: list[AnyMessage]) -> list[AnyMessage]:
    """Últimas preguntas completas, para que el contexto no crezca sin límite."""
    inicios = [i for i, m in enumerate(mensajes) if isinstance(m, HumanMessage)]
    return (
        mensajes[inicios[-PREGUNTAS_EN_MEMORIA] :]
        if len(inicios) > PREGUNTAS_EN_MEMORIA
        else mensajes
    )


def nodo_agente(estado: Estado) -> dict:
    """El LLM decide si llama a una herramienta o si ya puede responder."""
    instrucciones = prompt_agente(get_settings().hoy)
    quedan_pasos = estado["vueltas"] < LIMITE_PASOS
    if not quedan_pasos:
        instrucciones += f"\n\n{AVISO_LIMITE}"
    with medir() as uso:
        mensaje = pedir_con_herramientas(
            [SystemMessage(instrucciones), *_recientes(estado["messages"])],
            list(HERRAMIENTAS.values()),
            permitir=quedan_pasos,
        )
    paso = Paso(
        nodo="agente", segundos=uso.segundos, tokens_entrada=uso.entrada, tokens_salida=uso.salida
    )
    return {"messages": [mensaje], "pasos": [paso.model_dump()]}


def nodo_herramientas(estado: Estado) -> dict:
    """Ejecuta las herramientas que ha pedido el agente."""
    mensajes, pasos = [], []
    for llamada in estado["messages"][-1].tool_calls:
        nombre = llamada["name"]
        with medir() as uso:
            try:
                mensaje = HERRAMIENTAS[nombre].invoke({**llamada, "type": "tool_call"})
            except Exception as e:
                # El agente tiene que recibir siempre una respuesta por cada llamada.
                log.exception("Ha fallado la herramienta %s", nombre)
                mensaje = ToolMessage(
                    str(e) if isinstance(e, ErrorLLM) else "Ha fallado por un error interno.",
                    tool_call_id=llamada["id"], name=nombre, status="error",
                )  # fmt: skip
        # Los datos completos van al registro; en la memoria solo queda el texto.
        resultado, mensaje.artifact = mensaje.artifact, None
        mensajes.append(mensaje)
        pasos.append(
            Paso(
                nodo="herramientas", herramienta=nombre, segundos=uso.segundos,
                tokens_entrada=uso.entrada, tokens_salida=uso.salida, resultado=resultado,
            ).model_dump()
        )  # fmt: skip
        log.info("%s: %.2f s, %d tokens", nombre, uso.segundos, uso.entrada + uso.salida)
    return {"messages": mensajes, "pasos": pasos, "vueltas": estado["vueltas"] + 1}


def decidir(estado: Estado) -> str:
    """Arista condicional: sigue mientras el agente pida herramientas y quede margen."""
    if estado["messages"][-1].tool_calls and estado["vueltas"] < LIMITE_PASOS:
        return "herramientas"
    return END


def crear_grafo(checkpointer: BaseCheckpointSaver | None = None):
    grafo = StateGraph(Estado)
    grafo.add_node("agente", nodo_agente)
    grafo.add_node("herramientas", nodo_herramientas)
    grafo.add_edge(START, "agente")
    grafo.add_conditional_edges("agente", decidir, ["herramientas", END])
    grafo.add_edge("herramientas", "agente")
    return grafo.compile(checkpointer=checkpointer)


@lru_cache
def grafo_sin_memoria():
    return crear_grafo()


def responder(
    pregunta: str, thread_id: str | None = None, grafo=None, modelo: str | None = None
) -> RespuestaChat:
    """Pasa una pregunta por el agente y reúne lo que necesita la API."""
    thread_id = thread_id or uuid.uuid4().hex
    with usar_modelo(modelo) as elegido:
        # Cada modelo tiene su propia memoria: los mensajes guardados llevan datos internos
        # del proveedor (como las firmas de razonamiento) que otro no aceptaría.
        estado = (grafo or grafo_sin_memoria()).invoke(
            {"messages": [HumanMessage(pregunta)], "vueltas": 0, "pasos": Overwrite([])},
            {"configurable": {"thread_id": f"{elegido.id}:{thread_id}"}},
        )
    pasos = [Paso(**p) for p in estado["pasos"]]

    def resultados(herramienta: str) -> list[dict]:
        return [p.resultado for p in pasos if p.herramienta == herramienta and p.resultado]

    entrada, salida = sum(p.tokens_entrada for p in pasos), sum(p.tokens_salida for p in pasos)
    return RespuestaChat(
        respuesta=estado["messages"][-1].text,
        thread_id=thread_id,
        modelo=elegido.id,
        herramientas=[p.herramienta for p in pasos if p.herramienta],
        consultas_sql=[ResultadoSQL(**r) for r in resultados("consultar_base_datos")],
        citas=[Cita(**c) for r in resultados("consultar_documentos") for c in r["citas"]],
        facturas=[ResultadoFactura(**r) for r in resultados("extraer_factura")],
        pasos=[p.model_copy(update={"resultado": None}) for p in pasos],
        tokens_entrada=entrada,
        tokens_salida=salida,
        coste_usd=round(calcular_coste(entrada, salida, elegido), 6),
    )
