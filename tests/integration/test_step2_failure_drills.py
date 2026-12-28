"""Step 2 Toxiproxy dependency failure and kill drills.

Covers:
- Valkey broker outage via Toxiproxy while a Celery worker is attached; queued
  work survives and is processed after reconnect.
- PostgreSQL outage via Toxiproxy; FastAPI readiness degrades to 503 and
  recovers without restarting the API.
- API process SIGKILL and restart against the same PostgreSQL database.
- Celery worker SIGKILL and replacement worker draining queued work.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from celery import Celery
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer

from backend.api.app import create_app
from rag.config import Settings

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.integration


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_status(url: str, expected: int, timeout: float = 45.0) -> httpx.Response:
    deadline = time.monotonic() + timeout
    last: str = "no response"
    while time.monotonic() < deadline:
        try:
            response = httpx.get(url, timeout=2.0)
            if response.status_code == expected:
                return response
            last = f"status={response.status_code}"
        except Exception as exc:  # noqa: BLE001 - diagnostic polling
            last = f"{type(exc).__name__}: {exc}"
        time.sleep(0.5)
    raise AssertionError(f"timed out waiting for {url} -> {expected} ({last})")


def _wait_marker(marker: Path, timeout: float = 45.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if marker.exists():
            return
        time.sleep(0.5)
    raise AssertionError(f"marker not written: {marker}")


@pytest.fixture(scope="module")
def toxiproxy_url() -> str:
    binary = shutil.which("toxiproxy-server")
    if binary is None:
        pytest.skip("toxiproxy-server not installed")
    port = _free_port()
    proc = subprocess.Popen(
        [binary, "-host", "127.0.0.1", "-port", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        _wait_status(f"{base}/version", 200, timeout=15)
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def _create_proxy(toxiproxy_url: str, name: str, upstream_host: str, upstream_port: int) -> int:
    listen_port = _free_port()
    response = httpx.post(
        f"{toxiproxy_url}/proxies",
        json={
            "name": name,
            "listen": f"127.0.0.1:{listen_port}",
            "upstream": f"{upstream_host}:{upstream_port}",
            "enabled": True,
        },
        timeout=5.0,
    )
    response.raise_for_status()
    return listen_port


def _set_proxy_enabled(toxiproxy_url: str, name: str, enabled: bool) -> None:
    response = httpx.post(
        f"{toxiproxy_url}/proxies/{name}",
        json={"enabled": enabled},
        timeout=5.0,
    )
    response.raise_for_status()


@pytest.fixture(scope="module")
def postgres_url() -> str:
    with PostgresContainer("pgvector/pgvector:pg17", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        config = Config(str(ROOT / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", url)
        config.set_main_option("script_location", str(ROOT / "backend" / "db" / "migrations"))
        command.upgrade(config, "head")
        yield url


@pytest.fixture(scope="module")
def valkey_endpoint():
    with RedisContainer("valkey/valkey:8-alpine") as valkey:
        yield valkey.get_container_host_ip(), int(valkey.get_exposed_port(6379))


def _start_worker(broker_url: str, log_path: Path) -> subprocess.Popen[bytes]:
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "RAG_VALKEY_URL": broker_url,
        "RAG_INGESTION_EAGER": "false",
    }
    log = log_path.open("wb")
    return subprocess.Popen(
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
        cwd=ROOT,
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )


def _stop_process(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def test_toxiproxy_valkey_outage_worker_reconnects_and_processes_queued_work(
    toxiproxy_url: str, valkey_endpoint, tmp_path: Path
) -> None:
    host, port = valkey_endpoint
    proxy_port = _create_proxy(toxiproxy_url, "drill-valkey", host, port)
    proxy_broker = f"redis://127.0.0.1:{proxy_port}/0"
    direct_broker = f"redis://{host}:{port}/0"
    worker = _start_worker(proxy_broker, tmp_path / "worker_valkey.log")
    try:
        producer = Celery("drill-valkey-producer", broker=direct_broker)
        first = tmp_path / "first.txt"
        producer.send_task("rag.health.ping", kwargs={"marker_path": str(first)}, queue="ingestion")
        _wait_marker(first)

        _set_proxy_enabled(toxiproxy_url, "drill-valkey", False)
        time.sleep(1.0)
        second = tmp_path / "queued_during_outage.txt"
        producer.send_task(
            "rag.health.ping", kwargs={"marker_path": str(second)}, queue="ingestion"
        )
        time.sleep(2.5)
        assert not second.exists(), "worker processed work while broker proxy was disabled"
        _set_proxy_enabled(toxiproxy_url, "drill-valkey", True)
        _wait_marker(second)
        assert worker.poll() is None
    finally:
        _stop_process(worker)


def test_toxiproxy_postgres_outage_readiness_degrades_and_recovers(
    toxiproxy_url: str, postgres_url: str, tmp_path: Path
) -> None:
    parsed = make_url(postgres_url)
    assert parsed.host is not None and parsed.port is not None
    proxy_port = _create_proxy(toxiproxy_url, "drill-postgres", parsed.host, parsed.port)
    proxied_url = parsed.set(host="127.0.0.1", port=proxy_port).render_as_string(
        hide_password=False
    )
    engine = create_engine(proxied_url)
    settings = Settings(
        database_url=proxied_url,
        max_request_body_bytes=1_000_000,
        rate_limit_per_minute=None,
        object_store_path=tmp_path / "objects",
    )
    app = create_app(settings, engine=engine)
    client = TestClient(app, base_url="https://testserver", raise_server_exceptions=False)
    try:
        ready = client.get("/ready")
        assert ready.status_code == 200, ready.text
        _set_proxy_enabled(toxiproxy_url, "drill-postgres", False)
        degraded = client.get("/ready")
        assert degraded.status_code == 503, degraded.text
        assert degraded.json()["error"]["code"] == "dependency_degraded"
        _set_proxy_enabled(toxiproxy_url, "drill-postgres", True)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and client.get("/ready").status_code != 200:
            time.sleep(0.25)
        recovered = client.get("/ready")
        assert recovered.status_code == 200, recovered.text
        assert recovered.json() == {"status": "ready"}
    finally:
        engine.dispose()


def test_api_process_sigkill_and_restart_keeps_database_ready(
    postgres_url: str, tmp_path: Path
) -> None:
    port = _free_port()
    runner = tmp_path / "drill_api.py"
    runner.write_text(
        "\n".join(
            [
                "import os",
                "import pathlib",
                "import uvicorn",
                "from backend.api.app import create_app",
                "from rag.config import Settings",
                "settings = Settings(",
                "    database_url=os.environ['DRILL_DATABASE_URL'],",
                "    max_request_body_bytes=1_000_000,",
                "    rate_limit_per_minute=None,",
                "    object_store_path=pathlib.Path(os.environ['DRILL_OBJECT_STORE']),",
                ")",
                "app = create_app(settings)",
                "uvicorn.run(app, host='127.0.0.1', port=int(os.environ['DRILL_API_PORT']), "
                "log_level='warning')",
            ]
        )
        + "\n"
    )
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "DRILL_DATABASE_URL": postgres_url,
        "DRILL_API_PORT": str(port),
        "DRILL_OBJECT_STORE": str(tmp_path / "objects"),
    }
    log = (tmp_path / "api_drill.log").open("wb")
    api = subprocess.Popen(
        [sys.executable, str(runner)],
        cwd=ROOT,
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    try:
        _wait_status(f"http://127.0.0.1:{port}/ready", 200)
        api.kill()
        api.wait(timeout=10)
        assert api.returncode == -9
        with pytest.raises(httpx.HTTPError):
            httpx.get(f"http://127.0.0.1:{port}/ready", timeout=1.0)
        replacement = subprocess.Popen(
            [sys.executable, str(runner)],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            recovered = _wait_status(f"http://127.0.0.1:{port}/ready", 200, timeout=30)
            assert recovered.json() == {"status": "ready"}
            assert replacement.poll() is None
        finally:
            _stop_process(replacement)
    finally:
        _stop_process(api)


def test_worker_sigkill_and_replacement_drains_queued_work(valkey_endpoint, tmp_path: Path) -> None:
    host, port = valkey_endpoint
    broker_url = f"redis://{host}:{port}/0"
    producer = Celery("drill-kill-producer", broker=broker_url)
    worker = _start_worker(broker_url, tmp_path / "worker_kill_1.log")
    replacement: subprocess.Popen[bytes] | None = None
    try:
        first = tmp_path / "before_kill.txt"
        producer.send_task("rag.health.ping", kwargs={"marker_path": str(first)}, queue="ingestion")
        _wait_marker(first)

        worker.kill()
        worker.wait(timeout=10)
        assert worker.returncode == -9

        second = tmp_path / "queued_while_dead.txt"
        producer.send_task(
            "rag.health.ping", kwargs={"marker_path": str(second)}, queue="ingestion"
        )
        time.sleep(1.5)
        assert not second.exists(), "marker written with no live worker"

        replacement = _start_worker(broker_url, tmp_path / "worker_kill_2.log")
        _wait_marker(second)
        assert replacement.poll() is None
    finally:
        _stop_process(worker)
        if replacement is not None:
            _stop_process(replacement)
