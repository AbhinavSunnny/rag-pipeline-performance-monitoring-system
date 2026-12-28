"""Step 2 staging Caddy TLS ingress smoke test."""

from __future__ import annotations

import shutil
import socket
import ssl
import subprocess
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CADDY_IMAGE = (
    "caddy:2-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0"
)
PYTHON_IMAGE = (
    "python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76"
)
pytestmark = pytest.mark.integration


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_caddy_staging_config_terminates_tls_and_applies_security_headers() -> None:
    if shutil.which("docker") is None:
        pytest.skip("docker not available")
    image_check = subprocess.run(
        ["docker", "image", "inspect", CADDY_IMAGE], capture_output=True, text=True
    )
    if image_check.returncode != 0:
        pytest.skip("pinned caddy image not available locally")
    validate = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-v",
            f"{ROOT / 'deployment' / 'staging' / 'Caddyfile'}:/etc/caddy/Caddyfile:ro",
            "-e",
            "RAG_STAGING_HOSTNAME=localhost",
            CADDY_IMAGE,
            "caddy",
            "validate",
            "--config",
            "/etc/caddy/Caddyfile",
            "--adapter",
            "caddyfile",
        ],
        capture_output=True,
        text=True,
    )
    assert validate.returncode == 0, validate.stdout + validate.stderr

    port = _free_port()
    suffix = uuid.uuid4().hex[:8]
    network = f"rag-step2-tls-{suffix}"
    api_name = f"rag-step2-api-{suffix}"
    name = f"rag-step2-caddy-{suffix}"
    api_script = (
        "from http.server import BaseHTTPRequestHandler, HTTPServer\n"
        "class H(BaseHTTPRequestHandler):\n"
        "    def do_GET(self):\n"
        '        body = b\'{"status":"ok"}\'\n'
        "        self.send_response(200)\n"
        "        self.send_header('Content-Type', 'application/json')\n"
        "        self.send_header('Content-Length', str(len(body)))\n"
        "        self.end_headers()\n"
        "        self.wfile.write(body)\n"
        "    def log_message(self, *args):\n"
        "        pass\n"
        "HTTPServer(('0.0.0.0', 8000), H).serve_forever()\n"
    )
    network_created = subprocess.run(
        ["docker", "network", "create", network], capture_output=True, text=True
    )
    assert network_created.returncode == 0, network_created.stderr
    api_started = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-d",
            "--name",
            api_name,
            "--network",
            network,
            "--network-alias",
            "api",
            PYTHON_IMAGE,
            "python",
            "-c",
            api_script,
        ],
        capture_output=True,
        text=True,
    )
    assert api_started.returncode == 0, api_started.stderr
    started = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-d",
            "--name",
            name,
            "--network",
            network,
            "-p",
            f"127.0.0.1:{port}:8443",
            "-v",
            f"{ROOT / 'deployment' / 'staging' / 'Caddyfile'}:/etc/caddy/Caddyfile:ro",
            "-e",
            "RAG_STAGING_HOSTNAME=localhost",
            CADDY_IMAGE,
        ],
        capture_output=True,
        text=True,
    )
    assert started.returncode == 0, started.stderr
    try:
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        deadline = time.monotonic() + 20
        response_data = b""
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=2) as raw:
                    with context.wrap_socket(raw, server_hostname="localhost") as tls:
                        certificate = tls.getpeercert(binary_form=True)
                        assert certificate
                        tls.sendall(
                            b"GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
                        )
                        chunks: list[bytes] = []
                        while True:
                            chunk = tls.recv(4096)
                            if not chunk:
                                break
                            chunks.append(chunk)
                        response_data = b"".join(chunks)
                head = response_data.split(b"\r\n\r\n", 1)[0].decode("iso-8859-1")
                if head.split("\r\n")[0].split()[1] == "200":
                    break
                response_data = b""
            except Exception as exc:  # noqa: BLE001 - wait for Caddy TLS listener
                last_error = exc
                time.sleep(0.5)
        if not response_data:
            pytest.fail(f"Caddy TLS listener did not respond: {last_error}")
        head = response_data.split(b"\r\n\r\n", 1)[0].decode("iso-8859-1")
        lines = head.split("\r\n")
        status = int(lines[0].split()[1])
        assert status == 200
        headers = {
            key.lower(): value.strip()
            for line in lines[1:]
            if ":" in line
            for key, value in [line.split(":", 1)]
        }
        assert "strict-transport-security" in headers
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["x-frame-options"] == "DENY"
    finally:
        subprocess.run(["docker", "rm", "-f", name, api_name], capture_output=True, text=True)
        subprocess.run(["docker", "network", "rm", network], capture_output=True, text=True)
