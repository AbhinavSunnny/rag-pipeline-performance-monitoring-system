"""Step 6 source fixtures, suggestions and isolated evaluation database.

Revision ID: 0006_sources_eval
Revises: 0005_retrieval_answering_schema
"""

from __future__ import annotations

from pathlib import Path

from alembic import op
from sqlalchemy import Engine

from backend.db.evaluation_store import (
    drop_evaluation_database,
    ensure_evaluation_database,
)

revision = "0006_sources_eval"
down_revision = "0005_retrieval_answering_schema"
branch_labels = None
depends_on = None

SQL_PATH = Path(__file__).resolve().parents[2] / "sql" / "0006_sources_suggestions_evaluation.sql"


def _database_url() -> str:
    bind = op.get_bind()
    engine: Engine = bind.engine
    return engine.url.render_as_string(hide_password=False)


def upgrade() -> None:
    ensure_evaluation_database(_database_url())
    sql = SQL_PATH.read_text(encoding="utf-8")
    sql = sql.replace("%", "%%")
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    drop_evaluation_database(_database_url())
    op.get_bind().exec_driver_sql(
        """
        DROP POLICY IF EXISTS eval_gate_tenant_isolation ON public.gate_result;
        DROP INDEX IF EXISTS gate_result_eval_tenant_idx;
        ALTER TABLE public.gate_result DROP COLUMN IF EXISTS tenant_id;
        REVOKE ALL ON ALL TABLES IN SCHEMA public FROM rag_eval;
        REVOKE ALL ON SCHEMA public FROM rag_eval;
        DROP TABLE IF EXISTS suggestion_evidence;
        DROP TABLE IF EXISTS suggestion_validation;
        DROP TABLE IF EXISTS suggestion;
        DROP TABLE IF EXISTS source_status_event;
        DROP TABLE IF EXISTS document_provenance;
        DROP TABLE IF EXISTS source_access_grant;
        DROP TABLE IF EXISTS tenant_source_enablement;
        ALTER TABLE public.source DROP CONSTRAINT IF EXISTS source_enabled_licence_check;
        ALTER TABLE public.source ADD CONSTRAINT source_check1 CHECK (
            NOT enabled OR (licence_spdx IS NOT NULL AND licence_spdx <> ''
            AND status IN ('verified', 'indexed'))
        );
        DROP ROLE IF EXISTS rag_eval;
        """
    )
