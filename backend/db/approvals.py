"""Central fail-closed approval engine for ITER-003 Step 2 (security hardened).

Implements approved data model revision 0.6 approval rules plus the Step 2
security corrections:
- binding digest v2 covers action/target/environment/candidate/evidence, tenant,
  proposed action and material target-row snapshot using canonical JSON;
- tenant ownership validation for target, requester, candidate and evidence;
- capability grants must match the actual approval target scope;
- trusted session/purpose-bound single-use reauthentication proofs (no caller
  timestamp trust, no Q-016 default policy);
- quorum, distinct approvers, required roles, separation of duties, expiry,
  gates, target approval links and fail-closed target-content checks.

State-changing methods do not commit; callers own the transaction.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, text

from backend.db.audit import append_audit_event
from backend.db.reauth import ReauthProofService, approval_purpose

BINDING_VERSION = 2
ACTION_TYPES = (
    "production_release",
    "rollback",
    "config_change",
    "source_registry_change",
    "alert_suppression",
    "raw_content_access",
    "deletion_purge",
    "corpus_change",
    "quarantine_release",
    "verification_waiver",
)
TARGET_TYPES = (
    "release",
    "rollback_record",
    "config_change",
    "source",
    "alert_suppression",
    "raw_content_grant",
    "document",
    "source_registry_change",
    "quarantine_record",
    "verification_waiver",
)
ACTION_TARGETS = {
    "production_release": {"release"},
    "rollback": {"rollback_record"},
    "config_change": {"config_change"},
    "source_registry_change": {"source_registry_change"},
    "corpus_change": {"source_registry_change"},
    "alert_suppression": {"alert_suppression"},
    "raw_content_access": {"raw_content_grant"},
    "deletion_purge": {"document"},
    "quarantine_release": {"quarantine_record"},
    "verification_waiver": {"verification_waiver"},
}


class ApprovalError(ValueError):
    """Raised when an approval rule fails closed."""


def _normalise(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, (list, tuple)):
        return [_normalise(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _normalise(item) for key, item in sorted(value.items())}
    return value


def canonical_binding_payload(
    *,
    action_type: str,
    target_type: str,
    target_id: str,
    tenant_id: str | None = None,
    environment: str | None = None,
    release_candidate_id: str | None = None,
    evidence_bundle_id: str | None = None,
    proposed_action: dict[str, Any] | None = None,
    target_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "binding_version": BINDING_VERSION,
        "action_type": action_type,
        "target_type": target_type,
        "target_id": target_id,
        "tenant_id": tenant_id,
        "environment": environment,
        "release_candidate_id": release_candidate_id,
        "evidence_bundle_id": evidence_bundle_id,
        "proposed_action": _normalise(proposed_action or {}),
        "target_snapshot": _normalise(target_snapshot or {}),
    }


def canonical_binding_json(**kwargs: Any) -> str:
    payload = canonical_binding_payload(**kwargs)
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_binding_digest(**kwargs: Any) -> str:
    return hashlib.sha256(canonical_binding_json(**kwargs).encode("utf-8")).hexdigest()


def _fetch_approval(
    connection: Connection, approval_id: str, *, lock: bool = False
) -> dict[str, Any]:
    query = "SELECT * FROM approval_request WHERE approval_id = :approval_id"
    if lock:
        query += " FOR UPDATE"
    row = connection.execute(text(query), {"approval_id": approval_id}).mappings().first()
    if row is None:
        raise ApprovalError("approval request not found")
    return dict(row)


def load_target_snapshot(
    connection: Connection,
    *,
    target_type: str,
    target_id: str,
    tenant_id: str | None = None,
) -> dict[str, Any] | None:
    """Load material target fields and enforce tenant/platform ownership."""

    def require_tenant(row_tenant: str | None) -> None:
        if tenant_id is not None and row_tenant != tenant_id:
            raise ApprovalError("approval target belongs to another tenant")

    if target_type == "release":
        row = (
            connection.execute(
                text(
                    """
                    SELECT release_id, tenant_id, candidate_id, environment, stage
                    FROM release WHERE release_id = :target_id
                    """
                ),
                {"target_id": target_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        require_tenant(row["tenant_id"])
        return _normalise(dict(row))

    if target_type == "alert_suppression":
        row = (
            connection.execute(
                text(
                    """
                    SELECT suppression_id, tenant_id, scope_type, scope_id, rule_id,
                           alert_id, service, justification, starts_at, expires_at
                    FROM alert_suppression WHERE suppression_id = :target_id
                    """
                ),
                {"target_id": target_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        require_tenant(row["tenant_id"])
        return _normalise(dict(row))

    if target_type == "config_change":
        row = (
            connection.execute(
                text(
                    """
                    SELECT change_id, tenant_id, scope_type, scope_id, config_key,
                           config_version_id, old_digest, new_digest, environment
                    FROM config_change WHERE change_id = :target_id
                    """
                ),
                {"target_id": target_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        require_tenant(row["tenant_id"])
        return _normalise(dict(row))

    if target_type == "source_registry_change":
        row = (
            connection.execute(
                text(
                    """
                    SELECT change_id, scope, tenant_id, source_id, change_type,
                           before_digest, after_digest
                    FROM source_registry_change WHERE change_id = :target_id
                    """
                ),
                {"target_id": target_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        if row["scope"] == "platform":
            if row["tenant_id"] is not None:
                raise ApprovalError("platform source change must not carry a tenant")
        elif row["scope"] == "tenant":
            require_tenant(row["tenant_id"])
        else:
            raise ApprovalError("invalid source_registry_change scope")
        if row["source_id"] is not None:
            source_scope = (
                connection.execute(
                    text("SELECT scope FROM source WHERE source_id = :source_id"),
                    {"source_id": row["source_id"]},
                )
                .mappings()
                .first()
            )
            if source_scope is not None and source_scope["scope"] != row["scope"]:
                raise ApprovalError("source_registry_change scope does not match its source scope")
        return _normalise(dict(row))

    if target_type == "source":
        row = (
            connection.execute(
                text(
                    """
                    SELECT source_id, scope, tenant_id, name, canonical_location,
                           pinned_policy, licence_spdx
                    FROM source WHERE source_id = :target_id
                    """
                ),
                {"target_id": target_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        if row["scope"] == "platform":
            if row["tenant_id"] is not None:
                raise ApprovalError("platform source must not carry a tenant")
        else:
            require_tenant(row["tenant_id"])
        return _normalise(dict(row))

    if target_type == "raw_content_grant":
        row = (
            connection.execute(
                text(
                    """
                    SELECT grant_id, tenant_id, actor_id, scope_type, scope_id,
                           purpose, expires_at
                    FROM raw_content_grant WHERE grant_id = :target_id
                    """
                ),
                {"target_id": target_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        require_tenant(row["tenant_id"])
        return _normalise(dict(row))

    if target_type == "document":
        row = (
            connection.execute(
                text(
                    """
                    SELECT doc_id, tenant_id, data_classification, source_id,
                           source_page_id, title, doc_type
                    FROM document WHERE doc_id = :target_id
                    """
                ),
                {"target_id": target_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        require_tenant(row["tenant_id"])
        return _normalise(dict(row))

    if target_type == "quarantine_record":
        row = (
            connection.execute(
                text(
                    """
                    SELECT q.quarantine_id, q.doc_id, q.doc_version_id,
                           q.snapshot_page_id, q.item_id, q.reason_code,
                           d.tenant_id AS doc_tenant_id,
                           dv.tenant_id AS version_tenant_id,
                           jr.tenant_id AS job_tenant_id
                    FROM quarantine_record q
                    LEFT JOIN document d ON d.doc_id = q.doc_id
                    LEFT JOIN document_version dv ON dv.doc_version_id = q.doc_version_id
                    LEFT JOIN job_item ji ON ji.item_id = q.item_id
                    LEFT JOIN job_run jr ON jr.job_id = ji.job_id
                    WHERE q.quarantine_id = :target_id
                    """
                ),
                {"target_id": target_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        tenants = {
            str(value)
            for value in (row["doc_tenant_id"], row["version_tenant_id"], row["job_tenant_id"])
            if value is not None
        }
        if len(tenants) != 1:
            raise ApprovalError("quarantine_record tenant ownership is missing or ambiguous")
        resolved_tenant = next(iter(tenants))
        require_tenant(resolved_tenant)
        snapshot = dict(row)
        snapshot["tenant_id"] = resolved_tenant
        for key in ("doc_tenant_id", "version_tenant_id", "job_tenant_id"):
            snapshot.pop(key, None)
        return _normalise(snapshot)

    if target_type == "rollback_record":
        row = (
            connection.execute(
                text(
                    """
                    SELECT rollback_id, tenant_id, release_id, target_release_id
                    FROM rollback_record WHERE rollback_id = :target_id
                    """
                ),
                {"target_id": target_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        require_tenant(row["tenant_id"])
        return _normalise(dict(row))

    if target_type == "verification_waiver":
        row = (
            connection.execute(
                text(
                    """
                    SELECT waiver_id, tenant_id, release_id, failed_check_ref,
                           check_type, rationale, granted_at, expires_at
                    FROM verification_waiver WHERE waiver_id = :target_id
                    """
                ),
                {"target_id": target_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        require_tenant(row["tenant_id"])
        return _normalise(dict(row))

    raise ApprovalError(f"target validation is not implemented for {target_type}")


def validate_target_exists(
    connection: Connection, *, target_type: str, target_id: str, tenant_id: str | None = None
) -> dict[str, Any]:
    snapshot = load_target_snapshot(
        connection, target_type=target_type, target_id=target_id, tenant_id=tenant_id
    )
    if snapshot is None:
        raise ApprovalError(f"approval target not found for {target_type}:{target_id}")
    return snapshot


def _ensure_actor_tenant(connection: Connection, actor_id: str, tenant_id: str, label: str) -> None:
    row = (
        connection.execute(
            text("SELECT tenant_id FROM actor WHERE actor_id = :actor_id"),
            {"actor_id": actor_id},
        )
        .mappings()
        .first()
    )
    if row is None or row["tenant_id"] != tenant_id:
        raise ApprovalError(f"{label} is not an actor in the approval tenant")


def _ensure_candidate_tenant(connection: Connection, candidate_id: str, tenant_id: str) -> None:
    row = (
        connection.execute(
            text("SELECT tenant_id FROM release_candidate WHERE release_candidate_id = :cid"),
            {"cid": candidate_id},
        )
        .mappings()
        .first()
    )
    if row is None or row["tenant_id"] != tenant_id:
        raise ApprovalError("release candidate does not belong to the approval tenant")


def _ensure_evidence_tenant(connection: Connection, bundle_id: str, tenant_id: str) -> None:
    row = (
        connection.execute(
            text("SELECT tenant_id FROM evidence_bundle WHERE bundle_id = :bundle_id"),
            {"bundle_id": bundle_id},
        )
        .mappings()
        .first()
    )
    if row is None or row["tenant_id"] != tenant_id:
        raise ApprovalError("evidence bundle does not belong to the approval tenant")


def create_approval_request(
    connection: Connection,
    *,
    approval_id: str | None = None,
    tenant_id: str,
    action_type: str,
    target_type: str,
    target_id: str,
    requested_by: str,
    expires_at: datetime,
    required_approvals: int,
    approval_policy_version: str,
    environment: str | None = None,
    release_candidate_id: str | None = None,
    evidence_bundle_id: str | None = None,
    proposed_action: dict[str, Any] | None = None,
    target_snapshot: dict[str, Any] | None = None,
    risk_summary: str | None = None,
    required_roles: list[str] | None = None,
    correlation_id: str | None = None,
    requested_at: datetime | None = None,
) -> dict[str, Any]:
    """Create a pending approval request with tenant checks and binding digest v2."""

    if action_type not in ACTION_TYPES:
        raise ApprovalError(f"unknown action_type: {action_type}")
    if target_type not in TARGET_TYPES:
        raise ApprovalError(f"unknown target_type: {target_type}")
    if target_type not in ACTION_TARGETS[action_type]:
        raise ApprovalError("action_type/target_type combination is not allowed")
    if required_approvals < 1:
        raise ApprovalError("required_approvals must be >= 1")
    if environment is not None and environment not in ("development", "staging", "production"):
        raise ApprovalError("invalid environment")
    if not approval_policy_version:
        raise ApprovalError("approval_policy_version is required")
    now = requested_at or datetime.now(UTC)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= now:
        raise ApprovalError("approval request must expire in the future")

    _ensure_actor_tenant(connection, requested_by, tenant_id, "requester")
    if release_candidate_id is not None:
        _ensure_candidate_tenant(connection, release_candidate_id, tenant_id)
    if evidence_bundle_id is not None:
        _ensure_evidence_tenant(connection, evidence_bundle_id, tenant_id)

    existing_snapshot = load_target_snapshot(
        connection, target_type=target_type, target_id=target_id, tenant_id=tenant_id
    )
    if existing_snapshot is not None:
        snapshot = existing_snapshot
    else:
        snapshot = _normalise(
            target_snapshot if target_snapshot is not None else (proposed_action or {})
        )
        if not snapshot:
            raise ApprovalError(
                "target does not exist yet; provide material target_snapshot/proposed_action"
            )
    proposed = _normalise(proposed_action or {})
    canonical = canonical_binding_json(
        action_type=action_type,
        target_type=target_type,
        target_id=target_id,
        tenant_id=tenant_id,
        environment=environment,
        release_candidate_id=release_candidate_id,
        evidence_bundle_id=evidence_bundle_id,
        proposed_action=proposed,
        target_snapshot=snapshot,
    )
    binding_digest = compute_binding_digest(
        action_type=action_type,
        target_type=target_type,
        target_id=target_id,
        tenant_id=tenant_id,
        environment=environment,
        release_candidate_id=release_candidate_id,
        evidence_bundle_id=evidence_bundle_id,
        proposed_action=proposed,
        target_snapshot=snapshot,
    )
    approval_id = approval_id or f"apr_{uuid.uuid4().hex}"
    connection.execute(
        text(
            """
            INSERT INTO approval_request (
                approval_id, tenant_id, action_type, target_type, target_id,
                environment, release_candidate_id, proposed_action, risk_summary,
                evidence_bundle_id, required_approvals, required_roles,
                approval_policy_version, binding_digest, binding_version,
                binding_canonical, target_snapshot, requested_by,
                requested_at, expires_at, state, correlation_id
            ) VALUES (
                :approval_id, :tenant_id, :action_type, :target_type, :target_id,
                :environment, :release_candidate_id, CAST(:proposed_action AS jsonb),
                :risk_summary, :evidence_bundle_id, :required_approvals,
                CAST(:required_roles AS jsonb), :approval_policy_version,
                :binding_digest, :binding_version, :binding_canonical,
                CAST(:target_snapshot AS jsonb), :requested_by, :requested_at,
                :expires_at, 'pending', :correlation_id
            )
            """
        ),
        {
            "approval_id": approval_id,
            "tenant_id": tenant_id,
            "action_type": action_type,
            "target_type": target_type,
            "target_id": target_id,
            "environment": environment,
            "release_candidate_id": release_candidate_id,
            "proposed_action": json.dumps(proposed, sort_keys=True),
            "risk_summary": risk_summary,
            "evidence_bundle_id": evidence_bundle_id,
            "required_approvals": required_approvals,
            "required_roles": json.dumps(required_roles or []),
            "approval_policy_version": approval_policy_version,
            "binding_digest": binding_digest,
            "binding_version": BINDING_VERSION,
            "binding_canonical": canonical,
            "target_snapshot": json.dumps(snapshot, sort_keys=True),
            "requested_by": requested_by,
            "requested_at": now,
            "expires_at": expires_at,
            "correlation_id": correlation_id,
        },
    )
    return _fetch_approval(connection, approval_id)


def add_approval_gate(connection: Connection, *, approval_id: str, gate_id: str) -> None:
    """Bind an automated gate result to a pending approval request."""

    approval = _fetch_approval(connection, approval_id)
    if approval["state"] != "pending":
        raise ApprovalError("gates can only be bound to a pending request")
    gate = (
        connection.execute(
            text("SELECT gate_id, candidate_id FROM gate_result WHERE gate_id = :gate_id"),
            {"gate_id": gate_id},
        )
        .mappings()
        .first()
    )
    if gate is None:
        raise ApprovalError("gate result not found")
    if (
        approval["release_candidate_id"] is not None
        and gate["candidate_id"] is not None
        and gate["candidate_id"] != approval["release_candidate_id"]
    ):
        raise ApprovalError("gate result belongs to a different release candidate")
    connection.execute(
        text(
            "INSERT INTO approval_gate (approval_id, gate_id) VALUES (:approval_id, :gate_id) "
            "ON CONFLICT (approval_id, gate_id) DO NOTHING"
        ),
        {"approval_id": approval_id, "gate_id": gate_id},
    )


def _actor_capability_grants(connection: Connection, actor_id: str) -> list[dict[str, str]]:
    rows = (
        connection.execute(
            text(
                """
            SELECT capability_code, scope_type, scope_id FROM actor_capability
            WHERE actor_id = :actor_id AND revoked_at IS NULL
              AND (expires_at IS NULL OR expires_at > now())
            UNION
            SELECT rc.capability_code, ar.scope_type, ar.scope_id
            FROM actor_role ar
            JOIN role_capability rc ON rc.role_code = ar.role_code
            WHERE ar.actor_id = :actor_id AND ar.revoked_at IS NULL
              AND (rc.expires_at IS NULL OR rc.expires_at > now())
            """
            ),
            {"actor_id": actor_id},
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


def _allowed_capability_scopes(approval: dict[str, Any]) -> set[tuple[str, str]]:
    allowed = {("tenant", str(approval["tenant_id"]))}
    snapshot = approval.get("target_snapshot") or {}
    if isinstance(snapshot, dict):
        if approval["target_type"] in (
            "config_change",
            "raw_content_grant",
            "quarantine_record",
        ):
            scope_type = snapshot.get("scope_type")
            scope_id = snapshot.get("scope_id")
            if scope_type in ("tenant", "knowledge_base", "source") and scope_id:
                allowed.add((str(scope_type), str(scope_id)))
        if approval["target_type"] in ("source_registry_change", "source"):
            source_id = snapshot.get("source_id")
            if source_id:
                allowed.add(("source", str(source_id)))
            if (
                approval["target_type"] == "source_registry_change"
                and snapshot.get("scope") == "tenant"
            ):
                tenant_scope_id = snapshot.get("tenant_id")
                if tenant_scope_id:
                    allowed.add(("tenant", str(tenant_scope_id)))
    return allowed


def _actor_has_role(connection: Connection, actor_id: str, role_code: str, tenant_id: str) -> bool:
    row = connection.execute(
        text(
            """
            SELECT 1 FROM actor_role
            WHERE actor_id = :actor_id AND role_code = :role_code
              AND revoked_at IS NULL AND scope_type = 'tenant' AND scope_id = :tenant_id
            """
        ),
        {"actor_id": actor_id, "role_code": role_code, "tenant_id": tenant_id},
    ).first()
    return row is not None


def _gates_pass(connection: Connection, approval_id: str) -> bool:
    failed = connection.execute(
        text(
            """
            SELECT count(*) FROM approval_gate ag
            JOIN gate_result gr ON gr.gate_id = ag.gate_id
            WHERE ag.approval_id = :approval_id AND gr.result <> 'pass'
            """
        ),
        {"approval_id": approval_id},
    ).scalar_one()
    return int(failed) == 0


def _quorum_satisfied(connection: Connection, approval: dict[str, Any]) -> bool:
    required_roles = approval["required_roles"] or []
    counts = (
        connection.execute(
            text(
                """
                SELECT count(DISTINCT approver_id) AS approvals
                FROM approval_decision
                WHERE approval_id = :approval_id AND decision = 'approve'
                """
            ),
            {"approval_id": approval["approval_id"]},
        )
        .mappings()
        .one()
    )
    if int(counts["approvals"]) < int(approval["required_approvals"]):
        return False
    for role in required_roles:
        present = connection.execute(
            text(
                "SELECT 1 FROM approval_decision WHERE approval_id = :approval_id "
                "AND decision = 'approve' AND approver_role = :role"
            ),
            {"approval_id": approval["approval_id"], "role": role},
        ).first()
        if present is None:
            return False
    return True


def _target_snapshot_matches(connection: Connection, approval: dict[str, Any]) -> bool:
    current = load_target_snapshot(
        connection,
        target_type=approval["target_type"],
        target_id=approval["target_id"],
        tenant_id=approval["tenant_id"],
    )
    if current is None:
        return False
    stored = approval.get("target_snapshot") or {}
    return _normalise(stored) == _normalise(current)


def _invalidate_for_changed_content(
    connection: Connection, approval: dict[str, Any], reason: str
) -> None:
    connection.execute(
        text(
            "UPDATE approval_request SET state = 'invalidated', state_reason = :reason "
            "WHERE approval_id = :approval_id"
        ),
        {"reason": reason, "approval_id": approval["approval_id"]},
    )
    append_audit_event(
        connection,
        tenant_id=approval["tenant_id"],
        action="approval.invalidated",
        object_type="approval_request",
        object_id=approval["approval_id"],
        outcome="invalidated",
        approval_id=approval["approval_id"],
    )


def invalidate_if_binding_changed(connection: Connection, *, approval_id: str) -> bool:
    """Invalidate an approval if bound target content no longer matches its snapshot."""

    approval = _fetch_approval(connection, approval_id, lock=True)
    if approval["state"] not in ("pending", "approved"):
        return False
    if _target_snapshot_matches(connection, approval):
        return False
    _invalidate_for_changed_content(connection, approval, "bound target content changed")
    return True


def record_decision(
    connection: Connection,
    *,
    approval_id: str,
    approver_id: str,
    decision: str,
    rationale: str,
    reauth_service: ReauthProofService,
    reauth_proof: str,
    session_id: str,
    approver_role: str | None = None,
    decision_id: str | None = None,
    enforce_capability: bool = True,
    forbidden_approver_capabilities: list[str] | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Record one approver decision with trusted proof and fail-closed checks."""

    if decision not in ("approve", "reject"):
        raise ApprovalError("decision must be approve or reject")
    if rationale is None or not rationale.strip():
        raise ApprovalError("rationale is required")
    now = datetime.now(UTC)

    approval = _fetch_approval(connection, approval_id, lock=True)
    if approval["state"] != "pending":
        raise ApprovalError(f"approval request is not pending (state={approval['state']})")
    expires_at = approval["expires_at"]
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if now >= expires_at:
        raise ApprovalError("approval request expired")
    if approver_id == approval["requested_by"]:
        raise ApprovalError("requester cannot decide their own approval request")

    _ensure_actor_tenant(connection, approver_id, approval["tenant_id"], "approver")
    required_roles = approval["required_roles"] or []
    if required_roles:
        if approver_role not in required_roles:
            raise ApprovalError("approver role must be one of the required roles")
        if not _actor_has_role(connection, approver_id, str(approver_role), approval["tenant_id"]):
            raise ApprovalError("approver does not hold the required role in tenant scope")

    grants = _actor_capability_grants(connection, approver_id)
    allowed_scopes = _allowed_capability_scopes(approval)
    capabilities = {
        row["capability_code"]
        for row in grants
        if (row["scope_type"], row["scope_id"]) in allowed_scopes
    }
    if enforce_capability and f"approve.{approval['action_type']}" not in capabilities:
        raise ApprovalError(
            "approver lacks required capability "
            f"approve.{approval['action_type']} for this target scope"
        )
    for forbidden in forbidden_approver_capabilities or []:
        if forbidden in capabilities:
            raise ApprovalError(
                f"approver holds forbidden separation-of-duties capability {forbidden}"
            )

    existing = connection.execute(
        text(
            "SELECT 1 FROM approval_decision "
            "WHERE approval_id = :approval_id AND approver_id = :approver_id"
        ),
        {"approval_id": approval_id, "approver_id": approver_id},
    ).first()
    if existing is not None:
        raise ApprovalError("approver has already decided this request")

    validate_target_exists(
        connection,
        target_type=approval["target_type"],
        target_id=approval["target_id"],
        tenant_id=approval["tenant_id"],
    )
    if not _target_snapshot_matches(connection, approval):
        raise ApprovalError("bound target content changed; approval must be invalidated")

    decision_id = decision_id or f"dec_{uuid.uuid4().hex}"
    purpose = approval_purpose(
        approval["approval_id"],
        approval["action_type"],
        approval["target_type"],
        approval["target_id"],
    )
    proof_id = reauth_service.consume(
        connection,
        token=reauth_proof,
        tenant_id=approval["tenant_id"],
        actor_id=approver_id,
        session_id=session_id,
        purpose=purpose,
        decision_id=decision_id,
    )
    connection.execute(
        text(
            """
            INSERT INTO approval_decision (
                decision_id, approval_id, approver_id, approver_role, decision,
                rationale, decided_at, reauthenticated_at, correlation_id,
                reauth_proof_id
            ) VALUES (
                :decision_id, :approval_id, :approver_id, :approver_role, :decision,
                :rationale, :decided_at, :reauthenticated_at, :correlation_id,
                :reauth_proof_id
            )
            """
        ),
        {
            "decision_id": decision_id,
            "approval_id": approval_id,
            "approver_id": approver_id,
            "approver_role": approver_role,
            "decision": decision,
            "rationale": rationale,
            "decided_at": now,
            "reauthenticated_at": now,
            "correlation_id": correlation_id,
            "reauth_proof_id": proof_id,
        },
    )

    if decision == "reject":
        connection.execute(
            text(
                "UPDATE approval_request SET state = 'rejected', state_reason = :reason "
                "WHERE approval_id = :approval_id"
            ),
            {"reason": rationale, "approval_id": approval_id},
        )
        new_state = "rejected"
    else:
        if (
            _quorum_satisfied(connection, approval)
            and _gates_pass(connection, approval_id)
            and _target_snapshot_matches(connection, approval)
        ):
            validate_target_exists(
                connection,
                target_type=approval["target_type"],
                target_id=approval["target_id"],
                tenant_id=approval["tenant_id"],
            )
            connection.execute(
                text(
                    "UPDATE approval_request SET state = 'approved', state_reason = NULL "
                    "WHERE approval_id = :approval_id"
                ),
                {"approval_id": approval_id},
            )
            new_state = "approved"
        else:
            new_state = "pending"

    append_audit_event(
        connection,
        tenant_id=approval["tenant_id"],
        actor_id=approver_id,
        action="approval.decision",
        object_type="approval_request",
        object_id=approval_id,
        outcome=new_state,
        approval_id=approval_id,
        correlation_id=correlation_id,
        version_ids={"decision_id": decision_id, "decision": decision},
    )
    updated = _fetch_approval(connection, approval_id)
    return {"approval_id": approval_id, "state": updated["state"], "decision_id": decision_id}


def invalidate_approval(
    connection: Connection, *, approval_id: str, reason: str, actor_id: str | None = None
) -> dict[str, Any]:
    """Invalidate an approval when a bound field or gate changes."""

    approval = _fetch_approval(connection, approval_id, lock=True)
    if approval["state"] not in ("pending", "approved"):
        raise ApprovalError("only pending or approved requests can be invalidated")
    connection.execute(
        text(
            "UPDATE approval_request SET state = 'invalidated', state_reason = :reason "
            "WHERE approval_id = :approval_id"
        ),
        {"reason": reason, "approval_id": approval_id},
    )
    append_audit_event(
        connection,
        tenant_id=approval["tenant_id"],
        actor_id=actor_id,
        action="approval.invalidated",
        object_type="approval_request",
        object_id=approval_id,
        outcome="invalidated",
        approval_id=approval_id,
    )
    return _fetch_approval(connection, approval_id)


def assert_approval_valid(
    connection: Connection,
    *,
    approval_id: str,
    action_type: str,
    target_type: str,
    target_id: str,
    environment: str | None = None,
    release_candidate_id: str | None = None,
    evidence_bundle_id: str | None = None,
) -> dict[str, Any]:
    """Fail closed unless an approved, unexpired, gate-passing binding exists."""

    approval = _fetch_approval(connection, approval_id)
    if approval["state"] != "approved":
        raise ApprovalError("approval request is not approved")
    now = datetime.now(UTC)
    expires_at = approval["expires_at"]
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if now >= expires_at:
        raise ApprovalError("approval request expired")
    if approval["binding_version"] != BINDING_VERSION or not approval["binding_canonical"]:
        raise ApprovalError("approval binding version/canonical payload is invalid")
    canonical = canonical_binding_json(
        action_type=action_type,
        target_type=target_type,
        target_id=target_id,
        tenant_id=approval["tenant_id"],
        environment=environment,
        release_candidate_id=release_candidate_id,
        evidence_bundle_id=evidence_bundle_id,
        proposed_action=approval["proposed_action"],
        target_snapshot=approval["target_snapshot"],
    )
    if canonical != approval["binding_canonical"]:
        raise ApprovalError("approval binding mismatch")
    expected = compute_binding_digest(
        action_type=action_type,
        target_type=target_type,
        target_id=target_id,
        tenant_id=approval["tenant_id"],
        environment=environment,
        release_candidate_id=release_candidate_id,
        evidence_bundle_id=evidence_bundle_id,
        proposed_action=approval["proposed_action"],
        target_snapshot=approval["target_snapshot"],
    )
    if approval["binding_digest"] != expected:
        raise ApprovalError("approval binding digest mismatch")
    if not _gates_pass(connection, approval_id):
        raise ApprovalError("bound gate has not passed")
    if not _quorum_satisfied(connection, approval):
        raise ApprovalError("approval quorum is not satisfied")
    validate_target_exists(
        connection,
        target_type=target_type,
        target_id=target_id,
        tenant_id=approval["tenant_id"],
    )
    if not _target_snapshot_matches(connection, approval):
        raise ApprovalError("bound target content changed; approval must be invalidated")
    return approval
