"""Step 2 backup/restore drill verification against the current schema head."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.container import ExecConfig

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.integration


def _seed_rows(engine) -> int:
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO tenant (tenant_id, name) VALUES ('tenant_drill', 'Drill Tenant')")
        )
        connection.execute(
            text(
                """
                INSERT INTO actor (
                    actor_id, tenant_id, actor_type, display_name, status, external_id
                ) VALUES (
                    'actor_drill', 'tenant_drill', 'person', 'Drill User', 'active',
                    'sub-drill-1'
                )
                """
            )
        )
        connection.execute(
            text("INSERT INTO role (role_code, display_name) VALUES ('viewer', 'Viewer')")
        )
        connection.execute(
            text(
                "INSERT INTO capability (capability_code, category) "
                "VALUES ('view_content', 'access')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO role_capability (role_code, capability_code) "
                "VALUES ('viewer', 'view_content')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO actor_role (actor_id, role_code, scope_type, scope_id) "
                "VALUES ('actor_drill', 'viewer', 'tenant', 'tenant_drill')"
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO knowledge_base (
                    kb_id, tenant_id, name, data_classification, created_by
                ) VALUES (
                    'kb_drill', 'tenant_drill', 'Drill KB', 'production', 'actor_drill'
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO kb_access_grant (
                    grant_id, kb_id, subject_type, subject_id, permission
                ) VALUES (
                    'grant_drill', 'kb_drill', 'actor', 'actor_drill', 'read'
                )
                """
            )
        )
    return 8


def test_backup_restore_drill_passes_on_current_schema_and_cleans_up() -> None:
    with PostgresContainer("pgvector/pgvector:pg17", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        config = Config(str(ROOT / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", url)
        config.set_main_option("script_location", str(ROOT / "backend" / "db" / "migrations"))
        command.upgrade(config, "head")
        engine = create_engine(url)
        seeded_rows = _seed_rows(engine)
        try:
            parsed = make_url(url)
            postgres.copy_into_container(
                ROOT / "scripts" / "backup_restore_drill.sh",
                "/tmp/backup_restore_drill.sh",
            )
            base_env = {
                "PGHOST": "127.0.0.1",
                "PGPORT": "5432",
                "PGUSER": str(parsed.username or "test"),
                "PGPASSWORD": str(parsed.password or "test"),
                "PGDATABASE": str(parsed.database or "test"),
            }
            guarded = postgres.exec(
                ExecConfig(
                    command=["bash", "/tmp/backup_restore_drill.sh"],
                    environment=base_env,
                )
            )
            assert guarded.exit_code == 3
            assert b"refusing to run without ALLOW_RESTORE_DRILL=yes" in guarded.output

            result = postgres.exec(
                ExecConfig(
                    command=["bash", "/tmp/backup_restore_drill.sh"],
                    environment={**base_env, "ALLOW_RESTORE_DRILL": "yes"},
                )
            )
            output = result.output.decode("utf-8", errors="replace")
            assert result.exit_code == 0, output
            match = re.search(r"restore drill passed: tables=(\d+) rows=(\d+)", output)
            assert match is not None, output
            tables, rows = int(match.group(1)), int(match.group(2))
            assert tables >= 30
            assert rows >= seeded_rows
            with engine.begin() as connection:
                leftover = connection.execute(
                    text("SELECT count(*) FROM pg_database WHERE datname LIKE 'restore_drill_%'")
                ).scalar_one()
            assert leftover == 0
        finally:
            engine.dispose()
