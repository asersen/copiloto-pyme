import json
from datetime import date
from decimal import Decimal

import pytest

from app.config import DIR_FACTURAS
from app.nif import nif_valido
from app.schemas import Factura
from app.tools.invoice_tool import (
    PDFNoValido,
    comprobar,
    extraer_factura,
    extraer_factura_guardada,
    leer_texto,
)  # fmt: skip

ESPERADO = json.loads((DIR_FACTURAS / "expected.json").read_text(encoding="utf-8"))
PDF = (DIR_FACTURAS / "factura_004.pdf").read_bytes()  # dos tipos de IVA


def factura(**cambios) -> Factura:
    return Factura.model_validate(ESPERADO["factura_004.pdf"] | cambios)


def falladas(f: Factura, archivo: str = "factura_004.pdf") -> list[str]:
    texto = leer_texto((DIR_FACTURAS / archivo).read_bytes())
    return [c.nombre for c in comprobar(f, texto) if not c.ok]


@pytest.mark.parametrize(
    "nif", ["12345678Z", "X1234567L", "A58818501", "a-58818501", "ESA58818501", "Q2826000H"]
)
def test_nif_valido(nif):
    assert nif_valido(nif)


@pytest.mark.parametrize("nif", ["12345678A", "X1234567A", "A58818502", "Q28260008", "", "B123"])
def test_nif_no_valido(nif):
    assert not nif_valido(nif)


@pytest.mark.parametrize("archivo", ESPERADO)
def test_las_facturas_generadas_cuadran(archivo):
    assert not falladas(Factura.model_validate(ESPERADO[archivo]), archivo)


@pytest.mark.parametrize("archivo", list(ESPERADO)[:4])
def test_el_pdf_contiene_los_datos_esperados(archivo):
    texto = leer_texto((DIR_FACTURAS / archivo).read_bytes())
    assert ESPERADO[archivo]["proveedor_nif"] in texto
    assert ESPERADO[archivo]["numero_factura"] in texto


def test_cada_validacion_detecta_su_error():
    f = factura()
    assert falladas(factura(proveedor_nif="B17000018")) == ["NIF del proveedor"]
    assert falladas(factura(lineas=f.model_dump()["lineas"][1:])) == [
        "Las líneas suman la base imponible"
    ]
    assert falladas(factura(total=f.total + 1)) == ["Base más IVA es igual al total"]
    assert falladas(factura(fecha_vencimiento=date(2020, 1, 1))) == [
        "Las fechas aparecen en el PDF",
        "El vencimiento no es anterior a la emisión",
    ]
    # Una fecha creíble pero mal leída: 29/11/26 leído como 2025.
    assert falladas(factura(fecha_emision="29/11/2025")) == ["Las fechas aparecen en el PDF"]
    tramos = f.model_dump()["desglose_iva"]
    tramos[0]["tipo"] = Decimal(4)
    assert falladas(factura(desglose_iva=tramos)) == ["La cuota de IVA es correcta"]


def test_tolerancia_de_un_centimo():
    f = factura()
    assert not falladas(factura(total=f.total + Decimal("0.01")))
    assert falladas(factura(total=f.total + Decimal("0.02")))


def test_factura_correcta_a_la_primera(llm_falso):
    llm = llm_falso(factura())
    r = extraer_factura(PDF)
    assert (r.estado, r.intentos, len(r.comprobaciones)) == ("ok", 1, 6)
    assert "A5445/26" in llm.recibido[0][1][1]


def test_reintenta_con_el_error_concreto(llm_falso):
    llm = llm_falso(factura(total=1), factura())
    r = extraer_factura(PDF)
    assert (r.estado, r.intentos) == ("ok", 2)
    assert "Base más IVA es igual al total" in llm.recibido[1][-1][1]


def test_si_sigue_sin_cuadrar_no_se_inventa_nada(llm_falso):
    llm_falso(factura(total=1), factura(total=1))
    r = extraer_factura(PDF)
    assert r.estado == "revisar"
    assert r.factura.total == 1
    assert len(r.errores) == 1


def test_respuesta_sin_formato_queda_para_revisar(llm_falso):
    llm_falso(None, None)
    r = extraer_factura(PDF)
    assert (r.estado, r.factura) == ("revisar", None)
    assert r.errores


def test_archivos_que_no_son_facturas():
    with pytest.raises(PDFNoValido):
        extraer_factura(b"esto no es un PDF")
    for nombre in ("../docs/politica_devoluciones.pdf", "/etc/passwd", "factura_999.pdf"):
        assert "No existe" in extraer_factura_guardada(nombre).errores[0]
