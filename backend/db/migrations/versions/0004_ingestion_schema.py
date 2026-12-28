"""Step 4 ingestion metadata, lifecycle and reconciliation schema.

Revision ID: 0004_ingestion_schema
Revises: 0003_api_roles
"""

from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0004_ingestion_schema"
down_revision = "0003_api_roles"
branch_labels = None
depends_on = None

SQL_PATH = Path(__file__).resolve().parents[2] / "sql" / "0004_ingestion_schema.sql"


def upgrade() -> None:
    sql = SQL_PATH.read_text(encoding="utf-8")
    sql = sql.replace("%", "%%")
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(
        """
        REVOKE ALL PRIVILEGES ON TABLE
            document_metadata, document_lifecycle_event, reconciliation_record FROM rag_app;
        DROP TABLE IF EXISTS reconciliation_record;
        DROP TABLE IF EXISTS document_lifecycle_event;
        DROP TABLE IF EXISTS document_metadata;
        """
    )
