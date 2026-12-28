#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

echo "== ruff check =="
.venv/bin/ruff check .

echo "== ruff format check =="
.venv/bin/ruff format --check .

echo "== mypy =="
.venv/bin/mypy

echo "== pytest unit =="
.venv/bin/pytest -q -m "not integration"

if [[ "${1:-}" == "--integration" ]]; then
  echo "== pytest integration =="
  .venv/bin/pytest -q -m integration
fi
