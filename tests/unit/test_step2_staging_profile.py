"""Step 2 staging/integration Compose profile and TLS configuration checks."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

import yaml

ROOT = Path(__file__).resolve().parents[2]
STAGING = ROOT / "deployment" / "staging"


def test_staging_compose_profile_has_hardened_pinned_services_and_tls() -> None:
    payload = yaml.safe_load((ROOT / "deployment" / "compose.staging.yaml").read_text())
    services = payload["services"]
    assert {"migrate", "api", "worker", "frontend", "caddy"} <= set(services)
    for name in ("migrate", "api", "worker", "frontend", "caddy"):
        assert services[name]["profiles"] == ["staging"]
        assert services[name]["read_only"] is True
        assert "ALL" in services[name]["cap_drop"]
        assert "no-new-privileges:true" in services[name]["security_opt"]
        if "image" in services[name] and "build" not in services[name]:
            assert "@sha256:" in services[name]["image"]
        assert services[name]["mem_limit"]
        assert services[name]["cpus"] > 0
    for name in ("api", "worker", "migrate"):
        assert services[name]["secrets"] == [
            "rag_db_password",
            "rag_reauth_hmac",
            "rag_raw_content_key",
        ]
        assert (
            "/run/secrets/rag_db_password" == services[name]["environment"]["RAG_DB_PASSWORD_FILE"]
        )
    caddy = services["caddy"]
    assert "caddy:2-alpine@sha256:" in caddy["image"]
    assert all(port.startswith("127.0.0.1:") for port in caddy["ports"])
    assert "./staging/Caddyfile:/etc/caddy/Caddyfile:ro" in caddy["volumes"]
    assert set(payload["secrets"]) == {
        "rag_db_password",
        "rag_reauth_hmac",
        "rag_raw_content_key",
    }
    compose_text = (ROOT / "deployment" / "compose.staging.yaml").read_text()
    assert "rag_dev_local_only" not in compose_text
    assert "POSTGRES_PASSWORD:" not in compose_text
    assert "RAG_REAUTH_HMAC_SECRET:" not in compose_text


def test_caddy_tls_ingress_and_secret_templates_are_safe() -> None:
    caddy = (STAGING / "Caddyfile").read_text()
    assert "tls internal" in caddy
    assert "https_port 8443" in caddy
    assert "http_port 8080" in caddy
    assert "reverse_proxy api:8000" in caddy
    assert "reverse_proxy frontend:8501" in caddy
    assert "Strict-Transport-Security" in caddy
    assert "X-Content-Type-Options" in caddy
    assert "X-Frame-Options" in caddy
    assert "Referrer-Policy" in caddy
    env = (STAGING / "staging.env.example").read_text()
    assert "RAG_APP_ENV=staging" in env
    assert "RAG_DB_PASSWORD_FILE=/run/secrets/rag_db_password" in env
    assert "RAG_REAUTH_HMAC_SECRET_FILE=/run/secrets/rag_reauth_hmac" in env
    assert "RAG_RAW_CONTENT_ENCRYPTION_KEY_FILE=/run/secrets/rag_raw_content_key" in env
    assert "rag_dev_local_only" not in env
    assert "RAG_OIDC_CLIENT_SECRET=" not in env
    secret_lines = [
        line
        for line in (STAGING / "secrets.env.example").read_text().splitlines()
        if line and not line.startswith("#")
    ]
    assert secret_lines
    assert all(line.endswith("=") for line in secret_lines)
    for dockerfile in (
        ROOT / "deployment" / "docker" / "api.Dockerfile",
        ROOT / "deployment" / "docker" / "frontend.Dockerfile",
    ):
        text = dockerfile.read_text()
        assert "FROM python:3.12-slim@sha256:" in text
        assert "USER 10001:10001" in text
        assert "container_entrypoint.py" in text
        assert "PRIVATE KEY" not in text


def test_container_entrypoint_materializes_db_url_from_secret_file(tmp_path: Path) -> None:
    secret = tmp_path / "db_password"
    password = "p@ss:/word+value"
    secret.write_text(password + "\n")
    env = {
        **os.environ,
        "RAG_DB_PASSWORD_FILE": str(secret),
        "RAG_DB_USER": "rag_staging",
        "RAG_DB_HOST": "postgres",
        "RAG_DB_PORT": "5432",
        "RAG_DB_NAME": "rag_staging",
    }
    env.pop("RAG_DATABASE_URL", None)
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "deployment" / "docker" / "container_entrypoint.py"),
            sys.executable,
            "-c",
            "import os; print(os.environ['RAG_DATABASE_URL'])",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    expected_password = quote(password, safe="")
    assert result.stdout.strip() == (
        f"postgresql+psycopg://rag_staging:{expected_password}@postgres:5432/rag_staging"
    )
