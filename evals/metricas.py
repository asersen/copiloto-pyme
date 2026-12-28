"""Comparaciones entre lo que devuelve el sistema y la respuesta correcta."""

import re
from collections import Counter
from itertools import product


def _celda(valor):
    if isinstance(valor, bool) or valor is None:
        return valor
    if isinstance(valor, int | float):
        return round(float(valor), 1)  # el LLM puede redondear y el SQL correcto no
    return str(valor).strip().lower()


def mismas_filas(esperadas: list[list], obtenidas: list[list], orden: bool = False) -> bool:
    """¿Contiene `obtenidas` las columnas esperadas, con las mismas filas?

    No importan el nombre ni el orden de las columnas, y puede haber columnas de más.
    """
    if len(esperadas) != len(obtenidas):
        return False
    if not esperadas:
        return True
    esperadas = [[_celda(v) for v in f] for f in esperadas]
    obtenidas = [[_celda(v) for v in f] for f in obtenidas]
    candidatas = []
    for i in range(len(esperadas[0])):
        buscada = Counter(f[i] for f in esperadas)
        iguales = [
            j for j in range(len(obtenidas[0])) if Counter(f[j] for f in obtenidas) == buscada
        ]
        if not iguales:
            return False
        candidatas.append(iguales)
    for columnas in product(*candidatas):
        if len(set(columnas)) < len(columnas):
            continue
        proyectadas = [tuple(f[j] for j in columnas) for f in obtenidas]
        correctas = [tuple(f) for f in esperadas]
        if proyectadas == correctas or (not orden and Counter(proyectadas) == Counter(correctas)):
            return True
    return False


def _texto(valor) -> str:
    return re.sub(r"[\W_]+", "", str(valor)).lower()


def _iguales(esperado, obtenido) -> bool:
    if esperado is None or obtenido is None:
        return esperado is obtenido
    if isinstance(esperado, int | float):
        return abs(float(esperado) - float(obtenido)) < 0.005
    if isinstance(esperado, list):
        return len(esperado) == len(obtenido) and all(
            _iguales(e, o) for e, o in zip(esperado, obtenido, strict=True)
        )
    if isinstance(esperado, dict):
        return all(_iguales(v, obtenido.get(k)) for k, v in esperado.items())
    return _texto(esperado) == _texto(obtenido)


def campos_correctos(esperado: dict, obtenido: dict, campos: list[str]) -> dict[str, bool]:
    esperado, obtenido = dict(esperado), dict(obtenido)
    for f in (esperado, obtenido):  # el orden de los tipos de IVA da igual
        f["desglose_iva"] = sorted(f["desglose_iva"], key=lambda t: float(t["tipo"]))
    return {c: _iguales(esperado[c], obtenido.get(c)) for c in campos}


def contiene_datos(respuesta: str, datos: list) -> bool:
    """Cada dato debe aparecer completo: '30' no vale si la respuesta dice '300' o '1.30'."""

    def aparece(dato: str) -> bool:
        patron = rf"(?<![\w.,]){re.escape(dato.lower())}(?!\w|[.,]\d)"
        return re.search(patron, respuesta.lower()) is not None

    return all(any(map(aparece, d if isinstance(d, list) else [d])) for d in datos)
