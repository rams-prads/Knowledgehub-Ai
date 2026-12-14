# KnowledgeHub AI in one container: the React UI is built, then served by
# the FastAPI backend from the same address (no CORS, one port).
#
#   docker compose up --build            (with a local Postgres, see docker-compose.yml)
#   docker build -t knowledgehub .        (on its own, with DATABASE_URL pointing elsewhere)
#
# Everything here is free: CPU-only torch, open models, Postgres + pgvector.

# ---------------------------------------------------------------- frontend
FROM node:22-slim AS frontend

WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ----------------------------------------------------------------- backend
FROM python:3.12-slim

# Tesseract reads scanned pages (OCR). Drop it to save ~30 MB if your
# documents all have real text.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/app/models \
    PORT=8000 \
    UPLOAD_DIR=/app/data/uploads \
    STORE_FILES_IN_DB=True

WORKDIR /app/backend

# CPU-only torch first (about 200 MB instead of 2 to 3 GB for the CUDA build).
RUN pip install torch==2.13.0 --index-url https://download.pytorch.org/whl/cpu
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt

# Bake the embedding and reranker models into the image, so a restart on a
# free host does not download them again. Build with
# --build-arg PRELOAD_MODELS=0 to skip (they then download on first start).
ARG PRELOAD_MODELS=1
ARG EMBEDDING_MODEL_NAME=BAAI/bge-small-en-v1.5
ARG RERANKER_MODEL=BAAI/bge-reranker-base
RUN if [ "$PRELOAD_MODELS" = "1" ]; then \
      python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; \
SentenceTransformer('${EMBEDDING_MODEL_NAME}'); CrossEncoder('${RERANKER_MODEL}')"; \
    fi

COPY backend/ ./
COPY --from=frontend /app/frontend/dist /app/frontend/dist
COPY docker/start.sh /app/start.sh

# Run as a normal user (Hugging Face Spaces requires uid 1000).
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /app/data/uploads /app/models \
    && chown -R app /app/data /app/models \
    && chmod +x /app/start.sh
USER app

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/api/health', timeout=4)"

CMD ["/app/start.sh"]
