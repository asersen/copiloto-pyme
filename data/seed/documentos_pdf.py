"""Convierte los documentos internos de data/seed/documentos/*.md en PDF."""

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

ORIGEN = Path(__file__).parent / "documentos"
CUERPO = ParagraphStyle("cuerpo", fontName="Helvetica", fontSize=11, leading=16, spaceAfter=8)
LISTA = ParagraphStyle("lista", parent=CUERPO, leftIndent=16, spaceAfter=4)
TITULO = ParagraphStyle("titulo", fontName="Helvetica-Bold", fontSize=20, leading=26, spaceAfter=16)
APARTADO = ParagraphStyle(
    "apartado", fontName="Helvetica-Bold", fontSize=13, leading=18, spaceBefore=10, spaceAfter=6
)


def leer_paginas(ruta: Path) -> tuple[str, list[str]]:
    """Título y páginas de un documento; '---' marca el cambio de página."""
    texto = ruta.read_text(encoding="utf-8").strip()
    titulo = texto.splitlines()[0].removeprefix("# ").strip()
    return titulo, texto.split("\n---\n")


def generar_documentos(destino: Path) -> int:
    destino.mkdir(parents=True, exist_ok=True)
    rutas = sorted(ORIGEN.glob("*.md"))
    for ruta in rutas:
        titulo, paginas = leer_paginas(ruta)
        contenido = []
        for i, pagina in enumerate(paginas):
            if i:
                contenido.append(PageBreak())
            for linea in filter(None, map(str.strip, pagina.splitlines())):
                if linea.startswith("## "):
                    contenido.append(Paragraph(linea[3:], APARTADO))
                elif linea.startswith("# "):
                    contenido.append(Paragraph(linea[2:], TITULO))
                elif linea.startswith("- "):
                    contenido.append(Paragraph(f"• {linea[2:]}", LISTA))
                else:
                    contenido.append(Paragraph(linea, CUERPO))
            contenido.append(Spacer(1, 0.2 * cm))

        def pie(lienzo, doc, titulo=titulo):
            lienzo.setFont("Helvetica", 8)
            lienzo.drawString(2.5 * cm, 1.5 * cm, f"Ferretería Ter, S.L. · {titulo}")
            lienzo.drawRightString(A4[0] - 2.5 * cm, 1.5 * cm, f"Página {doc.page}")

        doc = SimpleDocTemplate(
            str(destino / f"{ruta.stem}.pdf"), pagesize=A4, title=titulo, author="Ferretería Ter",
            leftMargin=2.5 * cm, rightMargin=2.5 * cm, topMargin=2.5 * cm, bottomMargin=2.5 * cm,
            invariant=1,
        )  # fmt: skip
        doc.build(contenido, onFirstPage=pie, onLaterPages=pie)
        if doc.page != len(paginas):
            raise RuntimeError(f"{ruta.name}: se esperaban {len(paginas)} páginas, hay {doc.page}")
    return len(rutas)
