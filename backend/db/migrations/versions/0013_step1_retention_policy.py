"""ITER-005 Step 1 retention_policy schema.

Revision ID: 0013_retention_policy
Revises: 0012_document_deletion
"""

from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0013_retention_policy"
down_revision = "0012_document_deletion"
branch_labels = None
depends_on = None
SQL_PATH = Path(__file__).resolve().parents[2] / "sql" / "0013_retention_policy.sql"


def upgrade() -> None:
    sql = SQL_PATH.read_text(encoding="utf-8").replace("%", "%%")
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    op.get_bind().exec_driver_sql("DROP TABLE IF EXISTS retention_policy;")
