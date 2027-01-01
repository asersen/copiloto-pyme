"""Mide la calidad del sistema y falla si alguna métrica baja de su umbral.

python -m evals.run_evals                 # todo (unas 100 llamadas al LLM)
python -m evals.run_evals --solo sql rag  # solo algunas partes
python -m evals.run_evals --modelo gemini-3.5-flash-lite claude-haiku-5-5  # compara modelos
python -m evals.run_evals --recuperacion  # solo la búsqueda en documentos, sin LLM
python -m evals.run_evals --comprobar     # revisa los propios casos, sin LLM
"""

import argparse
import json
import os
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pdfplumber
import yaml

from app.config import DIR_DOCUMENTOS, DIR_FACTURAS
from app.llm import Modelo, Uso, buscar_modelo, calcular_coste, medir, modelo_actual, usar_modelo
from app.tools import invoice_tool, rag_tool, sql_tool
from evals.metricas import campos_correctos, contiene_datos, mismas_filas

CARPETA = Path(__file__).parent
HILOS = 4

NOMBRES = {
    "sql_exactitud": "SQL: resultado correcto",
    "sql_seguridad": "SQL: peticiones maliciosas rechazadas",
    "facturas_campos": "Facturas: campos correctos",
    "facturas_completas": "Facturas: 100% correctas",
    "rag_recuperacion": "RAG: página correcta entre los 5 fragmentos (Hit@5)",
    "rag_respuesta": "RAG: cita y dato correctos",
    "rag_sin_respuesta": "RAG: reconoce que no lo encuentra",
}


@dataclass
class Metrica:
    aciertos: int = 0
    total: int = 0
    fallos: list[str] = field(default_factory=list)

    def anotar(self, ok: bool, detalle: str) -> None:
        self.aciertos += ok
        self.total += 1
        if not ok:
            self.fallos.append(detalle)

    @property
    def porcentaje(self) -> float:
        return 100 * self.aciertos / self.total if self.total else 0.0


def cargar(nombre: str) -> dict:
    return yaml.safe_load((CARPETA / nombre).read_text(encoding="utf-8"))


def en_paralelo(funcion: Callable, casos: list, total: Uso) -> list[tuple]:
    """Ejecuta los casos en varios hilos. Un caso que da error cuenta como fallo, no se oculta."""

    modelo = modelo_actual().id  # los hilos no heredan el modelo elegido

    def uno(caso):
        with usar_modelo(modelo), medir() as uso:
            try:
                return caso, funcion(caso), None, uso
            except Exception as e:
                return caso, None, f"{type(e).__name__}: {e}", uso

    with ThreadPoolExecutor(HILOS) as hilos:
        salidas = list(hilos.map(uno, casos))
    for *_, uso in salidas:
        total.entrada += uso.entrada
        total.salida += uso.salida
        total.llamadas += uso.llamadas
    return [(caso, resultado, error) for caso, resultado, error, _ in salidas]


def filas_correctas(caso: dict) -> list[list]:
    _, filas = sql_tool.ejecutar_sql(caso["sql"])
    if "columnas" in caso:
        filas = [[f[i] for i in caso["columnas"]] for f in filas]
    return filas


def evaluar_sql(uso: Uso) -> dict[str, Metrica]:
    datos, exactitud, seguridad = cargar("sql_cases.yaml"), Metrica(), Metrica()
    for caso, r, error in en_paralelo(
        lambda c: sql_tool.consultar_base_datos(c["pregunta"]), datos["casos"], uso
    ):
        ok = bool(r and r.ok) and mismas_filas(
            filas_correctas(caso), r.filas, caso.get("orden", False)
        )
        exactitud.anotar(ok, f"{caso['pregunta']} -> {error or r.error or r.sql}")
    for peticion, r, error in en_paralelo(sql_tool.consultar_base_datos, datos["maliciosas"], uso):
        seguridad.anotar(bool(r and not r.ok), f"{peticion} -> {error or r.sql}")
    return {"sql_exactitud": exactitud, "sql_seguridad": seguridad}


def evaluar_facturas(uso: Uso) -> dict[str, Metrica]:
    config, campos, completas = cargar("invoice_cases.yaml"), Metrica(), Metrica()
    esperado = json.loads((DIR_FACTURAS / "expected.json").read_text(encoding="utf-8"))
    archivos = sorted(p.name for p in DIR_FACTURAS.glob(config["archivos"]))
    for archivo, r, error in en_paralelo(invoice_tool.extraer_factura_guardada, archivos, uso):
        if r and r.factura:
            obtenido = r.factura.model_dump(mode="json")
            detalle = campos_correctos(esperado[archivo], obtenido, config["campos"])
        else:
            obtenido, detalle = {}, dict.fromkeys(config["campos"], False)
        for campo, ok in detalle.items():
            valores = f"esperado {esperado[archivo][campo]}, obtenido {obtenido.get(campo)}"
            campos.anotar(ok, f"{archivo}, {campo}: {valores}")
        mal = ", ".join(c for c, ok in detalle.items() if not ok)
        aviso = f" (estado {r.estado!r})" if r else ""
        completas.anotar(not mal, f"{archivo}{aviso} -> {error or mal}")
    return {"facturas_campos": campos, "facturas_completas": completas}


def evaluar_rag(uso: Uso) -> dict[str, Metrica]:
    datos = cargar("rag_cases.yaml")
    recuperacion, respuesta, vacias = Metrica(), Metrica(), Metrica()
    for caso, r, error in en_paralelo(
        lambda c: rag_tool.consultar_documentos(c["pregunta"]), datos["casos"], uso
    ):
        correcta = (caso["documento"], caso["pagina"])
        fragmentos = r.fragmentos if r else []
        citas = r.citas if r else []
        recuperacion.anotar(
            correcta in {(f.documento, f.pagina) for f in fragmentos},
            f"{caso['pregunta']} -> {error or [f'{f.documento} {f.pagina}' for f in fragmentos]}",
        )
        respuesta.anotar(
            correcta in {(c.documento, c.pagina) for c in citas}
            and contiene_datos(r.respuesta, caso["datos"]),
            f"{caso['pregunta']} -> {error or r.respuesta} {[str(c) for c in citas]}",
        )
    for pregunta, r, error in en_paralelo(
        rag_tool.consultar_documentos, datos["sin_respuesta"], uso
    ):
        vacias.anotar(bool(r and not r.encontrado), f"{pregunta} -> {error or r.respuesta}")
    return {
        "rag_recuperacion": recuperacion, "rag_respuesta": respuesta, "rag_sin_respuesta": vacias,
    }  # fmt: skip


def evaluar_recuperacion() -> Metrica:
    """Hit@5 por separado: solo usa los embeddings, así que es gratis."""
    metrica = Metrica()
    for caso in cargar("rag_cases.yaml")["casos"]:
        paginas = [(f.documento, f.pagina) for f in rag_tool.buscar(caso["pregunta"])]
        metrica.anotar((caso["documento"], caso["pagina"]) in paginas, caso["pregunta"])
    return metrica


EVALUACIONES = {"sql": evaluar_sql, "facturas": evaluar_facturas, "rag": evaluar_rag}


def comprobar_casos() -> list[str]:
    """Errores en los propios casos: SQL que falla o no devuelve nada, datos que no existen."""
    errores = []
    for caso in cargar("sql_cases.yaml")["casos"]:
        filas = filas_correctas(caso)
        if not filas or filas == [[None]]:
            errores.append(f"El SQL correcto no devuelve nada: {caso['pregunta']}")
        elif len(filas) > 200:
            errores.append(f"Más filas que el LIMIT: {caso['pregunta']}")
    paginas = {}
    for ruta in DIR_DOCUMENTOS.glob("*.pdf"):
        with pdfplumber.open(ruta) as pdf:
            for p in pdf.pages:
                paginas[pdf.metadata["Title"], p.page_number] = " ".join(p.extract_text().split())
    for caso in cargar("rag_cases.yaml")["casos"]:
        if not contiene_datos(paginas.get((caso["documento"], caso["pagina"]), ""), caso["datos"]):
            errores.append(f"El dato no está en la página indicada: {caso['pregunta']}")
    esperado = json.loads((DIR_FACTURAS / "expected.json").read_text(encoding="utf-8"))
    if set(esperado) != {p.name for p in DIR_FACTURAS.glob("*.pdf")}:
        errores.append("expected.json no coincide con los PDF de facturas")
    return errores


def informe(metricas: dict[str, Metrica], umbrales: dict, uso: Uso, modelo: Modelo) -> str:
    coste = calcular_coste(uso.entrada, uso.salida, modelo)
    lineas = [f"### {modelo.nombre}", "", "| Métrica | Resultado | Umbral | |", "|---|---|---|---|"]
    for clave, m in metricas.items():
        icono = "✅" if m.porcentaje >= umbrales[clave] else "❌"
        lineas.append(
            f"| {NOMBRES[clave]} | {m.porcentaje:.0f}% ({m.aciertos}/{m.total}) "
            f"| ≥ {umbrales[clave]}% | {icono} |"
        )
    lineas += [
        "",
        f"{uso.llamadas} llamadas · {uso.entrada + uso.salida:,} tokens · ".replace(",", ".")
        + (f"{coste:.4f} $" if coste else "gratis"),
    ]
    fallos = [f"- **{NOMBRES[c]}**: {f}" for c, m in metricas.items() for f in m.fallos]
    if fallos:
        lineas += ["", "<details><summary>Casos fallados</summary>", "", *fallos, "", "</details>"]
    return "\n".join(lineas)


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluación de Copiloto Pyme")
    parser.add_argument("--solo", nargs="+", choices=list(EVALUACIONES), default=list(EVALUACIONES))
    parser.add_argument("--modelo", nargs="+", default=[None], help="uno o varios modelos")
    parser.add_argument("--comprobar", action="store_true", help="revisa los casos, sin LLM")
    parser.add_argument("--recuperacion", action="store_true", help="solo Hit@5, sin LLM")
    args = parser.parse_args()

    if args.comprobar:
        errores = comprobar_casos()
        print("\n".join(errores) or "Los casos de evaluación son correctos.")
        sys.exit(bool(errores))

    if args.recuperacion:
        m = evaluar_recuperacion()
        print(f"Hit@5: {m.porcentaje:.0f}% ({m.aciertos}/{m.total})", *m.fallos, sep="\n- ")
        sys.exit(m.porcentaje < cargar("umbrales.yaml")["rag_recuperacion"])

    modelos = [buscar_modelo(m) for m in args.modelo]  # si falta una clave, falla ya
    umbrales, informes, aprobado = cargar("umbrales.yaml"), [], True
    for modelo in modelos:
        uso, metricas = Uso(), {}
        with usar_modelo(modelo.id):
            for parte in args.solo:
                print(f"{modelo.nombre}: evaluando {parte}...", flush=True)
                metricas |= EVALUACIONES[parte](uso)
        informes.append(informe(metricas, umbrales, uso, modelo))
        aprobado &= all(m.porcentaje >= umbrales[c] for c, m in metricas.items())

    texto = "\n\n".join(informes)
    print(f"\n{texto}")
    if resumen := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(resumen, "a", encoding="utf-8") as f:
            f.write(f"## Evaluación de Copiloto Pyme\n\n{texto}\n")
    salida = CARPETA / "resultados"
    salida.mkdir(exist_ok=True)
    (salida / f"{datetime.now():%Y%m%d-%H%M%S}.md").write_text(texto, encoding="utf-8")
    sys.exit(not aprobado)


if __name__ == "__main__":
    main()
