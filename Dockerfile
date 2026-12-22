# ==============================================================================
# AskCorp — Multi-Stage Production Dockerfile
# Stage 1: Build virtual environment with compiled dependencies
# Stage 2: Minimal non-root runtime image with built-in healthcheck
# ==============================================================================

FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install -r requirements.txt

# ------------------------------------------------------------------------------
# Runtime Stage
# ------------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

RUN groupadd --system askcorp && useradd --system --gid askcorp --create-home askcorp

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY app ./app
COPY mcp_server ./mcp_server
COPY evals ./evals
COPY frontend ./frontend
COPY data/docs ./data/docs
COPY .env.example ./.env.example

RUN mkdir -p /app/data && chown -R askcorp:askcorp /app

USER askcorp

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
