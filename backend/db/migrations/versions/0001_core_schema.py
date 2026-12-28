"""core schema foundation (data model revision 0.6 core entities)

Revision ID: 0001_core_schema
Revises:
Create Date: 2026-12-27
"""

from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0001_core_schema"
down_revision = None
branch_labels = None
depends_on = None

SQL_PATH = Path(__file__).resolve().parents[2] / "sql" / "0001_core_schema.sql"

TABLES = [
    "audit_outbox",
    "audit_verification_run",
    "audit_head_anchor",
    "audit_event",
    "evidence_item",
    "quarantine_record",
    "verification_waiver",
    "release",
    "raw_content_grant",
    "source_registry_change",
    "config_change",
    "approval_decision",
    "approval_gate",
    "approval_request",
    "evidence_bundle",
    "gate_result",
    "release_candidate",
    "dead_letter_record",
    "idempotency_record",
    "job_stage",
    "workflow_step",
    "job_item",
    "snapshot_diff",
    "snapshot_page",
    "snapshot",
    "job_run",
    "workflow_conflict_rule",
    "workflow_run",
    "source_page",
    "config_version",
    "artifact",
    "source_version",
    "stored_object",
    "kb_access_grant",
    "knowledge_base",
    "actor_capability",
    "actor_role",
    "role_capability",
    "capability",
    "role",
    "actor",
    "tenant",
    "source",
    "index_version_chunk",
    "index_version",
    "embedding",
    "chunk",
    "document_version",
    "document",
    "document_kb",
]


def upgrade() -> None:
    sql = SQL_PATH.read_text(encoding="utf-8")
    # psycopg treats percent signs as placeholders even without bind params.
    sql = sql.replace("%", "%%")
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    connection = op.get_bind()
    for table in TABLES:
        connection.exec_driver_sql(f"DROP TABLE IF EXISTS {table} CASCADE")
    connection.exec_driver_sql("DROP FUNCTION IF EXISTS prevent_audit_mutation() CASCADE")
    connection.exec_driver_sql(
        "DROP FUNCTION IF EXISTS prevent_approval_decision_mutation() CASCADE"
    )
    connection.exec_driver_sql("DROP FUNCTION IF EXISTS enforce_quarantine_release() CASCADE")
    connection.exec_driver_sql(
        "DROP FUNCTION IF EXISTS enforce_verification_waiver_active() CASCADE"
    )
    connection.exec_driver_sql(
        "DROP FUNCTION IF EXISTS enforce_approved_change_application() CASCADE"
    )
