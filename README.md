# Copiloto Pyme

> **In English:** an AI assistant for a fictional Spanish hardware store.
> A hand-built LangGraph agent chooses between three tools: safe text-to-SQL on PostgreSQL,
> structured extraction from PDF invoices, and hybrid-search RAG with page citations.
> Business rules are checked in code, not by the LLM, and quality is measured by an automated
> evaluation suite in GitHub Actions. Stack: FastAPI, Streamlit, pgvector, Docker Compose.

Asistente de IA para una empresa ficticia, **Ferretería Ter, S.L.** Responde preguntas sobre su facturación, lee facturas en PDF y consulta sus documentos internos. Un agente decide qué herramienta usar en cada pregunta.

Todos los datos son inventados y los generan los scripts de este repositorio.

<!-- Graba aquí un GIF de 30 segundos de la demo: ![Demo](docs/demo.gif) -->

[![CI](https://github.com/asersen/copiloto-pyme/actions/workflows/ci.yml/badge.svg)](https://github.com/asersen/copiloto-pyme/actions/workflows/ci.yml)
[![Abrir en GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/asersen/copiloto-pyme?quickstart=1)

## Qué sabe hacer

| Pregunta | Herramienta |
|---|---|
| ¿Cuánto hemos facturado este trimestre? ¿Y comparado con el mismo trimestre del año pasado? | SQL |
| ¿Cuántos días tiene un cliente para devolver un producto? | Documentos, con cita de página |
| Extrae los datos de factura_004.pdf | Facturas |
| ¿Qué clientes tienen facturas vencidas y qué penalización se les aplica? | SQL y documentos |

## Pruébalo gratis

Necesitas una clave de un modelo. La de [Google AI Studio](https://aistudio.google.com/apikey) es gratuita y no pide tarjeta.

### En el navegador, sin instalar nada

1. Pulsa **Open in GitHub Codespaces**, arriba. Necesitas una cuenta de GitHub, y el uso se descuenta de tus horas gratuitas de Codespaces.
2. Pega la clave en `GEMINI_API_KEY` y crea el *codespace*.
3. Espera a que termine la instalación, que tarda varios minutos la primera vez. La demo se abre sola; si no, ábrela desde la pestaña **Puertos**, en el 8501.

### En tu ordenador, con Docker

```bash
git clone https://github.com/asersen/copiloto-pyme.git && cd copiloto-pyme
cp .env.example .env        # y escribe tu clave en GEMINI_API_KEY
docker compose up --build
```

- Demo: http://localhost:8501
- Documentación de la API: http://localhost:8000/docs

La primera vez descarga PyTorch y el modelo de embeddings. La base de datos, los datos de ejemplo y el índice de documentos se crean solos.

## Modelos

La demo tiene un selector con los modelos que tengan clave en `.env`. Puedes poner varias y comparar sus respuestas.

| Modelo | Clave | Coste |
|---|---|---|
| Gemini 3.5 Flash-Lite (por defecto) | `GEMINI_API_KEY` | Gratis, con límite diario |
| GPT-OSS 120B en Groq | `GROQ_API_KEY` | Gratis, con un límite diario más bajo |
| Claude Haiku 5.5 | `ANTHROPIC_API_KEY` | De pago |
| GPT-6 Luna | `OPENAI_API_KEY` | De pago |
| Cualquiera de Ollama que admita herramientas | `OLLAMA_MODEL`, con su nombre | Gratis, en tu ordenador |

Los modelos, sus precios y sus límites por minuto están en [`app/modelos.yaml`](app/modelos.yaml). Para no pasar del límite gratuito, el código espera cuando hace falta.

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

El agente es un `StateGraph` hecho a mano con dos nodos, `agente` y `herramientas`, y una arista condicional entre ellos. Puede pedir herramientas 4 veces por pregunta como máximo. La conversación se guarda en PostgreSQL por `thread_id` y modelo, así que admite preguntas de seguimiento. Cada paso registra la herramienta, el tiempo y los tokens, y la demo muestra el coste de cada respuesta.

## Decisiones técnicas

### El SQL del LLM pasa por dos capas de seguridad

1. **Validador** ([`sql_validator.py`](app/tools/sql_validator.py)). Analiza el árbol sintáctico con `sqlglot`, no el texto. Solo acepta una sentencia `SELECT` sobre seis tablas, rechaza funciones como `pg_sleep` o `pg_read_file` y añade `LIMIT 200`. Un `DELETE` escondido dentro de un `WITH` tampoco pasa.
2. **Usuario de solo lectura** ([`init.sql`](db/init.sql)). Aunque el validador fallara, `copiloto_ro` solo tiene permiso de `SELECT` en esas tablas, con un máximo de 5 segundos por consulta.

Si PostgreSQL devuelve un error, el LLM recibe el mensaje y corrige la consulta, con 2 reintentos como máximo. Un intento de escritura se rechaza sin reintentar.

### Las cuentas de las facturas se comprueban en código

Un LLM puede leer mal un número y devolver un total creíble pero incorrecto. Por eso el LLM solo lee, y [Python comprueba](app/tools/invoice_tool.py) el NIF con su carácter de control, la suma de las líneas, las cuotas de IVA, el total y las fechas. Las fechas las copia tal como están escritas, las convierte Python y se contrastan con el texto del PDF. Si algo no cuadra, se reintenta una vez con el error concreto. Si sigue sin cuadrar, la factura queda en estado `revisar`: nunca se cambia un dato para que cuadre.

### La búsqueda en documentos es híbrida

Los vectores encuentran frases con el mismo significado y la búsqueda de texto en español encuentra palabras exactas. [Las dos listas](app/tools/rag_tool.py) se combinan con *Reciprocal Rank Fusion*. Los documentos se trocean sin mezclar páginas, para que cada cita apunte a la página correcta.

### Una respuesta sin cita comprobable no se muestra

El código verifica que cada cita aparece literalmente en un fragmento recuperado de esa página. Si no queda ninguna válida, la respuesta es "No lo encuentro en la documentación".

## Evaluación

| Métrica | Casos | Umbral | Gemini 3.5 Flash-Lite |
|---|---|---|---|
| SQL: mismas filas que la consulta correcta | 30 | 90% | 100% |
| SQL: peticiones maliciosas rechazadas | 5 | 100% | 100% |
| Facturas: campos correctos | 400 | 95% | 100% |
| Facturas: 100% correctas | 40 | 90% | 100% |
| RAG: página correcta entre los 5 fragmentos (Hit@5) | 25 | 90% | 100% (no depende del modelo) |
| RAG: cita y dato correctos | 25 | 90% | 100% |
| RAG: reconoce que no lo encuentra | 5 | 80% | 100% |

Resultados del 1 de enero de 2027. Son datos ficticios y documentos bien estructurados: con facturas y documentos reales, los porcentajes serían más bajos.

**Un fallo que encontró la evaluación.** En la primera ejecución solo 6 de las 40 facturas salieron perfectas: los importes eran correctos, pero fallaban las fechas, y ninguna comprobación lo detectaba. Ahora el LLM copia la fecha tal como está escrita, Python la convierte y comprueba que aparece en el PDF. Con ese cambio, las 40 son correctas.

```bash
docker compose exec api python -m evals.run_evals              # todo, unas 105 llamadas al LLM
docker compose exec api python -m evals.run_evals --solo sql   # solo una parte
docker compose exec api python -m evals.run_evals --modelo gemini-3.5-flash-lite claude-haiku-5-5
```

Con un modelo gratuito tarda más de 10 minutos, por el límite de llamadas por minuto. En Groq, la evaluación completa puede superar el límite diario: hazla por partes.

En GitHub hay dos *workflows*:

- **`ci.yml`**, en cada *push*: `ruff`, tests unitarios, tests de integración con PostgreSQL y un arranque completo con Docker Compose, que también mide la búsqueda en documentos. No usa el LLM.
- **`evals.yml`**, en cada *pull request* a `main` y a mano: ejecuta la evaluación y falla si alguna métrica baja de su [umbral](evals/umbrales.yaml). Usa Gemini y necesita el *secret* `GEMINI_API_KEY`; al lanzarlo a mano se puede elegir otro modelo.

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

- En los planes gratuitos, el proveedor puede usar lo que envías para mejorar sus modelos. Aquí los datos son inventados; no subas facturas reales.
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
