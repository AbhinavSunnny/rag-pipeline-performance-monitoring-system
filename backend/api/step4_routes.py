"""ITER-004 Step 4 incident response and evidence workbench APIs."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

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
from backend.db.approvals import ApprovalError, assert_approval_valid
from backend.db.audit import append_audit_event

ITEM_TYPES = (
    "metric_snapshot",
    "log_excerpt",
    "trace",
    "affected_request",
    "version_record",
    "config_change",
    "approval_record",
    "audit_event",
    "timeline_event",
    "deployment_record",
    "evaluation_report",
    "stored_object",
    "external_document",
)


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


def _manifest_digest(items: list[dict[str, Any]]) -> str:
    payload = json.dumps(items, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(payload).hexdigest()


class ServiceImpact(BaseModel):
    service: str = Field(min_length=1, max_length=200)
    stage: str | None = None
    impact_note: str | None = None


class IncidentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    severity: Literal["critical", "high", "medium", "low", "info"]
    origin: Literal["alert_triggered", "manually_reported", "system_detected"]
    alert_ids: list[str] = Field(default_factory=list)
    owner_actor_id: str | None = None
    affected_request_ids: list[str] = Field(default_factory=list)
    version_ids: dict[str, Any] = Field(default_factory=dict)
    impact_summary: str | None = None
    root_cause: str | None = None
    services: list[ServiceImpact] = Field(default_factory=list)


class AnnotationCreate(BaseModel):
    note_type: Literal["finding", "root_cause", "contributing_factor", "impact"]
    body: str = Field(min_length=1, max_length=4000)


class CorrectiveActionCreate(BaseModel):
    description: str = Field(min_length=1, max_length=2000)
    owner_actor_id: str = Field(min_length=1, max_length=100)
    due_at: datetime | None = None
    evidence_bundle_id: str | None = None


class CorrectiveActionUpdate(BaseModel):
    state: Literal["open", "in_progress", "done", "verified", "dismissed"]
    verification_note: str | None = Field(default=None, max_length=2000)


class EvidenceBundleCreate(BaseModel):
    redaction_policy_version: str = Field(min_length=1, max_length=100)


class EvidenceItemCreate(BaseModel):
    item_type: Literal[
        "metric_snapshot",
        "log_excerpt",
        "trace",
        "affected_request",
        "version_record",
        "config_change",
        "approval_record",
        "audit_event",
        "timeline_event",
        "deployment_record",
        "evaluation_report",
        "stored_object",
        "external_document",
    ]
    ref_type: str = Field(min_length=1, max_length=100)
    ref_id: str = Field(min_length=1, max_length=200)
    stored_object_key: str | None = None
    digest: str | None = None
    notes: str | None = Field(default=None, max_length=2000)


class EvidenceExportBody(BaseModel):
    redaction_policy_version: str | None = None
    include_raw_content: bool = False
    approval_id: str | None = None
    grant_id: str | None = None


def _incident_dict(row: Any) -> dict[str, Any]:
    return {
        "incident_id": str(row["incident_id"]),
        "origin": str(row["origin"]),
        "reported_by_actor_id": row["reported_by_actor_id"],
        "title": str(row["title"]),
        "severity": str(row["severity"]),
        "state": str(row["state"]),
        "opened_at": _iso(row["opened_at"]),
        "closed_at": _iso(row["closed_at"]),
        "owner_actor_id": row["owner_actor_id"],
        "affected_request_ids": row["affected_request_ids"] or [],
        "version_ids": row["version_ids"] or {},
        "impact_summary": row["impact_summary"],
        "root_cause": row["root_cause"],
        "disposition": row["disposition"],
        "created_at": _iso(row["created_at"]),
    }


def register_step4_routes(app: FastAPI) -> None:
    def _timeline_event(
        connection: Any,
        incident_id: str,
        *,
        event_type: str,
        summary: str,
        actor_id: str | None,
        ref_type: str | None = None,
        ref_id: str | None = None,
    ) -> str:
        timeline_id = _new_id("itl")
        connection.execute(
            text(
                """
                INSERT INTO incident_timeline_event (
                    timeline_id, incident_id, occurred_at, event_type, ref_type,
                    ref_id, summary, recorded_by
                ) VALUES (
                    :timeline_id, :incident_id, now(), :event_type, :ref_type,
                    :ref_id, :summary, :recorded_by
                )
                """
            ),
            {
                "timeline_id": timeline_id,
                "incident_id": incident_id,
                "event_type": event_type,
                "ref_type": ref_type,
                "ref_id": ref_id,
                "summary": summary,
                "recorded_by": actor_id,
            },
        )
        return timeline_id

    @app.get("/api/v1/incidents")
    def list_incidents(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        page: Annotated[PageRequest, Depends(page_request)],
        state: str | None = None,
        severity: str | None = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        clauses = ["1 = 1"]
        params: dict[str, Any] = {"limit": page.limit + 1, "offset": page.offset}
        for column, value in (("state", state), ("severity", severity)):
            if value:
                clauses.append(f"{column} = :{column}")
                params[column] = value
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            rows = (
                connection.execute(
                    text(
                        "SELECT * FROM incident WHERE "
                        + " AND ".join(clauses)
                        + " ORDER BY opened_at DESC, incident_id LIMIT :limit OFFSET :offset"
                    ),
                    params,
                )
                .mappings()
                .all()
            )
        more = len(rows) > page.limit
        return {
            "items": [_incident_dict(row) for row in rows[: page.limit]],
            "next_cursor": encode_cursor(page.offset + page.limit) if more else None,
        }

    @app.post("/api/v1/incidents", status_code=201)
    def create_incident(
        body: IncidentCreate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_incidents")
        if body.origin == "alert_triggered" and not body.alert_ids:
            raise ApiError(
                422,
                "validation_error",
                "alert_triggered incident requires at least one alert_id",
            )
        incident_id = _new_id("inc")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            if body.alert_ids:
                found = (
                    connection.execute(
                        text("SELECT alert_id FROM alert WHERE alert_id = ANY(:ids)"),
                        {"ids": body.alert_ids},
                    )
                    .scalars()
                    .all()
                )
                missing = sorted(set(body.alert_ids) - set(found))
                if missing:
                    raise ApiError(404, "not_found", f"Alert not found: {missing[0]}")
            reported_by = principal.actor_id if body.origin == "manually_reported" else None
            connection.execute(
                text(
                    """
                    INSERT INTO incident (
                        incident_id, tenant_id, origin, reported_by_actor_id, title,
                        severity, state, opened_at, owner_actor_id,
                        affected_request_ids, version_ids, impact_summary, root_cause
                    ) VALUES (
                        :incident_id, :tenant_id, :origin, :reported_by, :title,
                        :severity, 'open', now(), :owner_actor_id,
                        CAST(:affected_request_ids AS jsonb), CAST(:version_ids AS jsonb),
                        :impact_summary, :root_cause
                    )
                    """
                ),
                {
                    "incident_id": incident_id,
                    "tenant_id": principal.tenant_id,
                    "origin": body.origin,
                    "reported_by": reported_by,
                    "title": body.title,
                    "severity": body.severity,
                    "owner_actor_id": body.owner_actor_id or principal.actor_id,
                    "affected_request_ids": json.dumps(body.affected_request_ids),
                    "version_ids": json.dumps(body.version_ids, sort_keys=True),
                    "impact_summary": body.impact_summary,
                    "root_cause": body.root_cause,
                },
            )
            for alert_id in body.alert_ids:
                connection.execute(
                    text(
                        "INSERT INTO incident_alert (incident_id, alert_id, linked_by) "
                        "VALUES (:incident_id, :alert_id, :linked_by)"
                    ),
                    {
                        "incident_id": incident_id,
                        "alert_id": alert_id,
                        "linked_by": principal.actor_id,
                    },
                )
            for service in body.services:
                connection.execute(
                    text(
                        "INSERT INTO incident_service (incident_id, service, stage, impact_note) "
                        "VALUES (:incident_id, :service, :stage, :impact_note)"
                    ),
                    {
                        "incident_id": incident_id,
                        "service": service.service,
                        "stage": service.stage,
                        "impact_note": service.impact_note,
                    },
                )
            _timeline_event(
                connection,
                incident_id,
                event_type="incident.opened",
                summary=f"Incident opened ({body.origin})",
                actor_id=principal.actor_id,
            )
            append_audit_event(
                connection,
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                action="incident.created",
                object_type="incident",
                object_id=incident_id,
                outcome="open",
                correlation_id=getattr(request.state, "request_id", None),
            )
            row = (
                connection.execute(
                    text("SELECT * FROM incident WHERE incident_id = :id"),
                    {"id": incident_id},
                )
                .mappings()
                .one()
            )
        return _incident_dict(row)

    @app.get("/api/v1/incidents/{incident_id}")
    def get_incident(
        incident_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text("SELECT * FROM incident WHERE incident_id = :id"),
                    {"id": incident_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                raise ApiError(404, "not_found", "Incident not found")
            alerts = (
                connection.execute(
                    text(
                        "SELECT ia.alert_id, ia.linked_at, ia.linked_by, a.severity, a.state "
                        "FROM incident_alert ia JOIN alert a ON a.alert_id = ia.alert_id "
                        "WHERE ia.incident_id = :id ORDER BY ia.linked_at"
                    ),
                    {"id": incident_id},
                )
                .mappings()
                .all()
            )
            services = (
                connection.execute(
                    text("SELECT * FROM incident_service WHERE incident_id = :id ORDER BY service"),
                    {"id": incident_id},
                )
                .mappings()
                .all()
            )
            timeline = (
                connection.execute(
                    text(
                        "SELECT * FROM incident_timeline_event WHERE incident_id = :id "
                        "ORDER BY occurred_at ASC, timeline_id"
                    ),
                    {"id": incident_id},
                )
                .mappings()
                .all()
            )
            annotations = (
                connection.execute(
                    text(
                        "SELECT * FROM incident_annotation WHERE incident_id = :id "
                        "ORDER BY created_at ASC, annotation_id"
                    ),
                    {"id": incident_id},
                )
                .mappings()
                .all()
            )
            actions = (
                connection.execute(
                    text(
                        "SELECT * FROM corrective_action WHERE incident_id = :id "
                        "ORDER BY created_at ASC, action_id"
                    ),
                    {"id": incident_id},
                )
                .mappings()
                .all()
            )
            bundles = (
                connection.execute(
                    text(
                        "SELECT * FROM evidence_bundle WHERE incident_id = :id "
                        "ORDER BY created_at ASC, bundle_id"
                    ),
                    {"id": incident_id},
                )
                .mappings()
                .all()
            )
        return {
            **_incident_dict(row),
            "alerts": [
                {
                    "alert_id": str(item["alert_id"]),
                    "severity": item["severity"],
                    "state": item["state"],
                    "linked_at": _iso(item["linked_at"]),
                    "linked_by": item["linked_by"],
                }
                for item in alerts
            ],
            "services": [dict(item) for item in services],
            "timeline": [
                {
                    "timeline_id": str(item["timeline_id"]),
                    "occurred_at": _iso(item["occurred_at"]),
                    "event_type": str(item["event_type"]),
                    "ref_type": item["ref_type"],
                    "ref_id": item["ref_id"],
                    "summary": item["summary"],
                    "recorded_by": item["recorded_by"],
                }
                for item in timeline
            ],
            "annotations": [
                {
                    "annotation_id": str(item["annotation_id"]),
                    "note_type": str(item["note_type"]),
                    "body": str(item["body"]),
                    "author_id": item["author_id"],
                    "created_at": _iso(item["created_at"]),
                }
                for item in annotations
            ],
            "corrective_actions": [
                {
                    "action_id": str(item["action_id"]),
                    "description": str(item["description"]),
                    "owner_actor_id": item["owner_actor_id"],
                    "due_at": _iso(item["due_at"]),
                    "state": str(item["state"]),
                    "completed_at": _iso(item["completed_at"]),
                    "verification_note": item["verification_note"],
                    "evidence_bundle_id": item["evidence_bundle_id"],
                    "created_at": _iso(item["created_at"]),
                }
                for item in actions
            ],
            "evidence_bundles": [
                {
                    "bundle_id": str(item["bundle_id"]),
                    "completeness_state": str(item["completeness_state"]),
                    "redaction_policy_version": item["redaction_policy_version"],
                    "created_at": _iso(item["created_at"]),
                    "validated_at": _iso(item["validated_at"]),
                }
                for item in bundles
            ],
        }

    @app.post("/api/v1/incidents/{incident_id}/annotations", status_code=201)
    def create_annotation(
        incident_id: str,
        body: AnnotationCreate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_incidents")
        annotation_id = _new_id("ian")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            exists = connection.execute(
                text("SELECT 1 FROM incident WHERE incident_id = :id"), {"id": incident_id}
            ).scalar_one_or_none()
            if exists is None:
                raise ApiError(404, "not_found", "Incident not found")
            connection.execute(
                text(
                    "INSERT INTO incident_annotation "
                    "(annotation_id, incident_id, note_type, body, author_id) "
                    "VALUES (:id, :incident_id, :note_type, :body, :author_id)"
                ),
                {
                    "id": annotation_id,
                    "incident_id": incident_id,
                    "note_type": body.note_type,
                    "body": body.body,
                    "author_id": principal.actor_id,
                },
            )
            _timeline_event(
                connection,
                incident_id,
                event_type="annotation.added",
                summary=f"Annotation added: {body.note_type}",
                actor_id=principal.actor_id,
                ref_type="incident_annotation",
                ref_id=annotation_id,
            )
            append_audit_event(
                connection,
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                action="incident.annotation.created",
                object_type="incident",
                object_id=incident_id,
                outcome=body.note_type,
                correlation_id=getattr(request.state, "request_id", None),
            )
        return {
            "annotation_id": annotation_id,
            "incident_id": incident_id,
            "note_type": body.note_type,
            "body": body.body,
        }

    @app.post("/api/v1/incidents/{incident_id}/corrective-actions", status_code=201)
    def create_corrective_action(
        incident_id: str,
        body: CorrectiveActionCreate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_incidents")
        action_id = _new_id("act")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            exists = connection.execute(
                text("SELECT 1 FROM incident WHERE incident_id = :id"), {"id": incident_id}
            ).scalar_one_or_none()
            if exists is None:
                raise ApiError(404, "not_found", "Incident not found")
            if body.evidence_bundle_id:
                bundle_exists = connection.execute(
                    text("SELECT 1 FROM evidence_bundle WHERE bundle_id = :id"),
                    {"id": body.evidence_bundle_id},
                ).scalar_one_or_none()
                if bundle_exists is None:
                    raise ApiError(404, "not_found", "Evidence bundle not found")
            connection.execute(
                text(
                    """
                    INSERT INTO corrective_action (
                        action_id, incident_id, description, owner_actor_id, due_at,
                        state, evidence_bundle_id
                    ) VALUES (
                        :action_id, :incident_id, :description, :owner_actor_id, :due_at,
                        'open', :evidence_bundle_id
                    )
                    """
                ),
                {
                    "action_id": action_id,
                    "incident_id": incident_id,
                    "description": body.description,
                    "owner_actor_id": body.owner_actor_id,
                    "due_at": body.due_at,
                    "evidence_bundle_id": body.evidence_bundle_id,
                },
            )
            _timeline_event(
                connection,
                incident_id,
                event_type="corrective_action.created",
                summary=f"Corrective action created: {body.description[:120]}",
                actor_id=principal.actor_id,
                ref_type="corrective_action",
                ref_id=action_id,
            )
            append_audit_event(
                connection,
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                action="incident.corrective_action.created",
                object_type="incident",
                object_id=incident_id,
                outcome="open",
                correlation_id=getattr(request.state, "request_id", None),
            )
        return {
            "action_id": action_id,
            "incident_id": incident_id,
            "owner_actor_id": body.owner_actor_id,
            "state": "open",
        }

    @app.patch("/api/v1/incidents/{incident_id}/corrective-actions/{action_id}")
    def update_corrective_action(
        incident_id: str,
        action_id: str,
        body: CorrectiveActionUpdate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_incidents")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text(
                        "SELECT * FROM corrective_action WHERE action_id = :id "
                        "AND incident_id = :incident_id FOR UPDATE"
                    ),
                    {"id": action_id, "incident_id": incident_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                raise ApiError(404, "not_found", "Corrective action not found")
            if row["state"] == "dismissed" and body.state != "dismissed":
                raise ApiError(409, "invalid_transition", "Dismissed action cannot be reopened")
            connection.execute(
                text(
                    """
                    UPDATE corrective_action SET
                        state = :state,
                        completed_at = CASE WHEN :state IN ('done', 'verified', 'dismissed')
                            THEN coalesce(completed_at, now()) ELSE completed_at END,
                        verification_note = coalesce(:note, verification_note)
                    WHERE action_id = :id
                    """
                ),
                {"state": body.state, "note": body.verification_note, "id": action_id},
            )
            _timeline_event(
                connection,
                incident_id,
                event_type="corrective_action.updated",
                summary=f"Corrective action {action_id} -> {body.state}",
                actor_id=principal.actor_id,
                ref_type="corrective_action",
                ref_id=action_id,
            )
            append_audit_event(
                connection,
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                action="incident.corrective_action.updated",
                object_type="incident",
                object_id=incident_id,
                outcome=body.state,
                correlation_id=getattr(request.state, "request_id", None),
            )
        return {"action_id": action_id, "state": body.state}

    @app.post("/api/v1/incidents/{incident_id}/evidence-bundles", status_code=201)
    def create_evidence_bundle(
        incident_id: str,
        body: EvidenceBundleCreate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_evidence")
        bundle_id = _new_id("evb")
        try:
            with scoped_connection(
                app.state.engine, principal.tenant_id, "rag_approval_writer"
            ) as connection:
                incident = connection.execute(
                    text("SELECT 1 FROM incident WHERE incident_id = :id"), {"id": incident_id}
                ).scalar_one_or_none()
                if incident is None:
                    raise ApiError(404, "not_found", "Incident not found")
                connection.execute(
                    text(
                        """
                        INSERT INTO evidence_bundle (
                            bundle_id, tenant_id, incident_id, created_by,
                            redaction_policy_version, completeness_state
                        ) VALUES (
                            :bundle_id, :tenant_id, :incident_id, :created_by,
                            :redaction_policy_version, 'pending'
                        )
                        """
                    ),
                    {
                        "bundle_id": bundle_id,
                        "tenant_id": principal.tenant_id,
                        "incident_id": incident_id,
                        "created_by": principal.actor_id,
                        "redaction_policy_version": body.redaction_policy_version,
                    },
                )
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="evidence.bundle.created",
                    object_type="evidence_bundle",
                    object_id=bundle_id,
                    outcome="pending",
                    correlation_id=getattr(request.state, "request_id", None),
                )
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Evidence store unavailable") from exc
        return {
            "bundle_id": bundle_id,
            "incident_id": incident_id,
            "completeness_state": "pending",
            "redaction_policy_version": body.redaction_policy_version,
        }

    def _bundle_detail(connection: Any, bundle_id: str) -> dict[str, Any] | None:
        bundle = (
            connection.execute(
                text("SELECT * FROM evidence_bundle WHERE bundle_id = :id"),
                {"id": bundle_id},
            )
            .mappings()
            .first()
        )
        if bundle is None:
            return None
        items = (
            connection.execute(
                text(
                    "SELECT * FROM evidence_item WHERE bundle_id = :id ORDER BY item_type, ref_id"
                ),
                {"id": bundle_id},
            )
            .mappings()
            .all()
        )
        validations = (
            connection.execute(
                text(
                    "SELECT * FROM evidence_validation_record WHERE bundle_id = :id "
                    "ORDER BY validated_at DESC, validation_id"
                ),
                {"id": bundle_id},
            )
            .mappings()
            .all()
        )
        exports = (
            connection.execute(
                text(
                    "SELECT * FROM evidence_export WHERE bundle_id = :id "
                    "ORDER BY exported_at DESC, export_id"
                ),
                {"id": bundle_id},
            )
            .mappings()
            .all()
        )
        return {
            "bundle_id": str(bundle["bundle_id"]),
            "tenant_id": str(bundle["tenant_id"]),
            "incident_id": bundle["incident_id"],
            "approval_id": bundle["approval_id"],
            "created_at": _iso(bundle["created_at"]),
            "created_by": bundle["created_by"],
            "manifest_digest": bundle["manifest_digest"],
            "redaction_policy_version": bundle["redaction_policy_version"],
            "completeness_state": str(bundle["completeness_state"]),
            "validated_at": _iso(bundle["validated_at"]),
            "validated_by": bundle["validated_by"],
            "items": [
                {
                    "item_id": str(item["item_id"]),
                    "item_type": str(item["item_type"]),
                    "ref_type": str(item["ref_type"]),
                    "ref_id": str(item["ref_id"]),
                    "stored_object_key": item["stored_object_key"],
                    "digest": item["digest"],
                    "validated": bool(item["validated"]),
                    "validated_at": _iso(item["validated_at"]),
                    "notes": item["notes"],
                }
                for item in items
            ],
            "validation_records": [
                {
                    "validation_id": str(item["validation_id"]),
                    "validated_by": item["validated_by"],
                    "validated_at": _iso(item["validated_at"]),
                    "item_count": int(item["item_count"]),
                    "result": str(item["result"]),
                }
                for item in validations
            ],
            "exports": [
                {
                    "export_id": str(item["export_id"]),
                    "exported_by": item["exported_by"],
                    "exported_at": _iso(item["exported_at"]),
                    "redaction_policy_version": item["redaction_policy_version"],
                    "format": item["format"],
                    "manifest_digest": item["manifest_digest"],
                    "item_count": int(item["item_count"]),
                    "raw_content_included": bool(item["raw_content_included"]),
                    "approval_id": item["approval_id"],
                }
                for item in exports
            ],
        }

    def _require_evidence_read(principal: Principal) -> None:
        if (
            "manage_evidence" in principal.capabilities
            or "export.evidence" in principal.capabilities
            or "view_audit" in principal.capabilities
            or {"auditor", "tenant_admin", "kb_admin"}.intersection(principal.roles)
        ):
            return
        raise ApiError(403, "insufficient_capability", "Evidence read access denied")

    @app.post("/api/v1/evidence-bundles/{bundle_id}/items", status_code=201)
    def add_evidence_item(
        bundle_id: str,
        body: EvidenceItemCreate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_evidence")
        item_id = _new_id("evi")
        try:
            with scoped_connection(
                app.state.engine, principal.tenant_id, "rag_approval_writer"
            ) as connection:
                bundle = (
                    connection.execute(
                        text(
                            "SELECT completeness_state FROM evidence_bundle WHERE bundle_id = :id"
                        ),
                        {"id": bundle_id},
                    )
                    .mappings()
                    .first()
                )
                if bundle is None:
                    raise ApiError(404, "not_found", "Evidence bundle not found")
                if bundle["completeness_state"] not in ("pending", "incomplete"):
                    raise ApiError(
                        409,
                        "bundle_immutable",
                        "Evidence items cannot be added to a validated bundle",
                    )
                connection.execute(
                    text(
                        """
                        INSERT INTO evidence_item (
                            item_id, bundle_id, item_type, ref_type, ref_id,
                            stored_object_key, digest, notes
                        ) VALUES (
                            :item_id, :bundle_id, :item_type, :ref_type, :ref_id,
                            :stored_object_key, :digest, :notes
                        )
                        """
                    ),
                    {
                        "item_id": item_id,
                        "bundle_id": bundle_id,
                        "item_type": body.item_type,
                        "ref_type": body.ref_type,
                        "ref_id": body.ref_id,
                        "stored_object_key": body.stored_object_key,
                        "digest": body.digest,
                        "notes": body.notes,
                    },
                )
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="evidence.item.added",
                    object_type="evidence_bundle",
                    object_id=bundle_id,
                    outcome="pending",
                    version_ids={"item_type": body.item_type, "ref_id": body.ref_id},
                    correlation_id=getattr(request.state, "request_id", None),
                )
        except IntegrityError as exc:
            raise ApiError(409, "duplicate_evidence_item", "Evidence item already exists") from exc
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Evidence store unavailable") from exc
        return {
            "item_id": item_id,
            "bundle_id": bundle_id,
            "item_type": body.item_type,
            "ref_type": body.ref_type,
            "ref_id": body.ref_id,
            "validated": False,
        }

    @app.post("/api/v1/evidence-bundles/{bundle_id}/export", status_code=201)
    def export_bundle(
        bundle_id: str,
        body: EvidenceExportBody,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        try:
            require_tenant_capability(principal, "export.evidence")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="evidence.export",
                object_type="evidence_bundle",
                object_id=bundle_id,
                reason=exc.code,
                correlation_id=request_id,
            )
            raise
        approver_approval: str | None = None
        if body.include_raw_content:
            if not body.approval_id or not body.grant_id:
                raise ApiError(
                    409,
                    "approval_required",
                    "Raw content export requires approved raw_content_access approval and grant_id",
                )
            try:
                with scoped_connection(
                    app.state.engine, principal.tenant_id, "rag_approval_writer"
                ) as raw_connection:
                    grant = (
                        raw_connection.execute(
                            text(
                                "SELECT grant_id, approval_id, state FROM raw_content_grant "
                                "WHERE grant_id = :grant_id AND state = 'active'"
                            ),
                            {"grant_id": body.grant_id},
                        )
                        .mappings()
                        .first()
                    )
                    if grant is None or str(grant["approval_id"]) != body.approval_id:
                        raise ApiError(
                            409,
                            "raw_content_grant_required",
                            "Active raw-content grant bound to approval is required",
                        )
                    assert_approval_valid(
                        raw_connection,
                        approval_id=body.approval_id,
                        action_type="raw_content_access",
                        target_type="raw_content_grant",
                        target_id=body.grant_id,
                    )
                    approver_approval = body.approval_id
            except ApprovalError as exc:
                raise ApiError(409, "approval_invalid", str(exc)) from exc
        try:
            with scoped_connection(
                app.state.engine, principal.tenant_id, "rag_approval_writer"
            ) as connection:
                bundle = _bundle_detail(connection, bundle_id)
                if bundle is None:
                    raise ApiError(404, "not_found", "Evidence bundle not found")
                if bundle["completeness_state"] != "validated":
                    raise ApiError(
                        409,
                        "evidence_not_ready",
                        "Evidence export requires a validated bundle",
                    )
                export_id = _new_id("evex")
                policy_version = body.redaction_policy_version or str(
                    bundle["redaction_policy_version"]
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO evidence_export (
                            export_id, tenant_id, bundle_id, exported_by,
                            redaction_policy_version, format, manifest_digest,
                            item_count, approval_id, raw_content_included
                        ) VALUES (
                            :export_id, :tenant_id, :bundle_id, :exported_by,
                            :policy, 'json', :manifest_digest, :item_count,
                            :approval_id, :raw
                        )
                        """
                    ),
                    {
                        "export_id": export_id,
                        "tenant_id": principal.tenant_id,
                        "bundle_id": bundle_id,
                        "exported_by": principal.actor_id,
                        "policy": policy_version,
                        "manifest_digest": str(bundle["manifest_digest"] or "unvalidated"),
                        "item_count": len(bundle["items"]),
                        "approval_id": approver_approval,
                        "raw": body.include_raw_content,
                    },
                )
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="evidence.exported",
                    object_type="evidence_bundle",
                    object_id=bundle_id,
                    outcome="exported",
                    approval_id=approver_approval,
                    correlation_id=request_id,
                )
        except SQLAlchemyError as exc:
            raise ApiError(409, "evidence_export_failed", str(getattr(exc, "orig", exc))) from exc
        return {
            "export_id": export_id,
            "bundle_id": bundle_id,
            "format": "json",
            "redacted": not body.include_raw_content,
            "raw_content_included": body.include_raw_content,
            "redaction_policy_version": policy_version,
            "manifest_digest": bundle["manifest_digest"],
            "item_count": len(bundle["items"]),
            "items": bundle["items"],
            "chain": "redacted metadata only; raw payloads require active raw-content grant",
        }
