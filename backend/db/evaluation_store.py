"""Helpers for the physically separate `rag_eval` evaluation database."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import URL, Engine, create_engine, make_url, text
from sqlalchemy.pool import NullPool

EVAL_DATABASE_NAME = "rag_eval"


def evaluation_database_url(database_url: str | URL) -> URL:
    """Return the SQLAlchemy URL for the separate rag_eval database."""

    return make_url(database_url).set(database=EVAL_DATABASE_NAME)


def make_evaluation_engine(database_url: str | URL) -> Engine:
    """Create an engine bound to the separate rag_eval database."""

    return create_engine(
        evaluation_database_url(database_url),
        pool_pre_ping=True,
        poolclass=NullPool,
    )


def evaluation_schema_sql_path() -> Path:
    return Path(__file__).resolve().parent / "sql" / "0006_rag_eval_database.sql"


def ensure_evaluation_database(database_url: str | URL, *, sql_text: str | None = None) -> None:
    """Create the rag_eval database (same cluster) and install its schema."""

    admin = create_engine(database_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        with admin.connect() as connection:
            connection.execute(
                text(
                    """
                    DO $$
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_eval') THEN
                            CREATE ROLE rag_eval NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
                        END IF;
                    END
                    $$
                    """
                )
            )
            exists = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": EVAL_DATABASE_NAME},
            ).first()
            if exists is None:
                connection.execute(text(f'CREATE DATABASE "{EVAL_DATABASE_NAME}"'))
            connection.execute(text(f'REVOKE ALL ON DATABASE "{EVAL_DATABASE_NAME}" FROM PUBLIC'))
            connection.execute(
                text(
                    f"""
                    DO $$
                    BEGIN
                        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_app') THEN
                            REVOKE ALL ON DATABASE "{EVAL_DATABASE_NAME}" FROM rag_app;
                        END IF;
                        IF EXISTS (
                            SELECT 1 FROM pg_roles WHERE rolname = 'rag_approval_writer'
                        ) THEN
                            REVOKE ALL ON DATABASE "{EVAL_DATABASE_NAME}"
                            FROM rag_approval_writer;
                        END IF;
                    END
                    $$
                    """
                )
            )
            connection.execute(
                text(f'GRANT CONNECT ON DATABASE "{EVAL_DATABASE_NAME}" TO rag_eval')
            )
        eval_engine = make_evaluation_engine(database_url)
        try:
            sql = (
                sql_text
                if sql_text is not None
                else evaluation_schema_sql_path().read_text(encoding="utf-8")
            )
            with eval_engine.begin() as connection:
                connection.exec_driver_sql(sql.replace("%", "%%"))
        finally:
            eval_engine.dispose()
    finally:
        admin.dispose()


def drop_evaluation_database(database_url: str | URL) -> None:
    admin = create_engine(database_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{EVAL_DATABASE_NAME}" WITH (FORCE)'))
    finally:
        admin.dispose()
