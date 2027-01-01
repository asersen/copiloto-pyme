"""Genera 40 facturas de proveedores en PDF, con cuatro plantillas distintas."""

import json
import random
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from faker import Faker
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from data.seed.negocio import cif_ficticio, euros

SEMILLA = 40
N_FACTURAS = 40
CLIENTE = "Ferretería Ter, S.L."
CLIENTE_NIF = "B17000019"
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
         "octubre", "noviembre", "diciembre"]  # fmt: skip

ARTICULOS_21 = [
    ("Caja de tornillos 5x60", 6, 14), ("Broca de widia 8 mm", 2, 9), ("Taladro percutor 750 W", 60, 130),
    ("Disco de corte 125 mm", 1, 4), ("Rollo de cable 2,5 mm", 28, 60), ("Pintura plástica 15 L", 30, 72),
    ("Cinta métrica 5 m", 4, 12), ("Silicona neutra", 3, 8), ("Candado de latón 50 mm", 7, 18),
    ("Escalera de aluminio", 45, 110), ("Guantes de nitrilo (caja)", 6, 13), ("Bisagra inoxidable", 2, 7),
]  # fmt: skip
ARTICULOS_10 = [
    ("Garrafa de agua para oficina", 4, 8), ("Semillas de césped 5 kg", 12, 28),
    ("Sustrato universal 50 L", 5, 11), ("Transporte de personal (taxi)", 12, 40),
]  # fmt: skip

NORMAL = ParagraphStyle("normal", fontName="Helvetica", fontSize=9.5, leading=13)
GRANDE = ParagraphStyle("grande", fontName="Helvetica-Bold", fontSize=17, leading=22)
DERECHA = ParagraphStyle("derecha", parent=NORMAL, alignment=2)


def num(valor: Decimal) -> str:
    """1234.5 -> 1.234,50"""
    return f"{valor:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def fecha_larga(d: date) -> str:
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def _tabla(filas, anchos, color=None, rejilla=False):
    estilo = [
        ("FONT", (0, 0), (-1, -1), "Helvetica", 9),
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.black),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]
    if color:
        estilo += [("BACKGROUND", (0, 0), (-1, 0), color), ("TEXTCOLOR", (0, 0), (-1, 0), "white")]
    if rejilla:
        estilo.append(("GRID", (0, 0), (-1, -1), 0.4, colors.grey))
    return Table(filas, colWidths=[a * cm for a in anchos], style=TableStyle(estilo))


def _plantilla_clasica(f, direccion):
    """Cabecera del proveedor arriba, datos de la factura debajo y totales al final."""
    lineas = [["Concepto", "Cant.", "Precio", "Importe"]] + [
        [x["descripcion"], x["cantidad"], num(x["precio_unitario"]), num(x["importe"])]
        for x in f["lineas"]
    ]
    return [
        Paragraph(f["proveedor_nombre"], GRANDE),
        Paragraph(f"CIF: {f['proveedor_nif']}<br/>{direccion}", NORMAL),
        Spacer(1, 0.7 * cm),
        Paragraph(
            f"Factura n.º: {f['numero_factura']}<br/>Fecha: {f['fecha_emision']:%d/%m/%Y}<br/>"
            f"Vencimiento: {f['fecha_vencimiento']:%d/%m/%Y}", NORMAL),
        Spacer(1, 0.4 * cm),
        Paragraph(f"Cliente: {CLIENTE} · NIF {CLIENTE_NIF}", NORMAL),
        Spacer(1, 0.6 * cm),
        _tabla(lineas, [8.5, 2, 2.75, 2.75]),
        Spacer(1, 0.6 * cm),
        Paragraph(
            f"Base imponible: {num(f['base_imponible'])} €<br/>"
            f"IVA 21%: {num(f['cuota_iva'])} €<br/><b>TOTAL: {num(f['total'])} €</b>", DERECHA),
    ]  # fmt: skip


def _plantilla_moderna(f, direccion):
    """El cliente aparece antes que el proveedor, y el total antes que las líneas."""
    lineas = [["Descripción", "Uds.", "€/ud.", "Subtotal"]] + [
        [x["descripcion"], x["cantidad"], num(x["precio_unitario"]), num(x["importe"])]
        for x in f["lineas"]
    ]
    return [
        Paragraph(f"FACTURA {f['numero_factura']}", GRANDE),
        Spacer(1, 0.3 * cm),
        Paragraph(f"<b>Facturado a</b><br/>{CLIENTE}<br/>{CLIENTE_NIF}", NORMAL),
        Spacer(1, 0.3 * cm),
        Paragraph(
            f"<b>Emitida por</b><br/>{f['proveedor_nombre']}<br/>NIF {f['proveedor_nif']}<br/>"
            f"{direccion}", NORMAL),
        Spacer(1, 0.4 * cm),
        Paragraph(
            f"<b>Total a pagar: {num(f['total'])} EUR</b> antes del "
            f"{fecha_larga(f['fecha_vencimiento'])}", NORMAL),
        Paragraph(f"Fecha de emisión: {fecha_larga(f['fecha_emision'])}", NORMAL),
        Spacer(1, 0.5 * cm),
        _tabla(lineas, [8.5, 2, 2.75, 2.75], color="#1f4e5f"),
        Spacer(1, 0.4 * cm),
        Paragraph(
            f"Subtotal {num(f['base_imponible'])} EUR<br/>"
            f"Impuestos (IVA 21%) {num(f['cuota_iva'])} EUR", DERECHA),
    ]  # fmt: skip


def _plantilla_compacta(f, direccion):
    """Todo en tablas, columnas en otro orden y sin fecha de vencimiento."""
    lineas = [["Artículo", "Importe", "Precio", "Cantidad"]] + [
        [x["descripcion"], num(x["importe"]), num(x["precio_unitario"]), x["cantidad"]]
        for x in f["lineas"]
    ]
    return [
        _tabla(
            [["Documento", "Fecha", "NIF emisor"],
             [f["numero_factura"], f"{f['fecha_emision']:%d-%m-%Y}", f["proveedor_nif"]]],
            [6, 5, 5], rejilla=True),
        Spacer(1, 0.5 * cm),
        _tabla(lineas, [7, 3, 3, 3], rejilla=True),
        Spacer(1, 0.5 * cm),
        _tabla(
            [["Base", "% IVA", "Cuota", "Total factura"],
             [num(f["base_imponible"]), "21", num(f["cuota_iva"]), num(f["total"])]],
            [4, 4, 4, 4], rejilla=True),
        Spacer(1, 0.6 * cm),
        Paragraph(f"Destinatario: {CLIENTE} ({CLIENTE_NIF})", NORMAL),
        Spacer(1, 0.8 * cm),
        Paragraph(f"{f['proveedor_nombre']} · {direccion} · Pago al contado", NORMAL),
    ]  # fmt: skip


def _plantilla_dos_ivas(f, direccion):
    """Productos al 10% y al 21% en la misma factura, con el IVA desglosado."""
    lineas = [["Producto", "Cantidad", "Precio", "IVA", "Importe"]] + [
        [x["descripcion"], x["cantidad"], num(x["precio_unitario"]), f"{x['iva']}%",
         num(x["importe"])]
        for x in f["lineas"]
    ]  # fmt: skip
    tramos = [["Tipo de IVA", "Base", "Cuota"]] + [
        [f"{t['tipo']}%", num(t["base"]), num(t["cuota"])] for t in f["desglose_iva"]
    ]
    return [
        Paragraph(f["proveedor_nombre"], GRANDE),
        Paragraph(f"{direccion} · CIF {f['proveedor_nif']}", NORMAL),
        Spacer(1, 0.4 * cm),
        Paragraph(
            f"Núm. {f['numero_factura']} · Emisión {f['fecha_emision']:%d/%m/%y} · "
            f"Vence {f['fecha_vencimiento']:%d/%m/%y}", NORMAL),
        Paragraph(f"Cliente: {CLIENTE} — {CLIENTE_NIF}", NORMAL),
        Spacer(1, 0.5 * cm),
        _tabla(lineas, [7, 2.2, 2.3, 1.8, 2.7], color="#7a3e1d"),
        Spacer(1, 0.5 * cm),
        _tabla(tramos, [4, 3, 3]),
        Spacer(1, 0.4 * cm),
        Paragraph(
            f"Total sin IVA: {num(f['base_imponible'])} €<br/>Total IVA: {num(f['cuota_iva'])} €"
            f"<br/><b>Importe total: {num(f['total'])} €</b>", DERECHA),
    ]  # fmt: skip


PLANTILLAS = [_plantilla_clasica, _plantilla_moderna, _plantilla_compacta, _plantilla_dos_ivas]


def _datos_factura(i: int, rng: random.Random, fake: Faker) -> dict:
    plantilla = i % 4
    articulos = [(*a, 21) for a in rng.sample(ARTICULOS_21, rng.randint(2, 5))]
    if plantilla == 3:
        articulos += [(*a, 10) for a in rng.sample(ARTICULOS_10, rng.randint(1, 2))]
    lineas, bases = [], {}
    for descripcion, minimo, maximo, tipo in articulos:
        cantidad, precio = rng.randint(1, 40), euros(rng.uniform(minimo, maximo))
        importe = cantidad * precio
        bases[tipo] = bases.get(tipo, Decimal(0)) + importe
        lineas.append({"descripcion": descripcion, "cantidad": cantidad, "precio_unitario": precio,
                       "importe": importe, "iva": tipo})  # fmt: skip
    desglose = [
        {"tipo": tipo, "base": base, "cuota": euros(base * tipo / 100)}
        for tipo, base in sorted(bases.items())
    ]
    base, cuota = sum(bases.values()), sum(t["cuota"] for t in desglose)
    emision = date(2026, 1, 7) + timedelta(days=rng.randint(0, 340))
    formatos = ["{a}/{n:04d}", "FV-{a}-{n}", "{n:06d}", "A{n}/{c}"]
    numero = formatos[plantilla].format(
        a=emision.year, c=emision.year % 100, n=rng.randint(10, 9999)
    )
    return {
        "proveedor_nombre": fake.company(),
        "proveedor_nif": cif_ficticio(rng, rng.choice("AB")),
        "numero_factura": numero,
        "fecha_emision": emision,
        "fecha_vencimiento": None if plantilla == 2 else emision + timedelta(days=rng.choice([30, 60])),
        "lineas": lineas,
        "desglose_iva": desglose,
        "base_imponible": base,
        "cuota_iva": cuota,
        "total": base + cuota,
    }  # fmt: skip


def generar_facturas(destino: Path) -> int:
    destino.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEMILLA)
    fake = Faker("es_ES")
    fake.seed_instance(SEMILLA)
    esperado = {}
    for i in range(N_FACTURAS):
        factura = _datos_factura(i, rng, fake)
        direccion = f"{fake.street_address()}, {fake.postcode()} {fake.city()}"
        nombre = f"factura_{i + 1:03d}.pdf"
        doc = SimpleDocTemplate(
            str(destino / nombre), pagesize=A4, title=f"Factura {factura['numero_factura']}",
            leftMargin=2.5 * cm, rightMargin=2.5 * cm, invariant=1,
        )  # fmt: skip
        doc.build(PLANTILLAS[i % 4](factura, direccion))
        for linea in factura["lineas"]:
            del linea["iva"]  # solo se usa para pintar la plantilla
        esperado[nombre] = factura
    guardar_esperado(esperado, destino)
    return N_FACTURAS


def guardar_esperado(esperado: dict, destino: Path) -> None:
    (destino / "expected.json").write_text(
        json.dumps(
            esperado, ensure_ascii=False, indent=2,
            default=lambda v: float(v) if isinstance(v, Decimal) else str(v),
        ) + "\n",
        encoding="utf-8",
    )  # fmt: skip
