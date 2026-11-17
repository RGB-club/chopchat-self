FROM python:3.12.12-slim

WORKDIR /app

COPY pyproject.toml ./
COPY LICENSE ./
COPY src ./src

RUN pip install --no-cache-dir .

RUN useradd --system --uid 1000 knowledge-base-sync \
    && mkdir -p /data \
    && chown knowledge-base-sync:knowledge-base-sync /data

USER knowledge-base-sync

ENV PYTHONUNBUFFERED=1 \
    STATE_DIR=/data \
    HEALTH_PORT=8080

HEALTHCHECK --interval=60s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen('http://localhost:%s/healthz' % os.environ.get('HEALTH_PORT','8080'))" || exit 1

ENTRYPOINT ["python", "-m", "knowledge_base_sync"]
