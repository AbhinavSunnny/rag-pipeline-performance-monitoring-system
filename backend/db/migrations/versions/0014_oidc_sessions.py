"""ITER-005 Step 2 persistent OIDC login state and API sessions.

Revision ID: 0014_oidc_sessions
Revises: 0013_retention_policy
"""

from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0014_oidc_sessions"
down_revision = "0013_retention_policy"
branch_labels = None
depends_on = None
SQL_PATH = Path(__file__).resolve().parents[2] / "sql" / "0014_oidc_sessions.sql"


def upgrade() -> None:
    sql = SQL_PATH.read_text(encoding="utf-8").replace("%", "%%")
    op.get_bind().exec_driver_sql(sql)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(
        """
        DROP FUNCTION IF EXISTS app_consume_oidc_login_transaction(text, text);
        DROP FUNCTION IF EXISTS app_create_oidc_login_transaction(
            text, text, text, text, text, timestamptz
        );
        DROP FUNCTION IF EXISTS app_resolve_api_session(text);
        DROP TABLE IF EXISTS api_session;
        DROP TABLE IF EXISTS oidc_login_transaction;
        """
    )
