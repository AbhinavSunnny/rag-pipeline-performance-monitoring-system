"""Step 5 grounded question/answer, citation and claim routes."""

from __future__ import annotations

from typing import Annotated, Any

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
from backend.services.answering import (
    AnsweringError,
    AnsweringService,
    ProviderUnavailableError,
)


class QuestionRequest(BaseModel):
    question: str
    kb_scope: list[str] = Field(default_factory=list)
    client_request_id: str | None = Field(default=None, max_length=200)


def _resolve_service(app: FastAPI) -> AnsweringService:
    service: AnsweringService | None = getattr(app.state, "answering_service", None)
    if service is None:
        raise ApiError(503, "dependency_degraded", "Answering service is not configured")
    return service


def _validate_kb_scope(
    app: FastAPI,
    principal: Principal,
    kb_scope: list[str],
) -> list[str]:
    unique = list(dict.fromkeys(kb_scope))
    if not unique:
        raise ApiError(
            422,
            "invalid_scope",
            "kb_scope must contain at least one production knowledge base",
            details=[{"field": "kb_scope", "reason": "must be non-empty"}],
        )
    with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
        rows = (
            connection.execute(
                text(
                    "SELECT kb_id, data_classification FROM knowledge_base "
                    "WHERE tenant_id = :tenant_id AND kb_id = ANY(:kb_ids)"
                ),
                {"tenant_id": principal.tenant_id, "kb_ids": unique},
            )
            .mappings()
            .all()
        )
    found = {str(row["kb_id"]): str(row["data_classification"]) for row in rows}
    for kb_id in unique:
        if kb_id not in found:
            raise ApiError(
                422,
                "unknown_kb",
                "Knowledge base was not found",
                details=[{"field": "kb_scope", "reason": "unknown_kb"}],
            )
        if kb_id not in principal.authorized_kb_ids:
            raise ApiError(403, "forbidden_scope", "Knowledge base is outside the authorised scope")
        if found[kb_id] != "production":
            raise ApiError(
                422,
                "invalid_scope",
                "Only production knowledge bases may be queried",
                details=[{"field": "kb_scope", "reason": "non-production"}],
            )
    return unique


def _require_kb_access(principal: Principal, kb_scope: list[str]) -> None:
    if not kb_scope or not any(kb_id in principal.authorized_kb_ids for kb_id in kb_scope):
        raise ApiError(404, "not_found", "Resource not found")


def _map_answering_error(exc: AnsweringError) -> ApiError:
    return ApiError(exc.status_code, exc.code, exc.detail)


def _strip_internal(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if not key.startswith("_")}


def register_answering_routes(app: FastAPI) -> None:
    @app.post("/api/v1/questions")
    def ask_question(
        body: QuestionRequest,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        try:
            require_tenant_capability(principal, "ask_question")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="question.ask",
                object_type="question",
                object_id="new",
                reason=exc.code,
                correlation_id=request_id,
            )
            raise
        if not body.question.strip():
            append_denied_audit(
                app.state.engine,
                principal,
                action="question.ask",
                object_type="question",
                object_id="new",
                reason="missing_field",
                correlation_id=request_id,
            )
            raise ApiError(
                422,
                "missing_field",
                "question is required",
                details=[{"field": "question", "reason": "required"}],
            )
        try:
            scope_ids = _validate_kb_scope(app, principal, body.kb_scope)
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="question.ask",
                object_type="question",
                object_id="new",
                reason=exc.code,
                correlation_id=request_id,
            )
            raise
        key = normalize_key(idempotency_key)
        payload_hash = request_hash(
            {
                "actor_id": principal.actor_id,
                "question": body.question,
                "kb_scope": scope_ids,
                "client_request_id": body.client_request_id,
            }
        )
        service = _resolve_service(app)
        try:
            result = service.ask(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                question=body.question,
                kb_ids=scope_ids,
                correlation_id=request_id,
                idempotency_key=key,
                payload_hash=payload_hash if key is not None else None,
            )
            return _strip_internal(result)
        except ProviderUnavailableError as exc:
            raise ApiError(
                503,
                "provider_unavailable",
                "Answer provider is unavailable",
                headers={"Retry-After": str(exc.retry_after_seconds)},
            ) from exc
        except AnsweringError as exc:
            raise _map_answering_error(exc) from exc
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Answering store unavailable") from exc

    @app.get("/api/v1/questions/{request_id}")
    def get_question(
        request_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        service = _resolve_service(app)
        trace = service.get_question(principal.tenant_id, request_id)
        if trace is None:
            raise ApiError(404, "not_found", "Question not found")
        _require_kb_access(principal, list(trace.get("_kb_scope") or []))
        return _strip_internal(trace)

    @app.get("/api/v1/answers/{answer_id}")
    def get_answer(
        answer_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        service = _resolve_service(app)
        data = service.get_answer(principal.tenant_id, answer_id)
        if data is None:
            raise ApiError(404, "not_found", "Answer not found")
        _require_kb_access(principal, list(data.get("_kb_scope") or []))
        return _strip_internal(data)

    @app.get("/api/v1/answers/{answer_id}/claims")
    def get_answer_claims(
        answer_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        service = _resolve_service(app)
        data = service.get_answer_claims(principal.tenant_id, answer_id)
        if data is None:
            raise ApiError(404, "not_found", "Answer not found")
        _require_kb_access(principal, list(data.get("_kb_scope") or []))
        return _strip_internal(data)

    @app.get("/api/v1/citations/{citation_id}")
    def get_citation(
        citation_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        service = _resolve_service(app)
        data = service.get_citation(principal.tenant_id, citation_id)
        if data is None:
            raise ApiError(404, "not_found", "Citation not found")
        _require_kb_access(principal, list(data.get("_kb_scope") or []))
        return _strip_internal(data)
