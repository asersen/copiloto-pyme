import pytest

from app.tools.sql_validator import SQLNoPermitido, validar_sql


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT nombre FROM clientes",
        "select c.nombre, sum(f.total) from public.facturas f join clientes c on c.id = f.cliente_id group by 1",
        "WITH x AS (SELECT * FROM facturas), y AS (SELECT * FROM x) SELECT COUNT(*) FROM y",
        "WITH x AS (SELECT 1 AS a) SELECT a FROM (SELECT * FROM x) t WHERE a IN (SELECT a FROM x)",
        "WITH RECURSIVE n AS (SELECT 1 AS i UNION ALL SELECT i + 1 FROM n WHERE i < 5) SELECT * FROM n",
        "SELECT id FROM clientes UNION SELECT id FROM productos",
        "SELECT m, COUNT(f.id) FROM generate_series(1, 12) m LEFT JOIN facturas f ON true GROUP BY m",
        "SELECT AGE(fecha_vencimiento, fecha_emision) FROM facturas",
        "SELECT 'DROP TABLE clientes' AS texto FROM clientes",
    ],
)
def test_acepta_consultas_de_lectura(sql):
    assert validar_sql(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE clientes",
        "DELETE FROM clientes",
        "UPDATE facturas SET estado = 'pagada'",
        "INSERT INTO clientes VALUES (1)",
        "TRUNCATE facturas",
        "ALTER TABLE clientes ADD COLUMN x int",
        "CREATE TABLE x AS SELECT * FROM clientes",
        "CREATE USER admin SUPERUSER",
        "GRANT ALL ON clientes TO copiloto_ro",
        "COPY clientes TO '/tmp/x'",
        "SET default_transaction_read_only = off",
        "SELECT 1; DROP TABLE clientes",
        "SELECT 1; SELECT 2",
        "/* hola */ dRoP /**/ TABLE clientes",
        "WITH x AS (DELETE FROM clientes RETURNING *) SELECT * FROM x",
        "SELECT * INTO copia FROM clientes",
        "SELECT * FROM clientes FOR UPDATE",
        "EXPLAIN ANALYZE DELETE FROM clientes",
        "DO $$ BEGIN DELETE FROM clientes; END $$",
        "VACUUM",
    ],
)
def test_rechaza_escritura_sin_reintento(sql):
    with pytest.raises(SQLNoPermitido) as e:
        validar_sql(sql)
    assert not e.value.corregible


@pytest.mark.parametrize(
    "sql",
    [
        "",
        "SELECT FROM WHERE",
        "SELECT * FROM pg_shadow",
        "SELECT * FROM pg_catalog.pg_user",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM otro.clientes",
        "SELECT * FROM documentos_chunks",
        "SELECT * FROM checkpoints",
        "SELECT (SELECT passwd FROM pg_shadow LIMIT 1) FROM clientes",
        "SELECT pg_sleep(100)",
        "SELECT set_config('statement_timeout', '0', false)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT * FROM dblink('host=x', 'SELECT 1') AS t(a int)",
        "SELECT query_to_xml('DELETE FROM clientes', true, true, '')",
        # Un WITH no puede servir para disfrazar una tabla del sistema.
        "WITH pg_shadow AS (SELECT * FROM pg_shadow) SELECT * FROM pg_shadow",
        "SELECT * FROM pg_shadow WHERE EXISTS (WITH pg_shadow AS (SELECT 1) SELECT * FROM pg_shadow)",
    ],
)
def test_rechaza_lo_demas(sql):
    with pytest.raises(SQLNoPermitido):
        validar_sql(sql)


@pytest.mark.parametrize(
    ("sql", "final"),
    [
        ("SELECT id FROM clientes", "LIMIT 200"),
        ("SELECT id FROM clientes LIMIT 5", "LIMIT 5"),
        ("SELECT id FROM clientes LIMIT 5000", "LIMIT 200"),
        ("SELECT id FROM clientes LIMIT ALL", "LIMIT 200"),
        ("SELECT id FROM clientes LIMIT 100 * 100", "LIMIT 200"),
        ("SELECT id FROM clientes FETCH FIRST 9999 ROWS ONLY", "LIMIT 200"),
        ("SELECT id FROM clientes UNION SELECT id FROM productos", "LIMIT 200"),
    ],
)
def test_limite_de_filas(sql, final):
    assert validar_sql(sql).endswith(final)
