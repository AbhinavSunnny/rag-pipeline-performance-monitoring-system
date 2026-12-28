# syntax=docker/dockerfile:1
# Streamlit is pinned to the locally approved version; it is not yet present in
# requirements.lock (recorded limitation in the Step 2 report).
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY requirements.lock pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.lock \
    && pip install --no-cache-dir streamlit==1.69.0

COPY frontend ./frontend
COPY rag ./rag
COPY deployment/docker ./deployment/docker

RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app \
    && chown -R 10001:10001 /app

USER 10001:10001
EXPOSE 8501
ENTRYPOINT ["python", "/app/deployment/docker/container_entrypoint.py"]
CMD ["streamlit", "run", "frontend/streamlit_app/app.py", \
     "--server.port=8501", "--server.address=0.0.0.0", \
     "--server.headless=true", "--browser.gatherUsageStats=false"]
