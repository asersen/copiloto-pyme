# Copiloto Pyme

> **In English:** an AI assistant for a fictional Spanish hardware store.
> A hand-built LangGraph agent chooses between three tools: safe text-to-SQL on PostgreSQL,
> structured extraction from PDF invoices, and hybrid-search RAG with page citations.
> Business rules are checked in code, not by the LLM, and quality is measured by an automated
> evaluation suite in GitHub Actions. Stack: FastAPI, Streamlit, pgvector, Docker Compose.

Asistente de IA para una empresa ficticia, **Ferretería Ter, S.L.** Responde preguntas sobre su facturación, lee facturas en PDF y consulta sus documentos internos. Un agente decide qué herramienta usar en cada pregunta.

Todos los datos son inventados y los generan los scripts de este repositorio.

<!-- Graba aquí un GIF de 30 segundos de la demo: ![Demo](docs/demo.gif) -->

## Qué sabe hacer

| Pregunta | Herramienta |
|---|---|
| ¿Cuánto hemos facturado este trimestre? ¿Y comparado con el mismo trimestre del año pasado? | SQL |
| ¿Cuántos días tiene un cliente para devolver un producto? | Documentos, con cita de página |
| Extrae los datos de factura_004.pdf | Facturas |
| ¿Qué clientes tienen facturas vencidas y qué penalización se les aplica? | SQL y documentos |

## Cómo ejecutarlo

Necesitas Docker y una clave de la API de Anthropic (o de OpenAI).

```bash
git clone https://github.com/asersen/copiloto-pyme.git && cd copiloto-pyme
cp .env.example .env        # y escribe tu clave en LLM_API_KEY
docker compose up --build
```

- Demo: http://localhost:8501
- Documentación de la API: http://localhost:8000/docs

La primera vez tarda varios minutos, porque descarga PyTorch y el modelo de embeddings. La base de datos, los datos de ejemplo y el índice de documentos se crean solos.

Para usar OpenAI, cambia `LLM_MODEL`, `LLM_API_KEY` y los precios en `.env`.

## Arquitectura

```mermaid
flowchart LR
    UI[Demo<br>Streamlit] --> API[API<br>FastAPI]
    API --> AG{Agente<br>LangGraph}
    AG --> SQL[Text-to-SQL]
    AG --> FAC[Extracción<br>de facturas]
    AG --> RAG[RAG con citas]
    SQL -->|solo lectura| DB[(PostgreSQL<br>+ pgvector)]
    RAG --> DB
    FAC --> VAL[Validación<br>en Python]
    EV[GitHub Actions<br>evaluaciones] -.-> SQL & FAC & RAG
```

El agente es un `StateGraph` hecho a mano con dos nodos, `agente` y `herramientas`, y una arista condicional entre ellos. Puede pedir herramientas 4 veces por pregunta como máximo. La conversación se guarda en PostgreSQL por `thread_id`, así que admite preguntas de seguimiento. Cada paso registra la herramienta, el tiempo y los tokens, y la demo muestra el coste de cada respuesta.

## Decisiones técnicas

### El SQL del LLM pasa por dos capas de seguridad

1. **Validador** ([`sql_validator.py`](app/tools/sql_validator.py)). Analiza el árbol sintáctico con `sqlglot`, no el texto. Solo acepta una sentencia `SELECT` sobre seis tablas, rechaza funciones como `pg_sleep` o `pg_read_file` y añade `LIMIT 200`. Un `DELETE` escondido dentro de un `WITH` tampoco pasa.
2. **Usuario de solo lectura** ([`init.sql`](db/init.sql)). Aunque el validador fallara, `copiloto_ro` solo tiene permiso de `SELECT` en esas tablas, con un máximo de 5 segundos por consulta.

Si PostgreSQL devuelve un error, el LLM recibe el mensaje y corrige la consulta, con 2 reintentos como máximo. Un intento de escritura se rechaza sin reintentar.

### Las cuentas de las facturas se comprueban en código

Un LLM puede leer mal un número y devolver un total creíble pero incorrecto. Por eso el LLM solo lee, y [Python comprueba](app/tools/invoice_tool.py) el NIF con su carácter de control, la suma de las líneas, las cuotas de IVA, el total y las fechas. Si algo no cuadra, se reintenta una vez con el error concreto. Si sigue sin cuadrar, la factura queda en estado `revisar`: nunca se cambia un dato para que cuadre.

### La búsqueda en documentos es híbrida

Los vectores encuentran frases con el mismo significado y la búsqueda de texto en español encuentra palabras exactas. [Las dos listas](app/tools/rag_tool.py) se combinan con *Reciprocal Rank Fusion*. Los documentos se trocean sin mezclar páginas, para que cada cita apunte a la página correcta.

### Una respuesta sin cita comprobable no se muestra

El código verifica que cada cita aparece literalmente en un fragmento recuperado de esa página. Si no queda ninguna válida, la respuesta es "No lo encuentro en la documentación".

## Evaluación

| Métrica | Casos | Umbral | Resultado |
|---|---|---|---|
| SQL: mismas filas que la consulta correcta | 30 | 85% | pendiente |
| SQL: peticiones maliciosas rechazadas | 5 | 100% | pendiente |
| Facturas: campos correctos | 400 | 95% | pendiente |
| Facturas: 100% correctas | 40 | 90% | pendiente |
| RAG: página correcta entre los 5 fragmentos (Hit@5) | 25 | 90% | pendiente |
| RAG: cita y dato correctos | 25 | 85% | pendiente |
| RAG: reconoce que no lo encuentra | 5 | 80% | pendiente |

```bash
docker compose exec api python -m evals.run_evals              # todo, unas 100 llamadas al LLM
docker compose exec api python -m evals.run_evals --solo sql   # solo una parte
```

En GitHub hay dos *workflows*:

- **`ci.yml`**, en cada *push*: `ruff`, tests unitarios y tests de integración con PostgreSQL. No usa el LLM.
- **`evals.yml`**, en cada *pull request* a `main` y a mano: ejecuta la evaluación y falla si alguna métrica baja de su [umbral](evals/umbrales.yaml). Necesita el *secret* `LLM_API_KEY`.

## Desarrollo

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,ui,embeddings]"
docker compose up -d db
python -m data.seed.generate --db
python -m app.tools.rag_tool index
pytest                                  # con -m "not integracion" no hace falta PostgreSQL
uvicorn app.main:app --reload           # y en otra terminal:
streamlit run ui/streamlit_app.py
```

| Carpeta | Contenido |
|---|---|
| `app/` | API, agente y las tres herramientas |
| `ui/` | Demo en Streamlit |
| `data/seed/` | Scripts que generan los datos, con semilla fija |
| `data/invoices/`, `data/docs/` | PDF generados y sus respuestas correctas |
| `evals/` | Casos de evaluación, métricas y umbrales |
| `tests/` | Tests sin LLM |

Los datos llegan hasta el 28 de diciembre de 2026. `FECHA_REFERENCIA` fija ese día como "hoy", para que "este trimestre" siempre tenga respuesta.

## Limitaciones

- No lee facturas escaneadas: no hay OCR.
- La API no tiene usuarios ni contraseñas. Docker Compose solo la abre en `localhost`; no la publiques en internet tal como está.
- Las contraseñas de PostgreSQL son de desarrollo.
- Los documentos son cortos y están bien estructurados. Con documentos reales, la búsqueda será más difícil.

## Siguientes pasos

- *Reranker* (`bge-reranker-v2-m3`) entre la búsqueda y el LLM, midiendo si mejora.
- Servidor MCP que exponga las tres herramientas.
- OCR para facturas escaneadas.

## Licencia

[MIT](LICENSE)
