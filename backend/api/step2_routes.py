"""ITER-004 Step 2 operations, version-read, withdraw and audit-export APIs."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Query, Request
from pydantic import BaseModel, Field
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
from backend.db.audit import append_audit_event, verify_audit_chain

EXPECTED_SIGNALS = (
    "traces",
    "metrics.http",
    "logs",
    "sqlalchemy_instrumentation",
    "httpx_instrumentation",
    "celery_instrumentation",
)


class WithdrawBody(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return str(value.isoformat())
    return str(value)


def _require_capability_or_role(principal: Principal, capability: str, roles: set[str]) -> None:
    if capability in principal.capabilities or roles.intersection(principal.roles):
        return
    raise ApiError(403, "insufficient_capability", "Required capability is not held")


def _require_view_operations(principal: Principal) -> None:
    require_tenant_capability(principal, "view_operations")


def _artifact_dict(row: Any) -> dict[str, Any]:
    return {
        "artifact_id": str(row["artifact_id"]),
        "artifact_type": str(row["artifact_type"]),
        "name": str(row["name"]),
        "version_label": str(row["version_label"]),
        "digest": str(row["digest"]),
        "created_at": _iso(row["created_at"]),
        "created_by": row["created_by"],
        "parent_artifact_id": row["parent_artifact_id"],
        "attributes": row["attributes"] or {},
    }


def register_step2_routes(app: FastAPI) -> None:
    @app.get("/api/v1/health/details")
    def health_details(
        request: Request, principal: Annotated[Principal, Depends(get_principal)]
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        _require_view_operations(principal)
        runtime = app.state.telemetry_runtime
        dependencies = runtime.health_registry.check_all()
        telemetry = runtime.telemetry_health_snapshot()
        states = [item["state"] for item in dependencies.values()]
        if any(state == "unhealthy" for state in states):
            overall = "unhealthy"
        elif (
            any(state in ("degraded", "unknown") for state in states)
            or telemetry["stats"]["export_failures"]
        ):
            overall = "degraded"
        else:
            overall = "healthy"
        return {
            "status": overall,
            "dependencies": dependencies,
            "telemetry": telemetry,
            "generated_at": datetime.now(UTC).isoformat(),
        }

    @app.get("/api/v1/operations/overview")
    def operations_overview(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        environment: str | None = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        _require_view_operations(principal)
        if environment is not None and environment not in ("development", "staging", "production"):
            raise ApiError(
                422,
                "validation_error",
                "environment must be development, staging or production",
                details=[{"field": "environment", "reason": "invalid"}],
            )
        runtime = app.state.telemetry_runtime
        dependencies = runtime.health_registry.check_all()
        gaps = _gap_payload(runtime)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            counts = {}
            for name, table in (
                ("knowledge_bases", "knowledge_base"),
                ("documents", "document"),
                ("sources", "source"),
                ("suggestions", "suggestion"),
                ("quarantine_records", "quarantine_record"),
                ("job_runs", "job_run"),
            ):
                counts[name] = int(
                    connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()
                )
        degraded = any(item["state"] not in ("healthy",) for item in dependencies.values()) or [
            item for item in gaps["items"] if item["state"] in ("degraded", "stale")
        ]
        return {
            "tenant_id": principal.tenant_id,
            "environment": environment or app.state.settings.app_env,
            "generated_at": datetime.now(UTC).isoformat(),
            "partial": True,
            "degraded": bool(degraded),
            "service_health": {
                "status": "degraded" if degraded else "healthy",
                "dependencies": dependencies,
            },
            "counts": counts,
            "telemetry": {
                "gaps": gaps,
                "health": runtime.telemetry_health_snapshot(),
            },
            "slo": {
                "status": "not_configured",
                "configured": False,
                "reason": "Q-003 unresolved: SLOs and error-budget policy not approved",
            },
            "sections": {
                "alerts": {"status": "not_implemented", "reason": "ITER-004 Step 3 not started"},
                "incidents": {
                    "status": "not_implemented",
                    "reason": "ITER-004 Step 4 not started",
                },
                "releases": {"status": "not_implemented", "reason": "ITER-004 Step 5 not started"},
            },
        }

    @app.get("/api/v1/metrics/query")
    def metrics_query(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        name: str | None = None,
        label_key: str | None = None,
        label_value: str | None = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        _require_capability_or_role(principal, "query_telemetry", {"auditor"})
        snapshot = app.state.telemetry_runtime.metrics_snapshot()
        items = []
        for metric_name, metric in sorted(snapshot.items()):
            if name and metric_name != name:
                continue
            for point in metric["data_points"]:
                attributes = point["attributes"]
                if label_key is not None and str(attributes.get(label_key)) != str(label_value):
                    continue
                tenant_label = attributes.get("tenant.id")
                if tenant_label is not None and str(tenant_label) != principal.tenant_id:
                    continue
                items.append(
                    {
                        "name": metric_name,
                        "unit": metric["unit"],
                        "description": metric["description"],
                        "attributes": attributes,
                        "value": point["value"],
                    }
                )
        return {
            "source": "in_memory_runtime",
            "filters": {"name": name, "label_key": label_key, "label_value": label_value},
            "data_state": "available" if items else "no_data",
            "items": items,
            "note": "Local in-memory metrics; persistent store query is Step 3/4 wiring.",
        }

    @app.get("/api/v1/telemetry/gaps")
    def telemetry_gaps(
        request: Request, principal: Annotated[Principal, Depends(get_principal)]
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "query_telemetry")
        return _gap_payload(app.state.telemetry_runtime)

    @app.get("/api/v1/slo/status")
    def slo_status(
        request: Request, principal: Annotated[Principal, Depends(get_principal)]
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        _require_view_operations(principal)
        return {
            "status": "not_configured",
            "configured": False,
            "reason": "Q-003 unresolved: SLOs and error-budget policy not approved",
            "items": [],
            "generated_at": datetime.now(UTC).isoformat(),
        }

    @app.get("/api/v1/artifacts")
    def list_artifacts(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        page: Annotated[PageRequest, Depends(page_request)],
        artifact_type: str | None = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            if artifact_type:
                rows = (
                    connection.execute(
                        text(
                            "SELECT * FROM artifact WHERE artifact_type = :artifact_type "
                            "ORDER BY created_at DESC, artifact_id LIMIT :limit OFFSET :offset"
                        ),
                        {
                            "artifact_type": artifact_type,
                            "limit": page.limit + 1,
                            "offset": page.offset,
                        },
                    )
                    .mappings()
                    .all()
                )
            else:
                rows = (
                    connection.execute(
                        text(
                            "SELECT * FROM artifact ORDER BY created_at DESC, artifact_id "
                            "LIMIT :limit OFFSET :offset"
                        ),
                        {"limit": page.limit + 1, "offset": page.offset},
                    )
                    .mappings()
                    .all()
                )
        more = len(rows) > page.limit
        return {
            "items": [_artifact_dict(row) for row in rows[: page.limit]],
            "next_cursor": encode_cursor(page.offset + page.limit) if more else None,
        }

    @app.get("/api/v1/artifacts/{artifact_id}")
    def get_artifact(
        artifact_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text("SELECT * FROM artifact WHERE artifact_id = :artifact_id"),
                    {"artifact_id": artifact_id},
                )
                .mappings()
                .first()
            )
        if row is None:
            raise ApiError(404, "not_found", "Artifact not found")
        return _artifact_dict(row)

    @app.get("/api/v1/artifact-diffs")
    def artifact_diff(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        left: Annotated[str, Query(min_length=1)],
        right: Annotated[str, Query(min_length=1)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            rows = {
                str(row["artifact_id"]): row
                for row in (
                    connection.execute(
                        text("SELECT * FROM artifact WHERE artifact_id = ANY(:ids)"),
                        {"ids": [left, right]},
                    )
                    .mappings()
                    .all()
                )
            }
        if left not in rows or right not in rows:
            raise ApiError(404, "not_found", "Artifact not found")
        left_attrs = dict(rows[left]["attributes"] or {})
        right_attrs = dict(rows[right]["attributes"] or {})
        changed_keys = sorted(
            key
            for key in set(left_attrs) | set(right_attrs)
            if left_attrs.get(key) != right_attrs.get(key)
        )
        metadata_diff = {
            key: {"left": rows[left][key], "right": rows[right][key]}
            for key in ("artifact_type", "name", "version_label", "digest", "parent_artifact_id")
            if rows[left][key] != rows[right][key]
        }
        return {
            "left": _artifact_dict(rows[left]),
            "right": _artifact_dict(rows[right]),
            "metadata_changed": metadata_diff,
            "changed_attribute_keys": changed_keys,
            "attributes": {
                key: {"left": left_attrs.get(key), "right": right_attrs.get(key)}
                for key in changed_keys
            },
            "impact_summary": {
                "changed_count": len(metadata_diff) + len(changed_keys),
                "note": "Version diff only; metric/quality impact summary requires Step 5 wiring.",
            },
        }

    @app.post("/api/v1/approvals/{approval_id}/withdraw")
    def withdraw_approval(
        approval_id: str,
        body: WithdrawBody,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        try:
            with scoped_connection(
                app.state.engine, principal.tenant_id, "rag_approval_writer"
            ) as connection:
                row = (
                    connection.execute(
                        text(
                            "SELECT approval_id, requested_by, state FROM approval_request "
                            "WHERE approval_id = :approval_id"
                        ),
                        {"approval_id": approval_id},
                    )
                    .mappings()
                    .first()
                )
                if row is None or str(row["requested_by"]) != principal.actor_id:
                    raise ApiError(404, "not_found", "Approval request not found")
                if row["state"] == "withdrawn":
                    return {"approval_id": approval_id, "state": "withdrawn"}
                if row["state"] != "pending":
                    raise ApiError(
                        409,
                        "approval_not_pending",
                        "Only pending approval requests may be withdrawn",
                    )
                connection.execute(
                    text(
                        "UPDATE approval_request SET state = 'withdrawn', state_reason = :reason "
                        "WHERE approval_id = :approval_id"
                    ),
                    {"reason": body.reason.strip(), "approval_id": approval_id},
                )
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="approval.withdrawn",
                    object_type="approval_request",
                    object_id=approval_id,
                    outcome="withdrawn",
                    approval_id=approval_id,
                    correlation_id=request_id,
                )
                return {
                    "approval_id": approval_id,
                    "state": "withdrawn",
                    "reason": body.reason.strip(),
                }
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="approval.withdraw",
                object_type="approval_request",
                object_id=approval_id,
                reason=exc.code,
                approval_id=approval_id,
                correlation_id=request_id,
            )
            raise
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Approval store unavailable") from exc

    @app.get("/api/v1/audit/export")
    def audit_export(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        action: str | None = None,
        object_type: str | None = None,
        object_id: str | None = None,
        approval_id: str | None = None,
        correlation_id: str | None = None,
        actor_id: str | None = None,
        limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        try:
            require_tenant_capability(principal, "export.evidence")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="audit.export",
                object_type="audit_event",
                object_id="export",
                reason=exc.code,
                correlation_id=request_id,
            )
            raise
        clauses = ["1 = 1"]
        params: dict[str, Any] = {"limit": limit}
        for column, value in (
            ("action", action),
            ("object_type", object_type),
            ("object_id", object_id),
            ("approval_id", approval_id),
            ("correlation_id", correlation_id),
            ("actor_id", actor_id),
        ):
            if value:
                clauses.append(f"{column} = :{column}")
                params[column] = value
        query = text(
            "SELECT event_id, chain_seq, occurred_at, actor_id, action, object_type, "
            "object_id, before_ref, after_ref, version_ids, correlation_id, approval_id, "
            "outcome, previous_event_hash, event_hash FROM audit_event WHERE "
            + " AND ".join(clauses)
            + " ORDER BY chain_seq ASC LIMIT :limit"
        )
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            rows = connection.execute(query, params).mappings().all()
            chain = verify_audit_chain(connection, principal.tenant_id)
            export_event = append_audit_event(
                connection,
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                action="audit.export",
                object_type="audit_event",
                object_id="redacted_export",
                outcome="exported",
                version_ids={"exported_count": len(rows), "redacted": True},
                correlation_id=request_id,
            )
        return {
            "format": "json",
            "redacted": True,
            "raw_content_included": False,
            "export_event_id": str(export_event["event_id"]),
            "chain": chain,
            "items": [
                {
                    "event_id": str(row["event_id"]),
                    "chain_seq": int(row["chain_seq"]),
                    "occurred_at": _iso(row["occurred_at"]),
                    "actor_id": row["actor_id"],
                    "action": str(row["action"]),
                    "object_type": str(row["object_type"]),
                    "object_id": str(row["object_id"]),
                    "before_ref": row["before_ref"],
                    "after_ref": row["after_ref"],
                    "version_ids": row["version_ids"],
                    "correlation_id": row["correlation_id"],
                    "approval_id": row["approval_id"],
                    "outcome": str(row["outcome"]),
                    "previous_event_hash": str(row["previous_event_hash"]),
                    "event_hash": str(row["event_hash"]),
                }
                for row in rows
            ],
        }


def _gap_payload(runtime: Any) -> dict[str, Any]:
    snapshot = runtime.gap_tracker.snapshot()
    items = []
    for signal in sorted(set(EXPECTED_SIGNALS) | set(snapshot)):
        if signal in snapshot:
            item = dict(snapshot[signal])
        else:
            item = {
                "signal": signal,
                "state": "no_data",
                "last_success_at": None,
                "last_failure_at": None,
                "failure_count": 0,
                "last_error": None,
            }
        items.append(item)
    states = {item["state"] for item in items}
    if "degraded" in states:
        overall = "degraded"
    elif "stale" in states:
        overall = "stale"
    elif states == {"no_data"}:
        overall = "no_data"
    else:
        overall = "healthy"
    return {
        "state": overall,
        "expected_interval_seconds": runtime.gap_tracker.expected_interval_seconds,
        "generated_at": datetime.now(UTC).isoformat(),
        "items": items,
    }
