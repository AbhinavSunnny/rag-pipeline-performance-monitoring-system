from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from testcontainers.community.postgres import PostgresContainer

from backend.db.approvals import (
    ApprovalError,
    add_approval_gate,
    assert_approval_valid,
    create_approval_request,
    invalidate_approval,
    invalidate_if_binding_changed,
    record_decision,
)
from backend.db.audit import (
    AuditError,
    append_audit_event,
    deliver_audit_outbox,
    enqueue_audit_outbox,
    sign_audit_anchor,
    verify_audit_anchor,
    verify_audit_chain,
)
from backend.db.evidence import EvidenceValidationError, validate_evidence_bundle
from backend.db.reauth import ReauthError, ReauthProofService, approval_purpose

ROOT = Path(__file__).resolve().parents[2]
REAUTH = ReauthProofService(b"test-reauth-secret-0123456789abcdef")
pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def engine():
    with PostgresContainer("pgvector/pgvector:pg17", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        config = Config(str(ROOT / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", url)
        config.set_main_option("script_location", str(ROOT / "backend" / "db" / "migrations"))
        command.upgrade(config, "head")
        db_engine = create_engine(url)
        yield db_engine
        db_engine.dispose()


def seed_tenant_actors(connection, tenant_id: str, actor_ids: list[str]) -> None:
    connection.execute(
        text("INSERT INTO tenant (tenant_id, name) VALUES (:tenant_id, :name)"),
        {"tenant_id": tenant_id, "name": f"Tenant {tenant_id}"},
    )
    for actor_id in actor_ids:
        connection.execute(
            text(
                "INSERT INTO actor (actor_id, tenant_id, actor_type, display_name) "
                "VALUES (:actor_id, :tenant_id, 'person', :display_name)"
            ),
            {"actor_id": actor_id, "tenant_id": tenant_id, "display_name": actor_id},
        )


def grant_capability(
    connection,
    tenant_id: str,
    actor_id: str,
    role_code: str,
    capability_code: str,
    *,
    scope_type: str = "tenant",
    scope_id: str | None = None,
) -> None:
    connection.execute(
        text(
            "INSERT INTO role (role_code, display_name) VALUES (:role_code, :role_code) "
            "ON CONFLICT (role_code) DO NOTHING"
        ),
        {"role_code": role_code},
    )
    connection.execute(
        text(
            "INSERT INTO capability (capability_code, category) "
            "VALUES (:capability_code, 'approval') ON CONFLICT (capability_code) DO NOTHING"
        ),
        {"capability_code": capability_code},
    )
    connection.execute(
        text(
            "INSERT INTO actor_role (actor_id, role_code, scope_type, scope_id) "
            "VALUES (:actor_id, :role_code, 'tenant', :tenant_id) ON CONFLICT DO NOTHING"
        ),
        {"actor_id": actor_id, "role_code": role_code, "tenant_id": tenant_id},
    )
    connection.execute(
        text(
            "INSERT INTO actor_capability (actor_id, capability_code, scope_type, scope_id) "
            "VALUES (:actor_id, :capability_code, :scope_type, :scope_id) ON CONFLICT DO NOTHING"
        ),
        {
            "actor_id": actor_id,
            "capability_code": capability_code,
            "scope_type": scope_type,
            "scope_id": scope_id or tenant_id,
        },
    )


def issue_proof(
    connection,
    *,
    tenant_id: str,
    actor_id: str,
    approval_id: str,
    action_type: str,
    target_type: str,
    target_id: str,
    session_id: str = "session-1",
    ttl_seconds: int = 300,
) -> str:
    return REAUTH.issue(
        connection,
        tenant_id=tenant_id,
        actor_id=actor_id,
        session_id=session_id,
        purpose=approval_purpose(approval_id, action_type, target_type, target_id),
        ttl_seconds=ttl_seconds,
    )


def config_snapshot(
    *,
    change_id: str,
    tenant_id: str,
    scope_type: str = "tenant",
    scope_id: str | None = None,
    config_key: str = "retrieval.threshold",
    old_digest: str = "old",
    new_digest: str = "new",
    environment: str = "development",
) -> dict:
    return {
        "change_id": change_id,
        "tenant_id": tenant_id,
        "scope_type": scope_type,
        "scope_id": scope_id or tenant_id,
        "config_key": config_key,
        "config_version_id": None,
        "old_digest": old_digest,
        "new_digest": new_digest,
        "environment": environment,
    }


def create_config_change_approval(
    connection,
    *,
    tenant_id: str,
    suffix: str,
    requester: str,
    approval_id: str | None = None,
    scope_type: str = "tenant",
    scope_id: str | None = None,
    config_key: str = "retrieval.threshold",
    environment: str = "development",
    required_approvals: int = 1,
    required_roles: list[str] | None = None,
    expires_at: datetime | None = None,
    requested_at: datetime | None = None,
    evidence_bundle_id: str | None = None,
) -> tuple[str, str, dict]:
    change_id = f"change_{suffix}"
    approval_id = approval_id or f"apr_{suffix}"
    snapshot = config_snapshot(
        change_id=change_id,
        tenant_id=tenant_id,
        scope_type=scope_type,
        scope_id=scope_id,
        config_key=config_key,
        environment=environment,
    )
    create_approval_request(
        connection,
        approval_id=approval_id,
        tenant_id=tenant_id,
        action_type="config_change",
        target_type="config_change",
        target_id=change_id,
        environment=environment,
        evidence_bundle_id=evidence_bundle_id,
        requested_by=requester,
        requested_at=requested_at,
        expires_at=expires_at or datetime.now(UTC) + timedelta(hours=1),
        required_approvals=required_approvals,
        required_roles=required_roles or [],
        approval_policy_version="test-policy-v1",
        proposed_action=snapshot,
    )
    connection.execute(
        text(
            """
            INSERT INTO config_change (
                change_id, tenant_id, scope_type, scope_id, config_key,
                config_version_id, old_digest, new_digest, changed_by,
                approval_id, environment, state
            ) VALUES (
                :change_id, :tenant_id, :scope_type, :scope_id, :config_key,
                NULL, 'old', 'new', :requester, :approval_id, :environment,
                'pending_approval'
            )
            """
        ),
        {
            "change_id": change_id,
            "tenant_id": tenant_id,
            "scope_type": scope_type,
            "scope_id": scope_id or tenant_id,
            "config_key": config_key,
            "requester": requester,
            "approval_id": approval_id,
            "environment": environment,
        },
    )
    return change_id, approval_id, snapshot


def add_gate(connection, approval_id: str, gate_id: str, result: str = "pass") -> None:
    connection.execute(
        text(
            "INSERT INTO gate_result (gate_id, environment, gate_type, result) "
            "VALUES (:gate_id, 'development', 'quality', :result)"
        ),
        {"gate_id": gate_id, "result": result},
    )
    add_approval_gate(connection, approval_id=approval_id, gate_id=gate_id)


def create_validated_bundle(connection, tenant_id: str, actor_id: str, suffix: str) -> str:
    object_key = f"obj_{suffix}"
    bundle_id = f"bundle_{suffix}"
    connection.execute(
        text(
            """
            INSERT INTO stored_object (
                object_key, scope, tenant_id, digest_alg, digest, size_bytes,
                encryption_policy, encryption_key_id, encryption_key_version
            ) VALUES (
                :object_key, 'tenant', :tenant_id, 'sha256', 'digest_obj', 1,
                'required_at_rest', 'key_id', 'key_v1'
            )
            """
        ),
        {"object_key": object_key, "tenant_id": tenant_id},
    )
    connection.execute(
        text(
            "INSERT INTO evidence_bundle (bundle_id, tenant_id, manifest_digest) "
            "VALUES (:bundle_id, :tenant_id, 'digest_bundle')"
        ),
        {"bundle_id": bundle_id, "tenant_id": tenant_id},
    )
    connection.execute(
        text(
            """
            INSERT INTO evidence_item (
                item_id, bundle_id, item_type, ref_type, ref_id, stored_object_key
            ) VALUES (
                :item_id, :bundle_id, 'stored_object', 'stored_object', :object_key, :object_key
            )
            """
        ),
        {"item_id": f"item_{suffix}", "bundle_id": bundle_id, "object_key": object_key},
    )
    connection.execute(
        text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
        {"tenant_id": tenant_id},
    )
    validate_evidence_bundle(connection, bundle_id=bundle_id, validated_by=actor_id)
    return bundle_id


def test_migration_creates_core_schema_and_hardening(engine) -> None:
    with engine.connect() as connection:
        version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert version == "0014_oidc_sessions"
        for table in (
            "tenant",
            "actor",
            "knowledge_base",
            "document",
            "document_version",
            "chunk",
            "index_version",
            "job_run",
            "workflow_run",
            "job_stage",
            "idempotency_record",
            "approval_request",
            "approval_decision",
            "approval_gate",
            "evidence_bundle",
            "evidence_item",
            "evidence_validation_record",
            "reauthentication_proof",
            "verification_waiver",
            "quarantine_record",
            "config_change",
            "source_registry_change",
            "audit_event",
            "audit_outbox",
            "audit_head_anchor",
        ):
            exists = connection.execute(
                text("SELECT to_regclass(:name)"), {"name": table}
            ).scalar_one()
            assert exists is not None, table
        policies = connection.execute(
            text(
                """
                SELECT count(DISTINCT tablename) FROM pg_policies
                WHERE schemaname = 'public'
                """
            )
        ).scalar_one()
        assert policies >= 40


def test_audit_chain_outbox_anchor_and_immutability(engine) -> None:
    now = datetime(2026, 12, 27, 12, 0, 0, tzinfo=UTC)
    with engine.begin() as connection:
        seed_tenant_actors(connection, "tenant_audit", ["actor_audit"])
        first = append_audit_event(
            connection,
            tenant_id="tenant_audit",
            actor_id="actor_audit",
            action="test.first",
            object_type="doc",
            object_id="doc_1",
            outcome="ok",
            occurred_at=now,
        )
        second = append_audit_event(
            connection,
            tenant_id="tenant_audit",
            actor_id="actor_audit",
            action="test.second",
            object_type="doc",
            object_id="doc_2",
            outcome="ok",
            occurred_at=now + timedelta(seconds=1),
        )
        duplicate = append_audit_event(
            connection,
            tenant_id="tenant_audit",
            actor_id="actor_audit",
            action="test.first",
            object_type="doc",
            object_id="doc_1",
            outcome="ok",
            event_id=first["event_id"],
        )
        assert first["chain_seq"] == 1
        assert second["chain_seq"] == 2
        assert duplicate["event_hash"] == first["event_hash"]

        unanchored = verify_audit_chain(connection, "tenant_audit")
        assert unanchored["result"] == "pass"
        assert unanchored["anchor_status"] == "unanchored"
        assert unanchored["externally_anchored"] is False

        outbox_id = enqueue_audit_outbox(
            connection,
            tenant_id="tenant_audit",
            payload={
                "event_id": "evt_outbox_1",
                "occurred_at": now.isoformat(),
                "action": "test.outbox",
                "object_type": "doc",
                "object_id": "doc_3",
                "outcome": "ok",
            },
        )
        outbox_event = deliver_audit_outbox(connection, outbox_id)
        assert outbox_event is not None
        deliver_audit_outbox(connection, outbox_id)
        count = connection.execute(
            text("SELECT count(*) FROM audit_event WHERE tenant_id = 'tenant_audit'")
        ).scalar_one()
        assert count == 3

        private_key = Ed25519PrivateKey.generate()
        anchor = sign_audit_anchor(connection, tenant_id="tenant_audit", private_key=private_key)
        assert verify_audit_anchor(
            connection, anchor_id=anchor["anchor_id"], public_key=private_key.public_key()
        )
        anchored = verify_audit_chain(
            connection,
            "tenant_audit",
            anchor_id=anchor["anchor_id"],
            public_key=private_key.public_key(),
        )
        assert anchored["result"] == "pass"
        assert anchored["anchor_status"] == "db_anchored"
        assert anchored["externally_anchored"] is False

        external_anchor = sign_audit_anchor(
            connection,
            tenant_id="tenant_audit",
            private_key=private_key,
            anchor_method="external_store",
        )
        external = verify_audit_chain(
            connection,
            "tenant_audit",
            anchor_id=external_anchor["anchor_id"],
            public_key=private_key.public_key(),
        )
        assert external["anchor_status"] == "anchored_external"
        assert external["externally_anchored"] is True

        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text("UPDATE audit_event SET outcome = 'tampered' WHERE event_id = :id"),
                    {"id": first["event_id"]},
                )
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text("UPDATE audit_head_anchor SET head_hash = 'x' WHERE anchor_id = :id"),
                    {"id": anchor["anchor_id"]},
                )
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text("DELETE FROM audit_head_anchor WHERE anchor_id = :id"),
                    {"id": anchor["anchor_id"]},
                )


def test_audit_truncation_anchor_mismatch_and_tenant_safety(engine) -> None:
    now = datetime(2026, 12, 27, 13, 0, 0, tzinfo=UTC)
    with engine.begin() as connection:
        seed_tenant_actors(connection, "tenant_audit_t", ["actor_a"])
        seed_tenant_actors(connection, "tenant_audit_b", ["actor_b"])
        events = [
            append_audit_event(
                connection,
                tenant_id="tenant_audit_t",
                actor_id="actor_a",
                action=f"test.event{i}",
                object_type="doc",
                object_id=f"doc_{i}",
                outcome="ok",
                occurred_at=now + timedelta(seconds=i),
            )
            for i in range(3)
        ]
        private_key = Ed25519PrivateKey.generate()
        anchor = sign_audit_anchor(connection, tenant_id="tenant_audit_t", private_key=private_key)
        connection.execute(
            text("ALTER TABLE audit_event DISABLE TRIGGER audit_event_no_update_delete")
        )
        connection.execute(
            text("DELETE FROM audit_event WHERE event_id = :event_id"),
            {"event_id": events[2]["event_id"]},
        )
        connection.execute(
            text("ALTER TABLE audit_event ENABLE TRIGGER audit_event_no_update_delete")
        )
        truncated = verify_audit_chain(
            connection,
            "tenant_audit_t",
            anchor_id=anchor["anchor_id"],
            public_key=private_key.public_key(),
        )
        assert truncated["result"] == "mismatch"
        assert truncated["anchor_status"] == "anchor_mismatch"

        with pytest.raises(AuditError, match="already in use"):
            append_audit_event(
                connection,
                tenant_id="tenant_audit_b",
                actor_id="actor_b",
                action="cross.tenant.reuse",
                object_type="doc",
                object_id="doc_x",
                outcome="ok",
                event_id=events[0]["event_id"],
            )
        with pytest.raises(AuditError, match="tenant_id"):
            enqueue_audit_outbox(
                connection,
                tenant_id="tenant_audit_b",
                payload={
                    "event_id": "evt_cross_outbox",
                    "tenant_id": "tenant_audit_t",
                    "action": "test.outbox",
                    "object_type": "doc",
                    "object_id": "doc_x",
                    "outcome": "ok",
                },
            )
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO audit_outbox (
                            outbox_id, tenant_id, event_id, payload, status, attempts
                        ) VALUES (
                            'outbox_cross', 'tenant_audit_b', 'evt_cross_db',
                            CAST(:payload AS jsonb), 'pending', 0
                        )
                        """
                    ),
                    {"payload": '{"tenant_id": "tenant_audit_t", "event_id": "evt_cross_db"}'},
                )


def test_approval_quorum_reauth_proof_binding_and_gates(engine) -> None:
    now = datetime.now(UTC)
    with engine.begin() as connection:
        seed_tenant_actors(
            connection, "tenant_ap", ["req_ap", "approver1", "approver2", "approver3"]
        )
        grant_capability(connection, "tenant_ap", "approver1", "kb_admin", "approve.config_change")
        grant_capability(
            connection, "tenant_ap", "approver2", "tenant_admin", "approve.config_change"
        )
        connection.execute(
            text(
                "INSERT INTO actor_role (actor_id, role_code, scope_type, scope_id) "
                "VALUES ('approver3', 'kb_admin', 'tenant', 'tenant_ap') "
                "ON CONFLICT DO NOTHING"
            )
        )
        change_id, approval_id, _ = create_config_change_approval(
            connection,
            tenant_id="tenant_ap",
            suffix="ap",
            requester="req_ap",
            required_approvals=2,
            required_roles=["kb_admin", "tenant_admin"],
            expires_at=now + timedelta(hours=1),
        )
        add_gate(connection, approval_id, "gate_ok_config")

        self_proof = issue_proof(
            connection,
            tenant_id="tenant_ap",
            actor_id="req_ap",
            approval_id=approval_id,
            action_type="config_change",
            target_type="config_change",
            target_id=change_id,
        )
        with pytest.raises(ApprovalError, match="requester cannot decide"):
            record_decision(
                connection,
                approval_id=approval_id,
                approver_id="req_ap",
                approver_role="kb_admin",
                decision="approve",
                rationale="self",
                reauth_service=REAUTH,
                reauth_proof=self_proof,
                session_id="session-1",
            )

        no_cap_proof = issue_proof(
            connection,
            tenant_id="tenant_ap",
            actor_id="approver3",
            approval_id=approval_id,
            action_type="config_change",
            target_type="config_change",
            target_id=change_id,
        )
        with pytest.raises(ApprovalError, match="required capability"):
            record_decision(
                connection,
                approval_id=approval_id,
                approver_id="approver3",
                approver_role="kb_admin",
                decision="approve",
                rationale="no capability",
                reauth_service=REAUTH,
                reauth_proof=no_cap_proof,
                session_id="session-1",
            )

        proof1 = issue_proof(
            connection,
            tenant_id="tenant_ap",
            actor_id="approver1",
            approval_id=approval_id,
            action_type="config_change",
            target_type="config_change",
            target_id=change_id,
        )
        wrong_session_proof = issue_proof(
            connection,
            tenant_id="tenant_ap",
            actor_id="approver1",
            approval_id=approval_id,
            action_type="config_change",
            target_type="config_change",
            target_id=change_id,
            session_id="session-2",
        )
        with pytest.raises(ReauthError):
            record_decision(
                connection,
                approval_id=approval_id,
                approver_id="approver1",
                approver_role="kb_admin",
                decision="approve",
                rationale="wrong session",
                reauth_service=REAUTH,
                reauth_proof=wrong_session_proof,
                session_id="session-1",
            )
        first = record_decision(
            connection,
            approval_id=approval_id,
            approver_id="approver1",
            approver_role="kb_admin",
            decision="approve",
            rationale="reviewed",
            reauth_service=REAUTH,
            reauth_proof=proof1,
            session_id="session-1",
        )
        assert first["state"] == "pending"
        with pytest.raises(ApprovalError, match="already decided"):
            record_decision(
                connection,
                approval_id=approval_id,
                approver_id="approver1",
                approver_role="kb_admin",
                decision="approve",
                rationale="duplicate",
                reauth_service=REAUTH,
                reauth_proof=proof1,
                session_id="session-1",
            )
        with pytest.raises(ReauthError, match="already been used"):
            REAUTH.consume(
                connection,
                token=proof1,
                tenant_id="tenant_ap",
                actor_id="approver1",
                session_id="session-1",
                purpose=approval_purpose(approval_id, "config_change", "config_change", change_id),
                decision_id="dec_replay",
            )
        proof2 = issue_proof(
            connection,
            tenant_id="tenant_ap",
            actor_id="approver2",
            approval_id=approval_id,
            action_type="config_change",
            target_type="config_change",
            target_id=change_id,
        )
        second = record_decision(
            connection,
            approval_id=approval_id,
            approver_id="approver2",
            approver_role="tenant_admin",
            decision="approve",
            rationale="reviewed",
            reauth_service=REAUTH,
            reauth_proof=proof2,
            session_id="session-1",
        )
        assert second["state"] == "approved"
        valid = assert_approval_valid(
            connection,
            approval_id=approval_id,
            action_type="config_change",
            target_type="config_change",
            target_id=change_id,
            environment="development",
        )
        assert valid["state"] == "approved"
        with pytest.raises(ApprovalError, match="binding mismatch"):
            assert_approval_valid(
                connection,
                approval_id=approval_id,
                action_type="config_change",
                target_type="config_change",
                target_id=change_id,
                environment="production",
            )
        invalidated = invalidate_approval(
            connection, approval_id=approval_id, reason="target changed", actor_id="req_ap"
        )
        assert invalidated["state"] == "invalidated"
        with pytest.raises(ApprovalError, match="not approved"):
            assert_approval_valid(
                connection,
                approval_id=approval_id,
                action_type="config_change",
                target_type="config_change",
                target_id=change_id,
                environment="development",
            )


def test_failed_gate_expired_request_and_forged_state_rejected(engine) -> None:
    now = datetime.now(UTC)
    with engine.begin() as connection:
        seed_tenant_actors(connection, "tenant_block", ["req_b", "approver_b"])
        grant_capability(
            connection, "tenant_block", "approver_b", "kb_admin", "approve.config_change"
        )
        change_id, approval_id, _ = create_config_change_approval(
            connection,
            tenant_id="tenant_block",
            suffix="block",
            requester="req_b",
            expires_at=now + timedelta(hours=1),
        )
        add_gate(connection, approval_id, "gate_fail_block", result="fail")
        proof = issue_proof(
            connection,
            tenant_id="tenant_block",
            actor_id="approver_b",
            approval_id=approval_id,
            action_type="config_change",
            target_type="config_change",
            target_id=change_id,
        )
        result = record_decision(
            connection,
            approval_id=approval_id,
            approver_id="approver_b",
            approver_role="kb_admin",
            decision="approve",
            rationale="approve but gate failed",
            reauth_service=REAUTH,
            reauth_proof=proof,
            session_id="session-1",
        )
        assert result["state"] == "pending"

        # Direct state forgery and binding mutation fail at the database.
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text("UPDATE approval_request SET state = 'approved' WHERE approval_id = :id"),
                    {"id": approval_id},
                )
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO approval_request (
                            approval_id, tenant_id, action_type, target_type, target_id,
                            required_approvals, approval_policy_version, binding_digest,
                            requested_by, expires_at, state
                        ) VALUES (
                            'forged_apr', 'tenant_block', 'config_change', 'config_change',
                            'x', 1, 'p', 'd', 'req_b', now() + interval '1 hour', 'approved'
                        )
                        """
                    )
                )
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text(
                        "UPDATE approval_request SET binding_digest = 'tampered' "
                        "WHERE approval_id = :id"
                    ),
                    {"id": approval_id},
                )
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO approval_decision (
                            decision_id, approval_id, approver_id, decision,
                            rationale, reauthenticated_at, reauth_proof_id
                        ) VALUES (
                            'dec_forged', :approval_id, 'approver_b', 'approve',
                            'forged', now(), NULL
                        )
                        """
                    ),
                    {"approval_id": approval_id},
                )

        # Gate tampering is impossible: result updates and gate deletion fail.
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text("UPDATE gate_result SET result = 'pass' WHERE gate_id = 'gate_fail_block'")
                )
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text(
                        "DELETE FROM approval_gate WHERE approval_id = :id "
                        "AND gate_id = 'gate_fail_block'"
                    ),
                    {"id": approval_id},
                )
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text(
                        "UPDATE approval_gate SET gate_id = 'gate_other' "
                        "WHERE approval_id = :id AND gate_id = 'gate_fail_block'"
                    ),
                    {"id": approval_id},
                )

        # Expired approval: request created already expired relative to actual time.
        expired_change, expired_approval, _ = create_config_change_approval(
            connection,
            tenant_id="tenant_block",
            suffix="expire",
            requester="req_b",
            requested_at=now - timedelta(seconds=20),
            expires_at=now - timedelta(seconds=10),
        )
        add_gate(connection, expired_approval, "gate_ok_expire")
        expired_proof = issue_proof(
            connection,
            tenant_id="tenant_block",
            actor_id="approver_b",
            approval_id=expired_approval,
            action_type="config_change",
            target_type="config_change",
            target_id=expired_change,
        )
        with pytest.raises(ApprovalError, match="expired"):
            record_decision(
                connection,
                approval_id=expired_approval,
                approver_id="approver_b",
                approver_role="kb_admin",
                decision="approve",
                rationale="too late",
                reauth_service=REAUTH,
                reauth_proof=expired_proof,
                session_id="session-1",
            )


def test_capability_scope_mismatch_rejected_and_matching_scope_allowed(engine) -> None:
    now = datetime.now(UTC)
    with engine.begin() as connection:
        seed_tenant_actors(connection, "tenant_scope", ["req_s", "approver_s"])
        grant_capability(
            connection,
            "tenant_scope",
            "approver_s",
            "kb_admin",
            "approve.config_change",
            scope_type="knowledge_base",
            scope_id="kb_other",
        )
        change_id, approval_id, _ = create_config_change_approval(
            connection,
            tenant_id="tenant_scope",
            suffix="scope",
            requester="req_s",
            scope_type="knowledge_base",
            scope_id="kb_target",
            expires_at=now + timedelta(hours=1),
        )
        add_gate(connection, approval_id, "gate_scope_ok")
        proof = issue_proof(
            connection,
            tenant_id="tenant_scope",
            actor_id="approver_s",
            approval_id=approval_id,
            action_type="config_change",
            target_type="config_change",
            target_id=change_id,
        )
        with pytest.raises(ApprovalError, match="target scope"):
            record_decision(
                connection,
                approval_id=approval_id,
                approver_id="approver_s",
                decision="approve",
                rationale="wrong scope",
                reauth_service=REAUTH,
                reauth_proof=proof,
                session_id="session-1",
            )
        grant_capability(
            connection,
            "tenant_scope",
            "approver_s",
            "kb_admin",
            "approve.config_change",
            scope_type="knowledge_base",
            scope_id="kb_target",
        )
        proof2 = issue_proof(
            connection,
            tenant_id="tenant_scope",
            actor_id="approver_s",
            approval_id=approval_id,
            action_type="config_change",
            target_type="config_change",
            target_id=change_id,
        )
        approved = record_decision(
            connection,
            approval_id=approval_id,
            approver_id="approver_s",
            decision="approve",
            rationale="matching scope",
            reauth_service=REAUTH,
            reauth_proof=proof2,
            session_id="session-1",
        )
        assert approved["state"] == "approved"


def test_cross_tenant_references_rejected(engine) -> None:
    now = datetime.now(UTC)
    with engine.begin() as connection:
        seed_tenant_actors(connection, "tenant_x", ["req_x"])
        seed_tenant_actors(connection, "tenant_y", ["req_y"])
        connection.execute(
            text(
                "INSERT INTO release_candidate (release_candidate_id, tenant_id, name) "
                "VALUES ('rc_y', 'tenant_y', 'candidate Y')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO evidence_bundle (bundle_id, tenant_id, manifest_digest) "
                "VALUES ('bundle_y', 'tenant_y', 'digest_y')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO document (doc_id, tenant_id, data_classification, title) "
                "VALUES ('doc_y', 'tenant_y', 'production', 'Y doc')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO quarantine_record (quarantine_id, doc_id, reason_code, state) "
                "VALUES ('q_y', 'doc_y', 'parse_failed', 'open')"
            )
        )
        with pytest.raises(ApprovalError, match="requester"):
            create_approval_request(
                connection,
                approval_id="apr_bad_req",
                tenant_id="tenant_x",
                action_type="config_change",
                target_type="config_change",
                target_id="change_x",
                requested_by="req_y",
                expires_at=now + timedelta(hours=1),
                required_approvals=1,
                approval_policy_version="test-policy-v1",
                proposed_action=config_snapshot(change_id="change_x", tenant_id="tenant_x"),
            )
        with pytest.raises(ApprovalError, match="release candidate"):
            create_approval_request(
                connection,
                approval_id="apr_bad_rc",
                tenant_id="tenant_x",
                action_type="config_change",
                target_type="config_change",
                target_id="change_x",
                release_candidate_id="rc_y",
                requested_by="req_x",
                expires_at=now + timedelta(hours=1),
                required_approvals=1,
                approval_policy_version="test-policy-v1",
                proposed_action=config_snapshot(change_id="change_x", tenant_id="tenant_x"),
            )
        with pytest.raises(ApprovalError, match="evidence bundle"):
            create_approval_request(
                connection,
                approval_id="apr_bad_ev",
                tenant_id="tenant_x",
                action_type="config_change",
                target_type="config_change",
                target_id="change_x",
                evidence_bundle_id="bundle_y",
                requested_by="req_x",
                expires_at=now + timedelta(hours=1),
                required_approvals=1,
                approval_policy_version="test-policy-v1",
                proposed_action=config_snapshot(change_id="change_x", tenant_id="tenant_x"),
            )
        with pytest.raises(ApprovalError, match="another tenant"):
            create_approval_request(
                connection,
                approval_id="apr_bad_quarantine",
                tenant_id="tenant_x",
                action_type="quarantine_release",
                target_type="quarantine_record",
                target_id="q_y",
                requested_by="req_x",
                expires_at=now + timedelta(hours=1),
                required_approvals=1,
                approval_policy_version="test-policy-v1",
                proposed_action={
                    "quarantine_id": "q_y",
                    "tenant_id": "tenant_y",
                    "doc_id": "doc_y",
                },
            )


def test_platform_source_change_explicit_scope_and_config_application_binding(engine) -> None:
    now = datetime.now(UTC)
    with engine.begin() as connection:
        seed_tenant_actors(connection, "tenant_plat", ["req_p", "approver_p"])
        grant_capability(
            connection,
            "tenant_plat",
            "approver_p",
            "kb_admin",
            "approve.source_registry_change",
        )
        connection.execute(
            text(
                """
                INSERT INTO source (
                    source_id, scope, tenant_id, name, canonical_location, pinned_policy
                ) VALUES (
                    'src_platform', 'platform', NULL, 'Platform source',
                    'https://example.invalid/source', 'hold'
                )
                """
            )
        )
        change_id = "change_platform_1"
        approval_id = "apr_platform_1"
        snapshot = {
            "change_id": change_id,
            "scope": "platform",
            "tenant_id": None,
            "source_id": "src_platform",
            "change_type": "disable",
            "before_digest": "before",
            "after_digest": "after",
        }
        create_approval_request(
            connection,
            approval_id=approval_id,
            tenant_id="tenant_plat",
            action_type="source_registry_change",
            target_type="source_registry_change",
            target_id=change_id,
            requested_by="req_p",
            expires_at=now + timedelta(hours=1),
            required_approvals=1,
            required_roles=[],
            approval_policy_version="test-policy-v1",
            proposed_action=snapshot,
        )
        connection.execute(
            text(
                """
                INSERT INTO source_registry_change (
                    change_id, source_id, change_type, before_digest, after_digest,
                    requested_by, approval_id, state, scope, tenant_id
                ) VALUES (
                    :change_id, 'src_platform', 'disable', 'before', 'after',
                    'req_p', :approval_id, 'pending_approval', 'platform', NULL
                )
                """
            ),
            {"change_id": change_id, "approval_id": approval_id},
        )
        add_gate(connection, approval_id, "gate_platform_ok")
        proof = issue_proof(
            connection,
            tenant_id="tenant_plat",
            actor_id="approver_p",
            approval_id=approval_id,
            action_type="source_registry_change",
            target_type="source_registry_change",
            target_id=change_id,
        )
        decision = record_decision(
            connection,
            approval_id=approval_id,
            approver_id="approver_p",
            decision="approve",
            rationale="platform source change reviewed",
            reauth_service=REAUTH,
            reauth_proof=proof,
            session_id="session-1",
        )
        assert decision["state"] == "approved"
        connection.execute(
            text("UPDATE source_registry_change SET state = 'applied' WHERE change_id = :id"),
            {"id": change_id},
        )
        applied = connection.execute(
            text("SELECT state FROM source_registry_change WHERE change_id = :id"),
            {"id": change_id},
        ).scalar_one()
        assert applied == "applied"

        # A tenant-scoped change from another tenant is rejected by target validation.
        seed_tenant_actors(connection, "tenant_other", ["req_o"])
        connection.execute(
            text(
                """
                INSERT INTO source (
                    source_id, scope, tenant_id, name, canonical_location, pinned_policy
                ) VALUES (
                    'src_other', 'tenant', 'tenant_other', 'Other source',
                    'https://example.invalid/other', 'hold'
                )
                """
            )
        )
        create_approval_request(
            connection,
            approval_id="apr_other_own",
            tenant_id="tenant_other",
            action_type="source_registry_change",
            target_type="source_registry_change",
            target_id="change_other",
            requested_by="req_o",
            expires_at=now + timedelta(hours=1),
            required_approvals=1,
            required_roles=[],
            approval_policy_version="test-policy-v1",
            proposed_action={
                "change_id": "change_other",
                "scope": "tenant",
                "tenant_id": "tenant_other",
                "source_id": "src_other",
                "change_type": "disable",
                "before_digest": "before",
                "after_digest": "after",
            },
        )
        connection.execute(
            text(
                """
                INSERT INTO source_registry_change (
                    change_id, source_id, change_type, before_digest, after_digest,
                    requested_by, approval_id, state, scope, tenant_id
                ) VALUES (
                    'change_other', 'src_other', 'disable', 'before', 'after',
                    'req_o', 'apr_other_own', 'pending_approval', 'tenant', 'tenant_other'
                )
                """
            )
        )
        with pytest.raises(ApprovalError, match="another tenant"):
            create_approval_request(
                connection,
                approval_id="apr_foreign_change",
                tenant_id="tenant_plat",
                action_type="source_registry_change",
                target_type="source_registry_change",
                target_id="change_other",
                requested_by="req_p",
                expires_at=now + timedelta(hours=1),
                required_approvals=1,
                required_roles=[],
                approval_policy_version="test-policy-v1",
                proposed_action={
                    "change_id": "change_other",
                    "scope": "tenant",
                    "tenant_id": "tenant_other",
                    "source_id": "src_other",
                    "change_type": "disable",
                    "before_digest": "before",
                    "after_digest": "after",
                },
            )


def test_binding_change_invalidates_approval_and_blocks_application(engine) -> None:
    now = datetime.now(UTC)
    with engine.begin() as connection:
        seed_tenant_actors(connection, "tenant_bind", ["req_bi", "approver_bi"])
        grant_capability(
            connection, "tenant_bind", "approver_bi", "kb_admin", "approve.config_change"
        )
        change_id, approval_id, _ = create_config_change_approval(
            connection,
            tenant_id="tenant_bind",
            suffix="bind",
            requester="req_bi",
            expires_at=now + timedelta(hours=1),
        )
        add_gate(connection, approval_id, "gate_bind_ok")
        proof = issue_proof(
            connection,
            tenant_id="tenant_bind",
            actor_id="approver_bi",
            approval_id=approval_id,
            action_type="config_change",
            target_type="config_change",
            target_id=change_id,
        )
        assert (
            record_decision(
                connection,
                approval_id=approval_id,
                approver_id="approver_bi",
                decision="approve",
                rationale="approved",
                reauth_service=REAUTH,
                reauth_proof=proof,
                session_id="session-1",
            )["state"]
            == "approved"
        )
        connection.execute(
            text("UPDATE config_change SET old_digest = 'old_changed' WHERE change_id = :id"),
            {"id": change_id},
        )
        assert invalidate_if_binding_changed(connection, approval_id=approval_id) is True
        state = connection.execute(
            text("SELECT state FROM approval_request WHERE approval_id = :id"),
            {"id": approval_id},
        ).scalar_one()
        assert state == "invalidated"
        with pytest.raises(ApprovalError, match="not approved"):
            assert_approval_valid(
                connection,
                approval_id=approval_id,
                action_type="config_change",
                target_type="config_change",
                target_id=change_id,
                environment="development",
            )
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text("UPDATE config_change SET state = 'applied' WHERE change_id = :id"),
                    {"id": change_id},
                )


def test_evidence_validation_and_quarantine_release_rules(engine) -> None:
    now = datetime.now(UTC)
    with engine.begin() as connection:
        seed_tenant_actors(connection, "tenant_am01", ["req_am", "approver_am"])
        grant_capability(
            connection, "tenant_am01", "approver_am", "kb_admin", "approve.quarantine_release"
        )
        bundle_id = create_validated_bundle(connection, "tenant_am01", "approver_am", "am")
        bundle_state = connection.execute(
            text("SELECT completeness_state FROM evidence_bundle WHERE bundle_id = :id"),
            {"id": bundle_id},
        ).scalar_one()
        assert bundle_state == "validated"
        connection.execute(
            text(
                "INSERT INTO document (doc_id, tenant_id, data_classification, title) "
                "VALUES ('doc_am', 'tenant_am01', 'production', 'AM doc')"
            )
        )
        snapshot = {
            "quarantine_id": "q_am",
            "tenant_id": "tenant_am01",
            "doc_id": "doc_am",
            "doc_version_id": None,
            "snapshot_page_id": None,
            "item_id": None,
            "reason_code": "parse_failed",
        }
        create_approval_request(
            connection,
            approval_id="apr_quarantine_1",
            tenant_id="tenant_am01",
            action_type="quarantine_release",
            target_type="quarantine_record",
            target_id="q_am",
            environment="development",
            evidence_bundle_id=bundle_id,
            requested_by="req_am",
            expires_at=now + timedelta(hours=1),
            required_approvals=1,
            required_roles=[],
            approval_policy_version="test-policy-v1",
            proposed_action=snapshot,
        )
        connection.execute(
            text(
                "INSERT INTO quarantine_record "
                "(quarantine_id, doc_id, reason_code, state, approval_id) "
                "VALUES ('q_am', 'doc_am', 'parse_failed', 'open', 'apr_quarantine_1')"
            )
        )
        proof = issue_proof(
            connection,
            tenant_id="tenant_am01",
            actor_id="approver_am",
            approval_id="apr_quarantine_1",
            action_type="quarantine_release",
            target_type="quarantine_record",
            target_id="q_am",
        )
        decision = record_decision(
            connection,
            approval_id="apr_quarantine_1",
            approver_id="approver_am",
            decision="approve",
            rationale="validated evidence",
            reauth_service=REAUTH,
            reauth_proof=proof,
            session_id="session-1",
        )
        assert decision["state"] == "approved"
        connection.execute(
            text("UPDATE quarantine_record SET state = 'released' WHERE quarantine_id = 'q_am'")
        )

        # Invalid evidence validation paths.
        connection.execute(
            text(
                "INSERT INTO evidence_bundle (bundle_id, tenant_id, manifest_digest) "
                "VALUES ('bundle_empty', 'tenant_am01', 'digest_empty')"
            )
        )
        with pytest.raises(EvidenceValidationError):
            with connection.begin_nested():
                validate_evidence_bundle(
                    connection, bundle_id="bundle_empty", validated_by="approver_am"
                )
        connection.execute(
            text(
                "INSERT INTO evidence_bundle (bundle_id, tenant_id, manifest_digest) "
                "VALUES ('bundle_bad_ref', 'tenant_am01', 'digest_bad')"
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO evidence_item (
                    item_id, bundle_id, item_type, ref_type, ref_id
                ) VALUES (
                    'item_bad_ref', 'bundle_bad_ref', 'audit_event', 'audit_event', 'missing_event'
                )
                """
            )
        )
        connection.execute(text("SELECT set_config('app.tenant_id', 'tenant_am01', true)"))
        with pytest.raises(EvidenceValidationError):
            with connection.begin_nested():
                validate_evidence_bundle(
                    connection, bundle_id="bundle_bad_ref", validated_by="approver_am"
                )
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text(
                        "UPDATE evidence_bundle SET completeness_state = 'validated' "
                        "WHERE bundle_id = 'bundle_empty'"
                    )
                )
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text("UPDATE evidence_item SET validated = true WHERE item_id = 'item_bad_ref'")
                )
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text(
                        "UPDATE evidence_validation_record SET result = 'pass' "
                        "WHERE bundle_id = :id"
                    ),
                    {"id": bundle_id},
                )
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text("DELETE FROM evidence_item WHERE bundle_id = :id"),
                    {"id": bundle_id},
                )


def test_quarantine_release_requires_validated_evidence(engine) -> None:
    now = datetime.now(UTC)
    with engine.begin() as connection:
        seed_tenant_actors(connection, "tenant_q2", ["req_q", "approver_q"])
        grant_capability(
            connection, "tenant_q2", "approver_q", "kb_admin", "approve.quarantine_release"
        )
        connection.execute(
            text(
                "INSERT INTO evidence_bundle (bundle_id, tenant_id, manifest_digest) "
                "VALUES ('bundle_pending', 'tenant_q2', 'digest_pending')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO document (doc_id, tenant_id, data_classification, title) "
                "VALUES ('doc_q2', 'tenant_q2', 'production', 'Q2 doc')"
            )
        )
        snapshot = {
            "quarantine_id": "q_pending",
            "tenant_id": "tenant_q2",
            "doc_id": "doc_q2",
            "doc_version_id": None,
            "snapshot_page_id": None,
            "item_id": None,
            "reason_code": "parse_failed",
        }
        create_approval_request(
            connection,
            approval_id="apr_q_pending",
            tenant_id="tenant_q2",
            action_type="quarantine_release",
            target_type="quarantine_record",
            target_id="q_pending",
            environment="development",
            evidence_bundle_id="bundle_pending",
            requested_by="req_q",
            expires_at=now + timedelta(hours=1),
            required_approvals=1,
            required_roles=[],
            approval_policy_version="test-policy-v1",
            proposed_action=snapshot,
        )
        connection.execute(
            text(
                "INSERT INTO quarantine_record "
                "(quarantine_id, doc_id, reason_code, state, approval_id) "
                "VALUES ('q_pending', 'doc_q2', 'parse_failed', 'open', 'apr_q_pending')"
            )
        )
        proof = issue_proof(
            connection,
            tenant_id="tenant_q2",
            actor_id="approver_q",
            approval_id="apr_q_pending",
            action_type="quarantine_release",
            target_type="quarantine_record",
            target_id="q_pending",
        )
        assert (
            record_decision(
                connection,
                approval_id="apr_q_pending",
                approver_id="approver_q",
                decision="approve",
                rationale="approved",
                reauth_service=REAUTH,
                reauth_proof=proof,
                session_id="session-1",
            )["state"]
            == "approved"
        )
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text(
                        "UPDATE quarantine_record SET state = 'released' "
                        "WHERE quarantine_id = 'q_pending'"
                    )
                )


def test_verification_waiver_requires_valid_binding_and_unexpired_approval(engine) -> None:
    now = datetime.now(UTC).replace(microsecond=0)
    with engine.begin() as connection:
        seed_tenant_actors(connection, "tenant_w", ["req_w", "approver_w"])
        grant_capability(
            connection, "tenant_w", "approver_w", "kb_admin", "approve.verification_waiver"
        )
        connection.execute(
            text(
                "INSERT INTO release_candidate (release_candidate_id, tenant_id, name) "
                "VALUES ('rc_w', 'tenant_w', 'candidate')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO release (release_id, tenant_id, candidate_id, environment, status) "
                "VALUES ('rel_w', 'tenant_w', 'rc_w', 'development', 'pending')"
            )
        )
        waiver_expires = now + timedelta(hours=1)
        snapshot = {
            "waiver_id": "w_bound",
            "tenant_id": "tenant_w",
            "release_id": "rel_w",
            "failed_check_ref": "gate_fail_ref",
            "check_type": "quality",
            "rationale": "time-boxed waiver",
            "granted_at": now.isoformat().replace("+00:00", "Z"),
            "expires_at": waiver_expires.isoformat().replace("+00:00", "Z"),
        }
        create_approval_request(
            connection,
            approval_id="apr_waiver_bound",
            tenant_id="tenant_w",
            action_type="verification_waiver",
            target_type="verification_waiver",
            target_id="w_bound",
            environment="development",
            requested_by="req_w",
            expires_at=now + timedelta(hours=1),
            required_approvals=1,
            required_roles=[],
            approval_policy_version="test-policy-v1",
            proposed_action=snapshot,
        )
        connection.execute(
            text(
                """
                INSERT INTO verification_waiver (
                    waiver_id, tenant_id, release_id, approval_id, failed_check_ref,
                    check_type, rationale, granted_at, expires_at, state
                ) VALUES (
                    'w_bound', 'tenant_w', 'rel_w', 'apr_waiver_bound', 'gate_fail_ref',
                    'quality', 'time-boxed waiver', :granted, :expires, 'requested'
                )
                """
            ),
            {"granted": now, "expires": waiver_expires},
        )
        proof = issue_proof(
            connection,
            tenant_id="tenant_w",
            actor_id="approver_w",
            approval_id="apr_waiver_bound",
            action_type="verification_waiver",
            target_type="verification_waiver",
            target_id="w_bound",
        )
        assert (
            record_decision(
                connection,
                approval_id="apr_waiver_bound",
                approver_id="approver_w",
                decision="approve",
                rationale="waiver approved",
                reauth_service=REAUTH,
                reauth_proof=proof,
                session_id="session-1",
            )["state"]
            == "approved"
        )
        connection.execute(
            text("UPDATE verification_waiver SET state = 'active' WHERE waiver_id = 'w_bound'")
        )
        # Duplicate active waiver is rejected by the unique active index/trigger.
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO verification_waiver (
                            waiver_id, tenant_id, release_id, approval_id, failed_check_ref,
                            check_type, rationale, granted_at, expires_at, state
                        ) VALUES (
                            'w_dup', 'tenant_w', 'rel_w', 'apr_waiver_bound', 'gate_fail_ref',
                            'quality', 'duplicate active', :granted, :expires, 'active'
                        )
                        """
                    ),
                    {"granted": now, "expires": waiver_expires},
                )

        # Approved waiver with expiring approval cannot be activated after expiry.
        connection.execute(
            text(
                """
                INSERT INTO release (
                    release_id, tenant_id, candidate_id, environment, status
                ) VALUES (
                    'rel_w2', 'tenant_w', 'rc_w', 'development', 'pending'
                )
                """
            )
        )
        short_expires = datetime.now(UTC).replace(microsecond=0) + timedelta(seconds=1)
        snapshot2 = {
            "waiver_id": "w_short",
            "tenant_id": "tenant_w",
            "release_id": "rel_w2",
            "failed_check_ref": "gate_fail_ref",
            "check_type": "quality",
            "rationale": "short approval",
            "granted_at": now.isoformat().replace("+00:00", "Z"),
            "expires_at": (now + timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
        }
        create_approval_request(
            connection,
            approval_id="apr_waiver_short",
            tenant_id="tenant_w",
            action_type="verification_waiver",
            target_type="verification_waiver",
            target_id="w_short",
            environment="development",
            requested_by="req_w",
            expires_at=short_expires,
            required_approvals=1,
            required_roles=[],
            approval_policy_version="test-policy-v1",
            proposed_action=snapshot2,
        )
        connection.execute(
            text(
                """
                INSERT INTO verification_waiver (
                    waiver_id, tenant_id, release_id, approval_id, failed_check_ref,
                    check_type, rationale, granted_at, expires_at, state
                ) VALUES (
                    'w_short', 'tenant_w', 'rel_w2', 'apr_waiver_short', 'gate_fail_ref',
                    'quality', 'short approval', :granted, :expires, 'requested'
                )
                """
            ),
            {"granted": now, "expires": waiver_expires},
        )
        proof2 = issue_proof(
            connection,
            tenant_id="tenant_w",
            actor_id="approver_w",
            approval_id="apr_waiver_short",
            action_type="verification_waiver",
            target_type="verification_waiver",
            target_id="w_short",
        )
        assert (
            record_decision(
                connection,
                approval_id="apr_waiver_short",
                approver_id="approver_w",
                decision="approve",
                rationale="approved",
                reauth_service=REAUTH,
                reauth_proof=proof2,
                session_id="session-1",
            )["state"]
            == "approved"
        )
        import time

        time.sleep(1.2)
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text(
                        "UPDATE verification_waiver SET state = 'active' "
                        "WHERE waiver_id = 'w_short'"
                    )
                )


def test_reauth_proof_is_short_lived_and_expired_proof_is_rejected(engine) -> None:
    with engine.begin() as connection:
        seed_tenant_actors(connection, "tenant_reauth_exp", ["actor_exp"])
        token = REAUTH.issue(
            connection,
            tenant_id="tenant_reauth_exp",
            actor_id="actor_exp",
            session_id="session-exp",
            purpose="approval:test",
            ttl_seconds=1,
        )
        import time

        time.sleep(1.2)
        with pytest.raises(ReauthError, match="expired"):
            REAUTH.consume(
                connection,
                token=token,
                tenant_id="tenant_reauth_exp",
                actor_id="actor_exp",
                session_id="session-exp",
                purpose="approval:test",
                decision_id="dec_expired",
            )


def test_rls_fail_closed_and_rag_app_least_privilege(engine) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO tenant (tenant_id, name) VALUES "
                "('tenant_rls_1', 'A'), ('tenant_rls_2', 'B')"
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO knowledge_base (kb_id, tenant_id, name, data_classification)
                VALUES ('kb_a', 'tenant_rls_1', 'A KB', 'production'),
                       ('kb_b', 'tenant_rls_2', 'B KB', 'production')
                """
            )
        )
        connection.execute(
            text(
                "INSERT INTO document (doc_id, tenant_id, data_classification, title) VALUES "
                "('doc_a', 'tenant_rls_1', 'production', 'A'), "
                "('doc_b', 'tenant_rls_2', 'production', 'B')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO document_kb (doc_id, kb_id) "
                "VALUES ('doc_a', 'kb_a'), ('doc_b', 'kb_b')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO source "
                "(source_id, scope, tenant_id, name, canonical_location, pinned_policy) "
                "VALUES "
                "('src_plate', 'platform', NULL, 'Platform', "
                "'https://example.invalid/p', 'hold'), "
                "('src_a', 'tenant', 'tenant_rls_1', 'A source', "
                "'https://example.invalid/a', 'hold'), "
                "('src_b', 'tenant', 'tenant_rls_2', 'B source', "
                "'https://example.invalid/b', 'hold')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO role (role_code, display_name) VALUES ('kb_admin', 'kb_admin') "
                "ON CONFLICT DO NOTHING"
            )
        )
        connection.execute(
            text(
                "INSERT INTO capability (capability_code, category) "
                "VALUES ('approve.config_change', 'approval') ON CONFLICT DO NOTHING"
            )
        )
        connection.execute(
            text(
                "INSERT INTO role_capability (role_code, capability_code) "
                "VALUES ('kb_admin', 'approve.config_change') ON CONFLICT DO NOTHING"
            )
        )

    # Tenant-scoped read sees only the tenant's rows, including child-table RLS.
    with engine.begin() as connection:
        connection.execute(text("SET LOCAL ROLE rag_app"))
        connection.execute(text("SELECT set_config('app.tenant_id', 'tenant_rls_1', true)"))
        assert connection.execute(
            text("SELECT kb_id FROM knowledge_base ORDER BY kb_id")
        ).scalars().all() == ["kb_a"]
        assert connection.execute(
            text("SELECT doc_id FROM document_kb ORDER BY doc_id")
        ).scalars().all() == ["doc_a"]
        sources = (
            connection.execute(
                text(
                    "SELECT source_id FROM source "
                    "WHERE source_id IN ('src_a', 'src_b', 'src_plate') ORDER BY source_id"
                )
            )
            .scalars()
            .all()
        )
        assert sources == ["src_a", "src_plate"]
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text(
                        "INSERT INTO knowledge_base (kb_id, tenant_id, name, data_classification) "
                        "VALUES ('kb_c', 'tenant_rls_2', 'C KB', 'production')"
                    )
                )

    # Missing tenant context fails closed for direct and platform/child tables.
    with engine.begin() as connection:
        connection.execute(text("SET LOCAL ROLE rag_app"))
        assert connection.execute(text("SELECT count(*) FROM knowledge_base")).scalar_one() == 0
        assert connection.execute(text("SELECT count(*) FROM source")).scalar_one() == 0
        assert connection.execute(text("SELECT count(*) FROM document_kb")).scalar_one() == 0
        assert connection.execute(text("SELECT count(*) FROM tenant")).scalar_one() == 0

    # rag_app has no write privileges on role/capability, approval, evidence,
    # gate or audit-anchor security tables (privilege escalation and forgery blocked).
    denied_statements = [
        "UPDATE role_capability SET capability_code = capability_code",
        "INSERT INTO actor_capability (actor_id, capability_code, scope_type, scope_id) "
        "VALUES ('x', 'approve.config_change', 'tenant', 'tenant_rls_1')",
        "INSERT INTO approval_request (approval_id) VALUES ('x')",
        "UPDATE approval_request SET state = 'approved'",
        "INSERT INTO approval_decision (decision_id) VALUES ('x')",
        "INSERT INTO approval_gate (approval_id, gate_id) VALUES ('x', 'y')",
        "UPDATE gate_result SET result = 'pass'",
        "UPDATE evidence_bundle SET completeness_state = 'validated'",
        "INSERT INTO evidence_validation_record (validation_id) VALUES ('x')",
        "UPDATE audit_head_anchor SET head_hash = 'x'",
        "DELETE FROM audit_event",
    ]
    for statement in denied_statements:
        with engine.begin() as connection:
            connection.execute(text("SET LOCAL ROLE rag_app"))
            connection.execute(text("SELECT set_config('app.tenant_id', 'tenant_rls_1', true)"))
            with pytest.raises(DBAPIError):
                with connection.begin_nested():
                    connection.execute(text(statement))
