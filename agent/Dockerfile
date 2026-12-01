FROM python:3.15.2-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e

WORKDIR /app

# Dependencies first, hash-locked (requirements.lock: runtime deps + the
# setuptools build backend), then the package itself with no resolution and no
# isolated build env — nothing is fetched that the lock does not name.
COPY requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock

COPY pyproject.toml ./
COPY LICENSE ./
COPY src ./src

RUN pip install --no-cache-dir --no-deps --no-build-isolation .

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
