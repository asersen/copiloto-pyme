"""Funcionalidad 3: respuestas sobre los documentos internos, con citas de página.

Indexar:  python -m app.tools.rag_tool index [--si-vacio]
"""

import argparse
import re
from pathlib import Path

import pdfplumber

from app.agent.prompts import NO_ENCONTRADO, PROMPT_RAG
from app.config import DIR_DOCUMENTOS
from app.db import conectar
from app.embeddings import embeber_consulta, embeber_pasajes
from app.llm import RespuestaNoValida, pedir_estructurado
from app.schemas import Cita, Fragmento, RespuestaConCitas, ResultadoRAG

TAMANO, SOLAPAMIENTO = 800, 100
CANDIDATOS, FINALES = 10, 5
K_RRF = 60  # constante habitual de Reciprocal Rank Fusion


# --- Indexación -----------------------------------------------------------------------


def trocear(texto: str, tamano: int = TAMANO, solapamiento: int = SOLAPAMIENTO) -> list[str]:
    """Trozos de hasta `tamano` caracteres, sin cortar palabras y con solapamiento."""
    texto = re.sub(r"\s+", " ", texto).strip()
    trozos, inicio = [], 0
    while inicio < len(texto):
        fin = min(inicio + tamano, len(texto))
        if fin < len(texto):
            corte = texto.rfind(" ", inicio + solapamiento + 1, fin + 1)
            fin = corte if corte > 0 else fin
        trozos.append(texto[inicio:fin].strip())
        if fin == len(texto):
            break
        siguiente = texto.find(" ", fin - solapamiento, fin)
        inicio = siguiente + 1 if siguiente > 0 else fin - solapamiento
    return trozos


def leer_documento(ruta: Path) -> list[tuple[str, int, str]]:
    """(documento, página, texto) de cada trozo. Nunca mezcla dos páginas."""
    with pdfplumber.open(ruta) as pdf:
        titulo = (pdf.metadata or {}).get("Title") or ruta.stem
        return [
            (titulo, pagina.page_number, trozo)
            for pagina in pdf.pages
            for trozo in trocear(pagina.extract_text() or "")
        ]


def indexar(carpeta: Path = DIR_DOCUMENTOS, solo_si_vacio: bool = False) -> dict[str, int]:
    """Sustituye el índice completo en una sola transacción."""
    with conectar() as con, con.cursor() as cur:
        if (
            solo_si_vacio
            and cur.execute("SELECT EXISTS (SELECT FROM documentos_chunks)").fetchone()[0]
        ):
            return {"documentos": 0, "fragmentos": 0}
        rutas = sorted(carpeta.glob("*.pdf"))
        trozos = [t for ruta in rutas for t in leer_documento(ruta)]
        vectores = embeber_pasajes([texto for _, _, texto in trozos]) if trozos else []
        cur.execute("DELETE FROM documentos_chunks")
        cur.executemany(
            "INSERT INTO documentos_chunks (documento, pagina, texto, embedding) "
            "VALUES (%s, %s, %s, %s)",
            [(*trozo, vector) for trozo, vector in zip(trozos, vectores, strict=True)],
        )
    return {"documentos": len(rutas), "fragmentos": len(trozos)}


def listar_documentos() -> list[dict]:
    with conectar() as con:
        filas = con.execute(
            "SELECT documento, MAX(pagina), COUNT(*) FROM documentos_chunks "
            "GROUP BY documento ORDER BY documento"
        ).fetchall()
    return [{"documento": d, "paginas": p, "fragmentos": n} for d, p, n in filas]


# --- Búsqueda -------------------------------------------------------------------------

SQL_VECTORES = """
    SELECT id FROM documentos_chunks ORDER BY embedding <=> %(vector)s LIMIT %(n)s
"""
# plainto_tsquery une las palabras con AND, demasiado estricto para una pregunta entera.
SQL_TEXTO = """
    SELECT id FROM documentos_chunks,
        (SELECT replace(plainto_tsquery('spanish', %(pregunta)s)::text, '&', '|')::tsquery)
            AS q (consulta)
    WHERE busqueda @@ consulta
    ORDER BY ts_rank_cd(busqueda, consulta, 1) DESC, id LIMIT %(n)s
"""


def fusionar(*listas: list[int], k: int = K_RRF) -> dict[int, float]:
    """Reciprocal Rank Fusion: premia lo que aparece arriba en varias listas."""
    puntos: dict[int, float] = {}
    for lista in listas:
        for posicion, id_ in enumerate(lista, 1):
            puntos[id_] = puntos.get(id_, 0) + 1 / (k + posicion)
    return dict(sorted(puntos.items(), key=lambda x: (-x[1], x[0])))


def buscar(pregunta: str, n: int = FINALES) -> list[Fragmento]:
    parametros = {"vector": embeber_consulta(pregunta), "pregunta": pregunta, "n": CANDIDATOS}
    with conectar() as con:
        por_vector = [f[0] for f in con.execute(SQL_VECTORES, parametros)]
        por_texto = [f[0] for f in con.execute(SQL_TEXTO, parametros)]
        puntos = dict(list(fusionar(por_vector, por_texto).items())[:n])
        filas = con.execute(
            "SELECT id, documento, pagina, texto FROM documentos_chunks WHERE id = ANY(%s)",
            [list(puntos)],
        ).fetchall()
    fragmentos = [
        Fragmento(id=i, documento=d, pagina=p, texto=t, puntuacion=round(puntos[i], 5))
        for i, d, p, t in filas
    ]
    return sorted(fragmentos, key=lambda f: -f.puntuacion)


# --- Respuesta ------------------------------------------------------------------------


def _plano(texto: str) -> str:
    return re.sub(r"\W+", " ", texto.lower()).strip()


def verificar_citas(citas: list[Cita], fragmentos: list[Fragmento]) -> list[Cita]:
    """Se queda solo con las citas cuyo texto está en un fragmento recuperado de esa página."""
    return [
        cita
        for cita in citas
        if _plano(cita.fragmento)
        and any(
            f.documento == cita.documento
            and f.pagina == cita.pagina
            and _plano(cita.fragmento) in _plano(f.texto)
            for f in fragmentos
        )
    ]


def consultar_documentos(pregunta: str) -> ResultadoRAG:
    fragmentos = buscar(pregunta)
    nada = ResultadoRAG(encontrado=False, respuesta=NO_ENCONTRADO, fragmentos=fragmentos)
    if not fragmentos:
        return nada
    contexto = "\n\n".join(
        f'<fragmento documento="{f.documento}" pagina="{f.pagina}">\n{f.texto}\n</fragmento>'
        for f in fragmentos
    )
    mensajes = [("system", PROMPT_RAG), ("human", f"{contexto}\n\nPregunta: {pregunta}")]
    for _ in range(2):
        try:
            salida = pedir_estructurado(RespuestaConCitas, mensajes)
        except RespuestaNoValida:
            continue
        if _plano(NO_ENCONTRADO) in _plano(salida.respuesta):
            return nada
        citas = verificar_citas(salida.citas, fragmentos)
        if citas:
            return ResultadoRAG(
                encontrado=True, respuesta=salida.respuesta, citas=citas, fragmentos=fragmentos
            )
        mensajes += [
            ("ai", salida.model_dump_json()),
            ("human", "Ninguna cita coincide con los fragmentos. Copia la frase literalmente o, "
                      f'si no respalda la respuesta, contesta "{NO_ENCONTRADO}"'),
        ]  # fmt: skip
    return nada  # una respuesta sin ninguna cita comprobable no se muestra


def main() -> None:
    parser = argparse.ArgumentParser(description="Índice de documentos internos")
    parser.add_argument("accion", choices=["index"])
    parser.add_argument("--si-vacio", action="store_true", help="no reindexa si ya hay fragmentos")
    args = parser.parse_args()
    print(indexar(solo_si_vacio=args.si_vacio))


if __name__ == "__main__":
    main()
