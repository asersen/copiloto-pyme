#!/bin/sh
# Prepara los datos la primera vez y arranca la API.
set -e
python -m data.seed.generate --db --si-vacia
python -m app.tools.rag_tool index --si-vacio
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
