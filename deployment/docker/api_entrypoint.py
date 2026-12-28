"""Staging container entrypoint for the FastAPI service."""

from __future__ import annotations

import os

import uvicorn

from backend.api.app import create_app
from rag.config import get_settings

app = create_app(get_settings())


def main() -> None:
    port = int(os.environ.get("RAG_API_PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")


if __name__ == "__main__":
    main()
