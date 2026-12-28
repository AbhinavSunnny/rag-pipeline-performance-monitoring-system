"""ITER-004 Step 3 alerts, baselines and suppression schema.

Revision ID: 0008_alerts_detection
Revises: 0007_quality_review
"""

from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0008_alerts_detection"
down_revision = "0007_quality_review"
branch_labels = None
depends_on = None

SQL_PATH = Path(__file__).resolve().parents[2] / "sql" / "0008_alerts_suppression.sql"
SECURITY_PATH = Path(__file__).resolve().parents[2] / "sql" / "0002_security_hardening.sql"


def _restore_original_target_valid() -> None:
    original = SECURITY_PATH.read_text(encoding="utf-8")
    start = original.index("CREATE OR REPLACE FUNCTION app_approval_target_valid")
    end = original.index("CREATE OR REPLACE FUNCTION", start + 10)
    op.get_bind().exec_driver_sql(original[start:end])


def upgrade() -> None:
    sql = SQL_PATH.read_text(encoding="utf-8").replace("%", "%%")
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(
        """
        DROP TRIGGER IF EXISTS alert_transition_no_update_delete ON alert_transition;
        DROP TRIGGER IF EXISTS alert_disposition_no_update_delete ON alert_disposition;
        DROP TRIGGER IF EXISTS baseline_record_immutable ON baseline_record;
        DROP FUNCTION IF EXISTS enforce_alert_append_only();
        DROP FUNCTION IF EXISTS enforce_baseline_immutable();
        DROP TABLE IF EXISTS alert_suppression;
        DROP TABLE IF EXISTS alert_disposition;
        DROP TABLE IF EXISTS alert_transition;
        DROP TABLE IF EXISTS alert;
        DROP TABLE IF EXISTS alert_rule;
        DROP TABLE IF EXISTS baseline_record;
        """
    )
    _restore_original_target_valid()
