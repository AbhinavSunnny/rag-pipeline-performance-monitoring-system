"""ITER-006 Step 2 local-only provisioning (D-096 target tenant/KB and actors).

Idempotent local development helper. Creates only the owner-approved local
tenant `tenant_iter006_dev`, KB `kb_external_docs_test`, least-privilege local
actors, a test-fixture retrieval config version (not Q-010 thresholds) and a
passing local gate result used to exercise the approval-bound source registry
lifecycle. No production credentials or data are involved.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rag.config import Settings  # noqa: E402

TENANT = "tenant_iter006_dev"
TENANT_NAME = "ITER-006 Development Tenant"
KB = "kb_external_docs_test"
KB_NAME = "External Documentation Test KB"
OWNER = "actor_iter006_owner"
INGEST = "actor_iter006_ingest"
VIEWER = "actor_iter006_viewer"
OWNER_SUBJECT = "sub-iter006-owner"
GATE_ID = "gate_iter006_step2_pass"
CONFIG_ID = "cfg_retrieval_iter006"

RETRIEVAL_PARAMETERS = {
    "config_version_id": CONFIG_ID,
    "top_k": 5,
    "min_vector_score": 0.3,
    "min_lexical_score": 0.01,
    "fusion_alpha": 0.5,
    "min_coverage_score": 0.6,
    "sufficiency_threshold": 0.25,
    "out_of_scope_threshold": 0.1,
    "min_question_tokens": 2,
    "claim_support_min_overlap": 0.6,
}


def main() -> None:
    settings = Settings()
    engine = create_engine(settings.database_url)
    capability_rows = {
        "manage_sources": ("governance", None),
        "manage_kb": ("governance", None),
        "sync_source": ("governance", None),
        "ask_question": ("governance", None),
        "view_operations": ("governance", None),
        "view_audit": ("access", None),
        "upload_document": ("access", None),
        "manage_document": ("governance", None),
        "approve.source_registry_change": ("approval", "source_registry_change"),
    }
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO tenant (tenant_id, name, status) "
                "VALUES (:tenant, :name, 'active') "
                "ON CONFLICT (tenant_id) DO NOTHING"
            ),
            {"tenant": TENANT, "name": TENANT_NAME},
        )
        for code, (category, approval_action) in capability_rows.items():
            connection.execute(
                text(
                    "INSERT INTO capability (capability_code, category, approval_action_type) "
                    "VALUES (:code, :category, :approval_action) "
                    "ON CONFLICT (capability_code) DO NOTHING"
                ),
                {"code": code, "category": category, "approval_action": approval_action},
            )
        for role_code, display_name in (
            ("tenant_admin", "Tenant Admin"),
            ("viewer", "Viewer"),
        ):
            connection.execute(
                text(
                    "INSERT INTO role (role_code, display_name) "
                    "VALUES (:code, :name) ON CONFLICT (role_code) DO NOTHING"
                ),
                {"code": role_code, "name": display_name},
            )
        for capability in (
            "manage_sources",
            "manage_kb",
            "sync_source",
            "ask_question",
            "view_operations",
            "view_audit",
            "upload_document",
            "manage_document",
            "approve.source_registry_change",
        ):
            connection.execute(
                text(
                    "INSERT INTO role_capability (role_code, capability_code) "
                    "VALUES ('tenant_admin', :cap) ON CONFLICT DO NOTHING"
                ),
                {"cap": capability},
            )
        connection.execute(
            text(
                "INSERT INTO role_capability (role_code, capability_code) "
                "VALUES ('viewer', 'ask_question') ON CONFLICT DO NOTHING"
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO actor (
                    actor_id, tenant_id, actor_type, display_name, status, external_id
                ) VALUES
                    (:owner, :tenant, 'person', 'ITER-006 Owner', 'active', :subject),
                    (:ingest, :tenant, 'service', 'ITER-006 Ingestion Service', 'active', NULL),
                    (:viewer, :tenant, 'person', 'ITER-006 Viewer', 'active', NULL)
                ON CONFLICT (actor_id) DO NOTHING
                """
            ),
            {
                "owner": OWNER,
                "ingest": INGEST,
                "viewer": VIEWER,
                "tenant": TENANT,
                "subject": OWNER_SUBJECT,
            },
        )
        connection.execute(
            text(
                "INSERT INTO actor_role (actor_id, role_code, scope_type, scope_id) "
                "VALUES (:owner, 'tenant_admin', 'tenant', :tenant), "
                "(:viewer, 'viewer', 'tenant', :tenant) "
                "ON CONFLICT DO NOTHING"
            ),
            {"owner": OWNER, "viewer": VIEWER, "tenant": TENANT},
        )
        for capability in ("manage_sources", "manage_kb", "sync_source"):
            connection.execute(
                text(
                    "INSERT INTO actor_capability "
                    "(actor_id, capability_code, scope_type, scope_id) "
                    "VALUES (:actor, :cap, 'tenant', :tenant) ON CONFLICT DO NOTHING"
                ),
                {"actor": INGEST, "cap": capability, "tenant": TENANT},
            )
        connection.execute(
            text(
                "INSERT INTO actor_capability "
                "(actor_id, capability_code, scope_type, scope_id) "
                "VALUES (:viewer, 'ask_question', 'tenant', :tenant) "
                "ON CONFLICT DO NOTHING"
            ),
            {"viewer": VIEWER, "tenant": TENANT},
        )
        connection.execute(
            text(
                "INSERT INTO knowledge_base "
                "(kb_id, tenant_id, name, data_classification, created_by) "
                "VALUES (:kb, :tenant, :name, 'production', :owner) "
                "ON CONFLICT (kb_id) DO NOTHING"
            ),
            {"kb": KB, "tenant": TENANT, "name": KB_NAME, "owner": OWNER},
        )
        for grant_id, actor_id, permission in (
            ("grant_iter006_owner", OWNER, "admin"),
            ("grant_iter006_ingest", INGEST, "read"),
            ("grant_iter006_viewer", VIEWER, "read"),
        ):
            connection.execute(
                text(
                    "INSERT INTO kb_access_grant "
                    "(grant_id, kb_id, subject_type, subject_id, permission, granted_by) "
                    "VALUES (:grant, :kb, 'actor', :actor, :permission, :owner) "
                    "ON CONFLICT DO NOTHING"
                ),
                {
                    "grant": grant_id,
                    "kb": KB,
                    "actor": actor_id,
                    "permission": permission,
                    "owner": OWNER,
                },
            )
        parameters = json.dumps(RETRIEVAL_PARAMETERS, sort_keys=True)
        connection.execute(
            text(
                """
                INSERT INTO config_version (
                    config_version_id, tenant_id, config_type, version_no,
                    parameters, digest, created_by, approved_by, approved_at, effective_at
                ) VALUES (
                    :config_id, :tenant, 'retrieval', 1,
                    CAST(:parameters AS jsonb), :digest, :owner, :owner, now(), now()
                )
                ON CONFLICT (config_version_id) DO NOTHING
                """
            ),
            {
                "config_id": CONFIG_ID,
                "tenant": TENANT,
                "parameters": parameters,
                "digest": hashlib.sha256(parameters.encode()).hexdigest(),
                "owner": OWNER,
            },
        )
        connection.execute(
            text(
                "INSERT INTO gate_result (gate_id, environment, gate_type, result, tenant_id) "
                "VALUES (:gate, 'development', 'quality', 'pass', :tenant) "
                "ON CONFLICT (gate_id) DO NOTHING"
            ),
            {"gate": GATE_ID, "tenant": TENANT},
        )
    engine.dispose()
    print(
        json.dumps(
            {
                "tenant": TENANT,
                "kb": KB,
                "owner": OWNER,
                "ingestion_service": INGEST,
                "viewer": VIEWER,
                "gate": GATE_ID,
                "retrieval_config": CONFIG_ID,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
