"""Lectura de fechas en los formatos habituales de las facturas españolas."""

import re
from datetime import date

MESES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
    "octubre", "noviembre", "diciembre",
]  # fmt: skip
PATRON = re.compile(
    r"(?<!\d)(?:"
    r"(?P<a1>\d{4})-(?P<m1>\d{2})-(?P<d1>\d{2})"  # 2026-04-20
    r"|(?P<d2>\d{1,2})(?P<sep>[/.-])(?P<m2>\d{1,2})(?P=sep)(?P<a2>\d{4}|\d{2})"  # 20/04/26
    rf"|(?P<d3>\d{{1,2}})\s+de\s+(?P<m3>{'|'.join(MESES)})\s+(?:de|del)\s+(?P<a3>\d{{4}})"
    r")(?!\d)",
    re.IGNORECASE,
)


def buscar_fechas(texto: str) -> list[date]:
    """Todas las fechas de un texto. En las numéricas, el día va antes que el mes."""
    fechas = []
    for c in PATRON.finditer(texto):
        dia = int(c["d1"] or c["d2"] or c["d3"])
        mes = MESES.index(c["m3"].lower()) + 1 if c["m3"] else int(c["m1"] or c["m2"])
        anio = int(c["a1"] or c["a2"] or c["a3"])
        try:
            fechas.append(date(anio + 2000 if anio < 100 else anio, mes, dia))
        except ValueError:  # 45/13/2026 no es una fecha
            continue
    return fechas


def convertir_fecha(valor):
    """Convierte en `date` el texto que copia el LLM. Un texto vacío es que no hay fecha."""
    if not isinstance(valor, str):
        return valor
    if not valor.strip():
        return None
    fechas = buscar_fechas(valor)
    if len(fechas) != 1:
        raise ValueError(f"No se entiende la fecha {valor!r}")
    return fechas[0]
