"""Step 7 quality review flags and claim reviews.

Revision ID: 0007_quality_review
Revises: 0006_sources_eval
"""

from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0007_quality_review"
down_revision = "0006_sources_eval"
branch_labels = None
depends_on = None

SQL_PATH = Path(__file__).resolve().parents[2] / "sql" / "0007_step7_quality.sql"


def upgrade() -> None:
    sql = SQL_PATH.read_text(encoding="utf-8").replace("%", "%%")
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(
        """
        DROP TRIGGER IF EXISTS answer_claim_review_no_update_delete ON answer_claim_review;
        DROP FUNCTION IF EXISTS enforce_claim_review_append_only();
        DROP TABLE IF EXISTS answer_claim_review;
        DROP TABLE IF EXISTS answer_flag;
        """
    )
