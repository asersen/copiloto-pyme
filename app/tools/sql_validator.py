"""Primera capa de seguridad del text-to-SQL: revisa la consulta antes de ejecutarla.

Se analiza el árbol sintáctico con sqlglot en vez de buscar palabras en el texto, así que
no se puede esquivar con comentarios, mayúsculas o un DELETE escondido dentro de un WITH.
"""

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

TABLAS_PERMITIDAS = {
    "clientes", "productos", "pedidos", "facturas", "lineas_factura", "cobros",
}  # fmt: skip
LIMITE_FILAS = 200

# sqlglot conoce las funciones SQL habituales; de las que no conoce, solo se aceptan estas.
# Quedan fuera pg_sleep, pg_read_file, set_config, dblink, query_to_xml...
FUNCIONES_EXTRA = {"age", "make_interval", "to_date", "justify_days", "isfinite"}

ESCRITURA = (
    exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter,
    exp.TruncateTable, exp.Command, exp.Copy, exp.Grant, exp.Set, exp.Transaction,
    exp.Commit, exp.Rollback,
)  # fmt: skip


class SQLNoPermitido(ValueError):
    """La consulta no pasa el validador. `corregible` indica si merece la pena reintentar."""

    def __init__(self, mensaje: str, corregible: bool = True):
        super().__init__(mensaje)
        self.corregible = corregible


def validar_sql(sql: str) -> str:
    """Devuelve la consulta lista para ejecutar, con LIMIT, o lanza SQLNoPermitido."""
    try:
        sentencias = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except SqlglotError as e:
        raise SQLNoPermitido(f"SQL no válido: {e}") from e

    if not sentencias:
        raise SQLNoPermitido("La consulta está vacía")
    for sentencia in sentencias:
        if sentencia.find(*ESCRITURA):
            raise SQLNoPermitido("Solo se permiten consultas de lectura", corregible=False)
    if len(sentencias) > 1:
        raise SQLNoPermitido("Solo se permite una sentencia", corregible=False)

    arbol = sentencias[0]
    if not isinstance(arbol, exp.Select | exp.SetOperation):
        raise SQLNoPermitido("Solo se permiten consultas SELECT", corregible=False)
    if arbol.find(exp.Into, exp.Lock):
        raise SQLNoPermitido("No se permite SELECT INTO ni bloquear filas", corregible=False)

    for tabla in arbol.find_all(exp.Table):
        _validar_tabla(tabla)
    for funcion in arbol.find_all(exp.Anonymous):
        if funcion.name.lower() not in FUNCIONES_EXTRA:
            raise SQLNoPermitido(f"Función no permitida: {funcion.name}")

    return _limitar(arbol).sql(dialect="postgres")


def _validar_tabla(tabla: exp.Table) -> None:
    if isinstance(tabla.this, exp.Func):  # generate_series(...) en el FROM
        return
    nombre = tabla.name.lower()
    if tabla.catalog or tabla.db.lower() not in ("", "public"):
        raise SQLNoPermitido(f"Tabla no permitida: {tabla.sql(dialect='postgres')}")
    if nombre in TABLAS_PERMITIDAS or (not tabla.db and _es_cte(tabla, nombre)):
        return
    raise SQLNoPermitido(
        f"Tabla no permitida: {nombre}. Disponibles: {', '.join(sorted(TABLAS_PERMITIDAS))}"
    )


def _es_cte(tabla: exp.Table, nombre: str) -> bool:
    """¿El nombre se refiere a un WITH visible desde este punto de la consulta?"""
    hijo, nodo = tabla, tabla.parent
    while nodo is not None:
        visibles = []
        if isinstance(nodo, exp.With):
            # Dentro de un WITH solo se ven los anteriores, salvo que sea recursivo.
            todos = nodo.expressions
            visibles = todos if nodo.args.get("recursive") else todos[: hijo.index]
        elif isinstance(nodo, exp.Query) and not isinstance(hijo, exp.With):
            visibles = nodo.ctes
        if any(cte.alias.lower() == nombre for cte in visibles):
            return True
        hijo, nodo = nodo, nodo.parent
    return False


def _limitar(arbol: exp.Query) -> exp.Query:
    """Añade LIMIT 200 si falta, y lo recorta si pide más filas."""
    limite = arbol.args.get("limit")
    if limite is not None:
        valor = limite.args.get("count") if isinstance(limite, exp.Fetch) else limite.expression
        if isinstance(valor, exp.Literal) and valor.is_int and int(valor.name) <= LIMITE_FILAS:
            return arbol
    return arbol.limit(LIMITE_FILAS)
