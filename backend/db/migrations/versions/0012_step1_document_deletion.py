"""ITER-005 Step 1 document deletion writer grants.

Revision ID: 0012_document_deletion
Revises: 0011_rollback_approval
"""

from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0012_document_deletion"
down_revision = "0011_rollback_approval"
branch_labels = None
depends_on = None
SQL_PATH = Path(__file__).resolve().parents[2] / "sql" / "0012_document_deletion_writer.sql"


def upgrade() -> None:
    sql = SQL_PATH.read_text(encoding="utf-8").replace("%", "%%")
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    pass
