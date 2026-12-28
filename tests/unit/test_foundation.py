import sys
from pathlib import Path

import backend
import evaluation
import mlops
import rag


def test_package_layout_imports() -> None:
    for module in (rag, mlops, backend, evaluation):
        assert module.__doc__


def test_python_version_is_312() -> None:
    assert sys.version_info[:2] == (3, 12)


def test_compose_is_minimal_without_caddy() -> None:
    compose_path = Path(__file__).resolve().parents[2] / "deployment" / "compose.yaml"
    text = compose_path.read_text(encoding="utf-8")
    assert "pgvector/pgvector:pg17@" in text
    assert "valkey/valkey:8-alpine@" in text
    assert "caddy" not in text.lower()
    assert "${RAG_POSTGRES_PORT:-5433}:5432" in text
    assert "${RAG_VALKEY_PORT:-6380}:6379" in text
