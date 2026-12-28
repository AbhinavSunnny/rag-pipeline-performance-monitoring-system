# syntax=docker/dockerfile:1
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY requirements.lock pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.lock

COPY rag ./rag
COPY backend ./backend
COPY mlops ./mlops
COPY evaluation ./evaluation
COPY scripts ./scripts
COPY deployment/docker ./deployment/docker

RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app \
    && mkdir -p /app/data/objects /app/data/source_fixtures \
    && chown -R 10001:10001 /app

USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["python", "/app/deployment/docker/container_entrypoint.py"]
CMD ["python", "/app/deployment/docker/api_entrypoint.py"]
