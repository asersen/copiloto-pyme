from datetime import date

import pytest

from app.fechas import buscar_fechas, convertir_fecha
from app.schemas import Factura


@pytest.mark.parametrize(
    "texto", ["05/03/2026", "5/3/26", "05-03-2026", "05.03.26", "5 de marzo de 2026", "2026-03-05"]
)
def test_formatos(texto):
    assert convertir_fecha(texto) == date(2026, 3, 5)


def test_valores_especiales():
    assert convertir_fecha("") is None
    assert convertir_fecha(None) is None
    for texto in ("45/13/2026", "ayer", "01/02/2026 o 03/02/2026"):
        with pytest.raises(ValueError, match="No se entiende"):
            convertir_fecha(texto)


def test_no_confunde_numeros_de_factura_ni_importes():
    assert buscar_fechas("FV-2026-6684 2026/7557 A5445/26 1.234,56 B17000019") == []


def test_el_llm_recibe_las_fechas_como_texto():
    campos = Factura.model_json_schema()["properties"]
    assert campos["fecha_emision"]["type"] == "string"
    assert "format" not in campos["fecha_emision"]
    assert campos["fecha_vencimiento"]["anyOf"] == [{"type": "string"}, {"type": "null"}]
