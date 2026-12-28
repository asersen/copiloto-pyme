import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from app.agent.graph import LIMITE_PASOS, crear_grafo, responder
from app.schemas import Cita, ResultadoRAG, ResultadoSQL
from tests.conftest import USO


def pide(herramienta: str, **args) -> AIMessage:
    llamada = {"name": herramienta, "args": args, "id": f"id-{herramienta}"}
    return AIMessage("", tool_calls=[llamada], usage_metadata=USO)


def dice(texto: str) -> AIMessage:
    return AIMessage(texto, usage_metadata=USO)


@pytest.fixture(autouse=True)
def herramientas(monkeypatch):
    sql = ResultadoSQL(ok=True, sql="SELECT 1", columnas=["total"], filas=[[42]])
    cita = Cita(documento="Alta", pagina=3, fragmento="recargo del 1,5%")
    rag = ResultadoRAG(encontrado=True, respuesta="Un 1,5% mensual.", citas=[cita])
    monkeypatch.setattr("app.tools.sql_tool.consultar_base_datos", lambda _: sql)
    monkeypatch.setattr("app.tools.rag_tool.consultar_documentos", lambda _: rag)


def test_responde_sin_herramientas(llm_falso):
    llm_falso(dice("Hola"))
    r = responder("Hola")
    assert (r.respuesta, r.herramientas) == ("Hola", [])


def test_pregunta_mixta_usa_sql_y_documentos(llm_falso):
    llm_falso(
        pide("consultar_base_datos", pregunta="vencidas"),
        pide("consultar_documentos", pregunta="penalización"),
        dice("Son 42 y pagan un 1,5%."),
    )
    r = responder("¿Quién debe y qué penalización tiene?")
    assert r.herramientas == ["consultar_base_datos", "consultar_documentos"]
    assert r.consultas_sql[0].filas == [[42]]
    assert str(r.citas[0]) == "[Alta, pág. 3]"
    assert (r.tokens_entrada, r.tokens_salida) == (300, 60)
    assert r.coste_usd == pytest.approx((300 * 0.10 + 60 * 0.50) / 1e6)


def test_limite_de_pasos(llm_falso):
    vueltas = [pide("consultar_base_datos", pregunta=str(i)) for i in range(LIMITE_PASOS)]
    llm = llm_falso(*vueltas, dice("No he podido terminar."))
    r = responder("Bucle")
    assert len(r.herramientas) == LIMITE_PASOS
    assert r.respuesta == "No he podido terminar."
    assert llm.tool_choice == [None] * LIMITE_PASOS + [{"type": "none"}]


def test_un_error_en_la_herramienta_no_rompe_la_conversacion(llm_falso, monkeypatch):
    def falla(_):
        raise RuntimeError("base de datos caída")

    monkeypatch.setattr("app.tools.sql_tool.consultar_base_datos", falla)
    llm = llm_falso(pide("consultar_base_datos", pregunta="x"), dice("Ahora no puedo."))
    assert responder("¿Cuánto?").respuesta == "Ahora no puedo."
    ultimo = llm.recibido[1][-1]
    assert ultimo.status == "error"
    assert "caída" not in ultimo.content


def test_memoria_por_conversacion(llm_falso):
    grafo = crear_grafo(InMemorySaver())
    llm = llm_falso(
        pide("consultar_base_datos", pregunta="este trimestre"), dice("42"), dice("40"), dice("?")
    )
    responder("¿Cuánto este trimestre?", "a", grafo)
    segunda = responder("¿Y el anterior?", "a", grafo)
    responder("¿Y el anterior?", "b", grafo)
    assert "¿Cuánto este trimestre?" in [m.content for m in llm.recibido[2]]
    assert len(llm.recibido[3]) == 2  # otra conversación: solo el sistema y la pregunta
    assert segunda.herramientas == []  # el registro empieza de cero en cada pregunta
    assert segunda.tokens_entrada == 100
