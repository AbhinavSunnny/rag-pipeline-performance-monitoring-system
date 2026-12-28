"""ITER-005 Step 1 rollback approval target validation and writer grants.

Revision ID: 0011_rollback_approval
Revises: 0010_release_rollback
"""

from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0011_rollback_approval"
down_revision = "0010_release_rollback"
branch_labels = None
depends_on = None
SQL_PATH = Path(__file__).resolve().parents[2] / "sql" / "0011_rollback_approval.sql"


def upgrade() -> None:
    sql = SQL_PATH.read_text(encoding="utf-8").replace("%", "%%")
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    pass
