"""Step 2 security hardening: RLS, privileges, approval/audit guards.

Revision ID: 0002_security_hardening
Revises: 0001_core_schema
"""

from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0002_security_hardening"
down_revision = "0001_core_schema"
branch_labels = None
depends_on = None

SQL_PATH = Path(__file__).resolve().parents[2] / "sql" / "0002_security_hardening.sql"


def upgrade() -> None:
    sql = SQL_PATH.read_text(encoding="utf-8")
    # psycopg treats percent signs as placeholders even without bind params.
    sql = sql.replace("%", "%%")
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    # Security controls are intentionally forward-only; downgrade removes the
    # added objects only for local migration tests.
    op.get_bind().exec_driver_sql(
        """
        DROP TABLE IF EXISTS evidence_validation_record;
        ALTER TABLE approval_decision DROP COLUMN IF EXISTS reauth_proof_id;
        DROP TABLE IF EXISTS reauthentication_proof;
        ALTER TABLE approval_request DROP COLUMN IF EXISTS target_snapshot;
        ALTER TABLE approval_request DROP COLUMN IF EXISTS binding_canonical;
        ALTER TABLE approval_request DROP COLUMN IF EXISTS binding_version;
        ALTER TABLE source_registry_change
            DROP CONSTRAINT IF EXISTS source_registry_change_scope_check;
        ALTER TABLE source_registry_change DROP COLUMN IF EXISTS tenant_id;
        ALTER TABLE source_registry_change DROP COLUMN IF EXISTS scope;
        """
    )
