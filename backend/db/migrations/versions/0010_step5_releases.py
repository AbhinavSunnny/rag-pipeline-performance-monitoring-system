"""ITER-004 Step 5 release pinning, deployment events and rollback schema.

Revision ID: 0010_release_rollback
Revises: 0009_incidents_evidence
"""

from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0010_release_rollback"
down_revision = "0009_incidents_evidence"
branch_labels = None
depends_on = None

SQL_PATH = Path(__file__).resolve().parents[2] / "sql" / "0010_release_rollback.sql"


def upgrade() -> None:
    sql = SQL_PATH.read_text(encoding="utf-8").replace("%", "%%")
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(
        """
        DROP TRIGGER IF EXISTS deployment_event_no_update_delete ON deployment_event;
        DROP TRIGGER IF EXISTS rollback_outcome_guard ON rollback_record;
        DROP TRIGGER IF EXISTS rollback_target_known_good ON rollback_record;
        DROP FUNCTION IF EXISTS enforce_deployment_event_append_only();
        DROP FUNCTION IF EXISTS enforce_rollback_outcome();
        DROP FUNCTION IF EXISTS enforce_rollback_target_known_good();
        DROP TABLE IF EXISTS rollback_record;
        DROP TABLE IF EXISTS deployment_event;
        DROP TABLE IF EXISTS release_candidate_artifact;
        """
    )
