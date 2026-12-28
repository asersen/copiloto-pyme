FROM python:3.12-slim AS base
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
COPY pyproject.toml README.md ./

# --- Demo ---
FROM base AS ui
RUN pip install "streamlit>=1.40,<2" "httpx>=0.27,<1" "pandas>=2.2"
COPY ui ui
RUN useradd --create-home copiloto
USER copiloto
EXPOSE 8501
CMD ["streamlit", "run", "ui/streamlit_app.py", "--server.address=0.0.0.0", "--server.headless=true", "--browser.gatherUsageStats=false"]

# --- API ---
FROM base AS api
# PyTorch sin CUDA: la imagen ocupa varios GB menos.
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu
RUN pip install ".[embeddings]"
COPY app app
COPY data data
COPY evals evals
COPY docker/inicio.sh /usr/local/bin/inicio.sh
RUN useradd --create-home copiloto \
    && mkdir -p /modelos evals/resultados \
    && chown copiloto /modelos evals/resultados \
    && chmod 755 /usr/local/bin/inicio.sh
USER copiloto
ENV HF_HOME=/modelos
EXPOSE 8000
CMD ["inicio.sh"]
