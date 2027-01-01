"""Doce facturas que no siguen las plantillas normales: otros idiomas, formatos y trampas.

Sirven para comparar modelos, porque las 40 facturas normales son demasiado fáciles.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

from data.seed.facturas_pdf import (
    CLIENTE,
    CLIENTE_NIF,
    DERECHA,
    GRANDE,
    NORMAL,
    _tabla,
    guardar_esperado,
)  # fmt: skip
from data.seed.negocio import euros

# factura, fecha, vencimiento, cliente, concepto, cantidad, precio, descuento, importe, base, total
TEXTOS = {
    "es": ["Factura", "Fecha factura", "Vencimiento", "Cliente", "Concepto", "Cant.", "Precio",
           "Dto.", "Importe", "Base imponible", "IVA", "Total"],
    "ca": ["Factura", "Data de la factura", "Venciment", "Client", "Concepte", "Quant.", "Preu",
           "Dte.", "Import", "Base imposable", "IVA", "Total a pagar"],
    "en": ["Invoice", "Invoice date", "Due date", "Bill to", "Description", "Qty", "Unit price",
           "Disc.", "Amount", "Subtotal", "VAT", "Total due"],
    "fr": ["Facture", "Date de facturation", "Échéance", "Client", "Désignation", "Qté",
           "P.U. HT", "Remise", "Montant HT", "Total HT", "TVA", "Total TTC"],
    "de": ["Rechnung", "Rechnungsdatum", "Fällig am", "Kunde", "Bezeichnung", "Menge",
           "Einzelpreis", "Rabatt", "Betrag", "Nettobetrag", "MwSt.", "Gesamtbetrag"],
}  # fmt: skip


@dataclass
class Caso:
    idioma: str
    proveedor: str
    nif: str
    numero: str
    emision: tuple[str, date]  # como se imprime y su valor
    vencimiento: tuple[str, date] | None
    lineas: list[tuple]  # descripción, cantidad, precio, % de IVA y, si hay, % de descuento
    otras_fechas: list[str] = field(default_factory=list)  # distracciones
    nota: str = ""
    error_total: int = 0  # euros de más en el total impreso
    lineas_por_pagina: int = 100


EXENTA_EN = "Reverse charge: VAT to be accounted for by the recipient."
CASOS = [
    Caso("ca", "Subministraments Puigverd, S.L.", "B17482050", "2026-0318",
         ("5 de març de 2026", date(2026, 3, 5)), ("4 d’abril de 2026", date(2026, 4, 4)),
         [("Cargols inoxidables 6x40", 25, "8.40", 21), ("Cola de fuster 5 kg", 12, "31.75", 21),
          ("Aigua per a l’oficina", 6, "5.20", 10)],
         ["Data de l’albarà: 27 de febrer de 2026"]),
    Caso("ca", "Eines del Ter, S.A.", "A17093451", "FC/26/0077",
         ("12 gen. 2026", date(2026, 1, 12)), ("11 febr. 2026", date(2026, 2, 11)),
         [("Serra circular 1400 W", 9, "129.90", 21), ("Disc de diamant", 30, "17.35", 21)]),
    Caso("en", "Liffey Tools Ltd", "IE6388047V", "INV-20417",
         ("March 5, 2026", date(2026, 3, 5)), ("April 4, 2026", date(2026, 4, 4)),
         [("Cordless drill 18 V", 14, "96.50", 0), ("Hex key set", 40, "11.25", 0)],
         ["Order date: February 20, 2026"], EXENTA_EN),
    Caso("en", "Shannon Fixings DAC", "IE9514236K", "SF-0093",
         ("09 Nov 2026", date(2026, 11, 9)), None,
         [("Stainless anchor bolts", 250, "4.18", 0), ("Torque wrench", 3, "148.00", 0)],
         ["Delivered: 02 Nov 2026"], EXENTA_EN + " Paid by card."),
    Caso("en", "Redwood Hardware Inc.", "94-3820571", "10-88213",
         ("03/05/2026", date(2026, 3, 5)), ("04/04/2026", date(2026, 4, 4)),
         [("Impact driver bits (pack)", 60, "13.99", 0), ("Work light LED", 8, "54.30", 0)],
         [], "Sacramento, CA, USA. Export sale, no sales tax."),
    Caso("fr", "Quincaillerie Morvan SARL", "FR40512874036", "FA-2026-512",
         ("17 juillet 2026", date(2026, 7, 17)), ("16 août 2026", date(2026, 8, 16)),
         [("Perceuse à percussion", 11, "118.60", 0), ("Mètre ruban 8 m", 45, "7.90", 0)],
         ["Date de commande : 2 juillet 2026"], "Autoliquidation de la TVA."),
    Caso("fr", "Outillage Garonne SAS", "FR83404833048", "2026/09/118",
         ("08/09/2026", date(2026, 9, 8)), ("08/10/2026", date(2026, 10, 8)),
         [("Cadenas laiton 50 mm", 80, "12.45", 0), ("Gants de travail", 120, "3.35", 0)],
         ["Date de livraison : 01/09/2026"], "Autoliquidation de la TVA."),
    Caso("de", "Werkzeughandel Brandt GmbH", "DE298471163", "RE-4471",
         ("5. März 2026", date(2026, 3, 5)), ("4. April 2026", date(2026, 4, 4)),
         [("Winkelschleifer 125 mm", 16, "84.90", 0), ("Schraubendreher-Satz", 22, "27.15", 0)],
         ["Lieferdatum: 26. Februar 2026"], "Steuerschuldnerschaft des Leistungsempfängers."),
    Caso("de", "Eisenwaren Lindner KG", "DE811904752", "26-10-0032",
         ("05.10.2026", date(2026, 10, 5)), ("04.11.2026", date(2026, 11, 4)),
         [("Dübel 8 mm (Karton)", 35, "19.80", 0), ("Leiter Aluminium", 6, "173.25", 0)],
         ["Bestelldatum: 21.09.2026"], "Steuerschuldnerschaft des Leistungsempfängers."),
    # Descuentos, una devolución en negativo y tres tipos de IVA.
    Caso("es", "Comercial Roca Alta, S.L.", "B25174301", "A/2026/1187",
         ("03/09/2026", date(2026, 9, 3)), ("02/11/2026", date(2026, 11, 2)),
         [("Taladro percutor 850 W", 10, "112.00", 21, 15), ("Brocas surtidas", 40, "9.60", 21, 5),
          ("Devolución: lijadora orbital", -2, "74.50", 21), ("Sustrato 50 L", 25, "7.80", 10, 10),
          ("Libro de prevención de riesgos", 5, "18.00", 4)],
         ["Fecha pedido: 21/08/2026", "Fecha albarán: 28/08/2026"]),
    # Dos páginas, con "suma y sigue".
    Caso("es", "Distribuciones Vallfosca, S.A.", "A08261752", "VF-26-00932",
         ("30/06/2026", date(2026, 6, 30)), ("29/08/2026", date(2026, 8, 29)),
         [(f"Tornillo métrico M{m}x{largo} (caja)", 2 + (m + largo) % 9,
           f"{3 + m * largo / 97:.2f}", 21)
          for m in (4, 5, 6, 8, 10, 12) for largo in (20, 30, 40, 50, 60, 80)],
         lineas_por_pagina=24),
    # El total impreso no cuadra: hay que copiarlo tal cual y avisar.
    Caso("es", "Suministros Peñalba, S.L.", "B50318260", "F-2026-204",
         ("14 de mayo de 2026", date(2026, 5, 14)), ("13 de junio de 2026", date(2026, 6, 13)),
         [("Cable eléctrico 3x2,5 (rollo)", 18, "46.20", 21), ("Regleta 6 tomas", 30, "13.75", 21)],
         error_total=90),
]  # fmt: skip


def _numero(valor: Decimal, idioma: str) -> str:
    texto = f"{valor:,.2f}"
    if idioma == "en":
        return texto
    return texto.replace(",", " " if idioma == "fr" else "_").replace(".", ",").replace("_", ".")


def _datos(caso: Caso) -> dict:
    lineas, bases = [], {}
    for descripcion, cantidad, precio, tipo, *descuento in caso.lineas:
        precio = Decimal(precio)
        importe = euros(cantidad * precio * (100 - (descuento[0] if descuento else 0)) / 100)
        bases[tipo] = bases.get(tipo, Decimal(0)) + importe
        lineas.append({"descripcion": descripcion, "cantidad": cantidad,
                       "precio_unitario": precio, "importe": importe})  # fmt: skip
    desglose = [
        {"tipo": tipo, "base": base, "cuota": euros(base * tipo / 100)}
        for tipo, base in sorted(bases.items())
    ]
    base, cuota = sum(bases.values()), sum(t["cuota"] for t in desglose)
    return {
        "proveedor_nombre": caso.proveedor,
        "proveedor_nif": caso.nif,
        "numero_factura": caso.numero,
        "fecha_emision": caso.emision[1],
        "fecha_vencimiento": caso.vencimiento[1] if caso.vencimiento else None,
        "lineas": lineas,
        "desglose_iva": desglose,
        "base_imponible": base,
        "cuota_iva": cuota,
        "total": base + cuota + caso.error_total,
        "descuadrada": bool(caso.error_total),
    }


def _contenido(caso: Caso, f: dict) -> list:
    factura, fecha, vence, cliente, concepto, cant, precio, dto, importe, base, iva, total = TEXTOS[
        caso.idioma
    ]

    def n(valor):
        return _numero(valor, caso.idioma)

    con_descuento = any(len(x) > 4 for x in caso.lineas)
    cabecera = [concepto, cant, precio, *([dto] if con_descuento else []), importe]
    filas = []
    for origen, x in zip(caso.lineas, f["lineas"], strict=True):
        fila = [x["descripcion"], x["cantidad"], n(x["precio_unitario"])]
        if con_descuento:
            fila.append(f"{origen[4]}%" if len(origen) > 4 else "")
        filas.append([*fila, n(x["importe"])])
    anchos = [7, 2, 2.5, 1.8, 2.7] if con_descuento else [8, 2.2, 2.9, 2.9]

    fechas = [*caso.otras_fechas, f"{fecha}: {caso.emision[0]}"]
    if caso.vencimiento:
        fechas.append(f"{vence}: {caso.vencimiento[0]}")
    salida = [
        Paragraph(caso.proveedor, GRANDE),
        Paragraph(caso.nif, NORMAL),
        Spacer(1, 0.5 * cm),
        Paragraph(f"{factura} {caso.numero}<br/>{'<br/>'.join(fechas)}", NORMAL),
        Spacer(1, 0.3 * cm),
        Paragraph(f"{cliente}: {CLIENTE} ({CLIENTE_NIF})", NORMAL),
        Spacer(1, 0.5 * cm),
    ]
    for i in range(0, len(filas), caso.lineas_por_pagina):
        if i:
            acumulado = n(sum(x["importe"] for x in f["lineas"][:i]))
            salida += [
                Paragraph(f"Suma y sigue: {acumulado}", DERECHA), PageBreak(),
                Paragraph(f"Suma anterior: {acumulado}", DERECHA), Spacer(1, 0.3 * cm),
            ]  # fmt: skip
        salida.append(_tabla([cabecera, *filas[i : i + caso.lineas_por_pagina]], anchos))
    resumen = [f"{base}: {n(f['base_imponible'])} €"]
    if f["cuota_iva"]:
        resumen += [
            f"{iva} {t['tipo']}% ({n(t['base'])}): {n(t['cuota'])} €" for t in f["desglose_iva"]
        ]
    else:
        resumen.append(f"{iva} 0%: {n(Decimal(0))} €")
    resumen.append(f"<b>{total}: {n(f['total'])} €</b>")
    return [
        *salida, Spacer(1, 0.5 * cm), Paragraph("<br/>".join(resumen), DERECHA),
        Spacer(1, 0.6 * cm), Paragraph(caso.nota, NORMAL),
    ]  # fmt: skip


def generar_dificiles(destino: Path) -> int:
    destino.mkdir(parents=True, exist_ok=True)
    esperado = {}
    for i, caso in enumerate(CASOS, 1):
        nombre = f"dificil_{i:02d}_{caso.idioma}.pdf"
        datos = _datos(caso)
        doc = SimpleDocTemplate(
            str(destino / nombre), pagesize=A4, title=f"Factura {caso.numero}",
            leftMargin=2.5 * cm, rightMargin=2.5 * cm, invariant=1,
        )  # fmt: skip
        doc.build(_contenido(caso, datos))
        esperado[nombre] = datos
    guardar_esperado(esperado, destino)
    return len(CASOS)
