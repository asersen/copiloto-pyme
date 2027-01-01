"""Lectura de fechas de facturas en español, catalán, inglés, francés y alemán."""

import re
import unicodedata
from datetime import date

NOMBRES_MES = [
    "enero gener january janvier januar",
    "febrero febrer february fevrier februar",
    "marzo marc march mars marz",
    "abril april avril",
    "mayo maig may mai",
    "junio juny june juin juni",
    "julio juliol july juillet juli",
    "agosto agost august aout",
    "septiembre setembre september septembre",
    "octubre october octobre oktober",
    "noviembre novembre november",
    "diciembre desembre december decembre dezember",
]
NUMERICA = re.compile(r"(?<!\d)(\d{1,2})([/.-])(\d{1,2})\2(\d{4}|\d{2})(?!\d)")
ISO = re.compile(r"(?<!\d)(\d{4})([-/])(\d{1,2})\2(\d{1,2})(?!\d)")
DIA_MES = re.compile(
    r"(?<!\d)(\d{1,2})(?:\.|st|nd|rd|th|er)?[\s-]*(?:de\s+|d['’]\s*)?([a-z]{3,})"
    r"\.?[\s,-]+(?:del?\s+)?(\d{4})(?!\d)"
)
MES_DIA = re.compile(r"\b([a-z]{3,})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})(?!\d)")


def _sin_acentos(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()


def _mes(palabra: str) -> int | None:
    """Número de mes de un nombre completo o abreviado ('mar', 'febr', 'August')."""
    for prefijo in (False, True):
        meses = {
            i
            for i, nombres in enumerate(NOMBRES_MES, 1)
            for n in nombres.split()
            if n == palabra or (prefijo and n.startswith(palabra))
        }
        if len(meses) == 1:
            return meses.pop()
    return None


def _fecha(anio: str, mes: int | None, dia: str) -> date | None:
    try:
        return date(int(anio) + (2000 if len(anio) == 2 else 0), mes or 0, int(dia))
    except ValueError:  # 45/13/2026 no es una fecha
        return None


def posibles_fechas(texto: str, dia_primero: bool = True) -> set[date]:
    """Fechas que puede significar un texto como '05/03/26' o '5. März 2026'.

    Devuelve dos si es ambiguo: sin `dia_primero`, 03/05/2026 puede ser 3 de mayo o 5 de marzo.
    """
    texto = _sin_acentos(texto.replace("’", "'"))
    fechas = {_fecha(a, int(m), d) for a, _, m, d in ISO.findall(texto)}
    fechas |= {_fecha(a, _mes(m), d) for d, m, a in DIA_MES.findall(texto)}
    fechas |= {_fecha(a, _mes(m), d) for m, d, a in MES_DIA.findall(texto)}
    for primero, _, segundo, anio in NUMERICA.findall(texto):
        europea, americana = (
            _fecha(anio, int(segundo), primero),
            _fecha(anio, int(primero), segundo),
        )
        fechas |= {europea or americana} if dia_primero else {europea, americana}
    return fechas - {None}
