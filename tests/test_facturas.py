import json
from datetime import date
from decimal import Decimal

import pytest

from app.config import DIR_DIFICILES, DIR_FACTURAS
from app.nif import nif_europeo_valido, nif_valido
from app.schemas import Factura, FacturaLeida, FechaLeida
from app.tools.invoice_tool import (
    PDFNoValido,
    comprobar,
    extraer_factura,
    extraer_factura_guardada,
    interpretar,
    leer_texto,
)  # fmt: skip
from data.seed.facturas_dificiles import CASOS

ESPERADO = json.loads((DIR_FACTURAS / "expected.json").read_text(encoding="utf-8"))
PDF = (DIR_FACTURAS / "factura_004.pdf").read_bytes()  # dos tipos de IVA
EMISION = FechaLeida(texto="29/11/26", iso="2026-11-29")


def factura(**cambios) -> Factura:
    return Factura.model_validate(ESPERADO["factura_004.pdf"] | cambios)


def leida(**cambios) -> FacturaLeida:
    """Lo que devolvería el LLM al leer bien factura_004.pdf."""
    fechas = {
        "fecha_emision": EMISION,
        "fecha_vencimiento": FechaLeida(texto="29/12/26", iso="2026-12-29"),
    }
    return FacturaLeida.model_validate(ESPERADO["factura_004.pdf"] | fechas | cambios)


def falladas(f: Factura) -> list[str]:
    return [c.nombre for c in comprobar(f) if not c.ok]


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
    assert not falladas(Factura.model_validate(ESPERADO[archivo]))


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
        "El vencimiento no es anterior a la emisión",
    ]
    tramos = f.model_dump()["desglose_iva"]
    tramos[0]["tipo"] = Decimal(4)
    assert falladas(factura(desglose_iva=tramos)) == ["La cuota de IVA es correcta"]


def test_tolerancia_de_un_centimo():
    f = factura()
    assert not falladas(factura(total=f.total + Decimal("0.01")))
    assert falladas(factura(total=f.total + Decimal("0.02")))


def test_factura_correcta_a_la_primera(llm_falso):
    llm = llm_falso(leida())
    r = extraer_factura(PDF)
    assert (r.estado, r.intentos, len(r.comprobaciones)) == ("ok", 1, 7)
    assert "A5445/26" in llm.recibido[0][1][1]


def test_reintenta_con_el_error_concreto(llm_falso):
    llm = llm_falso(leida(total=1), leida())
    r = extraer_factura(PDF)
    assert (r.estado, r.intentos) == ("ok", 2)
    assert "Base más IVA es igual al total" in llm.recibido[1][-1][1]


def test_si_sigue_sin_cuadrar_no_se_inventa_nada(llm_falso):
    llm_falso(leida(total=1), leida(total=1))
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


def extraer_con_fecha(llm_falso, texto: str, iso: str, **cambios):
    respuesta = leida(fecha_emision=FechaLeida(texto=texto, iso=iso), **cambios)
    llm = llm_falso(respuesta, respuesta)
    return extraer_factura(PDF), len(llm.recibido)


def test_python_corrige_la_fecha_iso_del_llm(llm_falso):
    r, llamadas = extraer_con_fecha(llm_falso, "29/11/26", "2025-11-28")
    assert (r.estado, r.factura.fecha_emision, llamadas) == ("ok", date(2026, 11, 29), 1)


def test_una_fecha_que_no_esta_en_el_pdf_se_reintenta_y_se_marca(llm_falso):
    r, llamadas = extraer_con_fecha(llm_falso, "30/11/26", "2026-11-30")
    assert (r.estado, llamadas) == ("revisar", 2)
    assert "no aparece en el PDF" in r.errores[0]


def test_un_formato_desconocido_no_pierde_la_factura(llm_falso):
    # "Emisión" está en el PDF, pero no es una fecha que Python entienda.
    r, llamadas = extraer_con_fecha(llm_falso, "Emisión", "2026-11-29")
    assert (r.estado, r.factura.fecha_emision) == ("revisar", date(2026, 11, 29))
    assert r.factura.total == leida().total
    assert llamadas == 1  # preguntar otra vez no serviría de nada


@pytest.mark.parametrize("nif", ["ESA58818501", "A-58.818.501", "A58818501"])
def test_el_nif_espanol_se_guarda_siempre_igual(nif):
    f, _ = interpretar(leida(proveedor_nif=nif), "")
    assert f.proveedor_nif == "A58818501"


def test_fecha_ambigua_de_un_proveedor_no_europeo():
    americana = leida(
        proveedor_nif="94-3820571", fecha_emision=FechaLeida(texto="03/05/2026", iso="2026-03-05")
    )
    f, comprobaciones = interpretar(americana, "Invoice date: 03/05/2026 Vence 29/12/26")
    assert f.fecha_emision == date(2026, 3, 5)
    assert "ambigua: 2026-03-05 o 2026-05-03" in comprobaciones[0].detalle
    espanola = americana.model_copy(update={"proveedor_nif": "A58818501"})
    f, comprobaciones = interpretar(espanola, "Fecha: 03/05/2026 Vence 29/12/26")
    assert (f.fecha_emision, comprobaciones[0].ok) == (date(2026, 5, 3), True)


@pytest.mark.parametrize(("numero", "caso"), list(enumerate(CASOS, 1)))
def test_facturas_dificiles_bien_leidas(numero, caso):
    """Si el LLM lee bien, solo quedan para revisar las que de verdad tienen un problema."""
    archivo = f"dificil_{numero:02d}_{caso.idioma}.pdf"
    datos = json.loads((DIR_DIFICILES / "expected.json").read_text(encoding="utf-8"))[archivo]
    fechas = {
        nombre: valor and FechaLeida(texto=valor[0], iso=str(valor[1]))
        for nombre, valor in (
            ("fecha_emision", caso.emision),
            ("fecha_vencimiento", caso.vencimiento),
        )
    }
    texto = leer_texto((DIR_DIFICILES / archivo).read_bytes())
    f, comprobaciones = interpretar(FacturaLeida.model_validate(datos | fechas), texto)
    assert f == Factura.model_validate(datos)
    mal = [c.nombre for c in comprobaciones if not c.ok]
    if caso.error_total:
        assert mal == ["Base más IVA es igual al total"]
    elif caso.nif.startswith("94-"):  # estadounidense: NIF no comprobable y fechas ambiguas
        assert mal == ["Fecha de emisión", "NIF del proveedor"]
    else:
        assert mal == []


def test_nif_iva_europeo():
    for nif in ("FR40512874036", "DE298471163", "IE6388047V", "ESA58818501", "12345678Z"):
        assert nif_europeo_valido(nif)
    for nif in ("94-3820571", "DE123", "A58818502"):
        assert not nif_europeo_valido(nif)
