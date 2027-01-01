"""Genera todos los datos ficticios del proyecto.

python -m data.seed.generate --pdf            # facturas y documentos en PDF
python -m data.seed.generate --db             # vacía y vuelve a cargar las tablas de negocio
python -m data.seed.generate --db --si-vacia  # carga solo si no hay datos
"""

import argparse

from app.config import DIR_DIFICILES, DIR_DOCUMENTOS, DIR_FACTURAS
from app.db import conectar
from data.seed.documentos_pdf import generar_documentos
from data.seed.facturas_dificiles import generar_dificiles
from data.seed.facturas_pdf import generar_facturas
from data.seed.negocio import generar_negocio


def cargar_base_datos(solo_si_vacia: bool = False) -> None:
    with conectar() as con, con.cursor() as cur:
        if solo_si_vacia and cur.execute("SELECT EXISTS (SELECT FROM clientes)").fetchone()[0]:
            print("La base de datos ya tiene datos: no se toca.")
            return
        tablas = generar_negocio()
        cur.execute(f"TRUNCATE {', '.join(tablas)}")
        for tabla, filas in tablas.items():
            with cur.copy(f"COPY {tabla} FROM STDIN") as copia:
                for fila in filas:
                    copia.write_row(fila)
            print(f"{tabla}: {len(filas)} filas")
        cur.execute("ANALYZE")


def main() -> None:
    parser = argparse.ArgumentParser(description="Genera los datos ficticios")
    parser.add_argument("--pdf", action="store_true", help="genera facturas y documentos en PDF")
    parser.add_argument("--db", action="store_true", help="carga las tablas de PostgreSQL")
    parser.add_argument(
        "--si-vacia", action="store_true", help="con --db, no toca datos existentes"
    )
    args = parser.parse_args()
    if not (args.pdf or args.db):
        parser.error("indica --pdf, --db o ambos")
    if args.pdf:
        print(f"{generar_facturas(DIR_FACTURAS)} facturas en {DIR_FACTURAS}")
        print(f"{generar_dificiles(DIR_DIFICILES)} facturas difíciles en {DIR_DIFICILES}")
        print(f"{generar_documentos(DIR_DOCUMENTOS)} documentos en {DIR_DOCUMENTOS}")
    if args.db:
        cargar_base_datos(args.si_vacia)


if __name__ == "__main__":
    main()
