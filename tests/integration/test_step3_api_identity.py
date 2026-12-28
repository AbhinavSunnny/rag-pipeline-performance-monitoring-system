from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from testcontainers.community.postgres import PostgresContainer

from backend.api.app import create_app
from backend.api.auth import DevOidcIssuer, JwtValidator
from backend.db.approvals import add_approval_gate, create_approval_request
from backend.db.reauth import approval_purpose
from rag.config import Settings

ROOT = Path(__file__).resolve().parents[2]
ISSUER = "http://127.0.0.1:8765/dev-issuer"
AUDIENCE = "rag-platform-api"
TEST_SECRET = "test-reauth-hmac-secret-0123456789abcdef"  # noqa: S105 - test-only fixture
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


@pytest.fixture(scope="module")
def issuer() -> DevOidcIssuer:
    return DevOidcIssuer(issuer=ISSUER, audience=AUDIENCE)


@pytest.fixture(scope="module")
def validator(issuer: DevOidcIssuer) -> JwtValidator:
    return JwtValidator(keys={issuer.kid: issuer.public_key}, issuer=ISSUER, audience=AUDIENCE)


@pytest.fixture(scope="module", autouse=True)
def seeded_identity(engine) -> None:
    with engine.begin() as connection:
        for tenant_id, name in (("tenant_api", "API Tenant"), ("tenant_api_b", "Other Tenant")):
            connection.execute(
                text("INSERT INTO tenant (tenant_id, name) VALUES (:id, :name)"),
                {"id": tenant_id, "name": name},
            )
        connection.execute(
            text(
                """
                INSERT INTO actor (actor_id, tenant_id, actor_type, display_name, status)
                VALUES
                    ('actor_api_req', 'tenant_api', 'person', 'Requester', 'active'),
                    ('actor_api_approver', 'tenant_api', 'person', 'Approver', 'active'),
                    ('actor_api_nocap', 'tenant_api', 'person', 'No Cap', 'active'),
                    ('actor_api_evidence', 'tenant_api', 'person', 'Evidence', 'active'),
                    ('actor_api_b', 'tenant_api_b', 'person', 'Other', 'active')
                """
            )
        )
        connection.execute(
            text(
                "INSERT INTO role (role_code, display_name) VALUES "
                "('kb_admin', 'KB Admin'), ('viewer', 'Viewer')"
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO capability (capability_code, category) VALUES
                    ('approve.config_change', 'approval'),
                    ('manage_evidence', 'governance')
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO actor_role (actor_id, role_code, scope_type, scope_id) VALUES
                    ('actor_api_approver', 'kb_admin', 'tenant', 'tenant_api'),
                    ('actor_api_evidence', 'kb_admin', 'tenant', 'tenant_api'),
                    ('actor_api_evidence', 'viewer', 'tenant', 'tenant_api'),
                    ('actor_api_req', 'viewer', 'tenant', 'tenant_api'),
                    ('actor_api_nocap', 'viewer', 'tenant', 'tenant_api')
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO actor_capability (
                    actor_id, capability_code, scope_type, scope_id
                ) VALUES
                    ('actor_api_approver', 'approve.config_change', 'tenant', 'tenant_api'),
                    ('actor_api_approver', 'manage_evidence', 'tenant', 'tenant_api'),
                    ('actor_api_req', 'approve.config_change', 'tenant', 'tenant_api'),
                    ('actor_api_evidence', 'manage_evidence', 'tenant', 'tenant_api')
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO knowledge_base (kb_id, tenant_id, name, data_classification)
                VALUES
                    ('kb_api', 'tenant_api', 'API KB', 'production'),
                    ('kb_api_b', 'tenant_api_b', 'Other KB', 'production')
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO kb_access_grant (grant_id, kb_id, subject_type, subject_id, permission)
                VALUES
                    ('grant_api_approver', 'kb_api', 'actor', 'actor_api_approver', 'read'),
                    ('grant_api_b', 'kb_api_b', 'actor', 'actor_api_b', 'read')
                """
            )
        )
        # An approval request in the other tenant for RLS/role tests.
        connection.execute(
            text(
                """
                INSERT INTO approval_request (
                    approval_id, tenant_id, action_type, target_type, target_id,
                    proposed_action, required_approvals, required_roles,
                    approval_policy_version, binding_digest, binding_version,
                    binding_canonical, target_snapshot, requested_by, expires_at
                ) VALUES (
                    'apr_tenant_b', 'tenant_api_b', 'config_change', 'config_change',
                    'change_b', CAST(:payload AS jsonb), 1, '[]'::jsonb,
                    'test-policy-v1', :digest, 2, :canonical, CAST(:snapshot AS jsonb),
                    'actor_api_b', now() + interval '1 hour'
                )
                """
            ),
            _binding_params_for_b(),
        )


def _binding_params_for_b() -> dict[str, Any]:
    from backend.db.approvals import canonical_binding_json, compute_binding_digest

    payload = {
        "change_id": "change_b",
        "tenant_id": "tenant_api_b",
        "scope_type": "tenant",
        "scope_id": "tenant_api_b",
        "config_key": "retrieval.threshold",
        "config_version_id": None,
        "old_digest": "old",
        "new_digest": "new",
        "environment": "development",
    }
    canonical = canonical_binding_json(
        action_type="config_change",
        target_type="config_change",
        target_id="change_b",
        tenant_id="tenant_api_b",
        environment="development",
        release_candidate_id=None,
        evidence_bundle_id=None,
        proposed_action=payload,
        target_snapshot=payload,
    )
    digest = compute_binding_digest(
        action_type="config_change",
        target_type="config_change",
        target_id="change_b",
        tenant_id="tenant_api_b",
        environment="development",
        release_candidate_id=None,
        evidence_bundle_id=None,
        proposed_action=payload,
        target_snapshot=payload,
    )
    import json

    return {
        "payload": json.dumps(payload, sort_keys=True),
        "snapshot": json.dumps(payload, sort_keys=True),
        "canonical": canonical,
        "digest": digest,
    }


def settings_for(engine, issuer: DevOidcIssuer, **overrides: Any) -> Settings:
    data: dict[str, Any] = {
        "database_url": engine.url.render_as_string(hide_password=False),
        "oidc_issuer": issuer.issuer,
        "oidc_audience": issuer.audience,
        "reauth_hmac_secret": SecretStr(TEST_SECRET),
        "reauth_policy_ttl_seconds": 300,
        "session_idle_timeout_seconds": 900,
        "session_warning_before_seconds": 60,
        "max_request_body_bytes": 5000,
        "rate_limit_per_minute": None,
    }
    data.update(overrides)
    return Settings(**data)


def make_client(
    engine,
    issuer: DevOidcIssuer,
    validator: JwtValidator,
    **settings_overrides: Any,
) -> TestClient:
    settings = settings_for(engine, issuer, **settings_overrides)
    app = create_app(settings, engine=engine, jwt_validator=validator)
    return TestClient(app, raise_server_exceptions=False)


def access_token(
    issuer: DevOidcIssuer,
    actor_id: str = "actor_api_approver",
    tenant_id: str = "tenant_api",
    session_id: str = "session_api",
    *,
    ttl_seconds: int = 300,
    issued_at: datetime | None = None,
) -> str:
    return issuer.issue_access_token(
        actor_id=actor_id,
        tenant_id=tenant_id,
        session_id=session_id,
        ttl_seconds=ttl_seconds,
        issued_at=issued_at,
    )


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def create_pending_config_approval(
    engine, suffix: str, tenant_id: str = "tenant_api"
) -> tuple[str, str]:
    change_id = f"change_{suffix}"
    approval_id = f"apr_{suffix}"
    snapshot = {
        "change_id": change_id,
        "tenant_id": tenant_id,
        "scope_type": "tenant",
        "scope_id": tenant_id,
        "config_key": "retrieval.threshold",
        "config_version_id": None,
        "old_digest": "old",
        "new_digest": "new",
        "environment": "development",
    }
    with engine.begin() as connection:
        create_approval_request(
            connection,
            approval_id=approval_id,
            tenant_id=tenant_id,
            action_type="config_change",
            target_type="config_change",
            target_id=change_id,
            environment="development",
            requested_by="actor_api_req" if tenant_id == "tenant_api" else "actor_api_b",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            required_approvals=1,
            required_roles=[],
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
                    :change_id, :tenant_id, 'tenant', :tenant_id, 'retrieval.threshold',
                    NULL, 'old', 'new', :requester, :approval_id, 'development',
                    'pending_approval'
                )
                """
            ),
            {
                "change_id": change_id,
                "tenant_id": tenant_id,
                "requester": "actor_api_req" if tenant_id == "tenant_api" else "actor_api_b",
                "approval_id": approval_id,
            },
        )
        gate_id = f"gate_{suffix}"
        connection.execute(
            text(
                "INSERT INTO gate_result (gate_id, environment, gate_type, result) "
                "VALUES (:gate_id, 'development', 'quality', 'pass')"
            ),
            {"gate_id": gate_id},
        )
        add_approval_gate(connection, approval_id=approval_id, gate_id=gate_id)
    return change_id, approval_id


def create_pending_bundle(engine, suffix: str, tenant_id: str = "tenant_api") -> str:
    bundle_id = f"bundle_{suffix}"
    object_key = f"obj_{suffix}"
    with engine.begin() as connection:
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
                    :item_id, :bundle_id, 'stored_object', 'stored_object',
                    :object_key, :object_key
                )
                """
            ),
            {"item_id": f"item_{suffix}", "bundle_id": bundle_id, "object_key": object_key},
        )
    return bundle_id


def approval_row(engine, approval_id: str) -> dict[str, Any]:
    with engine.begin() as connection:
        row = (
            connection.execute(
                text("SELECT * FROM approval_request WHERE approval_id = :id"),
                {"id": approval_id},
            )
            .mappings()
            .one()
        )
    return dict(row)


def test_health_ready_error_envelope_and_limits(engine, issuer, validator) -> None:
    with make_client(engine, issuer, validator) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}
        assert health.headers["x-schema-version"] == "1"
        assert health.headers["x-request-id"]
        ready = client.get("/ready")
        assert ready.status_code == 200
        assert ready.json() == {"status": "ready"}

        missing = client.get("/api/v1/me")
        assert missing.status_code == 401
        body = missing.json()
        assert body["error"]["code"] == "unauthenticated"
        assert body["error"]["correlation_id"] == missing.headers["x-request-id"]
        assert body["error"]["details"] == []

        custom = client.get("/api/v1/me", headers={"X-Request-Id": "req-custom-1"})
        assert custom.status_code == 401
        assert custom.headers["x-request-id"] == "req-custom-1"
        assert custom.json()["error"]["correlation_id"] == "req-custom-1"

        missing_route = client.get("/api/v1/does-not-exist")
        assert missing_route.status_code == 404
        assert missing_route.json()["error"]["code"] == "not_found"

        token = access_token(issuer)
        invalid = client.post(
            "/api/v1/approvals/apr_x/decisions",
            headers={**bearer(token), "Idempotency-Key": "k1"},
            json={"decision": "approve"},
        )
        assert invalid.status_code == 422
        error = invalid.json()["error"]
        assert error["code"] in ("missing_field", "validation_error")
        assert error["details"]
        assert error["correlation_id"] == invalid.headers["x-request-id"]

    with make_client(engine, issuer, validator, max_request_body_bytes=200) as limited:
        token = access_token(issuer)
        oversized = limited.post(
            "/api/v1/approvals/apr_x/decisions",
            headers={**bearer(token), "Idempotency-Key": "k2"},
            json={"decision": "approve", "rationale": "x" * 500, "step_up_id": "s"},
        )
        assert oversized.status_code == 413
        assert oversized.json()["error"]["code"] == "payload_too_large"


def test_me_tenant_context_binding(engine, issuer, validator) -> None:
    with make_client(engine, issuer, validator) as client:
        token = access_token(issuer, actor_id="actor_api_approver", tenant_id="tenant_api")
        response = client.get(
            "/api/v1/me?tenant_id=tenant_api_b",
            headers={**bearer(token), "X-Tenant-Id": "tenant_api_b"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["actor_id"] == "actor_api_approver"
        assert data["tenant_id"] == "tenant_api"
        assert data["session_id"] == "session_api"
        assert data["roles"] == ["kb_admin"]
        assert "approve.config_change" in data["capabilities"]
        assert "manage_evidence" in data["capabilities"]
        assert data["authorized_kb_ids"] == ["kb_api"]
        assert data["session"]["idle_timeout_seconds"] == 900
        assert data["session"]["warning_before_seconds"] == 60
        assert data["session"]["absolute_expires_at"].endswith("Z")
        assert token not in response.text

        expired = access_token(
            issuer,
            actor_id="actor_api_approver",
            tenant_id="tenant_api",
            issued_at=datetime.now(UTC) - timedelta(minutes=10),
            ttl_seconds=60,
        )
        assert client.get("/api/v1/me", headers=bearer(expired)).status_code == 401
        tampered = token[:-4] + ("XXXX" if not token.endswith("XXXX") else "AAAA")
        assert client.get("/api/v1/me", headers=bearer(tampered)).status_code == 401
        cross_tenant_actor = access_token(issuer, actor_id="actor_api_b", tenant_id="tenant_api")
        assert client.get("/api/v1/me", headers=bearer(cross_tenant_actor)).status_code == 401
        wrong_tenant = access_token(issuer, actor_id="actor_api_approver", tenant_id="tenant_api_b")
        assert client.get("/api/v1/me", headers=bearer(wrong_tenant)).status_code == 401


def test_reauth_secret_provisioning_and_step_up(engine, issuer, validator) -> None:
    _, approval_id = create_pending_config_approval(engine, "reauth")
    purpose = approval_purpose(approval_id, "config_change", "config_change", "change_reauth")
    token = access_token(issuer)
    assertion = issuer.issue_step_up_assertion(
        actor_id="actor_api_approver",
        tenant_id="tenant_api",
        session_id="session_api",
        purpose=purpose,
        ttl_seconds=120,
    )

    with make_client(
        engine,
        issuer,
        validator,
        reauth_hmac_secret=None,
        reauth_policy_ttl_seconds=300,
    ) as no_secret:
        response = no_secret.post(
            "/api/v1/session/reauthenticate",
            headers=bearer(token),
            json={"approval_id": approval_id, "step_up_assertion": assertion},
        )
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "dependency_degraded"
        assert TEST_SECRET not in response.text

    with make_client(
        engine,
        issuer,
        validator,
        reauth_policy_ttl_seconds=None,
    ) as no_ttl:
        response = no_ttl.post(
            "/api/v1/session/reauthenticate",
            headers=bearer(token),
            json={"approval_id": approval_id, "step_up_assertion": assertion},
        )
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "dependency_degraded"

    with make_client(engine, issuer, validator) as client:
        # An access token or a wrong-session assertion cannot become a step-up.
        resp = client.post(
            "/api/v1/session/reauthenticate",
            headers=bearer(token),
            json={"approval_id": approval_id, "step_up_assertion": token},
        )
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "step_up_required"

        wrong_session_assertion = issuer.issue_step_up_assertion(
            actor_id="actor_api_approver",
            tenant_id="tenant_api",
            session_id="other-session",
            purpose=purpose,
            ttl_seconds=120,
        )
        resp = client.post(
            "/api/v1/session/reauthenticate",
            headers=bearer(token),
            json={"approval_id": approval_id, "step_up_assertion": wrong_session_assertion},
        )
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "step_up_required"

        expired_assertion = issuer.issue_step_up_assertion(
            actor_id="actor_api_approver",
            tenant_id="tenant_api",
            session_id="session_api",
            purpose=purpose,
            ttl_seconds=60,
            issued_at=datetime.now(UTC) - timedelta(minutes=10),
        )
        resp = client.post(
            "/api/v1/session/reauthenticate",
            headers=bearer(token),
            json={"approval_id": approval_id, "step_up_assertion": expired_assertion},
        )
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "step_up_expired"

        valid = client.post(
            "/api/v1/session/reauthenticate",
            headers=bearer(token),
            json={"approval_id": approval_id, "step_up_assertion": assertion},
        )
        assert valid.status_code == 200
        data = valid.json()
        assert data["step_up_id"]
        assert data["reauthenticated_at"]
        assert data["expires_at"]
        assert data["step_up_id"] != TEST_SECRET

        with engine.begin() as connection:
            proof = (
                connection.execute(
                    text(
                        "SELECT * FROM reauthentication_proof WHERE proof_id IS NOT NULL "
                        "AND purpose = :purpose ORDER BY created_at DESC LIMIT 1"
                    ),
                    {"purpose": purpose},
                )
                .mappings()
                .one()
            )
            assert proof["token_hash"] != data["step_up_id"]
            assert proof["used_at"] is None
            audit_count = connection.execute(
                text(
                    "SELECT count(*) FROM audit_event WHERE tenant_id = 'tenant_api' "
                    "AND action = 'session.reauthenticate' AND actor_id = 'actor_api_approver'"
                )
            ).scalar_one()
            assert audit_count >= 1


def test_decision_api_success_idempotency_forbidden_and_capability(
    engine, issuer, validator
) -> None:
    _, approval_id = create_pending_config_approval(engine, "dec1")
    token = access_token(issuer)
    purpose = approval_purpose(approval_id, "config_change", "config_change", "change_dec1")
    assertion = issuer.issue_step_up_assertion(
        actor_id="actor_api_approver",
        tenant_id="tenant_api",
        session_id="session_api",
        purpose=purpose,
        ttl_seconds=120,
    )
    with make_client(engine, issuer, validator) as client:
        step = client.post(
            "/api/v1/session/reauthenticate",
            headers=bearer(token),
            json={"approval_id": approval_id, "step_up_assertion": assertion},
        )
        assert step.status_code == 200
        step_up_id = step.json()["step_up_id"]
        body = {"decision": "approve", "rationale": "reviewed", "step_up_id": step_up_id}
        headers = {**bearer(token), "Idempotency-Key": "decision-key-1"}
        decision = client.post(
            f"/api/v1/approvals/{approval_id}/decisions", headers=headers, json=body
        )
        assert decision.status_code == 200
        data = decision.json()
        assert data["state"] == "approved"
        decision_id = data["decision_id"]
        assert approval_row(engine, approval_id)["state"] == "approved"

        with engine.begin() as connection:
            decisions = connection.execute(
                text("SELECT count(*) FROM approval_decision WHERE approval_id = :id"),
                {"id": approval_id},
            ).scalar_one()
            assert decisions == 1
            approved_audit = connection.execute(
                text(
                    "SELECT count(*) FROM audit_event WHERE tenant_id = 'tenant_api' "
                    "AND action = 'approval.decision' AND outcome = 'approved'"
                )
            ).scalar_one()
            assert approved_audit >= 1
            proof_used = connection.execute(
                text(
                    "SELECT count(*) FROM reauthentication_proof WHERE purpose = :purpose "
                    "AND used_at IS NOT NULL AND used_by_decision_id = :decision_id"
                ),
                {"purpose": purpose, "decision_id": decision_id},
            ).scalar_one()
            assert proof_used == 1

        retry = client.post(
            f"/api/v1/approvals/{approval_id}/decisions", headers=headers, json=body
        )
        assert retry.status_code == 200
        assert retry.json() == data
        with engine.begin() as connection:
            assert (
                connection.execute(
                    text("SELECT count(*) FROM approval_decision WHERE approval_id = :id"),
                    {"id": approval_id},
                ).scalar_one()
                == 1
            )
            assert (
                connection.execute(
                    text(
                        "SELECT count(*) FROM audit_event WHERE action = 'approval.decision' "
                        "AND outcome = 'approved' AND approval_id = :id"
                    ),
                    {"id": approval_id},
                ).scalar_one()
                == 1
            )
        conflict = client.post(
            f"/api/v1/approvals/{approval_id}/decisions",
            headers=headers,
            json={"decision": "approve", "rationale": "changed", "step_up_id": step_up_id},
        )
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "idempotency_conflict"

        missing = client.post(
            "/api/v1/approvals/apr_missing/decisions",
            headers={**bearer(token), "Idempotency-Key": "decision-key-missing"},
            json=body,
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "not_found"

    # Self-approval and capability failures are 403 and audited as denied.
    _, approval_self = create_pending_config_approval(engine, "self")
    purpose_self = approval_purpose(approval_self, "config_change", "config_change", "change_self")
    req_token = access_token(issuer, actor_id="actor_api_req", tenant_id="tenant_api")
    req_assertion = issuer.issue_step_up_assertion(
        actor_id="actor_api_req",
        tenant_id="tenant_api",
        session_id="session_api",
        purpose=purpose_self,
        ttl_seconds=120,
    )
    with make_client(engine, issuer, validator) as client:
        step = client.post(
            "/api/v1/session/reauthenticate",
            headers=bearer(req_token),
            json={"approval_id": approval_self, "step_up_assertion": req_assertion},
        )
        assert step.status_code == 200
        body = {"decision": "approve", "rationale": "self", "step_up_id": step.json()["step_up_id"]}
        resp = client.post(
            f"/api/v1/approvals/{approval_self}/decisions",
            headers={**bearer(req_token), "Idempotency-Key": "self-key"},
            json=body,
        )
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "self_approval_forbidden"

        _, approval_nocap = create_pending_config_approval(engine, "nocap")
        purpose_nocap = approval_purpose(
            approval_nocap, "config_change", "config_change", "change_nocap"
        )
        nocap_token = access_token(issuer, actor_id="actor_api_nocap", tenant_id="tenant_api")
        nocap_assertion = issuer.issue_step_up_assertion(
            actor_id="actor_api_nocap",
            tenant_id="tenant_api",
            session_id="session_api",
            purpose=purpose_nocap,
            ttl_seconds=120,
        )
        step = client.post(
            "/api/v1/session/reauthenticate",
            headers=bearer(nocap_token),
            json={"approval_id": approval_nocap, "step_up_assertion": nocap_assertion},
        )
        assert step.status_code == 200
        body = {
            "decision": "approve",
            "rationale": "no capability",
            "step_up_id": step.json()["step_up_id"],
        }
        resp = client.post(
            f"/api/v1/approvals/{approval_nocap}/decisions",
            headers={**bearer(nocap_token), "Idempotency-Key": "nocap-key"},
            json=body,
        )
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "insufficient_capability"

    with engine.begin() as connection:
        denied = connection.execute(
            text(
                "SELECT count(*) FROM audit_event WHERE tenant_id = 'tenant_api' "
                "AND action = 'approval.decision' AND outcome = 'denied'"
            )
        ).scalar_one()
        assert denied >= 2
        assert approval_row(engine, approval_self)["state"] == "pending"


def test_evidence_validation_api_and_writer_least_privilege(engine, issuer, validator) -> None:
    bundle_id = create_pending_bundle(engine, "ev1")
    evidence_token = access_token(issuer, actor_id="actor_api_evidence")
    with make_client(engine, issuer, validator) as client:
        response = client.post(
            f"/api/v1/evidence-bundles/{bundle_id}/validate",
            headers={**bearer(evidence_token), "Idempotency-Key": "ev-key-1"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["bundle_id"] == bundle_id
        assert data["completeness_state"] == "validated"
        assert data["validated_by"] == "actor_api_evidence"
        retry = client.post(
            f"/api/v1/evidence-bundles/{bundle_id}/validate",
            headers={**bearer(evidence_token), "Idempotency-Key": "ev-key-1"},
        )
        assert retry.status_code == 200
        assert retry.json() == data
        with engine.begin() as connection:
            assert (
                connection.execute(
                    text("SELECT count(*) FROM evidence_validation_record WHERE bundle_id = :id"),
                    {"id": bundle_id},
                ).scalar_one()
                == 1
            )
            assert (
                connection.execute(
                    text(
                        "SELECT count(*) FROM audit_event "
                        "WHERE action = 'evidence_bundle.validate' "
                        "AND outcome = 'validated' AND object_id = :id"
                    ),
                    {"id": bundle_id},
                ).scalar_one()
                == 1
            )

        nocap_token = access_token(issuer, actor_id="actor_api_nocap")
        denied = client.post(
            f"/api/v1/evidence-bundles/{bundle_id}/validate",
            headers={**bearer(nocap_token), "Idempotency-Key": "ev-key-2"},
        )
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "insufficient_capability"

        other_tenant_bundle = create_pending_bundle(engine, "ev_b", tenant_id="tenant_api_b")
        cross = client.post(
            f"/api/v1/evidence-bundles/{other_tenant_bundle}/validate",
            headers={**bearer(evidence_token), "Idempotency-Key": "ev-key-3"},
        )
        assert cross.status_code == 404
        assert cross.json()["error"]["code"] == "not_found"

    with engine.begin() as connection:
        denied_audit = connection.execute(
            text(
                "SELECT count(*) FROM audit_event WHERE tenant_id = 'tenant_api' "
                "AND action = 'evidence_bundle.validate' AND outcome = 'denied'"
            )
        ).scalar_one()
        assert denied_audit >= 1

    # Least-privilege writer role: RLS applies, approval/evidence writes work,
    # identity/role/capability and destructive writes are denied.
    with engine.begin() as connection:
        connection.execute(text("SET LOCAL ROLE rag_approval_writer"))
        connection.execute(text("SELECT set_config('app.tenant_id', 'tenant_api', true)"))
        visible = (
            connection.execute(
                text("SELECT DISTINCT tenant_id FROM approval_request ORDER BY tenant_id")
            )
            .scalars()
            .all()
        )
        assert visible == ["tenant_api"]
        assert (
            connection.execute(
                text("SELECT count(*) FROM evidence_bundle WHERE bundle_id = :id"),
                {"id": bundle_id},
            ).scalar_one()
            == 1
        )
        for statement in (
            "UPDATE role_capability SET capability_code = capability_code",
            "UPDATE actor_role SET scope_id = scope_id",
            "INSERT INTO actor_capability (actor_id, capability_code, scope_type, scope_id) "
            "VALUES ('actor_api_nocap', 'approve.config_change', 'tenant', 'tenant_api')",
            "UPDATE tenant SET name = name",
            "UPDATE actor SET display_name = display_name",
            "UPDATE approval_decision SET rationale = rationale",
            "UPDATE gate_result SET result = 'pass'",
            "DELETE FROM approval_request",
            "DELETE FROM evidence_item",
        ):
            with pytest.raises(DBAPIError):
                with connection.begin_nested():
                    connection.execute(text(statement))

    with engine.begin() as connection:
        connection.execute(text("SET LOCAL ROLE rag_approval_writer"))
        assert connection.execute(text("SELECT count(*) FROM approval_request")).scalar_one() == 0
        assert connection.execute(text("SELECT count(*) FROM evidence_bundle")).scalar_one() == 0

    with engine.begin() as connection:
        connection.execute(text("SET LOCAL ROLE rag_app"))
        connection.execute(text("SELECT set_config('app.tenant_id', 'tenant_api', true)"))
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(
                    text("SELECT validate_evidence_bundle(:bundle_id, 'actor_api_evidence')"),
                    {"bundle_id": bundle_id},
                )


def test_rate_limit_hook_api(engine, issuer, validator) -> None:
    with make_client(engine, issuer, validator, rate_limit_per_minute=1) as client:
        token = access_token(issuer)
        assert client.get("/api/v1/me", headers=bearer(token)).status_code == 200
        limited = client.get("/api/v1/me", headers=bearer(token))
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "rate_limited"
        assert limited.headers.get("Retry-After")
        assert limited.json()["error"]["correlation_id"] == limited.headers["x-request-id"]
