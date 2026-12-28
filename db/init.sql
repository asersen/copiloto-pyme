-- Se ejecuta una sola vez, al crear la base de datos.
-- Las contraseñas son de desarrollo: cámbialas si despliegas el proyecto.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE clientes (
    id          integer PRIMARY KEY,
    nombre      text NOT NULL,
    nif         text NOT NULL UNIQUE,
    ciudad      text NOT NULL,
    sector      text NOT NULL,
    fecha_alta  date NOT NULL
);

CREATE TABLE productos (
    id               integer PRIMARY KEY,
    nombre           text NOT NULL,
    categoria        text NOT NULL,
    precio_unitario  numeric(10, 2) NOT NULL CHECK (precio_unitario > 0)
);

CREATE TABLE pedidos (
    id          integer PRIMARY KEY,
    cliente_id  integer NOT NULL REFERENCES clientes (id),
    fecha       date NOT NULL,
    estado      text NOT NULL CHECK (estado IN ('pendiente', 'enviado', 'entregado'))
);

CREATE TABLE facturas (
    id                 integer PRIMARY KEY,
    numero             text NOT NULL UNIQUE,
    cliente_id         integer NOT NULL REFERENCES clientes (id),
    pedido_id          integer NOT NULL UNIQUE REFERENCES pedidos (id),
    fecha_emision      date NOT NULL,
    fecha_vencimiento  date NOT NULL,
    base_imponible     numeric(12, 2) NOT NULL,
    iva                numeric(12, 2) NOT NULL,
    total              numeric(12, 2) NOT NULL,
    estado             text NOT NULL CHECK (estado IN ('pagada', 'pendiente', 'vencida')),
    CHECK (total = base_imponible + iva),
    CHECK (fecha_vencimiento >= fecha_emision)
);

CREATE TABLE lineas_factura (
    id           integer PRIMARY KEY,
    factura_id   integer NOT NULL REFERENCES facturas (id),
    producto_id  integer NOT NULL REFERENCES productos (id),
    cantidad     integer NOT NULL CHECK (cantidad > 0),
    precio       numeric(10, 2) NOT NULL,
    importe      numeric(12, 2) NOT NULL
);

CREATE TABLE cobros (
    id          integer PRIMARY KEY,
    factura_id  integer NOT NULL REFERENCES facturas (id),
    fecha       date NOT NULL,
    importe     numeric(12, 2) NOT NULL CHECK (importe > 0)
);

CREATE INDEX ON pedidos (cliente_id);
CREATE INDEX ON facturas (cliente_id);
CREATE INDEX ON facturas (fecha_emision);
CREATE INDEX ON lineas_factura (factura_id);
CREATE INDEX ON lineas_factura (producto_id);
CREATE INDEX ON cobros (factura_id);

-- Fragmentos de los documentos internos (RAG).
CREATE TABLE documentos_chunks (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    documento  text NOT NULL,
    pagina     integer NOT NULL,
    texto      text NOT NULL,
    embedding  vector(384) NOT NULL,
    busqueda   tsvector GENERATED ALWAYS AS (to_tsvector('spanish', texto)) STORED
);

CREATE INDEX ON documentos_chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX ON documentos_chunks USING gin (busqueda);

-- Segunda capa de seguridad del text-to-SQL: aunque el validador fallara, este
-- usuario solo puede leer las seis tablas de negocio.
CREATE ROLE copiloto_ro LOGIN PASSWORD 'copiloto_ro'
    NOSUPERUSER NOCREATEDB NOCREATEROLE;
ALTER ROLE copiloto_ro SET default_transaction_read_only = on;
ALTER ROLE copiloto_ro SET statement_timeout = '5s';
GRANT USAGE ON SCHEMA public TO copiloto_ro;
GRANT SELECT ON clientes, productos, pedidos, facturas, lineas_factura, cobros TO copiloto_ro;
