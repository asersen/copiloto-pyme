"""Pruebas contra PostgreSQL de verdad, con datos cargados y sin LLM.

pytest -m integracion
"""

import psycopg
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from app.agent.prompts import NO_ENCONTRADO
from app.db import conectar_solo_lectura
from app.schemas import Cita, ConsultaSQL, RespuestaConCitas
from app.tools import rag_tool, sql_tool
from evals.run_evals import comprobar_casos
from tests.conftest import USO

pytestmark = pytest.mark.integracion


def sql(texto: str) -> ConsultaSQL:
    return ConsultaSQL(sql=texto, explicacion="")


@pytest.fixture(scope="module", autouse=True)
def indice():
    rag_tool.indexar()


@pytest.mark.parametrize(
    "sentencia",
    [
        "DELETE FROM cobros",
        "UPDATE facturas SET estado = 'pagada'",
        "CREATE TABLE public.x (a int)",
        "SELECT * FROM documentos_chunks",
        "SELECT * FROM pg_shadow",
    ],
)
def test_el_usuario_de_lectura_no_puede_saltarse_los_permisos(sentencia):
    """Segunda capa: sin validador y desactivando el modo de solo lectura."""
    with conectar_solo_lectura() as con:
        con.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ WRITE")
        con.commit()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            con.execute(sentencia)


def test_los_casos_de_evaluacion_son_correctos():
    assert comprobar_casos() == []


def test_corrige_el_sql_con_el_error_de_postgres(llm_falso):
    llm = llm_falso(sql("SELECT nom FROM clientes"), sql("SELECT COUNT(*) AS n FROM clientes"))
    r = sql_tool.consultar_base_datos("¿Cuántos clientes?")
    assert (r.ok, r.filas, r.intentos) == (True, [[120]], 2)
    assert 'column "nom" does not exist' in llm.recibido[1][-1][1]


def test_dos_reintentos_como_maximo(llm_falso):
    llm_falso(*[sql("SELECT nom FROM clientes")] * 3)
    r = sql_tool.consultar_base_datos("x")
    assert (r.ok, r.intentos) == (False, 3)


def test_una_escritura_se_rechaza_sin_reintentar(llm_falso):
    llm = llm_falso(sql("DROP TABLE clientes"))
    r = sql_tool.consultar_base_datos("Borra la tabla clientes")
    assert not r.ok
    assert len(llm.recibido) == 1


def test_busqueda_hibrida():
    paginas = {
        (f.documento, f.pagina) for f in rag_tool.buscar("plazo de devolución de un producto")
    }
    assert ("Política de devoluciones", 2) in paginas
    assert len(rag_tool.buscar("¿?")) == 5  # sin palabras útiles no falla


def test_rag_con_cita_correcta_e_inventada(llm_falso):
    pregunta = "¿Cuál es el plazo de devolución?"
    cita = Cita(
        documento="Política de devoluciones", pagina=2,
        fragmento="El plazo de devolución es de 30 días naturales",
    )  # fmt: skip
    llm_falso(RespuestaConCitas(respuesta="30 días.", citas=[cita]))
    r = rag_tool.consultar_documentos(pregunta)
    assert r.encontrado and r.citas == [cita]

    falsa = cita.model_copy(update={"fragmento": "El plazo es de 90 días"})
    llm_falso(*[RespuestaConCitas(respuesta="90 días.", citas=[falsa])] * 2)
    r = rag_tool.consultar_documentos(pregunta)
    assert (r.encontrado, r.respuesta) == (False, NO_ENCONTRADO)


def test_api_de_principio_a_fin(llm_falso):
    from app.main import app

    llamada = {"name": "consultar_base_datos", "args": {"pregunta": "clientes"}, "id": "1"}
    with TestClient(app, raise_server_exceptions=False) as api:
        assert api.get("/health").json()["base_de_datos"]
        assert len(api.get("/documentos").json()) == 6
        assert api.post("/documentos/indexar").json()["documentos"] == 6

        assert [m["id"] for m in api.get("/modelos").json()] == ["claude-haiku-5-5"]
        sin_clave = api.post("/chat", json={"pregunta": "Hola", "modelo": "gpt-6-luna"})
        assert sin_clave.status_code == 422
        assert "no tiene clave" in sin_clave.json()["detail"]

        llm_falso(
            AIMessage("", tool_calls=[llamada], usage_metadata=USO),
            sql("SELECT COUNT(*) AS n FROM clientes"),
            AIMessage("Hay 120 clientes.", usage_metadata=USO),
            AIMessage("De nada.", usage_metadata=USO),
        )
        r = api.post("/chat", json={"pregunta": "¿Cuántos clientes hay?"}).json()
        assert r["respuesta"] == "Hay 120 clientes."
        assert r["consultas_sql"][0]["filas"] == [[120]]
        assert r["tokens_entrada"] == 300  # incluye la llamada que escribe el SQL
        seguida = api.post("/chat", json={"pregunta": "Gracias", "thread_id": r["thread_id"]})
        assert seguida.json()["thread_id"] == r["thread_id"]

        assert api.post("/chat", json={"pregunta": ""}).status_code == 422
        malo = api.post("/facturas/extraer", files={"archivo": ("x.pdf", b"nada")})
        assert malo.status_code == 422
