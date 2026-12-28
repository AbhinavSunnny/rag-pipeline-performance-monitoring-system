"""Step 5 retrieval and grounded answering schema.

Revision ID: 0005_retrieval_answering_schema
Revises: 0004_ingestion_schema
"""

from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0005_retrieval_answering_schema"
down_revision = "0004_ingestion_schema"
branch_labels = None
depends_on = None

SQL_PATH = Path(__file__).resolve().parents[2] / "sql" / "0005_retrieval_answering_schema.sql"


def upgrade() -> None:
    sql = SQL_PATH.read_text(encoding="utf-8")
    sql = sql.replace("%", "%%")
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(
        """
        REVOKE ALL PRIVILEGES ON TABLE
            chunk_search, question, question_kb_scope, retrieval_attempt,
            retrieval_evidence, sufficiency_decision, answer, answer_claim,
            answer_claim_evidence, citation FROM rag_app;
        DROP TABLE IF EXISTS answer_claim_evidence;
        DROP TABLE IF EXISTS citation;
        DROP TABLE IF EXISTS answer_claim;
        DROP TABLE IF EXISTS answer;
        DROP TABLE IF EXISTS sufficiency_decision;
        DROP TABLE IF EXISTS retrieval_evidence;
        DROP TABLE IF EXISTS retrieval_attempt;
        DROP TABLE IF EXISTS question_kb_scope;
        DROP TABLE IF EXISTS question;
        DROP INDEX IF EXISTS embedding_vector_hnsw;
        ALTER TABLE embedding DROP COLUMN IF EXISTS embedding_vector;
        DROP TABLE IF EXISTS chunk_search;
        """
    )
