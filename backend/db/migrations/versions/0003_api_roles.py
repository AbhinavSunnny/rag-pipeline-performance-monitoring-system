"""Step 3 least-privilege approval/evidence writer role.

Revision ID: 0003_api_roles
Revises: 0002_security_hardening
"""

from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0003_api_roles"
down_revision = "0002_security_hardening"
branch_labels = None
depends_on = None

SQL_PATH = Path(__file__).resolve().parents[2] / "sql" / "0003_api_roles.sql"


def upgrade() -> None:
    sql = SQL_PATH.read_text(encoding="utf-8")
    sql = sql.replace("%", "%%")
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(
        """
        REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM rag_approval_writer;
        REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM rag_approval_writer;
        REVOKE ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA public FROM rag_approval_writer;
        GRANT EXECUTE ON FUNCTION validate_evidence_bundle(text, text) TO rag_app;
        DROP ROLE IF EXISTS rag_approval_writer;
        """
    )
