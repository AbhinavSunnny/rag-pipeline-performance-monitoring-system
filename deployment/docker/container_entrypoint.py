"""Container bootstrap: materialise file-provided secrets into environment.

Reads a Docker secret file configured through ``RAG_DB_PASSWORD_FILE`` and
builds ``RAG_DATABASE_URL`` without placing the password in Compose files or
repository environment templates. Then execs the configured service command.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import quote


def _apply_db_password_file() -> None:
    secret_file = os.environ.get("RAG_DB_PASSWORD_FILE")
    if not secret_file or os.environ.get("RAG_DATABASE_URL"):
        return
    password = Path(secret_file).read_text(encoding="utf-8").strip()
    if not password:
        raise SystemExit(f"empty database password secret: {secret_file}")
    user = quote(os.environ.get("RAG_DB_USER", "rag_staging"), safe="")
    host = os.environ.get("RAG_DB_HOST", "postgres")
    port = os.environ.get("RAG_DB_PORT", "5432")
    name = quote(os.environ.get("RAG_DB_NAME", "rag_staging"), safe="")
    os.environ["RAG_DATABASE_URL"] = (
        f"postgresql+psycopg://{user}:{quote(password, safe='')}@{host}:{port}/{name}"
    )


def main() -> None:
    _apply_db_password_file()
    if len(sys.argv) < 2:
        raise SystemExit("no command supplied to container entrypoint")
    os.execvp(sys.argv[1], sys.argv[1:])


if __name__ == "__main__":
    main()
