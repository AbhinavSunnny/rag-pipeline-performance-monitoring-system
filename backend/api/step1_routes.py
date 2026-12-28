"""ITER-005 Step 1 approval-bound document deletion request."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from backend.api.context import (
    Principal,
    get_principal,
    require_tenant_capability,
    scoped_connection,
)
from backend.api.errors import ApiError
from backend.api.limits import enforce_rate_limit
from backend.db.approvals import ApprovalError, create_approval_request, load_target_snapshot
from backend.db.audit import append_audit_event


class RetentionPolicyUpdate(BaseModel):
    data_class: str = Field(min_length=1, max_length=100)
    duration_value: int = Field(gt=0)
    duration_unit: str = Field(min_length=1, max_length=50)
    source: Literal["proposed_default", "configurable", "governance_required"]
    notes: str | None = Field(default=None, max_length=2000)
    approval_policy_version: str = Field(min_length=1, max_length=100)
    required_approvals: int = Field(ge=1, le=5)
    required_roles: list[str] = Field(default_factory=list)
    expires_at: datetime


class DeletionRequestCreate(BaseModel):
    approval_policy_version: str = Field(min_length=1, max_length=100)
    required_approvals: int = Field(ge=1, le=5)
    required_roles: list[str] = Field(default_factory=list)
    expires_at: datetime


def register_step1_routes(app: FastAPI) -> None:

    @app.get("/api/v1/retention-policies")
    def list_retention_policies(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_retention_policy")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            rows = (
                connection.execute(
                    text("SELECT * FROM retention_policy ORDER BY data_class, policy_id")
                )
                .mappings()
                .all()
            )
        return {
            "items": [
                {
                    "policy_id": str(row["policy_id"]),
                    "tenant_id": row["tenant_id"],
                    "data_class": row["data_class"],
                    "duration_value": row["duration_value"],
                    "duration_unit": row["duration_unit"],
                    "source": row["source"],
                    "status": row["status"],
                    "approved_by": row["approved_by"],
                    "approved_at": row["approved_at"].isoformat() if row["approved_at"] else None,
                    "approval_id": row["approval_id"],
                    "notes": row["notes"],
                }
                for row in rows
            ]
        }

    @app.put("/api/v1/retention-policies/{policy_id}", status_code=202)
    def put_retention_policy(
        policy_id: str,
        body: RetentionPolicyUpdate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_retention_policy")
        expires = body.expires_at if body.expires_at.tzinfo else body.expires_at.replace(tzinfo=UTC)
        change_id = f"chg_{uuid.uuid4().hex}"
        approval_id = f"apr_{uuid.uuid4().hex}"
        new_payload = {
            "data_class": body.data_class,
            "duration_value": body.duration_value,
            "duration_unit": body.duration_unit,
            "source": body.source,
            "notes": body.notes,
        }
        new_digest = hashlib.sha256(json.dumps(new_payload, sort_keys=True).encode()).hexdigest()
        try:
            with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
                existing = (
                    connection.execute(
                        text("SELECT * FROM retention_policy WHERE policy_id = :id"),
                        {"id": policy_id},
                    )
                    .mappings()
                    .first()
                )
            old_payload = (
                {
                    "data_class": existing["data_class"],
                    "duration_value": existing["duration_value"],
                    "duration_unit": existing["duration_unit"],
                    "source": existing["source"],
                    "notes": existing["notes"],
                }
                if existing
                else {}
            )
            old_digest = hashlib.sha256(
                json.dumps(old_payload, sort_keys=True).encode()
            ).hexdigest()
            if old_digest == new_digest:
                raise ApiError(409, "no_change", "Retention policy change is a no-op")
            snapshot = {
                "change_id": change_id,
                "tenant_id": principal.tenant_id,
                "scope_type": "tenant",
                "scope_id": principal.tenant_id,
                "config_key": f"retention_policy:{policy_id}",
                "config_version_id": None,
                "old_digest": old_digest,
                "new_digest": new_digest,
                "environment": None,
            }
            proposed = {**snapshot, "new_policy": new_payload, "policy_id": policy_id}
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
                    expires_at=expires,
                    required_approvals=body.required_approvals,
                    approval_policy_version=body.approval_policy_version,
                    environment=None,
                    proposed_action=proposed,
                    target_snapshot=snapshot,
                    required_roles=body.required_roles,
                    correlation_id=getattr(request.state, "request_id", None),
                )
                connection.execute(
                    text(
                        "INSERT INTO config_change (change_id, tenant_id, scope_type, scope_id, "
                        "config_key, config_version_id, old_digest, new_digest, changed_by, "
                        "approval_id, environment, state, correlation_id) VALUES "
                        "(:cid, :tid, 'tenant', :tid, :ckey, NULL, :old, :new, :actor, :aid, "
                        "NULL, 'pending_approval', :corr)"
                    ),
                    {
                        "cid": change_id,
                        "tid": principal.tenant_id,
                        "ckey": f"retention_policy:{policy_id}",
                        "old": old_digest,
                        "new": new_digest,
                        "actor": principal.actor_id,
                        "aid": approval_id,
                        "corr": getattr(request.state, "request_id", None),
                    },
                )
                if existing is None:
                    connection.execute(
                        text(
                            "INSERT INTO retention_policy (policy_id, tenant_id, data_class, "
                            "duration_value, duration_unit, source, status, approval_id, notes) "
                            "VALUES (:pid, :tid, :dc, :dv, :du, :src, 'proposed', :aid, :notes)"
                        ),
                        {
                            "pid": policy_id,
                            "tid": principal.tenant_id,
                            "dc": body.data_class,
                            "dv": body.duration_value,
                            "du": body.duration_unit,
                            "src": body.source,
                            "aid": approval_id,
                            "notes": body.notes,
                        },
                    )
                else:
                    connection.execute(
                        text(
                            "UPDATE retention_policy SET data_class=:dc, duration_value=:dv, "
                            "duration_unit=:du, source=:src, notes=:notes, status='proposed', "
                            "approval_id=:aid WHERE policy_id=:pid"
                        ),
                        {
                            "pid": policy_id,
                            "dc": body.data_class,
                            "dv": body.duration_value,
                            "du": body.duration_unit,
                            "src": body.source,
                            "notes": body.notes,
                            "aid": approval_id,
                        },
                    )
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="retention_policy.change_requested",
                    object_type="config_change",
                    object_id=change_id,
                    outcome="pending_approval",
                    approval_id=approval_id,
                    correlation_id=getattr(request.state, "request_id", None),
                )
        except ApprovalError as exc:
            raise ApiError(409, "approval_invalid", str(exc)) from exc
        except IntegrityError as exc:
            raise ApiError(409, "retention_conflict", "Retention policy conflict") from exc
        return {
            "policy_id": policy_id,
            "change_id": change_id,
            "approval_id": approval_id,
            "state": "pending_approval",
        }

    @app.post("/api/v1/documents/{doc_id}/deletion-requests", status_code=202)
    def request_document_deletion(
        doc_id: str,
        body: DeletionRequestCreate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_document")
        expires = body.expires_at if body.expires_at.tzinfo else body.expires_at.replace(tzinfo=UTC)
        approval_id = f"apr_{uuid.uuid4().hex}"
        try:
            with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
                kb_ids = (
                    connection.execute(
                        text("SELECT kb_id FROM document_kb WHERE doc_id = :id"), {"id": doc_id}
                    )
                    .scalars()
                    .all()
                )
            if not any(str(kb) in principal.authorized_kb_ids for kb in kb_ids):
                raise ApiError(404, "not_found", "Document not found")
            with scoped_connection(
                app.state.engine, principal.tenant_id, "rag_approval_writer"
            ) as connection:
                snapshot = load_target_snapshot(
                    connection,
                    target_type="document",
                    target_id=doc_id,
                    tenant_id=principal.tenant_id,
                )
                if snapshot is None:
                    raise ApiError(404, "not_found", "Document not found")
                proposed = {**snapshot, "requested_action": "soft_delete"}
                create_approval_request(
                    connection,
                    approval_id=approval_id,
                    tenant_id=principal.tenant_id,
                    action_type="deletion_purge",
                    target_type="document",
                    target_id=doc_id,
                    requested_by=principal.actor_id,
                    expires_at=expires,
                    required_approvals=body.required_approvals,
                    approval_policy_version=body.approval_policy_version,
                    environment="development",
                    proposed_action=proposed,
                    target_snapshot=snapshot,
                    required_roles=body.required_roles,
                    correlation_id=getattr(request.state, "request_id", None),
                )
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="document.deletion_requested",
                    object_type="document",
                    object_id=doc_id,
                    outcome="pending",
                    approval_id=approval_id,
                    correlation_id=getattr(request.state, "request_id", None),
                )
        except ApprovalError as exc:
            raise ApiError(409, "approval_invalid", str(exc)) from exc
        except IntegrityError as exc:
            raise ApiError(409, "deletion_conflict", "Deletion request conflict") from exc
        return {"doc_id": doc_id, "approval_id": approval_id, "status": "pending_approval"}
