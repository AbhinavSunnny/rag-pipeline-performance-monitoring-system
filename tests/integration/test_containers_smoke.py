import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from celery import Celery
from sqlalchemy import create_engine, text
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer


@pytest.mark.integration
def test_postgres_pgvector_container() -> None:
    with PostgresContainer("pgvector/pgvector:pg17", driver="psycopg") as postgres:
        engine = create_engine(postgres.get_connection_url())
        with engine.connect() as connection:
            assert connection.execute(text("SELECT 1")).scalar_one() == 1
            vector_available = connection.execute(
                text("SELECT count(*) FROM pg_available_extensions WHERE name = 'vector'")
            ).scalar_one()
            assert vector_available == 1
        engine.dispose()


@pytest.mark.integration
def test_valkey_container() -> None:
    with RedisContainer("valkey/valkey:8-alpine") as valkey:
        client = valkey.get_client()
        assert client.ping() is True


@pytest.mark.integration
def test_live_celery_worker_round_trip_over_valkey(tmp_path: Path) -> None:
    with RedisContainer("valkey/valkey:8-alpine") as valkey:
        host = valkey.get_container_host_ip()
        port = valkey.get_exposed_port(6379)
        broker_url = f"redis://{host}:{port}/0"
        marker = tmp_path / "pong.txt"
        env = {
            **os.environ,
            "RAG_VALKEY_URL": broker_url,
            "RAG_INGESTION_EAGER": "false",
        }
        worker = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "celery",
                "-A",
                "backend.services.celery_tasks:celery_app",
                "worker",
                "-Q",
                "ingestion",
                "--pool=solo",
                "--loglevel=WARNING",
            ],
            cwd=Path(__file__).resolve().parents[2],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            producer = Celery("step6-live-ping", broker=broker_url)
            deadline = time.monotonic() + 30
            sent = False
            while time.monotonic() < deadline and not marker.exists():
                if not sent:
                    producer.send_task(
                        "rag.health.ping", kwargs={"marker_path": str(marker)}, queue="ingestion"
                    )
                    sent = True
                time.sleep(1)
            assert marker.exists(), "Celery worker did not process ping over live Valkey"
            assert worker.poll() is None
        finally:
            worker.terminate()
            try:
                worker.wait(timeout=10)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait(timeout=5)
