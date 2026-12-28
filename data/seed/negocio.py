"""Genera la actividad comercial ficticia de Ferretería Ter, S.L. (dos años)."""

import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from faker import Faker

from app.nif import control_cif

SEMILLA = 2026
INICIO = date(2025, 1, 1)
FIN = date(2026, 12, 28)  # coincide con FECHA_REFERENCIA en .env.example

N_CLIENTES, N_SIN_PEDIDOS, N_PEDIDOS, N_FACTURAS = 120, 8, 1500, 1400

CIUDADES = {
    "Girona": 30, "Salt": 14, "Figueres": 14, "Olot": 12, "Banyoles": 10, "Blanes": 8,
    "Barcelona": 12, "Lleida": 6, "Tarragona": 6, "Palafrugell": 8,
}  # fmt: skip
SECTORES = ["construcción", "instalaciones", "carpintería", "hostelería", "industria", "comercio"]

# Categoría -> (artículos, variantes, precio mínimo, precio máximo). 8 x 5 x 2 = 80 productos.
CATALOGO = {
    "herramienta manual": (
        ["Martillo de carpintero", "Llave inglesa", "Alicate universal", "Sierra de mano",
         "Juego de destornilladores"], ["estándar", "profesional"], 8, 45),
    "herramienta eléctrica": (
        ["Taladro percutor", "Amoladora angular", "Sierra de calar", "Lijadora orbital",
         "Atornillador de impacto"], ["con cable", "a batería"], 55, 240),
    "tornillería": (
        ["Tornillo para madera", "Tirafondo", "Tuerca hexagonal", "Arandela plana",
         "Taco de nailon"], ["caja de 100", "caja de 500"], 3, 28),
    "pintura": (
        ["Pintura plástica blanca", "Esmalte sintético", "Barniz al agua", "Imprimación",
         "Disolvente"], ["4 litros", "15 litros"], 9, 75),
    "electricidad": (
        ["Cable de cobre", "Regleta de enchufes", "Bombilla LED", "Interruptor doble",
         "Caja estanca"], ["básico", "alta gama"], 3, 60),
    "fontanería": (
        ["Grifo de cocina", "Tubo multicapa", "Válvula de escuadra", "Sifón extensible",
         "Llave de paso"], ["media pulgada", "tres cuartos"], 5, 85),
    "protección laboral": (
        ["Guantes anticorte", "Casco de obra", "Gafas de protección", "Calzado de seguridad",
         "Chaleco reflectante"], ["básico", "reforzado"], 4, 70),
    "jardinería": (
        ["Manguera", "Tijera de podar", "Rastrillo", "Pulverizador", "Carretilla"],
        ["doméstico", "profesional"], 9, 95),
}  # fmt: skip


def euros(valor) -> Decimal:
    return Decimal(valor).quantize(Decimal("0.01"), ROUND_HALF_UP)


def cif_ficticio(rng: random.Random, letra: str = "B") -> str:
    digitos = f"{rng.randint(1, 99):02d}{rng.randint(0, 99999):05d}"
    return f"{letra}{digitos}{control_cif(digitos)}"


def _dias_laborables() -> list[date]:
    dias = [INICIO + timedelta(days=i) for i in range((FIN - INICIO).days + 1)]
    return [d for d in dias if d.weekday() < 5]


def generar_negocio() -> dict[str, list[tuple]]:
    """Devuelve las filas de cada tabla, siempre las mismas para la misma semilla."""
    rng = random.Random(SEMILLA)
    fake = Faker("es_ES")
    fake.seed_instance(SEMILLA)

    clientes, nombres, nifs = [], set(), set()
    while len(clientes) < N_CLIENTES:
        nombre, nif = fake.company(), cif_ficticio(rng)
        if nombre in nombres or nif in nifs:
            continue
        nombres.add(nombre)
        nifs.add(nif)
        ciudad = rng.choices(list(CIUDADES), CIUDADES.values())[0]
        alta = INICIO - timedelta(days=rng.randint(30, 2500))
        clientes.append((len(clientes) + 1, nombre, nif, ciudad, rng.choice(SECTORES), alta))

    productos = []
    for categoria, (articulos, variantes, minimo, maximo) in CATALOGO.items():
        for articulo in articulos:
            precio = rng.uniform(minimo, maximo / 1.8)
            for i, variante in enumerate(variantes):
                productos.append(
                    (len(productos) + 1, f"{articulo} {variante}", categoria,
                     euros(precio * (1.8 if i else 1)))
                )  # fmt: skip

    # Los últimos clientes nunca han comprado nada; el resto compra con distinta frecuencia.
    activos = [c[0] for c in clientes[:-N_SIN_PEDIDOS]]
    peso_cliente = [rng.paretovariate(1.6) for _ in activos]
    plazo_cliente = {c: rng.choice([30, 30, 60]) for c in activos}
    retraso_cliente = {c: rng.choice([-5, 0, 0, 5, 15]) for c in activos}

    # Más ventas en primavera y otoño, y un 15% más en el segundo año.
    dias = _dias_laborables()
    estacion = [0.8, 0.9, 1.1, 1.2, 1.2, 1.1, 0.9, 0.5, 1.1, 1.2, 1.1, 0.8]
    peso_dia = [estacion[d.month - 1] * (1.15 if d.year == FIN.year else 1) for d in dias]
    fechas = sorted(rng.choices(dias, peso_dia, k=N_PEDIDOS))

    pedidos = []
    for i, fecha in enumerate(fechas, 1):
        antiguedad = (FIN - fecha).days
        if antiguedad <= 7:
            estado = "pendiente"
        elif antiguedad <= 14:
            estado = "enviado"
        else:
            estado = "entregado"
        pedidos.append((i, rng.choices(activos, peso_cliente)[0], fecha, estado))

    # Se facturan los pedidos ya enviados; unos pocos quedan sin facturar a propósito.
    facturables = [p for p in pedidos if p[3] != "pendiente"]
    facturados = sorted(rng.sample(facturables, N_FACTURAS))

    peso_producto = [rng.paretovariate(1.3) for _ in productos]
    facturas, lineas, cobros = [], [], []
    contador = {INICIO.year: 0, FIN.year: 0}
    for id_factura, (id_pedido, cliente, fecha, _) in enumerate(facturados, 1):
        emision = min(fecha + timedelta(days=rng.randint(0, 5)), FIN)
        base = Decimal(0)
        elegidos = dict.fromkeys(rng.choices(productos, peso_producto, k=rng.randint(2, 6)))
        for id_producto, _, _, precio in elegidos:
            cantidad = rng.randint(1, 20)
            importe = precio * cantidad
            base += importe
            lineas.append((len(lineas) + 1, id_factura, id_producto, cantidad, precio, importe))
        iva = euros(base * Decimal("0.21"))
        total = base + iva
        vencimiento = emision + timedelta(days=plazo_cliente[cliente])

        pagado = Decimal(0)
        impaga = rng.random() < 0.07
        if not impaga:
            pago = vencimiento + timedelta(days=retraso_cliente[cliente] + rng.randint(-6, 8))
            if rng.random() < 0.05:  # pago en dos plazos
                mitad = euros(total / 2)
                plazos = [(pago, mitad), (pago + timedelta(days=20), total - mitad)]
            else:
                plazos = [(pago, total)]
        elif rng.random() < 0.35:  # cobro parcial y el resto sin pagar
            plazos = [(vencimiento, euros(total * Decimal(rng.randint(20, 70)) / 100))]
        else:
            plazos = []
        for fecha_cobro, importe in plazos:
            if fecha_cobro <= FIN:
                cobros.append((len(cobros) + 1, id_factura, fecha_cobro, importe))
                pagado += importe

        estado = "vencida" if vencimiento < FIN else "pendiente"
        if pagado == total:
            estado = "pagada"
        contador[emision.year] += 1
        numero = f"F{emision.year}-{contador[emision.year]:04d}"
        facturas.append(
            (id_factura, numero, cliente, id_pedido, emision, vencimiento, base, iva, total, estado)
        )

    return {
        "clientes": clientes,
        "productos": productos,
        "pedidos": pedidos,
        "facturas": facturas,
        "lineas_factura": lineas,
        "cobros": cobros,
    }
