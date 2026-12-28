"""FastAPI application foundation for ITER-003 Step 3 (API foundation and identity)."""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.api.answering_routes import register_answering_routes
from backend.api.audit import append_denied_audit
from backend.api.auth import JwtError, JwtValidator, OidcIdTokenValidator
from backend.api.context import (
    Principal,
    get_principal,
    require_tenant_capability,
    scoped_connection,
)
from backend.api.errors import ApiError, error_response
from backend.api.idempotency import (
    lookup_idempotent,
    normalize_key,
    request_hash,
    save_idempotent,
)
from backend.api.ingestion_routes import register_ingestion_routes
from backend.api.limits import RateLimiter, enforce_rate_limit
from backend.api.oidc_routes import register_oidc_routes
from backend.api.schemas import (
    DecisionRequest,
    DecisionResponse,
    EvidenceValidationResponse,
    ReauthenticateRequest,
    ReauthenticateResponse,
)
from backend.api.secret import (
    ReauthSecretConfigError,
    load_reauth_service,
    resolve_reauth_ttl,
)
from backend.api.step1_routes import register_step1_routes
from backend.api.step2_routes import register_step2_routes
from backend.api.step3_routes import register_step3_routes
from backend.api.step4_routes import register_step4_routes
from backend.api.step5_routes import register_step5_routes
from backend.api.step6_routes import register_step6_routes
from backend.api.step7_routes import register_step7_routes
from backend.db.approvals import ApprovalError, record_decision
from backend.db.audit import append_audit_event
from backend.db.engine import make_engine
from backend.db.evidence import EvidenceValidationError, validate_evidence_bundle
from backend.db.reauth import ReauthError, ReauthProofService, approval_purpose
from backend.services.answering import AnsweringService
from backend.services.evaluation import EvaluationService
from backend.services.ingestion import IngestionService
from backend.services.sources import SourceService, SourceSyncService
from backend.services.suggestions import SuggestionService
from rag.config import Settings
from rag.instrumentation import instrument_app
from rag.telemetry import configure_telemetry


def _iso_z(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _get_reauth_service(request: Request) -> ReauthProofService:
    service = request.app.state.reauth_service
    if service is not None:
        return service
    try:
        return load_reauth_service(request.app.state.settings)
    except ReauthSecretConfigError as exc:
        raise ApiError(503, "dependency_degraded", "Re-authentication is not configured") from exc


def _get_approval_row(request: Request, tenant_id: str, approval_id: str) -> dict[str, Any]:
    engine: Engine = request.app.state.engine
    try:
        with scoped_connection(engine, tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text(
                        """
                        SELECT approval_id, tenant_id, action_type, target_type,
                               target_id, required_roles, state
                        FROM approval_request WHERE approval_id = :approval_id
                        """
                    ),
                    {"approval_id": approval_id},
                )
                .mappings()
                .first()
            )
    except SQLAlchemyError as exc:
        raise ApiError(503, "dependency_degraded", "Approval store unavailable") from exc
    if row is None:
        raise ApiError(404, "not_found", "Approval request not found")
    return dict(row)


def _map_approval_error(exc: ApprovalError) -> ApiError:
    message = str(exc).lower()
    if "not found" in message:
        return ApiError(404, "not_found", "Approval request not found")
    if "requester cannot decide" in message:
        return ApiError(403, "self_approval_forbidden", "Requester cannot decide own request")
    if "required capability" in message or "required role" in message or "approver role" in message:
        return ApiError(
            403, "insufficient_capability", "Approver lacks required capability or role"
        )
    if "expired" in message:
        return ApiError(409, "approval_expired", "Approval request has expired")
    if "gate" in message:
        return ApiError(409, "gate_not_passed", "A bound gate has not passed")
    if "evidence" in message:
        return ApiError(409, "evidence_not_ready", "Evidence is not ready for approval")
    if "binding" in message or "bound target content changed" in message:
        return ApiError(409, "binding_mismatch", "Approval binding does not match")
    return ApiError(409, "approval_not_pending", "Approval decision is not allowed")


def _map_reauth_error(exc: ReauthError) -> ApiError:
    if "expired" in str(exc).lower():
        return ApiError(401, "step_up_expired", "Re-authentication has expired")
    return ApiError(401, "step_up_required", "A valid re-authentication proof is required")


def _map_evidence_error(exc: EvidenceValidationError) -> ApiError:
    message = str(exc).lower()
    if "not found" in message:
        return ApiError(404, "not_found", "Evidence bundle not found")
    if "tenant context" in message or "does not belong" in message:
        return ApiError(403, "forbidden_scope", "Evidence bundle is outside the tenant scope")
    return ApiError(409, "evidence_not_ready", "Evidence bundle validation failed")


def create_app(
    settings: Settings,
    *,
    engine: Engine | None = None,
    jwt_validator: JwtValidator | None = None,
    oidc_token_validator: OidcIdTokenValidator | None = None,
    reauth_service: ReauthProofService | None = None,
    ingestion_service: IngestionService | None = None,
    ingestion_dispatcher: Any = None,
    answering_service: AnsweringService | None = None,
    source_service: SourceService | None = None,
    source_sync_service: SourceSyncService | None = None,
    suggestion_service: SuggestionService | None = None,
    evaluation_service: EvaluationService | None = None,
) -> FastAPI:
    app = FastAPI(
        title="RAG Pipeline Performance Monitoring API",
        version="0.1.0",
        openapi_version="3.1.0",
    )
    app.state.settings = settings
    app.state.engine = engine or make_engine(settings.database_url)
    if jwt_validator is None and settings.oidc_public_key_file is not None:
        jwt_validator = JwtValidator.from_public_key_file(
            settings.oidc_public_key_file,
            kid=settings.oidc_key_id,
            issuer=settings.oidc_issuer,
            audience=settings.oidc_audience,
        )
    app.state.jwt_validator = jwt_validator
    if oidc_token_validator is None and settings.oidc_jwks_uri:
        oidc_token_validator = OidcIdTokenValidator(
            jwks_uri=settings.oidc_jwks_uri,
            issuer=settings.oidc_issuer,
            audience=settings.oidc_audience,
            tenant_claim=settings.oidc_tenant_claim,
        )
    app.state.oidc_token_validator = oidc_token_validator
    app.state.reauth_service = reauth_service
    app.state.rate_limiter = RateLimiter(settings.rate_limit_per_minute)
    app.state.ingestion_service = ingestion_service
    app.state.ingestion_dispatcher = ingestion_dispatcher
    app.state.answering_service = answering_service
    app.state.source_service = source_service
    app.state.source_sync_service = source_sync_service
    app.state.suggestion_service = suggestion_service
    app.state.evaluation_service = evaluation_service
    runtime = configure_telemetry(settings, engine=app.state.engine)
    app.state.telemetry_runtime = runtime

    def _database_probe() -> bool:
        with app.state.engine.connect() as probe_connection:
            probe_connection.execute(text("SELECT 1"))
        return True

    runtime.health_registry.register("database", _database_probe)
    runtime.health_registry.register(
        "telemetry_exporter",
        lambda: "healthy" if runtime.stats.export_failures == 0 else "degraded",
    )
    if answering_service is not None and getattr(answering_service, "telemetry_sink", None) is None:
        answering_service.telemetry_sink = runtime.record_answer_telemetry
    if ingestion_service is not None and hasattr(ingestion_service, "telemetry_sink"):
        if ingestion_service.telemetry_sink is None:
            ingestion_service.telemetry_sink = runtime.record_ingestion_stage
    if suggestion_service is not None and hasattr(suggestion_service, "telemetry_sink"):
        if suggestion_service.telemetry_sink is None:
            suggestion_service.telemetry_sink = runtime.record_suggestion_job

    @app.middleware("http")
    async def request_context_middleware(request: Request, call_next: Any) -> Any:
        incoming = request.headers.get("x-request-id", "")
        request_id = (
            incoming if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", incoming) else uuid.uuid4().hex
        )
        request.state.request_id = request_id
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                length = int(content_length)
            except ValueError:
                response = error_response(
                    request, ApiError(400, "malformed_request", "Invalid Content-Length")
                )
                response.headers["X-Request-Id"] = request_id
                response.headers["X-Schema-Version"] = "1"
                return response
            if length > app.state.settings.max_request_body_bytes:
                response = error_response(
                    request, ApiError(413, "payload_too_large", "Request body is too large")
                )
                response.headers["X-Request-Id"] = request_id
                response.headers["X-Schema-Version"] = "1"
                return response
        try:
            response = await call_next(request)
        except Exception:
            response = error_response(
                request, ApiError(500, "internal_error", "An internal error occurred")
            )
        response.headers["X-Request-Id"] = request_id
        response.headers["X-Schema-Version"] = "1"
        return response

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return error_response(request, exc)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        details = []
        missing_only = bool(exc.errors())
        for error in exc.errors():
            loc = [
                str(part) for part in error.get("loc", []) if part not in ("body", "query", "path")
            ]
            field = ".".join(loc) or "body"
            details.append({"field": field, "reason": str(error.get("msg", "invalid value"))})
            if error.get("type") != "missing":
                missing_only = False
        code = "missing_field" if missing_only and details else "validation_error"
        return error_response(
            request, ApiError(422, code, "Request validation failed", details=details)
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "not_found" if exc.status_code == 404 else "malformed_request"
        message = "Resource not found" if exc.status_code == 404 else "Request failed"
        return error_response(request, ApiError(exc.status_code, code, message))

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        return error_response(
            request, ApiError(500, "internal_error", "An internal error occurred")
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        try:
            with app.state.engine.begin() as connection:
                connection.execute(text("SET LOCAL ROLE rag_app"))
                connection.execute(text("SELECT 1"))
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Dependency is not ready") from exc
        return {"status": "ready"}

    @app.get("/api/v1/me")
    def me(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        settings: Settings = app.state.settings
        return {
            "actor_id": principal.actor_id,
            "tenant_id": principal.tenant_id,
            "session_id": principal.session_id,
            "roles": list(principal.roles),
            "capabilities": list(principal.capabilities),
            "authorized_kb_ids": list(principal.authorized_kb_ids),
            "session": {
                "idle_timeout_seconds": settings.session_idle_timeout_seconds,
                "absolute_expires_at": _iso_z(principal.token_expires_at),
                "warning_before_seconds": settings.session_warning_before_seconds,
            },
        }

    @app.post("/api/v1/session/reauthenticate", response_model=ReauthenticateResponse)
    def reauthenticate(
        body: ReauthenticateRequest,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> ReauthenticateResponse:
        enforce_rate_limit(request, principal)
        approval = _get_approval_row(request, principal.tenant_id, body.approval_id)
        purpose = approval_purpose(
            approval["approval_id"],
            approval["action_type"],
            approval["target_type"],
            approval["target_id"],
        )
        validator = app.state.jwt_validator
        if validator is None:
            raise ApiError(503, "dependency_degraded", "Authentication is not configured")
        try:
            assertion = validator.validate(body.step_up_assertion, expected_token_use="step_up")
        except JwtError as exc:
            code = "step_up_expired" if "expired" in str(exc).lower() else "step_up_required"
            raise ApiError(401, code, "Re-authentication assertion is invalid or expired") from exc
        if (
            assertion.actor_id != principal.actor_id
            or assertion.tenant_id != principal.tenant_id
            or assertion.session_id != principal.session_id
            or assertion.purpose != purpose
        ):
            raise ApiError(
                401,
                "step_up_required",
                "Re-authentication assertion does not match this session/purpose",
            )
        service = _get_reauth_service(request)
        try:
            ttl_seconds = resolve_reauth_ttl(app.state.settings)
        except ReauthSecretConfigError as exc:
            raise ApiError(
                503, "dependency_degraded", "Re-authentication policy is not configured"
            ) from exc
        request_id = getattr(request.state, "request_id", None)
        try:
            with scoped_connection(
                app.state.engine, principal.tenant_id, "rag_approval_writer"
            ) as connection:
                token, issued_at, expires_at = service.issue_with_claims(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    session_id=principal.session_id,
                    purpose=purpose,
                    ttl_seconds=ttl_seconds,
                )
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="session.reauthenticate",
                    object_type="actor",
                    object_id=principal.actor_id,
                    outcome="step_up_issued",
                    approval_id=body.approval_id,
                    correlation_id=request_id,
                    version_ids={"approval_id": body.approval_id},
                )
        except SQLAlchemyError as exc:
            raise ApiError(
                503, "dependency_degraded", "Re-authentication store unavailable"
            ) from exc
        return ReauthenticateResponse(
            step_up_id=token,
            reauthenticated_at=issued_at,
            expires_at=expires_at,
        )

    @app.post("/api/v1/approvals/{approval_id}/decisions", response_model=DecisionResponse)
    def decide(
        approval_id: str,
        body: DecisionRequest,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> DecisionResponse:
        enforce_rate_limit(request, principal)
        key = normalize_key(idempotency_key)
        payload_hash = request_hash(
            {
                "actor_id": principal.actor_id,
                "approval_id": approval_id,
                "decision": body.decision,
                "rationale": body.rationale,
                "step_up_id": body.step_up_id,
            }
        )
        service = _get_reauth_service(request)
        request_id = getattr(request.state, "request_id", None)
        approval_found = False
        try:
            approval = _get_approval_row(request, principal.tenant_id, approval_id)
            approval_found = True
            required_roles = list(approval["required_roles"] or [])
            matching_role = next(
                (role for role in required_roles if role in principal.roles),
                None,
            )
            with scoped_connection(
                app.state.engine, principal.tenant_id, "rag_approval_writer"
            ) as connection:
                if key is not None:
                    existing = lookup_idempotent(
                        connection,
                        tenant_id=principal.tenant_id,
                        key=key,
                        payload_hash=payload_hash,
                    )
                    if existing is not None:
                        return DecisionResponse(**existing)
                result = record_decision(
                    connection,
                    approval_id=approval_id,
                    approver_id=principal.actor_id,
                    decision=body.decision,
                    rationale=body.rationale,
                    reauth_service=service,
                    reauth_proof=body.step_up_id,
                    session_id=principal.session_id,
                    approver_role=matching_role,
                    correlation_id=request_id,
                )
                if (
                    result["state"] == "approved"
                    and approval["action_type"] == "raw_content_access"
                ):
                    connection.execute(text("SET LOCAL ROLE rag_app"))
                    activated = connection.execute(
                        text(
                            "UPDATE raw_content_grant SET state = 'active', "
                            "starts_at = coalesce(starts_at, now()) "
                            "WHERE approval_id = :approval_id AND state = 'requested' "
                            "RETURNING grant_id"
                        ),
                        {"approval_id": approval_id},
                    ).scalar_one_or_none()
                    connection.execute(text("SET LOCAL ROLE rag_approval_writer"))
                    if activated is not None:
                        append_audit_event(
                            connection,
                            tenant_id=principal.tenant_id,
                            actor_id=principal.actor_id,
                            action="raw_content.grant.activated",
                            object_type="raw_content_grant",
                            object_id=str(activated),
                            outcome="active",
                            approval_id=approval_id,
                            correlation_id=request_id,
                        )
                if result["state"] == "approved" and approval["action_type"] == "alert_suppression":
                    connection.execute(text("SET LOCAL ROLE rag_approval_writer"))
                    activated = (
                        connection.execute(
                            text(
                                """
                                UPDATE alert_suppression
                                SET state = CASE WHEN starts_at <= now()
                                    THEN 'active' ELSE 'scheduled' END,
                                    approved_by = :approver_id
                                WHERE approval_id = :approval_id AND state = 'scheduled'
                                RETURNING suppression_id, state, starts_at, expires_at
                                """
                            ),
                            {
                                "approval_id": approval_id,
                                "approver_id": principal.actor_id,
                            },
                        )
                        .mappings()
                        .first()
                    )
                    if activated is not None:
                        append_audit_event(
                            connection,
                            tenant_id=principal.tenant_id,
                            actor_id=principal.actor_id,
                            action="alert_suppression.approved",
                            object_type="alert_suppression",
                            object_id=str(activated["suppression_id"]),
                            outcome=str(activated["state"]),
                            approval_id=approval_id,
                            correlation_id=request_id,
                        )
                if (
                    result["state"] == "approved"
                    and approval["action_type"] == "verification_waiver"
                ):
                    connection.execute(text("SET LOCAL ROLE rag_approval_writer"))
                    activated_waiver = (
                        connection.execute(
                            text(
                                """
                                UPDATE verification_waiver
                                SET state = 'active', applied_by = :approver_id
                                WHERE approval_id = :approval_id AND state = 'requested'
                                RETURNING waiver_id
                                """
                            ),
                            {
                                "approval_id": approval_id,
                                "approver_id": principal.actor_id,
                            },
                        )
                        .mappings()
                        .first()
                    )
                    if activated_waiver is not None:
                        append_audit_event(
                            connection,
                            tenant_id=principal.tenant_id,
                            actor_id=principal.actor_id,
                            action="verification_waiver.activated",
                            object_type="verification_waiver",
                            object_id=str(activated_waiver["waiver_id"]),
                            outcome="active",
                            approval_id=approval_id,
                            correlation_id=request_id,
                        )
                if (
                    result["state"] == "approved"
                    and approval["action_type"] == "deletion_purge"
                    and approval["target_type"] == "document"
                ):
                    connection.execute(text("SET LOCAL ROLE rag_approval_writer"))
                    deleted = (
                        connection.execute(
                            text(
                                "UPDATE document SET deleted_at = now(), deleted_by = :actor, "
                                "lifecycle_state = 'deleted' WHERE doc_id = :doc_id "
                                "AND deleted_at IS NULL RETURNING doc_id, tenant_id"
                            ),
                            {"doc_id": approval["target_id"], "actor": principal.actor_id},
                        )
                        .mappings()
                        .first()
                    )
                    if deleted is not None:
                        connection.execute(
                            text(
                                "INSERT INTO document_lifecycle_event (event_id, doc_id, "
                                "from_state, "
                                "to_state, actor_id, reason_code, approval_id) VALUES "
                                "(:eid, :doc_id, 'indexed', 'deleted', :actor, "
                                "'deletion_purge', :approval_id)"
                            ),
                            {
                                "eid": f"dle_{uuid.uuid4().hex}",
                                "doc_id": deleted["doc_id"],
                                "actor": principal.actor_id,
                                "approval_id": approval_id,
                            },
                        )
                        append_audit_event(
                            connection,
                            tenant_id=principal.tenant_id,
                            actor_id=principal.actor_id,
                            action="document.soft_deleted",
                            object_type="document",
                            object_id=str(deleted["doc_id"]),
                            outcome="deleted",
                            approval_id=approval_id,
                            correlation_id=request_id,
                        )
                if (
                    result["state"] == "approved"
                    and approval["action_type"] == "production_release"
                ):
                    connection.execute(text("SET LOCAL ROLE rag_approval_writer"))
                    activated_release = (
                        connection.execute(
                            text(
                                "UPDATE release SET status = 'deployed', deployed_at = now(), "
                                "deployed_by = :actor WHERE approval_id = :approval_id "
                                "AND status = 'pending' "
                                "RETURNING release_id, tenant_id, environment"
                            ),
                            {"approval_id": approval_id, "actor": principal.actor_id},
                        )
                        .mappings()
                        .first()
                    )
                    if activated_release is not None:
                        connection.execute(
                            text(
                                "INSERT INTO deployment_event (event_id, tenant_id, release_id, "
                                "environment, "
                                "event_type, outcome, details, recorded_by) VALUES "
                                "(:id, :tenant_id, :release_id, :environment, 'deployed', 'info', "
                                "CAST(:details AS jsonb), :recorded_by)"
                            ),
                            {
                                "id": f"dep_{uuid.uuid4().hex}",
                                "tenant_id": activated_release["tenant_id"],
                                "release_id": activated_release["release_id"],
                                "environment": activated_release["environment"],
                                "details": json.dumps({"approval_id": approval_id}),
                                "recorded_by": principal.actor_id,
                            },
                        )
                        append_audit_event(
                            connection,
                            tenant_id=principal.tenant_id,
                            actor_id=principal.actor_id,
                            action="release.deployed",
                            object_type="release",
                            object_id=str(activated_release["release_id"]),
                            outcome="deployed",
                            approval_id=approval_id,
                            correlation_id=request_id,
                        )
                if result["state"] == "approved" and approval["action_type"] == "rollback":
                    connection.execute(text("SET LOCAL ROLE rag_approval_writer"))
                    activated_rollback = (
                        connection.execute(
                            text(
                                "UPDATE rollback_record SET state = 'executing', "
                                "started_at = now() "
                                "WHERE approval_id = :approval_id AND state = 'pending' "
                                "RETURNING rollback_id, release_id, tenant_id"
                            ),
                            {"approval_id": approval_id},
                        )
                        .mappings()
                        .first()
                    )
                    if activated_rollback is not None:
                        release_env = connection.execute(
                            text("SELECT environment FROM release WHERE release_id = :id"),
                            {"id": activated_rollback["release_id"]},
                        ).scalar_one_or_none()
                        connection.execute(
                            text(
                                "INSERT INTO deployment_event (event_id, tenant_id, release_id, "
                                "environment, "
                                "event_type, outcome, details, recorded_by) VALUES "
                                "(:id, :tenant_id, :release_id, :environment, "
                                "'rollback_started', 'info', "
                                "CAST(:details AS jsonb), :recorded_by)"
                            ),
                            {
                                "id": f"dep_{uuid.uuid4().hex}",
                                "tenant_id": activated_rollback["tenant_id"],
                                "release_id": activated_rollback["release_id"],
                                "environment": release_env,
                                "details": json.dumps(
                                    {"rollback_id": activated_rollback["rollback_id"]}
                                ),
                                "recorded_by": principal.actor_id,
                            },
                        )
                        append_audit_event(
                            connection,
                            tenant_id=principal.tenant_id,
                            actor_id=principal.actor_id,
                            action="rollback.started",
                            object_type="rollback_record",
                            object_id=str(activated_rollback["rollback_id"]),
                            outcome="executing",
                            approval_id=approval_id,
                            correlation_id=request_id,
                        )
                if key is not None:
                    save_idempotent(
                        connection,
                        tenant_id=principal.tenant_id,
                        key=key,
                        payload_hash=payload_hash,
                        result=result,
                    )
            return DecisionResponse(**result)
        except ApiError as exc:
            if exc.status_code == 404:
                append_denied_audit(
                    app.state.engine,
                    principal,
                    action="approval.decision",
                    object_type="approval_request",
                    object_id=approval_id,
                    reason=exc.code,
                    approval_id=None,
                    correlation_id=request_id,
                )
            raise
        except ApprovalError as exc:
            api_error = _map_approval_error(exc)
            append_denied_audit(
                app.state.engine,
                principal,
                action="approval.decision",
                object_type="approval_request",
                object_id=approval_id,
                reason=api_error.code,
                approval_id=approval_id if approval_found else None,
                correlation_id=request_id,
            )
            raise api_error from exc
        except ReauthError as exc:
            api_error = _map_reauth_error(exc)
            append_denied_audit(
                app.state.engine,
                principal,
                action="approval.decision",
                object_type="approval_request",
                object_id=approval_id,
                reason=api_error.code,
                approval_id=approval_id if approval_found else None,
                correlation_id=request_id,
            )
            raise api_error from exc
        except SQLAlchemyError as exc:
            api_error = ApiError(
                409, "approval_not_pending", "Approval decision could not be recorded"
            )
            append_denied_audit(
                app.state.engine,
                principal,
                action="approval.decision",
                object_type="approval_request",
                object_id=approval_id,
                reason=api_error.code,
                approval_id=approval_id if approval_found else None,
                correlation_id=request_id,
            )
            raise api_error from exc

    @app.post(
        "/api/v1/evidence-bundles/{bundle_id}/validate",
        response_model=EvidenceValidationResponse,
    )
    def validate_bundle(
        bundle_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> EvidenceValidationResponse:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        try:
            require_tenant_capability(principal, "manage_evidence")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="evidence_bundle.validate",
                object_type="evidence_bundle",
                object_id=bundle_id,
                reason=exc.code,
                correlation_id=request_id,
            )
            raise
        key = normalize_key(idempotency_key)
        payload_hash = request_hash({"actor_id": principal.actor_id, "bundle_id": bundle_id})
        try:
            with scoped_connection(
                app.state.engine, principal.tenant_id, "rag_approval_writer"
            ) as connection:
                if key is not None:
                    existing = lookup_idempotent(
                        connection,
                        tenant_id=principal.tenant_id,
                        key=key,
                        payload_hash=payload_hash,
                    )
                    if existing is not None:
                        return EvidenceValidationResponse(**existing)
                row = validate_evidence_bundle(
                    connection,
                    bundle_id=bundle_id,
                    validated_by=principal.actor_id,
                )
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="evidence_bundle.validate",
                    object_type="evidence_bundle",
                    object_id=bundle_id,
                    outcome="validated",
                    correlation_id=request_id,
                )
                result: dict[str, Any] = {
                    "bundle_id": str(row["bundle_id"]),
                    "completeness_state": str(row["completeness_state"]),
                    "validated_at": _iso_z(row["validated_at"]),
                    "validated_by": str(row["validated_by"]) if row["validated_by"] else None,
                }
                if key is not None:
                    save_idempotent(
                        connection,
                        tenant_id=principal.tenant_id,
                        key=key,
                        payload_hash=payload_hash,
                        result=result,
                    )
            return EvidenceValidationResponse(**result)
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="evidence_bundle.validate",
                object_type="evidence_bundle",
                object_id=bundle_id,
                reason=exc.code,
                correlation_id=request_id,
            )
            raise
        except EvidenceValidationError as exc:
            api_error = _map_evidence_error(exc)
            append_denied_audit(
                app.state.engine,
                principal,
                action="evidence_bundle.validate",
                object_type="evidence_bundle",
                object_id=bundle_id,
                reason=api_error.code,
                correlation_id=request_id,
            )
            raise api_error from exc
        except SQLAlchemyError as exc:
            api_error = ApiError(503, "dependency_degraded", "Evidence store unavailable")
            append_denied_audit(
                app.state.engine,
                principal,
                action="evidence_bundle.validate",
                object_type="evidence_bundle",
                object_id=bundle_id,
                reason=api_error.code,
                correlation_id=request_id,
            )
            raise api_error from exc

    register_ingestion_routes(app)
    register_answering_routes(app)
    register_step2_routes(app)
    register_step3_routes(app)
    register_step4_routes(app)
    register_oidc_routes(app)
    register_step1_routes(app)
    register_step5_routes(app)
    register_step6_routes(app)
    register_step7_routes(app)
    instrument_app(app, tracer=runtime)
    return app
