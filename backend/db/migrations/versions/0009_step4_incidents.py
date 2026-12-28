"""ITER-004 Step 4 incident workbench and evidence schema.

Revision ID: 0009_incidents_evidence
Revises: 0008_alerts_detection
"""

from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0009_incidents_evidence"
down_revision = "0008_alerts_detection"
branch_labels = None
depends_on = None

SQL_PATH = Path(__file__).resolve().parents[2] / "sql" / "0009_incidents_evidence.sql"
SECURITY_PATH = Path(__file__).resolve().parents[2] / "sql" / "0002_security_hardening.sql"


def _restore_original_validate() -> None:
    original = SECURITY_PATH.read_text(encoding="utf-8")
    start = original.index("CREATE OR REPLACE FUNCTION validate_evidence_bundle")
    end = original.index("CREATE OR REPLACE FUNCTION", start + 10)
    op.get_bind().exec_driver_sql(original[start:end])


def upgrade() -> None:
    sql = SQL_PATH.read_text(encoding="utf-8").replace("%", "%%")
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(
        """
        DROP TRIGGER IF EXISTS evidence_export_no_update_delete ON evidence_export;
        DROP TRIGGER IF EXISTS evidence_export_guard ON evidence_export;
        DROP TRIGGER IF EXISTS evidence_item_pending_only ON evidence_item;
        DROP TRIGGER IF EXISTS evidence_bundle_immutable ON evidence_bundle;
        DROP TRIGGER IF EXISTS incident_annotation_no_update_delete ON incident_annotation;
        DROP TRIGGER IF EXISTS incident_timeline_no_update_delete ON incident_timeline_event;
        DROP TRIGGER IF EXISTS incident_origin_check ON incident;
        DROP FUNCTION IF EXISTS enforce_evidence_export_append_only();
        DROP FUNCTION IF EXISTS enforce_evidence_export();
        DROP FUNCTION IF EXISTS enforce_evidence_item_pending();
        DROP FUNCTION IF EXISTS enforce_evidence_bundle_immutable();
        DROP FUNCTION IF EXISTS enforce_incident_append_only();
        DROP FUNCTION IF EXISTS enforce_incident_origin();
        ALTER TABLE evidence_bundle DROP CONSTRAINT IF EXISTS evidence_bundle_incident_fk;
        DROP TABLE IF EXISTS evidence_export;
        DROP TABLE IF EXISTS corrective_action;
        DROP TABLE IF EXISTS incident_annotation;
        DROP TABLE IF EXISTS incident_timeline_event;
        DROP TABLE IF EXISTS incident_service;
        DROP TABLE IF EXISTS incident_alert;
        DROP TABLE IF EXISTS incident;
        """
    )
    _restore_original_validate()
