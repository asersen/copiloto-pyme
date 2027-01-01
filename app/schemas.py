"""Modelos Pydantic compartidos por las herramientas, el agente y la API."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, Field, PlainSerializer, WithJsonSchema

from app.fechas import convertir_fecha

# Decimal en Python (para que las sumas sean exactas) y un simple número en JSON.
Importe = Annotated[
    Decimal, WithJsonSchema({"type": "number"}), PlainSerializer(float, when_used="json")
]

# El LLM copia la fecha como texto y la convierte Python.
Fecha = Annotated[date, BeforeValidator(convertir_fecha), WithJsonSchema({"type": "string"})]


# --- Funcionalidad 1: SQL -------------------------------------------------------------


class ConsultaSQL(BaseModel):
    """Lo que devuelve el LLM al traducir una pregunta."""

    sql: str = Field(description="Una única sentencia SELECT, o vacío si no se puede responder")
    explicacion: str = Field(description="Qué calcula la consulta, o por qué no se puede responder")


class ResultadoSQL(BaseModel):
    ok: bool
    sql: str = ""
    explicacion: str = ""
    columnas: list[str] = []
    filas: list[list[Any]] = []
    error: str | None = None
    intentos: int = 0


# --- Funcionalidad 2: facturas --------------------------------------------------------


class LineaFactura(BaseModel):
    descripcion: str
    cantidad: Importe
    precio_unitario: Importe
    importe: Importe = Field(description="Importe de la línea sin IVA")


class TramoIVA(BaseModel):
    """Una factura puede mezclar productos al 21%, al 10% y al 4%."""

    tipo: Importe = Field(description="Porcentaje de IVA: 21, 10, 4 o 0")
    base: Importe
    cuota: Importe


class Factura(BaseModel):
    proveedor_nombre: str = Field(description="Quien emite la factura, no el cliente")
    proveedor_nif: str = Field(description="NIF o CIF de quien emite la factura")
    numero_factura: str
    fecha_emision: Fecha = Field(description="Copiada tal como aparece, sin cambiar el formato")
    fecha_vencimiento: Annotated[Fecha | None, BeforeValidator(convertir_fecha)] = Field(
        description="Copiada tal como aparece; null si la factura no la indica"
    )
    lineas: list[LineaFactura]
    desglose_iva: list[TramoIVA] = Field(description="Un elemento por cada tipo de IVA")
    base_imponible: Importe = Field(description="Suma de todas las bases")
    cuota_iva: Importe = Field(description="Suma de todas las cuotas de IVA")
    total: Importe


class Comprobacion(BaseModel):
    nombre: str
    ok: bool
    detalle: str


class ResultadoFactura(BaseModel):
    estado: Literal["ok", "revisar"]
    factura: Factura | None = None
    comprobaciones: list[Comprobacion] = []
    errores: list[str] = []
    intentos: int = 0


# --- Funcionalidad 3: RAG -------------------------------------------------------------


class Cita(BaseModel):
    documento: str = Field(description="Nombre del documento, tal como aparece en el fragmento")
    pagina: int
    fragmento: str = Field(description="Frase copiada literalmente que respalda la respuesta")

    def __str__(self) -> str:
        return f"[{self.documento}, pág. {self.pagina}]"


class RespuestaConCitas(BaseModel):
    """Lo que devuelve el LLM al responder con los fragmentos."""

    respuesta: str
    citas: list[Cita]


class Fragmento(BaseModel):
    id: int
    documento: str
    pagina: int
    texto: str
    puntuacion: float


class ResultadoRAG(BaseModel):
    encontrado: bool
    respuesta: str
    citas: list[Cita] = []
    fragmentos: list[Fragmento] = []


# --- Agente y API ---------------------------------------------------------------------


class Paso(BaseModel):
    """Registro de cada paso del agente."""

    nodo: str
    herramienta: str | None = None
    segundos: float
    tokens_entrada: int = 0
    tokens_salida: int = 0
    resultado: dict[str, Any] | None = None


class PeticionChat(BaseModel):
    pregunta: str = Field(min_length=1, max_length=2000)
    thread_id: str | None = Field(default=None, max_length=100)
    modelo: str | None = Field(default=None, description="Uno de GET /modelos")


class RespuestaChat(BaseModel):
    respuesta: str
    thread_id: str
    modelo: str
    herramientas: list[str]
    consultas_sql: list[ResultadoSQL]
    citas: list[Cita]
    facturas: list[ResultadoFactura]
    pasos: list[Paso]
    tokens_entrada: int
    tokens_salida: int
    coste_usd: float
