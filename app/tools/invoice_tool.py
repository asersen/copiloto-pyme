"""Funcionalidad 2: de una factura en PDF a un JSON validado.

El LLM solo lee. Las cuentas se comprueban en Python, porque un LLM puede devolver un total
creíble pero incorrecto, y una suma se verifica gratis y siempre da el mismo resultado.
"""

import io
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pdfplumber

from app.agent.prompts import PROMPT_FACTURA, prompt_reintento_factura
from app.config import DIR_FACTURAS
from app.fechas import posibles_fechas
from app.llm import RespuestaNoValida, pedir_estructurado
from app.nif import nif_europeo_valido, nif_valido, normalizar_nif
from app.schemas import Comprobacion, Factura, FacturaLeida, FechaLeida, ResultadoFactura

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


def _plano(texto: str) -> str:
    return " ".join(texto.split()).lower()


def interpretar_fecha(
    leida: FechaLeida | None, nombre: str, texto: str, dia_primero: bool
) -> tuple[date | None, Comprobacion]:
    """Obtiene la fecha en Python a partir del texto copiado, y avisa si no es segura.

    La versión ISO del LLM solo se usa si Python no entiende el texto o si es ambiguo.
    """

    def resultado(fecha, detalle, ok=False, reintentar=False):
        return fecha, Comprobacion(nombre=nombre, ok=ok, detalle=detalle, reintentar=reintentar)

    if leida is None or not (leida.texto.strip() or leida.iso.strip()):
        return resultado(None, "no indicada", ok=True)
    try:
        del_llm = date.fromisoformat(leida.iso.strip())
    except ValueError:
        del_llm = None
    posibles = posibles_fechas(leida.texto, dia_primero)
    fecha = posibles.copy().pop() if len(posibles) == 1 else del_llm

    if not leida.texto.strip() or _plano(leida.texto) not in _plano(texto):
        return resultado(fecha, f"«{leida.texto}» no aparece en el PDF", reintentar=True)
    if len(posibles) == 1:
        return resultado(fecha, f"«{leida.texto}» es {fecha}", ok=True)
    if posibles:
        opciones = " o ".join(map(str, sorted(posibles)))
        return resultado(fecha, f"«{leida.texto}» es ambigua: {opciones}")
    return resultado(fecha, f"«{leida.texto}» tiene un formato desconocido")


def interpretar(leida: FacturaLeida, texto: str) -> tuple[Factura, list[Comprobacion]]:
    """Convierte lo que ha leído el LLM en una factura con sus comprobaciones."""
    # En Europa el día va antes que el mes. Si no se sabe de dónde es, 03/05/2026 es ambigua.
    europea = nif_europeo_valido(leida.proveedor_nif)
    emision, comprobacion_emision = interpretar_fecha(
        leida.fecha_emision, "Fecha de emisión", texto, europea
    )
    if emision is None:
        comprobacion_emision.ok = False
    vencimiento, comprobacion_vencimiento = interpretar_fecha(
        leida.fecha_vencimiento, "Fecha de vencimiento", texto, europea
    )
    datos = leida.model_dump(exclude={"fecha_emision", "fecha_vencimiento"})
    if nif_valido(leida.proveedor_nif):  # ES-B17.482.050 y B17482050 son el mismo NIF
        datos["proveedor_nif"] = normalizar_nif(leida.proveedor_nif)
    factura = Factura(**datos, fecha_emision=emision, fecha_vencimiento=vencimiento)
    return factura, [comprobacion_emision, comprobacion_vencimiento, *comprobar(factura)]


def comprobar(f: Factura) -> list[Comprobacion]:
    """Las cinco validaciones de negocio."""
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
    vencimiento_ok = (
        f.fecha_vencimiento is None
        or f.fecha_emision is None
        or f.fecha_vencimiento >= f.fecha_emision
    )
    return [
        Comprobacion(
            nombre="NIF del proveedor",
            ok=nif_europeo_valido(f.proveedor_nif),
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
            leida = pedir_estructurado(FacturaLeida, mensajes)
        except RespuestaNoValida as e:
            resultado.intentos = intento
            resultado.errores = resultado.errores or [str(e)]
            continue
        factura, comprobaciones = interpretar(leida, texto)
        errores = [f"{c.nombre}: {c.detalle}" for c in comprobaciones if not c.ok]
        resultado = ResultadoFactura(
            estado="revisar" if errores else "ok",
            factura=factura,
            comprobaciones=comprobaciones,
            errores=errores,
            intentos=intento,
        )
        corregibles = [
            f"{c.nombre}: {c.detalle}" for c in comprobaciones if not c.ok and c.reintentar
        ]
        if not corregibles:
            break
        mensajes += [
            ("ai", leida.model_dump_json()),
            ("human", prompt_reintento_factura(corregibles)),
        ]
    return resultado


def extraer_factura_guardada(archivo: str, carpeta: Path = DIR_FACTURAS) -> ResultadoFactura:
    """Lee una factura de la carpeta de facturas recibidas (la usa el agente)."""
    nombres = {p.name: p for p in carpeta.glob("*.pdf")}
    buscado = archivo if archivo.endswith(".pdf") else f"{archivo}.pdf"
    if buscado not in nombres:  # solo nombres existentes: así no se puede salir de la carpeta
        return ResultadoFactura(estado="revisar", errores=[f"No existe la factura {archivo!r}"])
    return extraer_factura(nombres[buscado].read_bytes())
