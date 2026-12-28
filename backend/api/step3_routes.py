"""ITER-004 Step 3 detection, alerts, dispositions and suppression APIs."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend.api.audit import append_denied_audit
from backend.api.context import (
    Principal,
    get_principal,
    require_tenant_capability,
    scoped_connection,
)
from backend.api.errors import ApiError
from backend.api.limits import enforce_rate_limit
from backend.api.pagination import PageRequest, encode_cursor, page_request
from backend.db.approvals import (
    ApprovalError,
    assert_approval_valid,
    create_approval_request,
)
from backend.db.audit import append_audit_event


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return str(value)


def _digest(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(payload).hexdigest()


def _parse_dt(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class BaselineCreate(BaseModel):
    service: str = Field(min_length=1, max_length=200)
    environment: Literal["development", "staging", "production"]
    version_scope: dict[str, Any] = Field(default_factory=dict)
    workload_ref: str = Field(min_length=1, max_length=300)
    metrics: dict[str, Any] = Field(min_length=1)


class AlertRuleCreate(BaseModel):
    rule_id: str | None = None
    signal: str = Field(min_length=1, max_length=200)
    rule_type: Literal["threshold", "baseline", "trend"]
    threshold_policy: dict[str, Any] = Field(min_length=1)
    window_seconds: int = Field(gt=0, le=86400)
    severity: Literal["critical", "high", "medium", "low", "info"]
    approval_policy_version: str = Field(min_length=1, max_length=100)
    required_approvals: int = Field(ge=1, le=5)
    required_roles: list[str] = Field(default_factory=list)
    expires_at: datetime
    environment: Literal["development", "staging", "production"] | None = None

    @field_validator("threshold_policy")
    @classmethod
    def _require_service_and_runbook(cls, value: dict[str, Any]) -> dict[str, Any]:
        if not value.get("service") or not value.get("runbook_link"):
            raise ValueError("threshold_policy requires service and runbook_link")
        return value


class AlertRulePatch(BaseModel):
    signal: str | None = Field(default=None, min_length=1, max_length=200)
    rule_type: Literal["threshold", "baseline", "trend"] | None = None
    threshold_policy: dict[str, Any] | None = None
    window_seconds: int | None = Field(default=None, gt=0, le=86400)
    severity: Literal["critical", "high", "medium", "low", "info"] | None = None
    approval_policy_version: str = Field(min_length=1, max_length=100)
    required_approvals: int = Field(ge=1, le=5)
    required_roles: list[str] = Field(default_factory=list)
    expires_at: datetime
    environment: Literal["development", "staging", "production"] | None = None


class TransitionBody(BaseModel):
    to_state: Literal["open", "acknowledged", "investigating", "resolved", "closed"]
    note: str | None = Field(default=None, max_length=1000)


class DispositionBody(BaseModel):
    label: Literal["true_positive", "false_positive", "benign"]
    cause_category: str = Field(min_length=1, max_length=100)
    note: str | None = Field(default=None, max_length=1000)


class SuppressionCreate(BaseModel):
    scope_type: Literal["rule", "service", "alert"]
    scope_id: str = Field(min_length=1, max_length=200)
    justification: str = Field(min_length=1, max_length=1000)
    starts_at: datetime
    expires_at: datetime
    approval_policy_version: str = Field(min_length=1, max_length=100)
    required_approvals: int = Field(ge=1, le=5)
    required_roles: list[str] = Field(default_factory=list)
    environment: Literal["development", "staging", "production"] | None = None


class SuppressionExtend(BaseModel):
    new_expires_at: datetime
    justification: str = Field(min_length=1, max_length=1000)
    approval_policy_version: str = Field(min_length=1, max_length=100)
    required_approvals: int = Field(ge=1, le=5)
    required_roles: list[str] = Field(default_factory=list)


class SuppressionRevoke(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


def _rule_dict(row: Any) -> dict[str, Any]:
    return {
        "rule_id": str(row["rule_id"]),
        "signal": str(row["signal"]),
        "rule_type": str(row["rule_type"]),
        "threshold_policy": row["threshold_policy"] or {},
        "window_seconds": int(row["window_seconds"]),
        "severity": str(row["severity"]),
        "enabled": bool(row["enabled"]),
        "config_version_id": row["config_version_id"],
        "approval_id": str(row["approval_id"]),
        "created_at": _iso(row["created_at"]),
    }


def _alert_dict(row: Any) -> dict[str, Any]:
    return {
        "alert_id": str(row["alert_id"]),
        "rule_id": str(row["rule_id"]),
        "severity": str(row["severity"]),
        "service": str(row["service"]),
        "version_ids": row["version_ids"] or {},
        "stage": row["stage"],
        "metric": str(row["metric"]),
        "observed_value": float(row["observed_value"]),
        "baseline_value": (
            float(row["baseline_value"]) if row["baseline_value"] is not None else None
        ),
        "baseline_id": row["baseline_id"],
        "window_start": _iso(row["window_start"]),
        "window_end": _iso(row["window_end"]),
        "runbook_link": str(row["runbook_link"]),
        "dedupe_key": str(row["dedupe_key"]),
        "state": str(row["state"]),
        "created_at": _iso(row["created_at"]),
        "resolved_at": _iso(row["resolved_at"]),
    }


def _suppression_dict(row: Any) -> dict[str, Any]:
    return {
        "suppression_id": str(row["suppression_id"]),
        "scope_type": str(row["scope_type"]),
        "scope_id": str(row["scope_id"]),
        "rule_id": row["rule_id"],
        "alert_id": row["alert_id"],
        "service": row["service"],
        "justification": str(row["justification"]),
        "requested_by": row["requested_by"],
        "approved_by": row["approved_by"],
        "approval_id": str(row["approval_id"]),
        "starts_at": _iso(row["starts_at"]),
        "expires_at": _iso(row["expires_at"]),
        "state": str(row["state"]),
        "ended_at": _iso(row["ended_at"]),
        "ended_by": row["ended_by"],
        "end_reason": row["end_reason"],
        "extended_from_suppression_id": row["extended_from_suppression_id"],
        "created_at": _iso(row["created_at"]),
    }


ALLOWED_TRANSITIONS = {
    "open": {"acknowledged", "resolved", "closed"},
    "acknowledged": {"investigating", "resolved", "closed"},
    "investigating": {"resolved", "closed"},
    "resolved": {"closed"},
    "closed": set(),
}


def _map_approval_error(exc: Exception) -> ApiError:
    return ApiError(409, "approval_invalid", str(exc))


def register_step3_routes(app: FastAPI) -> None:
    @app.get("/api/v1/baselines")
    def list_baselines(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        service: str | None = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_baselines")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            if service:
                rows = (
                    connection.execute(
                        text(
                            "SELECT * FROM baseline_record WHERE service = :service "
                            "ORDER BY created_at DESC"
                        ),
                        {"service": service},
                    )
                    .mappings()
                    .all()
                )
            else:
                rows = (
                    connection.execute(
                        text("SELECT * FROM baseline_record ORDER BY created_at DESC")
                    )
                    .mappings()
                    .all()
                )
        return {
            "items": [
                {
                    "baseline_id": str(row["baseline_id"]),
                    "service": str(row["service"]),
                    "environment": str(row["environment"]),
                    "version_scope": row["version_scope"] or {},
                    "workload_ref": str(row["workload_ref"]),
                    "metrics": row["metrics"] or {},
                    "approved_by": row["approved_by"],
                    "approved_at": _iso(row["approved_at"]),
                    "status": str(row["status"]),
                    "created_at": _iso(row["created_at"]),
                }
                for row in rows
            ]
        }

    @app.post("/api/v1/baselines", status_code=201)
    def create_baseline(
        body: BaselineCreate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_baselines")
        baseline_id = _new_id("baseline")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text(
                        """
                        INSERT INTO baseline_record (
                            baseline_id, tenant_id, service, environment, version_scope,
                            workload_ref, metrics, approved_by, approved_at, status
                        ) VALUES (
                            :baseline_id, :tenant_id, :service, :environment,
                            CAST(:version_scope AS jsonb), :workload_ref, CAST(:metrics AS jsonb),
                            :approved_by, now(), 'approved'
                        ) RETURNING *
                        """
                    ),
                    {
                        "baseline_id": baseline_id,
                        "tenant_id": principal.tenant_id,
                        "service": body.service,
                        "environment": body.environment,
                        "version_scope": json.dumps(body.version_scope, sort_keys=True),
                        "workload_ref": body.workload_ref,
                        "metrics": json.dumps(body.metrics, sort_keys=True),
                        "approved_by": principal.actor_id,
                    },
                )
                .mappings()
                .one()
            )
            append_audit_event(
                connection,
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                action="baseline.created",
                object_type="baseline_record",
                object_id=baseline_id,
                outcome="approved",
                correlation_id=getattr(request.state, "request_id", None),
            )
        return {
            "baseline_id": baseline_id,
            "status": "approved",
            "service": row["service"],
            "environment": row["environment"],
            "metrics": row["metrics"] or {},
            "approved_by": row["approved_by"],
            "approved_at": _iso(row["approved_at"]),
        }

    @app.get("/api/v1/alert-rules")
    def list_alert_rules(
        request: Request, principal: Annotated[Principal, Depends(get_principal)]
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_alerts")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            rows = (
                connection.execute(text("SELECT * FROM alert_rule ORDER BY created_at DESC"))
                .mappings()
                .all()
            )
        return {"items": [_rule_dict(row) for row in rows]}

    def _create_rule_change(
        principal: Principal,
        request: Request,
        *,
        rule_id: str,
        rule_payload: dict[str, Any],
        change_type: str,
        old_digest: str,
        policy_version: str,
        required_approvals: int,
        required_roles: list[str],
        expires_at: datetime,
        environment: str | None,
        existing_rule_id: str | None = None,
    ) -> dict[str, Any]:
        approval_id = _new_id("apr")
        change_id = _new_id("cfg")
        new_digest = _digest(rule_payload)
        if old_digest == new_digest:
            raise ApiError(422, "no_change", "No effective alert-rule change supplied")
        snapshot = {
            "change_id": change_id,
            "tenant_id": principal.tenant_id,
            "scope_type": "tenant",
            "scope_id": principal.tenant_id,
            "config_key": f"alert_rule:{rule_id}",
            "config_version_id": None,
            "old_digest": old_digest,
            "new_digest": new_digest,
            "environment": environment,
        }
        try:
            with scoped_connection(
                app.state.engine, principal.tenant_id, "rag_approval_writer"
            ) as connection:
                create_approval_request(
                    connection,
                    approval_id=approval_id,
                    tenant_id=principal.tenant_id,
                    action_type="config_change",
                    target_type="config_change",
                    target_id=change_id,
                    requested_by=principal.actor_id,
                    expires_at=_parse_dt(expires_at),
                    required_approvals=required_approvals,
                    approval_policy_version=policy_version,
                    environment=environment,
                    proposed_action={"change_type": change_type, "rule": rule_payload},
                    target_snapshot=snapshot,
                    required_roles=required_roles,
                    correlation_id=getattr(request.state, "request_id", None),
                )
                gate_id = _new_id("gate")
                connection.execute(
                    text(
                        "SELECT app_attach_rule_validation_gate("
                        ":approval_id, :gate_id, :environment, 'pass')"
                    ),
                    {
                        "approval_id": approval_id,
                        "gate_id": gate_id,
                        "environment": environment or "development",
                    },
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO config_change (
                            change_id, tenant_id, scope_type, scope_id, config_key,
                            config_version_id, old_digest, new_digest, changed_by,
                            approval_id, environment, state, correlation_id
                        ) VALUES (
                            :change_id, :tenant_id, 'tenant', :tenant_id, :config_key,
                            NULL, :old_digest, :new_digest, :changed_by, :approval_id,
                            :environment, 'pending_approval', :correlation_id
                        )
                        """
                    ),
                    {
                        "change_id": change_id,
                        "tenant_id": principal.tenant_id,
                        "config_key": snapshot["config_key"],
                        "old_digest": old_digest,
                        "new_digest": new_digest,
                        "changed_by": principal.actor_id,
                        "approval_id": approval_id,
                        "environment": environment,
                        "correlation_id": getattr(request.state, "request_id", None),
                    },
                )
                if change_type == "create":
                    connection.execute(
                        text(
                            """
                            INSERT INTO alert_rule (
                                rule_id, tenant_id, signal, rule_type, threshold_policy,
                                window_seconds, severity, enabled, approval_id
                            ) VALUES (
                                :rule_id, :tenant_id, :signal, :rule_type,
                                CAST(:threshold_policy AS jsonb), :window_seconds,
                                :severity, false, :approval_id
                            )
                            """
                        ),
                        {
                            "rule_id": rule_id,
                            "tenant_id": principal.tenant_id,
                            "signal": rule_payload["signal"],
                            "rule_type": rule_payload["rule_type"],
                            "threshold_policy": json.dumps(
                                rule_payload["threshold_policy"], sort_keys=True
                            ),
                            "window_seconds": rule_payload["window_seconds"],
                            "severity": rule_payload["severity"],
                            "approval_id": approval_id,
                        },
                    )
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="config_change.requested",
                    object_type="config_change",
                    object_id=change_id,
                    outcome="pending_approval",
                    approval_id=approval_id,
                    correlation_id=getattr(request.state, "request_id", None),
                )
        except ApprovalError as exc:
            raise _map_approval_error(exc) from exc
        return {
            "change_id": change_id,
            "approval_id": approval_id,
            "rule_id": existing_rule_id or rule_id,
            "change_type": change_type,
            "state": "pending_approval",
            "new_digest": new_digest,
        }

    @app.post("/api/v1/alert-rules", status_code=201)
    def create_alert_rule(
        body: AlertRuleCreate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_alerts")
        rule_id = body.rule_id or _new_id("rule")
        rule_payload = {
            "signal": body.signal,
            "rule_type": body.rule_type,
            "threshold_policy": body.threshold_policy,
            "window_seconds": body.window_seconds,
            "severity": body.severity,
        }
        return _create_rule_change(
            principal,
            request,
            rule_id=rule_id,
            rule_payload=rule_payload,
            change_type="create",
            old_digest="none",
            policy_version=body.approval_policy_version,
            required_approvals=body.required_approvals,
            required_roles=body.required_roles,
            expires_at=body.expires_at,
            environment=body.environment,
        )

    @app.patch("/api/v1/alert-rules/{rule_id}")
    def patch_alert_rule(
        rule_id: str,
        body: AlertRulePatch,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_alerts")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text("SELECT * FROM alert_rule WHERE rule_id = :rule_id"),
                    {"rule_id": rule_id},
                )
                .mappings()
                .first()
            )
        if row is None:
            raise ApiError(404, "not_found", "Alert rule not found")
        old_payload: dict[str, Any] = {
            "signal": row["signal"],
            "rule_type": row["rule_type"],
            "threshold_policy": dict(row["threshold_policy"] or {}),
            "window_seconds": int(row["window_seconds"]),
            "severity": row["severity"],
        }
        threshold_policy: dict[str, Any] = (
            body.threshold_policy
            if body.threshold_policy is not None
            else dict(old_payload["threshold_policy"])
        )
        new_payload: dict[str, Any] = {
            "signal": body.signal if body.signal is not None else old_payload["signal"],
            "rule_type": body.rule_type if body.rule_type is not None else old_payload["rule_type"],
            "threshold_policy": threshold_policy,
            "window_seconds": (
                body.window_seconds
                if body.window_seconds is not None
                else old_payload["window_seconds"]
            ),
            "severity": body.severity if body.severity is not None else old_payload["severity"],
        }
        if not threshold_policy.get("service") or not threshold_policy.get("runbook_link"):
            raise ApiError(
                422,
                "validation_error",
                "threshold_policy requires service and runbook_link",
            )
        return _create_rule_change(
            principal,
            request,
            rule_id=rule_id,
            rule_payload=new_payload,
            change_type="update",
            old_digest=_digest(old_payload),
            policy_version=body.approval_policy_version,
            required_approvals=body.required_approvals,
            required_roles=body.required_roles,
            expires_at=body.expires_at,
            environment=body.environment,
            existing_rule_id=rule_id,
        )

    @app.get("/api/v1/config-changes/{change_id}")
    def get_config_change(
        change_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_alerts")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text("SELECT * FROM config_change WHERE change_id = :change_id"),
                    {"change_id": change_id},
                )
                .mappings()
                .first()
            )
            approval = None
            if row is not None:
                approval = (
                    connection.execute(
                        text(
                            "SELECT approval_id, state, proposed_action, target_snapshot "
                            "FROM approval_request WHERE approval_id = :approval_id"
                        ),
                        {"approval_id": row["approval_id"]},
                    )
                    .mappings()
                    .first()
                )
        if row is None:
            raise ApiError(404, "not_found", "Config change not found")
        return {
            "change_id": str(row["change_id"]),
            "config_key": str(row["config_key"]),
            "old_digest": str(row["old_digest"]),
            "new_digest": str(row["new_digest"]),
            "state": str(row["state"]),
            "approval_id": str(row["approval_id"]),
            "approval_state": approval["state"] if approval else None,
            "proposed_action": approval["proposed_action"] if approval else None,
            "applied_at": _iso(row["applied_at"]),
            "applied_by": row["applied_by"],
        }

    @app.post("/api/v1/config-changes/{change_id}/apply")
    def apply_config_change(
        change_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_alerts")
        try:
            with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
                change = (
                    connection.execute(
                        text("SELECT * FROM config_change WHERE change_id = :change_id"),
                        {"change_id": change_id},
                    )
                    .mappings()
                    .first()
                )
                if change is None:
                    raise ApiError(404, "not_found", "Config change not found")
                if change["state"] == "applied":
                    return {
                        "change_id": change_id,
                        "state": "applied",
                        "idempotent": True,
                    }
                if change["state"] not in ("pending_approval", "approved"):
                    raise ApiError(
                        409, "change_not_applicable", "Config change state is not applicable"
                    )
                assert_approval_valid(
                    connection,
                    approval_id=str(change["approval_id"]),
                    action_type="config_change",
                    target_type="config_change",
                    target_id=change_id,
                    environment=change["environment"],
                )
                approval = (
                    connection.execute(
                        text(
                            "SELECT proposed_action FROM approval_request "
                            "WHERE approval_id = :approval_id"
                        ),
                        {"approval_id": change["approval_id"]},
                    )
                    .mappings()
                    .one()
                )
                proposed = dict(approval["proposed_action"] or {})
                config_key = str(change["config_key"])
                if config_key.startswith("retention_policy:"):
                    new_policy = proposed.get("new_policy")
                    if not isinstance(new_policy, dict):
                        raise ApiError(
                            409, "invalid_change", "Retention change has no policy payload"
                        )
                    policy_id = config_key.split(":", 1)[1]
                    connection.execute(
                        text(
                            "UPDATE config_change SET state='applied', applied_at=now(), "
                            "applied_by=:actor WHERE change_id=:cid"
                        ),
                        {"cid": change_id, "actor": principal.actor_id},
                    )
                    connection.execute(
                        text(
                            "UPDATE retention_policy SET data_class=:dc, duration_value=:dv, "
                            "duration_unit=:du, source=:src, notes=:notes, status='approved', "
                            "approved_by=:actor, approved_at=now() WHERE policy_id=:pid"
                        ),
                        {
                            "pid": policy_id,
                            "dc": new_policy["data_class"],
                            "dv": new_policy["duration_value"],
                            "du": new_policy["duration_unit"],
                            "src": new_policy["source"],
                            "notes": new_policy.get("notes"),
                            "actor": principal.actor_id,
                        },
                    )
                    append_audit_event(
                        connection,
                        tenant_id=principal.tenant_id,
                        actor_id=principal.actor_id,
                        action="config_change.applied",
                        object_type="retention_policy",
                        object_id=policy_id,
                        outcome="approved",
                        approval_id=str(change["approval_id"]),
                        correlation_id=getattr(request.state, "request_id", None),
                    )
                    return {"change_id": change_id, "state": "applied", "policy_id": policy_id}
                raw_rule = proposed.get("rule")
                if not isinstance(raw_rule, dict):
                    raise ApiError(409, "invalid_change", "Config change has no rule payload")
                rule_payload: dict[str, Any] = raw_rule
                if not config_key.startswith("alert_rule:"):
                    raise ApiError(422, "unsupported_change", "Only alert-rule changes supported")
                rule_id = config_key.split(":", 1)[1]
                connection.execute(
                    text(
                        """
                        UPDATE config_change
                        SET state = 'applied', applied_at = now(), applied_by = :applied_by
                        WHERE change_id = :change_id
                        """
                    ),
                    {"change_id": change_id, "applied_by": principal.actor_id},
                )
                connection.execute(
                    text(
                        """
                        UPDATE alert_rule SET
                            signal = :signal, rule_type = :rule_type,
                            threshold_policy = CAST(:threshold_policy AS jsonb),
                            window_seconds = :window_seconds, severity = :severity,
                            enabled = true
                        WHERE rule_id = :rule_id
                        """
                    ),
                    {
                        "rule_id": rule_id,
                        "signal": rule_payload["signal"],
                        "rule_type": rule_payload["rule_type"],
                        "threshold_policy": json.dumps(
                            rule_payload["threshold_policy"], sort_keys=True
                        ),
                        "window_seconds": rule_payload["window_seconds"],
                        "severity": rule_payload["severity"],
                    },
                )
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="config_change.applied",
                    object_type="alert_rule",
                    object_id=rule_id,
                    outcome="applied",
                    approval_id=str(change["approval_id"]),
                    correlation_id=getattr(request.state, "request_id", None),
                )
            return {
                "change_id": change_id,
                "state": "applied",
                "rule_id": rule_id,
                "enabled": True,
            }
        except ApprovalError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="config_change.apply",
                object_type="config_change",
                object_id=change_id,
                reason="approval_invalid",
                correlation_id=getattr(request.state, "request_id", None),
            )
            raise _map_approval_error(exc) from exc
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Configuration store unavailable") from exc

    @app.get("/api/v1/alerts")
    def list_alerts(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        page: Annotated[PageRequest, Depends(page_request)],
        state: str | None = None,
        severity: str | None = None,
        service: str | None = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        clauses = ["1 = 1"]
        params: dict[str, Any] = {"limit": page.limit + 1, "offset": page.offset}
        for column, value in (("state", state), ("severity", severity), ("service", service)):
            if value:
                clauses.append(f"{column} = :{column}")
                params[column] = value
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            rows = (
                connection.execute(
                    text(
                        "SELECT * FROM alert WHERE "
                        + " AND ".join(clauses)
                        + " ORDER BY created_at DESC, alert_id LIMIT :limit OFFSET :offset"
                    ),
                    params,
                )
                .mappings()
                .all()
            )
        more = len(rows) > page.limit
        return {
            "items": [_alert_dict(row) for row in rows[: page.limit]],
            "next_cursor": encode_cursor(page.offset + page.limit) if more else None,
        }

    @app.get("/api/v1/alerts/{alert_id}")
    def get_alert(
        alert_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text("SELECT * FROM alert WHERE alert_id = :alert_id"),
                    {"alert_id": alert_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                raise ApiError(404, "not_found", "Alert not found")
            transitions = (
                connection.execute(
                    text(
                        "SELECT * FROM alert_transition WHERE alert_id = :alert_id "
                        "ORDER BY occurred_at ASC, transition_id"
                    ),
                    {"alert_id": alert_id},
                )
                .mappings()
                .all()
            )
            dispositions = (
                connection.execute(
                    text(
                        "SELECT * FROM alert_disposition WHERE alert_id = :alert_id "
                        "ORDER BY reviewed_at ASC, disposition_id"
                    ),
                    {"alert_id": alert_id},
                )
                .mappings()
                .all()
            )
        return {
            **_alert_dict(row),
            "transitions": [
                {
                    "transition_id": str(item["transition_id"]),
                    "from_state": str(item["from_state"]),
                    "to_state": str(item["to_state"]),
                    "actor_id": item["actor_id"],
                    "note": item["note"],
                    "occurred_at": _iso(item["occurred_at"]),
                }
                for item in transitions
            ],
            "dispositions": [
                {
                    "disposition_id": str(item["disposition_id"]),
                    "label": str(item["label"]),
                    "cause_category": str(item["cause_category"]),
                    "reviewer_id": item["reviewer_id"],
                    "reviewed_at": _iso(item["reviewed_at"]),
                    "note": item["note"],
                }
                for item in dispositions
            ],
        }

    @app.post("/api/v1/alerts/{alert_id}/transitions")
    def transition_alert(
        alert_id: str,
        body: TransitionBody,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_alerts")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text("SELECT * FROM alert WHERE alert_id = :alert_id FOR UPDATE"),
                    {"alert_id": alert_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                raise ApiError(404, "not_found", "Alert not found")
            current = str(row["state"])
            if body.to_state not in ALLOWED_TRANSITIONS[current]:
                raise ApiError(
                    409,
                    "invalid_transition",
                    f"Transition {current} -> {body.to_state} is not allowed",
                )
            transition_id = _new_id("atr")
            connection.execute(
                text(
                    """
                    INSERT INTO alert_transition (
                        transition_id, alert_id, from_state, to_state, actor_id, note
                    ) VALUES (
                        :transition_id, :alert_id, :from_state, :to_state, :actor_id, :note
                    )
                    """
                ),
                {
                    "transition_id": transition_id,
                    "alert_id": alert_id,
                    "from_state": current,
                    "to_state": body.to_state,
                    "actor_id": principal.actor_id,
                    "note": body.note,
                },
            )
            connection.execute(
                text(
                    """
                    UPDATE alert SET state = :to_state,
                        resolved_at = CASE WHEN :to_state IN ('resolved', 'closed')
                            THEN now() ELSE resolved_at END
                    WHERE alert_id = :alert_id
                    """
                ),
                {"to_state": body.to_state, "alert_id": alert_id},
            )
            append_audit_event(
                connection,
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                action="alert.transitioned",
                object_type="alert",
                object_id=alert_id,
                outcome=body.to_state,
                correlation_id=getattr(request.state, "request_id", None),
            )
        return {
            "alert_id": alert_id,
            "transition_id": transition_id,
            "from_state": current,
            "to_state": body.to_state,
        }

    @app.post("/api/v1/alerts/{alert_id}/dispositions", status_code=201)
    def dispose_alert(
        alert_id: str,
        body: DispositionBody,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_alerts")
        disposition_id = _new_id("adp")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            exists = connection.execute(
                text("SELECT 1 FROM alert WHERE alert_id = :alert_id"), {"alert_id": alert_id}
            ).scalar_one_or_none()
            if exists is None:
                raise ApiError(404, "not_found", "Alert not found")
            existing = connection.execute(
                text(
                    "SELECT 1 FROM alert_disposition WHERE alert_id = :alert_id "
                    "AND reviewer_id = :reviewer_id"
                ),
                {"alert_id": alert_id, "reviewer_id": principal.actor_id},
            ).scalar_one_or_none()
            if existing is not None:
                raise ApiError(
                    409, "duplicate_disposition", "Disposition already recorded by reviewer"
                )
            connection.execute(
                text(
                    """
                    INSERT INTO alert_disposition (
                        disposition_id, alert_id, label, cause_category, reviewer_id, note
                    ) VALUES (
                        :disposition_id, :alert_id, :label, :cause_category, :reviewer_id, :note
                    )
                    """
                ),
                {
                    "disposition_id": disposition_id,
                    "alert_id": alert_id,
                    "label": body.label,
                    "cause_category": body.cause_category,
                    "reviewer_id": principal.actor_id,
                    "note": body.note,
                },
            )
            append_audit_event(
                connection,
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                action="alert.dispositioned",
                object_type="alert",
                object_id=alert_id,
                outcome=body.label,
                correlation_id=getattr(request.state, "request_id", None),
            )
        return {
            "disposition_id": disposition_id,
            "alert_id": alert_id,
            "label": body.label,
            "cause_category": body.cause_category,
        }

    def _suppression_scope(
        connection: Any, principal: Principal, body: SuppressionCreate
    ) -> dict[str, Any]:
        rule_id = None
        alert_id = None
        service = None
        if body.scope_type == "rule":
            found = connection.execute(
                text("SELECT 1 FROM alert_rule WHERE rule_id = :rule_id"),
                {"rule_id": body.scope_id},
            ).scalar_one_or_none()
            if found is None:
                raise ApiError(404, "not_found", "Alert rule not found")
            rule_id = body.scope_id
        elif body.scope_type == "alert":
            found = connection.execute(
                text("SELECT 1 FROM alert WHERE alert_id = :alert_id"),
                {"alert_id": body.scope_id},
            ).scalar_one_or_none()
            if found is None:
                raise ApiError(404, "not_found", "Alert not found")
            alert_id = body.scope_id
        else:
            if not body.scope_id.strip():
                raise ApiError(422, "validation_error", "service scope requires service name")
            service = body.scope_id
        return {"rule_id": rule_id, "alert_id": alert_id, "service": service}

    def _create_suppression_request(
        principal: Principal,
        request: Request,
        body: SuppressionCreate,
        *,
        extended_from: str | None = None,
        starts_at_override: datetime | None = None,
    ) -> dict[str, Any]:
        starts_at = _parse_dt(starts_at_override or body.starts_at)
        expires_at = _parse_dt(body.expires_at)
        now = datetime.now(UTC)
        if expires_at <= starts_at:
            raise ApiError(422, "validation_error", "expires_at must be after starts_at")
        if expires_at <= now:
            raise ApiError(422, "validation_error", "expires_at must be in the future")
        suppression_id = _new_id("sup")
        approval_id = _new_id("apr")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as scope_conn:
            scope = _suppression_scope(scope_conn, principal, body)
        snapshot = {
            "suppression_id": suppression_id,
            "tenant_id": principal.tenant_id,
            "scope_type": body.scope_type,
            "scope_id": body.scope_id,
            "rule_id": scope["rule_id"],
            "alert_id": scope["alert_id"],
            "service": scope["service"],
            "justification": body.justification,
            "starts_at": _iso(starts_at),
            "expires_at": _iso(expires_at),
        }
        try:
            with scoped_connection(
                app.state.engine, principal.tenant_id, "rag_approval_writer"
            ) as connection:
                create_approval_request(
                    connection,
                    approval_id=approval_id,
                    tenant_id=principal.tenant_id,
                    action_type="alert_suppression",
                    target_type="alert_suppression",
                    target_id=suppression_id,
                    requested_by=principal.actor_id,
                    expires_at=expires_at,
                    required_approvals=body.required_approvals,
                    approval_policy_version=body.approval_policy_version,
                    environment=body.environment,
                    proposed_action={
                        "scope_type": body.scope_type,
                        "scope_id": body.scope_id,
                        "starts_at": _iso(starts_at),
                        "expires_at": _iso(expires_at),
                        "justification": body.justification,
                    },
                    target_snapshot=snapshot,
                    required_roles=body.required_roles,
                    correlation_id=getattr(request.state, "request_id", None),
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO alert_suppression (
                            suppression_id, tenant_id, scope_type, scope_id, rule_id,
                            alert_id, service, justification, requested_by, approval_id,
                            starts_at, expires_at, state, extended_from_suppression_id
                        ) VALUES (
                            :suppression_id, :tenant_id, :scope_type, :scope_id, :rule_id,
                            :alert_id, :service, :justification, :requested_by, :approval_id,
                            :starts_at, :expires_at, 'scheduled', :extended_from
                        )
                        """
                    ),
                    {
                        "suppression_id": suppression_id,
                        "tenant_id": principal.tenant_id,
                        "scope_type": body.scope_type,
                        "scope_id": body.scope_id,
                        "rule_id": scope["rule_id"],
                        "alert_id": scope["alert_id"],
                        "service": scope["service"],
                        "justification": body.justification,
                        "requested_by": principal.actor_id,
                        "approval_id": approval_id,
                        "starts_at": starts_at,
                        "expires_at": expires_at,
                        "extended_from": extended_from,
                    },
                )
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="alert_suppression.requested",
                    object_type="alert_suppression",
                    object_id=suppression_id,
                    outcome="scheduled",
                    approval_id=approval_id,
                    correlation_id=getattr(request.state, "request_id", None),
                )
        except ApprovalError as exc:
            raise _map_approval_error(exc) from exc
        return {
            "suppression_id": suppression_id,
            "approval_id": approval_id,
            "state": "scheduled",
            "scope_type": body.scope_type,
            "scope_id": body.scope_id,
            "starts_at": _iso(starts_at),
            "expires_at": _iso(expires_at),
            "extended_from_suppression_id": extended_from,
        }

    @app.get("/api/v1/alert-suppressions")
    def list_suppressions(
        request: Request, principal: Annotated[Principal, Depends(get_principal)]
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            rows = (
                connection.execute(text("SELECT * FROM alert_suppression ORDER BY created_at DESC"))
                .mappings()
                .all()
            )
        return {"items": [_suppression_dict(row) for row in rows]}

    @app.get("/api/v1/alert-suppressions/{suppression_id}")
    def get_suppression(
        suppression_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text("SELECT * FROM alert_suppression WHERE suppression_id = :id"),
                    {"id": suppression_id},
                )
                .mappings()
                .first()
            )
        if row is None:
            raise ApiError(404, "not_found", "Suppression not found")
        return _suppression_dict(row)

    @app.post("/api/v1/alert-suppressions", status_code=201)
    def create_suppression(
        body: SuppressionCreate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "approve.alert_suppression")
        return _create_suppression_request(principal, request, body)

    @app.post("/api/v1/alert-suppressions/{suppression_id}/extend", status_code=201)
    def extend_suppression(
        suppression_id: str,
        body: SuppressionExtend,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "approve.alert_suppression")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            existing = (
                connection.execute(
                    text("SELECT * FROM alert_suppression WHERE suppression_id = :id"),
                    {"id": suppression_id},
                )
                .mappings()
                .first()
            )
            if existing is None:
                raise ApiError(404, "not_found", "Suppression not found")
            new_body = SuppressionCreate(
                scope_type=existing["scope_type"],
                scope_id=existing["scope_id"],
                justification=body.justification,
                starts_at=existing["expires_at"],
                expires_at=body.new_expires_at,
                approval_policy_version=body.approval_policy_version,
                required_approvals=body.required_approvals,
                required_roles=body.required_roles,
            )
            _suppression_scope(connection, principal, new_body)
        return _create_suppression_request(
            principal,
            request,
            new_body,
            extended_from=suppression_id,
            starts_at_override=existing["expires_at"],
        )

    @app.post("/api/v1/alert-suppressions/{suppression_id}/revoke")
    def revoke_suppression(
        suppression_id: str,
        body: SuppressionRevoke,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_alerts")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text("SELECT * FROM alert_suppression WHERE suppression_id = :id FOR UPDATE"),
                    {"id": suppression_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                raise ApiError(404, "not_found", "Suppression not found")
            if row["state"] in ("revoked", "expired"):
                return {
                    "suppression_id": suppression_id,
                    "state": str(row["state"]),
                    "idempotent": True,
                }
            connection.execute(
                text(
                    """
                    UPDATE alert_suppression
                    SET state = 'revoked', ended_at = now(), ended_by = :ended_by,
                        end_reason = :reason
                    WHERE suppression_id = :id
                    """
                ),
                {"ended_by": principal.actor_id, "reason": body.reason, "id": suppression_id},
            )
            append_audit_event(
                connection,
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                action="alert_suppression.revoked",
                object_type="alert_suppression",
                object_id=suppression_id,
                outcome="revoked",
                correlation_id=getattr(request.state, "request_id", None),
            )
        return {
            "suppression_id": suppression_id,
            "state": "revoked",
            "ended_by": principal.actor_id,
            "reason": body.reason,
        }
