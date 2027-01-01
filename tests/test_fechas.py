from datetime import date

import pytest

from app.fechas import posibles_fechas
from app.schemas import FacturaLeida

CINCO_DE_MARZO = [
    "05/03/2026", "5/3/26", "05-03-2026", "05.03.26", "2026-03-05", "2026/03/05",
    "5 de marzo de 2026", "5 mar 2026", "5 mar. 2026", "5 de març de 2026", "5 març 2026",
    "March 5, 2026", "Mar 5th, 2026", "5 March 2026", "05-Mar-2026", "5 mars 2026",
    "5. März 2026", "5. Mär 2026",
]  # fmt: skip


@pytest.mark.parametrize("texto", CINCO_DE_MARZO)
def test_formatos_e_idiomas(texto):
    assert posibles_fechas(texto) == {date(2026, 3, 5)}


@pytest.mark.parametrize(
    ("texto", "mes"),
    [("4 d’abril de 2026", 4), ("11 febr. 2026", 2), ("16 août 2026", 8), ("17 juillet 2026", 7),
     ("4. Dezember 2026", 12), ("1er juin 2026", 6), ("12 gen. 2026", 1)],
)  # fmt: skip
def test_otros_meses(texto, mes):
    (fecha,) = posibles_fechas(texto)
    assert fecha.month == mes


def test_ambiguas_solo_si_no_se_sabe_el_orden():
    assert posibles_fechas("03/05/2026") == {date(2026, 5, 3)}
    assert posibles_fechas("03/05/2026", dia_primero=False) == {date(2026, 5, 3), date(2026, 3, 5)}
    assert posibles_fechas("03/25/2026", dia_primero=False) == {date(2026, 3, 25)}
    assert posibles_fechas("05/05/2026", dia_primero=False) == {date(2026, 5, 5)}


@pytest.mark.parametrize(
    "texto", ["", "ayer", "45/13/2026", "5 jui 2026", "FV-2026-6684 A5445/26 1.234,56 B17000019"]
)
def test_lo_que_no_es_una_fecha(texto):
    assert posibles_fechas(texto) == set()


def test_el_esquema_no_usa_el_tipo_fecha():
    """El LLM escribe texto y lo interpreta Python: pedir solo una fecha falló en 34 de 40."""
    assert "'format'" not in str(FacturaLeida.model_json_schema())
