"""Funcionalidad 2: de una factura en PDF a un JSON validado.

El LLM solo lee. Las cuentas se comprueban en Python, porque un LLM puede devolver un total
creíble pero incorrecto, y una suma se verifica gratis y siempre da el mismo resultado.
"""

import io
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pdfplumber

from app.agent.prompts import PROMPT_FACTURA, prompt_reintento_factura
from app.config import DIR_FACTURAS
from app.fechas import buscar_fechas
from app.llm import RespuestaNoValida, pedir_estructurado
from app.nif import nif_valido
from app.schemas import Comprobacion, Factura, ResultadoFactura

TOLERANCIA = Decimal("0.01")
MAX_PAGINAS = 20
MAX_INTENTOS = 2


class PDFNoValido(ValueError):
    """El archivo no es un PDF que se pueda leer."""


def leer_texto(pdf: bytes) -> str:
    try:
        with pdfplumber.open(io.BytesIO(pdf)) as doc:
            if len(doc.pages) > MAX_PAGINAS:
                raise PDFNoValido(f"El PDF tiene más de {MAX_PAGINAS} páginas")
            return "\n\n".join(p.extract_text(layout=True) or "" for p in doc.pages).strip()
    except PDFNoValido:
        raise
    except Exception as e:  # pdfplumber lanza excepciones muy distintas con archivos dañados
        raise PDFNoValido("No se puede leer el archivo como PDF") from e


def _iguales(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= TOLERANCIA


def comprobar(f: Factura, texto: str) -> list[Comprobacion]:
    """Validaciones de negocio. `texto` es el del PDF, para contrastar las fechas."""
    en_el_pdf = set(buscar_fechas(texto))
    fechas = [d for d in (f.fecha_emision, f.fecha_vencimiento) if d]
    sin_origen = [str(d) for d in fechas if d not in en_el_pdf]
    suma_lineas = sum((x.importe for x in f.lineas), Decimal(0))
    suma_bases = sum((t.base for t in f.desglose_iva), Decimal(0))
    suma_cuotas = sum((t.cuota for t in f.desglose_iva), Decimal(0))
    cuotas_mal = [
        f"{t.tipo}% de {t.base} no es {t.cuota}"
        for t in f.desglose_iva
        if not _iguales((t.base * t.tipo / 100).quantize(TOLERANCIA, ROUND_HALF_UP), t.cuota)
    ]
    iva_ok = (
        bool(f.desglose_iva)
        and not cuotas_mal
        and _iguales(suma_bases, f.base_imponible)
        and _iguales(suma_cuotas, f.cuota_iva)
    )
    detalle_iva = "; ".join(cuotas_mal) or (
        f"bases {suma_bases} de {f.base_imponible}, cuotas {suma_cuotas} de {f.cuota_iva}"
    )
    vencimiento_ok = f.fecha_vencimiento is None or f.fecha_vencimiento >= f.fecha_emision
    return [
        Comprobacion(
            nombre="NIF del proveedor",
            ok=nif_valido(f.proveedor_nif),
            detalle=f.proveedor_nif or "no aparece",
        ),
        Comprobacion(
            nombre="Las líneas suman la base imponible",
            ok=_iguales(suma_lineas, f.base_imponible),
            detalle=f"líneas {suma_lineas}, base {f.base_imponible}",
        ),
        Comprobacion(nombre="La cuota de IVA es correcta", ok=iva_ok, detalle=detalle_iva),
        Comprobacion(
            nombre="Base más IVA es igual al total",
            ok=_iguales(f.base_imponible + f.cuota_iva, f.total),
            detalle=f"{f.base_imponible} + {f.cuota_iva}, total {f.total}",
        ),
        Comprobacion(
            nombre="Las fechas aparecen en el PDF",
            ok=not sin_origen,
            detalle=f"no aparece {', '.join(sin_origen)}"
            if sin_origen
            else ", ".join(map(str, fechas)),
        ),
        Comprobacion(
            nombre="El vencimiento no es anterior a la emisión",
            ok=vencimiento_ok,
            detalle=f"emisión {f.fecha_emision}, vence {f.fecha_vencimiento or 'no indicado'}",
        ),
    ]


def extraer_factura(pdf: bytes) -> ResultadoFactura:
    texto = leer_texto(pdf)
    if not texto:
        return ResultadoFactura(
            estado="revisar", errores=["El PDF no contiene texto; puede ser un escaneo"]
        )

    mensajes = [("system", PROMPT_FACTURA), ("human", f"<factura>\n{texto}\n</factura>")]
    resultado = ResultadoFactura(estado="revisar")
    for intento in range(1, MAX_INTENTOS + 1):
        try:
            factura = pedir_estructurado(Factura, mensajes)
        except RespuestaNoValida as e:
            resultado.intentos = intento
            resultado.errores = resultado.errores or [str(e)]
            continue
        comprobaciones = comprobar(factura, texto)
        errores = [f"{c.nombre}: {c.detalle}" for c in comprobaciones if not c.ok]
        resultado = ResultadoFactura(
            estado="revisar" if errores else "ok",
            factura=factura,
            comprobaciones=comprobaciones,
            errores=errores,
            intentos=intento,
        )
        if not errores:
            break
        mensajes += [
            ("ai", factura.model_dump_json()),
            ("human", prompt_reintento_factura(errores)),
        ]
    return resultado


def extraer_factura_guardada(archivo: str, carpeta: Path = DIR_FACTURAS) -> ResultadoFactura:
    """Lee una factura de la carpeta de facturas recibidas (la usa el agente)."""
    nombres = {p.name: p for p in carpeta.glob("*.pdf")}
    buscado = archivo if archivo.endswith(".pdf") else f"{archivo}.pdf"
    if buscado not in nombres:  # solo nombres existentes: así no se puede salir de la carpeta
        return ResultadoFactura(estado="revisar", errores=[f"No existe la factura {archivo!r}"])
    return extraer_factura(nombres[buscado].read_bytes())
