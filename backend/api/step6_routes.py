"""Step 6 fixture source, suggestion and evaluation API routes."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Header, Request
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
from backend.api.idempotency import normalize_key, request_hash
from backend.api.limits import enforce_rate_limit
from backend.services.evaluation import EvaluationService
from backend.services.sources import SourceError, SourceService, SourceSyncService
from backend.services.suggestions import SuggestionService


class SourceSyncRequest(BaseModel):
    version_label: str | None = Field(default=None, max_length=200)
    commit_sha: str | None = Field(default=None, max_length=200)
    snapshot_date: str | None = Field(default=None, max_length=40)


class EvaluationCaseInput(BaseModel):
    case_id: str | None = None
    question: str
    expected_outcome: Literal["answered", "abstained"] = "answered"
    expected_answer: str | None = None
    expected_reason_code: str | None = None
    expected_key_passages: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class EvaluationDatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    version: str = Field(min_length=1, max_length=100)
    kind: Literal["fixture", "golden", "benchmark"] = "fixture"
    kb_id: str | None = None
    cases: list[EvaluationCaseInput] = Field(min_length=1)


class KbSourceEnablementBody(BaseModel):
    enabled: bool
    approval_id: str


class SourceRegistryPatchBody(BaseModel):
    approval_id: str
    enabled: bool | None = None
    version_label: str | None = Field(default=None, max_length=200)
    commit_sha: str | None = Field(default=None, max_length=200)
    snapshot_date: str | None = Field(default=None, max_length=40)
    licence_spdx: str | None = Field(default=None, max_length=200)
    licence_reference: str | None = Field(default=None, max_length=500)


class SourceRegistryChangeCreate(BaseModel):
    source_id: str | None = None
    change_type: Literal[
        "add_source",
        "enable",
        "disable",
        "version_boundary_update",
        "licence_update",
        "corpus_boundary",
    ]
    payload: dict[str, Any] = Field(default_factory=dict)
    approval_policy_version: str = Field(min_length=1, max_length=200)
    required_approvals: int = Field(ge=1)
    required_roles: list[str] = Field(default_factory=list)
    gate_ids: list[str] = Field(min_length=1)
    expires_at: datetime
    note: str | None = Field(default=None, max_length=1000)
    effective_at: str | None = None


class EvaluationRunCreate(BaseModel):
    dataset_id: str
    index_version_id: str
    kb_id: str
    gate_thresholds: dict[str, float]
    environment: Literal["development", "staging", "production"] = "development"
    mode: Literal["retrieval-only", "answer", "end-to-end"] = "answer"


def _source_service(app: FastAPI) -> SourceService:
    service: SourceService | None = getattr(app.state, "source_service", None)
    if service is None:
        raise ApiError(503, "dependency_degraded", "Source service is not configured")
    return service


def _source_sync_service(app: FastAPI) -> SourceSyncService:
    service: SourceSyncService | None = getattr(app.state, "source_sync_service", None)
    if service is None:
        raise ApiError(503, "dependency_degraded", "Source sync service is not configured")
    return service


def _suggestion_service(app: FastAPI) -> SuggestionService:
    service: SuggestionService | None = getattr(app.state, "suggestion_service", None)
    if service is None:
        raise ApiError(503, "dependency_degraded", "Suggestion service is not configured")
    return service


def _evaluation_service(app: FastAPI) -> EvaluationService:
    service: EvaluationService | None = getattr(app.state, "evaluation_service", None)
    if service is None:
        raise ApiError(503, "dependency_degraded", "Evaluation service is not configured")
    return service


def _map_source_error(exc: SourceError) -> ApiError:
    if exc.code == "not_found":
        return ApiError(404, "not_found", exc.detail)
    if exc.code in (
        "registry_change_approval_required",
        "approval_required",
        "approval_binding_mismatch",
        "change_not_pending",
        "change_already_applied",
        "change_already_applied",
        "licence_required",
        "source_disabled",
    ):
        return ApiError(409, exc.code, exc.detail)
    return ApiError(422, exc.code, exc.detail)


def _require_kb_access(principal: Principal, kb_id: str) -> None:
    if kb_id not in principal.authorized_kb_ids:
        raise ApiError(403, "forbidden_scope", "Knowledge base is outside the authorised scope")


def register_step6_routes(app: FastAPI) -> None:
    @app.get("/api/v1/sources")
    def list_sources(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        service = _source_service(app)
        service.refresh_staleness(principal.tenant_id)
        return {"items": service.list_sources(principal.tenant_id)}

    @app.get("/api/v1/sources/{source_id}")
    def get_source(
        source_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        service = _source_service(app)
        source = service.get_source(principal.tenant_id, source_id)
        if source is None:
            raise ApiError(404, "not_found", "Source not found")
        return source

    @app.post("/api/v1/sources/{source_id}/sync", status_code=202)
    def sync_source(
        source_id: str,
        body: SourceSyncRequest,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        try:
            require_tenant_capability(principal, "sync_source")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="source.sync.trigger",
                object_type="source",
                object_id=source_id,
                reason=exc.code,
                correlation_id=request_id,
            )
            raise
        service = _source_sync_service(app)
        try:
            return service.sync_source(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                source_id=source_id,
                version_label=body.version_label,
                commit_sha=body.commit_sha,
                snapshot_date=body.snapshot_date,
            )
        except SourceError as exc:
            raise _map_source_error(exc) from exc
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Source store unavailable") from exc

    @app.get("/api/v1/sources/{source_id}/snapshots")
    def list_source_snapshots(
        source_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        service = _source_sync_service(app)
        if service.get_source(principal.tenant_id, source_id) is None:
            raise ApiError(404, "not_found", "Source not found")
        return {"items": service.list_snapshots(principal.tenant_id, source_id)}

    @app.get("/api/v1/snapshots/{snapshot_id}")
    def get_snapshot(
        snapshot_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        service = _source_sync_service(app)
        snapshot = service.get_snapshot(principal.tenant_id, snapshot_id)
        if snapshot is None:
            raise ApiError(404, "not_found", "Snapshot not found")
        return snapshot

    @app.get("/api/v1/sources/{source_id}/status")
    def source_status(
        source_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        service = _source_service(app)
        service.refresh_staleness(principal.tenant_id)
        source = service.get_source(principal.tenant_id, source_id)
        if source is None:
            raise ApiError(404, "not_found", "Source not found")
        return {
            "source": source,
            "events": service.list_status_events(principal.tenant_id, source_id),
        }

    @app.get("/api/v1/source-status-events")
    def source_status_events(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        source_id: str | None = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        service = _source_service(app)
        return {"items": service.list_status_events(principal.tenant_id, source_id)}

    @app.get("/api/v1/knowledge-bases/{kb_id}/suggestions")
    def list_kb_suggestions(
        kb_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        _require_kb_access(principal, kb_id)
        service = _suggestion_service(app)
        return {
            "kb_id": kb_id,
            "items": service.list_suggestions(tenant_id=principal.tenant_id, kb_id=kb_id),
        }

    @app.get("/api/v1/documents/{doc_id}/suggestions")
    def list_document_suggestions(
        doc_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            kb_ids = (
                connection.execute(
                    text("SELECT kb_id FROM document_kb WHERE doc_id = :doc_id"),
                    {"doc_id": doc_id},
                )
                .scalars()
                .all()
            )
        if not kb_ids:
            raise ApiError(404, "not_found", "Document not found")
        kb_id = next(
            (str(kb) for kb in kb_ids if str(kb) in principal.authorized_kb_ids),
            None,
        )
        if kb_id is None:
            raise ApiError(404, "not_found", "Document not found")
        service = _suggestion_service(app)
        return {
            "doc_id": doc_id,
            "kb_id": kb_id,
            "items": service.list_suggestions(
                tenant_id=principal.tenant_id, kb_id=kb_id, doc_id=doc_id
            ),
        }

    @app.post("/api/v1/suggestions/{suggestion_id}/ask")
    def ask_suggestion(
        suggestion_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        try:
            require_tenant_capability(principal, "ask_question")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="suggestion.ask",
                object_type="suggestion",
                object_id=suggestion_id,
                reason=exc.code,
                correlation_id=getattr(request.state, "request_id", None),
            )
            raise
        service = _suggestion_service(app)
        try:
            result = service.ask_suggestion(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                suggestion_id=suggestion_id,
            )
        except ValueError as exc:
            code = str(exc)
            raise ApiError(
                409 if code == "suggestion_not_active" else 422,
                code,
                "Suggestion cannot be asked",
            ) from exc
        if result is None:
            raise ApiError(404, "not_found", "Suggestion not found")
        if not any(kb_id in principal.authorized_kb_ids for kb_id in result.get("_kb_scope", [])):
            raise ApiError(404, "not_found", "Suggestion not found")
        result = {key: value for key, value in result.items() if not key.startswith("_")}
        if idempotency_key is not None:
            normalize_key(idempotency_key)
        return result

    @app.get("/api/v1/knowledge-bases/{kb_id}/sources")
    def list_kb_sources(
        kb_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        _require_kb_access(principal, kb_id)
        service = _source_service(app)
        items = []
        for summary in service.list_sources(principal.tenant_id):
            source = service.get_source(principal.tenant_id, summary["source_id"])
            if source is None:
                continue
            enablement = next((e for e in source["enablements"] if e["kb_id"] == kb_id), None)
            if enablement is None:
                continue
            items.append({"source": source, "enablement": enablement})
        return {"kb_id": kb_id, "items": items}

    @app.put("/api/v1/knowledge-bases/{kb_id}/sources/{source_id}")
    def update_kb_source_enablement(
        kb_id: str,
        source_id: str,
        body: KbSourceEnablementBody,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        _require_kb_access(principal, kb_id)
        try:
            require_tenant_capability(principal, "manage_kb")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="source.enablement.update",
                object_type="source",
                object_id=source_id,
                reason=exc.code,
                correlation_id=getattr(request.state, "request_id", None),
            )
            raise
        key = normalize_key(idempotency_key)
        body_dump = body.model_dump()
        hash_value = (
            request_hash(
                {"route": "PUT kb source enablement", "source_id": source_id, "body": body_dump}
            )
            if key
            else None
        )
        service = _source_service(app)
        try:
            result = service.apply_change_for_approval(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                approval_id=body.approval_id,
                expected_source_id=source_id,
                expected_fields={"enabled": body.enabled},
                expected_kb_id=kb_id,
                idempotency_key=key,
                payload_hash=hash_value,
                correlation_id=getattr(request.state, "request_id", None),
            )
        except SourceError as exc:
            raise _map_source_error(exc) from exc
        return {"kb_id": kb_id, "source": result.get("source")}

    @app.patch("/api/v1/sources/{source_id}")
    def patch_source(
        source_id: str,
        body: SourceRegistryPatchBody,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        try:
            require_tenant_capability(principal, "manage_sources")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="source.registry.update",
                object_type="source",
                object_id=source_id,
                reason=exc.code,
                correlation_id=getattr(request.state, "request_id", None),
            )
            raise
        key = normalize_key(idempotency_key)
        provided = body.model_dump(exclude_unset=True, exclude={"approval_id"})
        hash_value = (
            request_hash({"route": "PATCH source", "source_id": source_id, "body": provided})
            if key
            else None
        )
        service = _source_service(app)
        try:
            result = service.apply_change_for_approval(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                approval_id=body.approval_id,
                expected_source_id=source_id,
                expected_fields=provided,
                idempotency_key=key,
                payload_hash=hash_value,
                correlation_id=getattr(request.state, "request_id", None),
            )
        except SourceError as exc:
            raise _map_source_error(exc) from exc
        return result.get("source") or {}

    @app.post("/api/v1/source-registry-changes", status_code=201)
    def create_source_registry_change(
        body: SourceRegistryChangeCreate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        try:
            require_tenant_capability(principal, "manage_sources")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="source.registry.change.create",
                object_type="source_registry_change",
                object_id="new",
                reason=exc.code,
                correlation_id=getattr(request.state, "request_id", None),
            )
            raise
        key = normalize_key(idempotency_key)
        body_dump = body.model_dump(mode="json")
        hash_value = (
            request_hash({"route": "POST source registry changes", "body": body_dump})
            if key
            else None
        )
        service = _source_service(app)
        try:
            change = service.create_registry_change(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                change_type=body.change_type,
                payload=body.payload,
                source_id=body.source_id,
                approval_policy_version=body.approval_policy_version,
                required_approvals=body.required_approvals,
                required_roles=body.required_roles,
                gate_ids=body.gate_ids,
                expires_at=body.expires_at,
                note=body.note,
                effective_at=body.effective_at,
                idempotency_key=key,
                payload_hash=hash_value,
                correlation_id=getattr(request.state, "request_id", None),
            )
        except SourceError as exc:
            raise _map_source_error(exc) from exc
        return change

    @app.get("/api/v1/source-registry-changes")
    def list_source_registry_changes(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        source_id: str | None = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        service = _source_service(app)
        return {"items": service.list_registry_changes(principal.tenant_id, source_id=source_id)}

    @app.get("/api/v1/source-registry-changes/{change_id}")
    def get_source_registry_change(
        change_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        change = _source_service(app).get_registry_change(principal.tenant_id, change_id)
        if change is None:
            raise ApiError(404, "not_found", "Registry change not found")
        return change

    @app.post("/api/v1/source-registry-changes/{change_id}/apply")
    def apply_source_registry_change(
        change_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        try:
            require_tenant_capability(principal, "manage_sources")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="source.registry.change.apply",
                object_type="source_registry_change",
                object_id=change_id,
                reason=exc.code,
                correlation_id=getattr(request.state, "request_id", None),
            )
            raise
        key = normalize_key(idempotency_key)
        hash_value = (
            request_hash({"route": "POST apply source registry change", "change_id": change_id})
            if key
            else None
        )
        try:
            return _source_service(app).apply_registry_change(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                change_id=change_id,
                idempotency_key=key,
                payload_hash=hash_value,
                correlation_id=getattr(request.state, "request_id", None),
            )
        except SourceError as exc:
            raise _map_source_error(exc) from exc

    @app.get("/api/v1/snapshots/{snapshot_id}/diff")
    def get_snapshot_diff(
        snapshot_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        diff = _source_sync_service(app).get_snapshot_diff(principal.tenant_id, snapshot_id)
        if diff is None:
            raise ApiError(404, "not_found", "Snapshot diff not found")
        return diff

    @app.get("/api/v1/gates")
    def list_gates(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "run_evaluation")
        return {"items": _evaluation_service(app).list_gates(principal.tenant_id)}

    @app.post("/api/v1/gates/{gate_id}/rerun", status_code=202)
    def rerun_gate(
        gate_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        try:
            require_tenant_capability(principal, "run_evaluation")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="gate.rerun",
                object_type="gate_result",
                object_id=gate_id,
                reason=exc.code,
                correlation_id=getattr(request.state, "request_id", None),
            )
            raise
        try:
            result = _evaluation_service(app).rerun_gate(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                gate_id=gate_id,
            )
        except ValueError as exc:
            raise ApiError(422, "validation_error", str(exc)) from exc
        if result is None:
            raise ApiError(404, "not_found", "Gate result not found")
        return result

    @app.get("/api/v1/evaluation-datasets")
    def list_evaluation_datasets(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        try:
            require_tenant_capability(principal, "run_evaluation")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="evaluation.dataset.list",
                object_type="evaluation_dataset",
                object_id="list",
                reason=exc.code,
                correlation_id=getattr(request.state, "request_id", None),
            )
            raise
        return {"items": _evaluation_service(app).list_datasets(principal.tenant_id)}

    @app.post("/api/v1/evaluation-datasets", status_code=201)
    def create_evaluation_dataset(
        body: EvaluationDatasetCreate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        try:
            require_tenant_capability(principal, "run_evaluation")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="evaluation.dataset.create",
                object_type="evaluation_dataset",
                object_id="new",
                reason=exc.code,
                correlation_id=getattr(request.state, "request_id", None),
            )
            raise
        service = _evaluation_service(app)
        try:
            return service.create_dataset(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                name=body.name,
                version=body.version,
                kind=body.kind,
                kb_id=body.kb_id,
                cases=[case.model_dump() for case in body.cases],
            )
        except ValueError as exc:
            raise ApiError(422, "validation_error", str(exc)) from exc

    @app.post("/api/v1/evaluations", status_code=202)
    def create_evaluation(
        body: EvaluationRunCreate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        try:
            require_tenant_capability(principal, "run_evaluation")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="evaluation.run.create",
                object_type="evaluation_run",
                object_id="new",
                reason=exc.code,
                correlation_id=getattr(request.state, "request_id", None),
            )
            raise
        service = _evaluation_service(app)
        try:
            return service.run_evaluation(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                dataset_id=body.dataset_id,
                index_version_id=body.index_version_id,
                kb_id=body.kb_id,
                gate_thresholds=body.gate_thresholds,
                environment=body.environment,
                mode=body.mode,
            )
        except ValueError as exc:
            raise ApiError(422, "validation_error", str(exc)) from exc

    @app.get("/api/v1/evaluations/{eval_run_id}")
    def get_evaluation(
        eval_run_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        try:
            require_tenant_capability(principal, "run_evaluation")
        except ApiError as exc:
            raise ApiError(
                403, "insufficient_capability", "Required capability is not held"
            ) from exc
        evaluation = _evaluation_service(app).get_evaluation(principal.tenant_id, eval_run_id)
        if evaluation is None:
            raise ApiError(404, "not_found", "Evaluation run not found")
        return evaluation

    @app.get("/api/v1/evaluations/{eval_run_id}/results")
    def get_evaluation_results(
        eval_run_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "run_evaluation")
        results = _evaluation_service(app).get_results(principal.tenant_id, eval_run_id)
        if results is None:
            raise ApiError(404, "not_found", "Evaluation run not found")
        return {"eval_run_id": eval_run_id, "items": results}

    @app.get("/api/v1/evaluations/{eval_run_id}/report")
    def get_evaluation_report(
        eval_run_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "run_evaluation")
        report = _evaluation_service(app).get_report(principal.tenant_id, eval_run_id)
        if report is None:
            raise ApiError(404, "not_found", "Evaluation report not found")
        return report
