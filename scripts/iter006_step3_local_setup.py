"""ITER-006 Step 3 local-only provisioning (evaluation + UI governance capabilities).

Idempotent local development helper. Grants the existing `run_evaluation` and
`manage_quarantine` capabilities to the local `tenant_admin` role so the
owner-approved ITER-006 development tenant owner can exercise the isolated
evaluation harness (`rag_eval` database/role) and the Document detail view
(which lists quarantine records). Least privilege is preserved: the ingestion
service and viewer actors keep their existing minimal capabilities.

No production credentials, data or thresholds are involved; Q-005/Q-007/
Q-010/Q-011 remain unresolved owner decisions.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rag.config import Settings  # noqa: E402

TENANT = "tenant_iter006_dev"
ROLE = "tenant_admin"
CAPABILITIES = ("run_evaluation", "manage_quarantine")


def main() -> None:
    settings = Settings()
    engine = create_engine(settings.database_url)
    with engine.begin() as connection:
        for capability in CAPABILITIES:
            connection.execute(
                text(
                    "INSERT INTO capability (capability_code, category, approval_action_type) "
                    "VALUES (:code, 'governance', NULL) "
                    "ON CONFLICT (capability_code) DO NOTHING"
                ),
                {"code": capability},
            )
            connection.execute(
                text(
                    "INSERT INTO role_capability (role_code, capability_code) "
                    "VALUES (:role, :cap) ON CONFLICT DO NOTHING"
                ),
                {"role": ROLE, "cap": capability},
            )
    engine.dispose()
    print(
        json.dumps({"tenant": TENANT, "role": ROLE, "capabilities": list(CAPABILITIES)}, indent=2)
    )


if __name__ == "__main__":
    main()
