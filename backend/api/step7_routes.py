"""Step 7 deferred obligations, approvals read models, audit reads and raw grants."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Header, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import bindparam, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from backend.api.audit import append_denied_audit
from backend.api.context import (
    Principal,
    get_principal,
    require_tenant_capability,
    scoped_connection,
)
from backend.api.errors import ApiError
from backend.api.idempotency import lookup_idempotent, normalize_key, request_hash, save_idempotent
from backend.api.ingestion_routes import (
    _dispatch,
    _first,
    _map_ingestion_error,
    _parse_multipart,
    _service,
)
from backend.api.limits import enforce_rate_limit
from backend.api.pagination import PageRequest, encode_cursor, page_request
from backend.db.approvals import ApprovalError, create_approval_request
from backend.db.audit import append_audit_event, verify_audit_chain
from backend.services.crypto import RawContentConfigError, load_raw_content_cipher
from backend.services.ingestion import IngestionError, UploadFileInput, UploadRequest
from backend.services.step7 import (
    Step7Error,
    active_raw_grant,
    create_answer_flag,
    create_claim_review,
    list_quality_samples,
    record_quality_verdict,
    release_quarantine,
)


class ApprovalRefBody(BaseModel):
    approval_id: str = Field(min_length=1, max_length=100)


class ApprovalCreateBody(BaseModel):
    action_type: Literal["quarantine_release"]
    target_type: Literal["quarantine_record"]
    target_id: str = Field(min_length=1, max_length=200)
    approval_policy_version: str = Field(min_length=1, max_length=200)
    required_approvals: int = Field(ge=1)
    required_roles: list[str] = Field(default_factory=list)
    expires_at: datetime
    evidence_bundle_id: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=1000)


class AnswerFlagBody(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


class ClaimReviewBody(BaseModel):
    verdict: Literal["supported", "unsupported", "citation_mismatch"]
    note: str | None = Field(default=None, max_length=2000)


class QualityVerdictBody(BaseModel):
    verdict: Literal["supported", "unsupported", "citation_mismatch"]
    note: str | None = Field(default=None, max_length=2000)


class RawContentGrantBody(BaseModel):
    actor_id: str | None = None
    scope_type: Literal["tenant", "knowledge_base", "source"]
    scope_id: str
    purpose: str = Field(min_length=1, max_length=1000)
    expires_at: datetime
    approval_policy_version: str = Field(min_length=1, max_length=200)
    required_approvals: int = Field(ge=1)
    required_roles: list[str] = Field(default_factory=list)


def _auth_roles(principal: Principal, roles: set[str]) -> bool:
    return bool(roles.intersection(principal.roles))


def _require_audit_access(principal: Principal) -> None:
    if "view_audit" in principal.capabilities or _auth_roles(
        principal, {"auditor", "tenant_admin"}
    ):
        return
    raise ApiError(403, "insufficient_capability", "Required capability is not held")


def _require_review_access(principal: Principal) -> None:
    require_tenant_capability(principal, "review_claims")


def _require_kb_authorized(principal: Principal, connection: Any, answer_id: str) -> None:
    kb_ids = [
        str(k)
        for k in connection.execute(
            text(
                """
                SELECT qks.kb_id
                FROM answer a
                JOIN question_kb_scope qks ON qks.request_id = a.request_id
                WHERE a.answer_id = :answer_id
                """
            ),
            {"answer_id": answer_id},
        )
        .scalars()
        .all()
    ]
    if not any(k in principal.authorized_kb_ids for k in kb_ids):
        raise ApiError(404, "not_found", "Answer not found")


def _approval_visible(principal: Principal, approval: Any) -> bool:
    if str(approval["requested_by"]) == principal.actor_id:
        return True
    if _auth_roles(principal, {"auditor", "tenant_admin"}):
        return True
    return f"approve.{approval['action_type']}" in principal.capabilities


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return str(value.isoformat())
    return str(value)


def _approval_dict(row: Any) -> dict[str, Any]:
    return {
        "approval_id": str(row["approval_id"]),
        "tenant_id": str(row["tenant_id"]),
        "action_type": str(row["action_type"]),
        "target_type": str(row["target_type"]),
        "target_id": str(row["target_id"]),
        "state": str(row["state"]),
        "requested_by": str(row["requested_by"]),
        "requested_at": _iso(row["requested_at"]),
        "expires_at": _iso(row["expires_at"]),
        "required_approvals": int(row["required_approvals"]),
        "required_roles": list(row["required_roles"] or []),
        "approval_policy_version": str(row["approval_policy_version"]),
        "environment": row["environment"],
        "release_candidate_id": row["release_candidate_id"],
        "evidence_bundle_id": row["evidence_bundle_id"],
        "binding_digest": str(row["binding_digest"]),
        "binding_version": int(row["binding_version"]),
        "risk_summary": row["risk_summary"],
    }


def _safe_evidence(connection: Any, bundle_id: str) -> dict[str, Any] | None:
    bundle = (
        connection.execute(
            text("SELECT * FROM evidence_bundle WHERE bundle_id = :bundle_id"),
            {"bundle_id": bundle_id},
        )
        .mappings()
        .first()
    )
    if bundle is None:
        return None
    items = (
        connection.execute(
            text(
                """
                SELECT item_id, item_type, ref_type, ref_id, digest, validated,
                       validated_at
                FROM evidence_item WHERE bundle_id = :bundle_id
                ORDER BY item_type, ref_id
                """
            ),
            {"bundle_id": bundle_id},
        )
        .mappings()
        .all()
    )
    validation = (
        connection.execute(
            text(
                "SELECT validation_id, validated_by, validated_at, item_count, result "
                "FROM evidence_validation_record WHERE bundle_id = :bundle_id"
            ),
            {"bundle_id": bundle_id},
        )
        .mappings()
        .first()
    )
    exports = (
        connection.execute(
            text(
                "SELECT export_id, exported_by, exported_at, redaction_policy_version, "
                "format, manifest_digest, item_count, raw_content_included, approval_id "
                "FROM evidence_export WHERE bundle_id = :bundle_id "
                "ORDER BY exported_at DESC, export_id"
            ),
            {"bundle_id": bundle_id},
        )
        .mappings()
        .all()
    )
    return {
        "bundle_id": str(bundle["bundle_id"]),
        "completeness_state": str(bundle["completeness_state"]),
        "manifest_digest": bundle["manifest_digest"],
        "redaction_policy_version": bundle["redaction_policy_version"],
        "validated_at": _iso(bundle["validated_at"]),
        "validated_by": bundle["validated_by"],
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
        "items": [
            {
                "item_id": str(item["item_id"]),
                "item_type": str(item["item_type"]),
                "ref_type": str(item["ref_type"]),
                "ref_id": str(item["ref_id"]),
                "digest": item["digest"],
                "validated": bool(item["validated"]),
                "validated_at": _iso(item["validated_at"]),
            }
            for item in items
        ],
        "validation": (
            {
                "validation_id": str(validation["validation_id"]),
                "validated_by": str(validation["validated_by"]),
                "validated_at": _iso(validation["validated_at"]),
                "item_count": int(validation["item_count"]),
                "result": str(validation["result"]),
            }
            if validation is not None
            else None
        ),
        "raw_content_included": False,
    }


def register_step7_routes(app: FastAPI) -> None:
    @app.post("/api/v1/documents/{doc_id}/versions", status_code=202)
    async def create_document_version(
        doc_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        try:
            require_tenant_capability(principal, "upload_document")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="document.version.create",
                object_type="document",
                object_id=doc_id,
                reason=exc.code,
                correlation_id=request_id,
            )
            raise
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            rows = (
                connection.execute(
                    text(
                        """
                        SELECT dk.kb_id FROM document d
                        JOIN document_kb dk ON dk.doc_id = d.doc_id
                        WHERE d.doc_id = :doc_id AND d.tenant_id = :tenant_id
                          AND d.deleted_at IS NULL
                        ORDER BY dk.kb_id
                        """
                    ),
                    {"doc_id": doc_id, "tenant_id": principal.tenant_id},
                )
                .scalars()
                .all()
            )
        kb_id = next((str(k) for k in rows if str(k) in principal.authorized_kb_ids), None)
        if kb_id is None:
            raise ApiError(404, "not_found", "Document not found")
        content_type = request.headers.get("content-type", "")
        fields, files = _parse_multipart(content_type, await request.body())
        title = (_first(fields, "title") or "").strip()
        doc_type = (_first(fields, "doc_type") or "").strip()
        if not title or not doc_type:
            raise ApiError(
                422,
                "missing_field",
                "title and doc_type form fields are required",
                details=[{"field": "title/doc_type", "reason": "required"}],
            )
        if len(files) != 1:
            raise ApiError(
                422,
                "missing_field",
                "exactly one file part is required",
                details=[{"field": "files", "reason": "exactly one file"}],
            )
        metadata_raw = _first(fields, "metadata")
        metadata: dict[str, Any] = {}
        if metadata_raw:
            try:
                parsed = json.loads(metadata_raw)
            except json.JSONDecodeError as exc:
                raise ApiError(422, "validation_error", "metadata must be valid JSON") from exc
            if not isinstance(parsed, dict):
                raise ApiError(422, "validation_error", "metadata must be a JSON object")
            metadata = parsed
        version_label = _first(fields, "version_label")
        key = normalize_key(idempotency_key)
        file = files[0]
        payload_hash = request_hash(
            {
                "doc_id": doc_id,
                "title": title,
                "doc_type": doc_type,
                "metadata": metadata,
                "version_label": version_label,
                "files": [
                    {
                        "filename": file.filename,
                        "content_type": file.content_type,
                        "digest": hashlib.sha256(file.data).hexdigest(),
                    }
                ],
            }
        )
        service = _service(request)
        try:
            with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
                if key is not None:
                    existing = lookup_idempotent(
                        connection,
                        tenant_id=principal.tenant_id,
                        key=key,
                        payload_hash=payload_hash,
                    )
                    if existing is not None:
                        return existing
                job = service.create_upload_job(
                    connection,
                    tenant_id=principal.tenant_id,
                    kb_id=kb_id,
                    actor_id=principal.actor_id,
                    upload=UploadRequest(
                        title=title,
                        doc_type=doc_type,
                        metadata=metadata,
                        version_label=version_label,
                        files=(UploadFileInput(file.filename, file.content_type, file.data),),
                    ),
                    correlation_id=request_id,
                    version_doc_id=doc_id,
                )
                if key is not None:
                    save_idempotent(
                        connection,
                        tenant_id=principal.tenant_id,
                        key=key,
                        payload_hash=payload_hash,
                        result=job,
                    )
        except ApiError:
            raise
        except IngestionError as exc:
            raise _map_ingestion_error(exc) from exc
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Ingestion store unavailable") from exc
        for item in job["items"]:
            try:
                _dispatch(app, str(item["item_id"]), principal.tenant_id, principal.actor_id)
            except Exception:
                pass
        return job

    @app.post("/api/v1/quarantine/{quarantine_id}/release")
    def post_quarantine_release(
        quarantine_id: str,
        body: ApprovalRefBody,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        try:
            require_tenant_capability(principal, "manage_quarantine")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="quarantine.release",
                object_type="quarantine_record",
                object_id=quarantine_id,
                reason=exc.code,
                correlation_id=request_id,
            )
            raise
        key = normalize_key(idempotency_key)
        payload_hash = request_hash(
            {
                "actor_id": principal.actor_id,
                "quarantine_id": quarantine_id,
                "approval_id": body.approval_id,
            }
        )
        try:
            with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
                if key is not None:
                    existing = lookup_idempotent(
                        connection,
                        tenant_id=principal.tenant_id,
                        key=key,
                        payload_hash=payload_hash,
                    )
                    if existing is not None:
                        return existing
                result = release_quarantine(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    quarantine_id=quarantine_id,
                    approval_id=body.approval_id,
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
                return result
        except Step7Error as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="quarantine.release",
                object_type="quarantine_record",
                object_id=quarantine_id,
                reason=exc.code,
                approval_id=body.approval_id,
                correlation_id=request_id,
            )
            raise ApiError(exc.status_code, exc.code, exc.detail) from exc
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Quarantine store unavailable") from exc

    @app.post("/api/v1/answers/{answer_id}/flags", status_code=201)
    def post_answer_flag(
        answer_id: str,
        body: AnswerFlagBody,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        try:
            with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
                _require_kb_authorized(principal, connection, answer_id)
                return create_answer_flag(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    answer_id=answer_id,
                    reason=body.reason,
                    correlation_id=getattr(request.state, "request_id", None),
                )
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="answer.flag.create",
                object_type="answer",
                object_id=answer_id,
                reason=exc.code,
                correlation_id=getattr(request.state, "request_id", None),
            )
            raise
        except Step7Error as exc:
            raise ApiError(exc.status_code, exc.code, exc.detail) from exc
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Quality store unavailable") from exc

    @app.post("/api/v1/claims/{claim_id}/reviews", status_code=201)
    def post_claim_review(
        claim_id: str,
        body: ClaimReviewBody,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        try:
            _require_review_access(principal)
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="claim.review.create",
                object_type="answer_claim",
                object_id=claim_id,
                reason=exc.code,
                correlation_id=request_id,
            )
            raise
        try:
            with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
                answer_id = connection.execute(
                    text("SELECT answer_id FROM answer_claim WHERE claim_id = :claim_id"),
                    {"claim_id": claim_id},
                ).scalar_one_or_none()
                if answer_id is None:
                    raise ApiError(404, "not_found", "Claim not found")
                _require_kb_authorized(principal, connection, str(answer_id))
                return create_claim_review(
                    connection,
                    tenant_id=principal.tenant_id,
                    reviewer_id=principal.actor_id,
                    claim_id=claim_id,
                    verdict=body.verdict,
                    note=body.note,
                    correlation_id=request_id,
                )
        except ApiError:
            raise
        except Step7Error as exc:
            raise ApiError(exc.status_code, exc.code, exc.detail) from exc
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Quality store unavailable") from exc

    @app.get("/api/v1/quality-review/samples")
    def get_quality_samples(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        page: Annotated[PageRequest, Depends(page_request)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        try:
            _require_review_access(principal)
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="quality_review.samples.read",
                object_type="quality_review",
                object_id="list",
                reason=exc.code,
                correlation_id=getattr(request.state, "request_id", None),
            )
            raise
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            items = list_quality_samples(connection, limit=page.limit + 1, offset=page.offset)
        more = len(items) > page.limit
        return {
            "items": items[: page.limit],
            "next_cursor": encode_cursor(page.offset + page.limit) if more else None,
        }

    @app.post("/api/v1/quality-review/samples/{sample_id}/verdict")
    def post_quality_verdict(
        sample_id: str,
        body: QualityVerdictBody,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        try:
            _require_review_access(principal)
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="quality_review.verdict",
                object_type="quality_review",
                object_id=sample_id,
                reason=exc.code,
                correlation_id=request_id,
            )
            raise
        try:
            with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
                answer_id = connection.execute(
                    text("SELECT answer_id FROM answer_flag WHERE flag_id = :flag_id"),
                    {"flag_id": sample_id},
                ).scalar_one_or_none()
                if answer_id is None:
                    raise ApiError(404, "not_found", "Quality review sample not found")
                _require_kb_authorized(principal, connection, str(answer_id))
                return record_quality_verdict(
                    connection,
                    tenant_id=principal.tenant_id,
                    reviewer_id=principal.actor_id,
                    sample_id=sample_id,
                    verdict=body.verdict,
                    note=body.note,
                    correlation_id=request_id,
                )
        except ApiError:
            raise
        except Step7Error as exc:
            raise ApiError(exc.status_code, exc.code, exc.detail) from exc
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Quality store unavailable") from exc

    @app.post("/api/v1/raw-content-grants", status_code=201)
    def post_raw_content_grant(
        body: RawContentGrantBody,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        actor_id = body.actor_id or principal.actor_id
        if actor_id != principal.actor_id and not _auth_roles(principal, {"tenant_admin"}):
            raise ApiError(403, "forbidden_scope", "Grant may only target the caller")
        now = datetime.now(UTC)
        expires_at = body.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at <= now:
            raise ApiError(422, "validation_error", "expires_at must be in the future")
        key = normalize_key(idempotency_key)
        expires_iso = expires_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
        grant_fields = {
            "actor_id": actor_id,
            "scope_type": body.scope_type,
            "scope_id": body.scope_id,
            "purpose": body.purpose,
            "expires_at": expires_iso,
        }
        payload_hash = request_hash({"actor_id": principal.actor_id, **grant_fields})
        seed = f"{principal.tenant_id}:{actor_id}:{key or 'new'}:{payload_hash}"
        grant_id = f"rawgrant_{hashlib.sha256(seed.encode()).hexdigest()[:20]}"
        approval_id = f"apr_{hashlib.sha256(grant_id.encode()).hexdigest()[:20]}"
        snapshot = {
            "grant_id": grant_id,
            "tenant_id": principal.tenant_id,
            **grant_fields,
        }
        try:
            with app.state.engine.begin() as connection:
                connection.execute(
                    text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                    {"tenant_id": principal.tenant_id},
                )
                connection.execute(text("SET LOCAL ROLE rag_approval_writer"))
                if key is not None:
                    existing = lookup_idempotent(
                        connection,
                        tenant_id=principal.tenant_id,
                        key=key,
                        payload_hash=payload_hash,
                    )
                    if existing is not None:
                        return existing
                try:
                    create_approval_request(
                        connection,
                        approval_id=approval_id,
                        tenant_id=principal.tenant_id,
                        action_type="raw_content_access",
                        target_type="raw_content_grant",
                        target_id=grant_id,
                        requested_by=principal.actor_id,
                        expires_at=expires_at,
                        required_approvals=body.required_approvals,
                        approval_policy_version=body.approval_policy_version,
                        proposed_action=snapshot,
                        target_snapshot=snapshot,
                        required_roles=body.required_roles,
                        correlation_id=request_id,
                    )
                except ApprovalError as exc:
                    raise ApiError(422, "validation_error", str(exc)) from exc
                connection.execute(text("SET LOCAL ROLE rag_app"))
                connection.execute(
                    text(
                        """
                        INSERT INTO raw_content_grant (
                            grant_id, tenant_id, actor_id, scope_type, scope_id,
                            purpose, approval_id, state, expires_at
                        ) VALUES (
                            :grant_id, :tenant_id, :actor_id, :scope_type, :scope_id,
                            :purpose, :approval_id, 'requested', :expires_at
                        )
                        """
                    ),
                    {
                        "grant_id": grant_id,
                        "tenant_id": principal.tenant_id,
                        "actor_id": actor_id,
                        "scope_type": body.scope_type,
                        "scope_id": body.scope_id,
                        "purpose": body.purpose,
                        "approval_id": approval_id,
                        "expires_at": expires_at,
                    },
                )
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="raw_content.grant.requested",
                    object_type="raw_content_grant",
                    object_id=grant_id,
                    outcome="requested",
                    approval_id=approval_id,
                    correlation_id=request_id,
                )
                result = {
                    "grant_id": grant_id,
                    "actor_id": actor_id,
                    "scope_type": body.scope_type,
                    "scope_id": body.scope_id,
                    "purpose": body.purpose,
                    "state": "requested",
                    "approval_id": approval_id,
                    "expires_at": expires_at.isoformat(),
                }
                if key is not None:
                    save_idempotent(
                        connection,
                        tenant_id=principal.tenant_id,
                        key=key,
                        payload_hash=payload_hash,
                        result=result,
                    )
                return result
        except ApiError:
            raise
        except IntegrityError as exc:
            raise ApiError(409, "conflict", "Raw-content grant could not be created") from exc
        except SQLAlchemyError as exc:
            raise ApiError(
                503, "dependency_degraded", "Raw-content grant store unavailable"
            ) from exc

    @app.get("/api/v1/raw-content-grants/{grant_id}")
    def get_raw_content_grant(
        grant_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text("SELECT * FROM raw_content_grant WHERE grant_id = :grant_id"),
                    {"grant_id": grant_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                raise ApiError(404, "not_found", "Raw-content grant not found")
            if str(row["actor_id"]) != principal.actor_id and not (
                _auth_roles(principal, {"tenant_admin", "auditor"})
                or "approve.raw_content_access" in principal.capabilities
            ):
                raise ApiError(404, "not_found", "Raw-content grant not found")
            return {
                "grant_id": str(row["grant_id"]),
                "actor_id": str(row["actor_id"]),
                "scope_type": str(row["scope_type"]),
                "scope_id": str(row["scope_id"]),
                "purpose": str(row["purpose"]),
                "approval_id": str(row["approval_id"]),
                "state": str(row["state"]),
                "starts_at": _iso(row["starts_at"]),
                "expires_at": _iso(row["expires_at"]),
                "revoked_at": _iso(row["revoked_at"]),
                "created_at": _iso(row["created_at"]),
            }

    @app.post("/api/v1/raw-content-grants/{grant_id}/revoke")
    def revoke_raw_content_grant(
        grant_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text("SELECT actor_id, state FROM raw_content_grant WHERE grant_id = :gid"),
                    {"gid": grant_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                raise ApiError(404, "not_found", "Raw-content grant not found")
            if str(row["actor_id"]) != principal.actor_id and not (
                _auth_roles(principal, {"tenant_admin"})
                or "approve.raw_content_access" in principal.capabilities
            ):
                raise ApiError(404, "not_found", "Raw-content grant not found")
            if row["state"] in ("revoked", "expired", "rejected"):
                return {"grant_id": grant_id, "state": str(row["state"])}
            connection.execute(
                text(
                    "UPDATE raw_content_grant SET state = 'revoked', revoked_at = now() "
                    "WHERE grant_id = :gid"
                ),
                {"gid": grant_id},
            )
            append_audit_event(
                connection,
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                action="raw_content.grant.revoked",
                object_type="raw_content_grant",
                object_id=grant_id,
                outcome="revoked",
                correlation_id=request_id,
            )
            return {"grant_id": grant_id, "state": "revoked"}

    @app.get("/api/v1/answers/{answer_id}/raw")
    def get_answer_raw(
        answer_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        try:
            require_tenant_capability(principal, "view_raw_content")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="raw_content.access",
                object_type="answer",
                object_id=answer_id,
                reason=exc.code,
                correlation_id=request_id,
            )
            raise
        try:
            cipher = load_raw_content_cipher(app.state.settings)
        except RawContentConfigError as exc:
            raise ApiError(
                503, "dependency_degraded", "Raw-content store is not configured"
            ) from exc
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            _require_kb_authorized(principal, connection, answer_id)
            grant = active_raw_grant(
                connection,
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                answer_id=answer_id,
            )
            if grant is None:
                raise ApiError(
                    403, "raw_content_grant_required", "An active raw-content grant is required"
                )
            answer = (
                connection.execute(
                    text(
                        "SELECT raw_prompt_ciphertext, raw_response_ciphertext, raw_content_nonce "
                        "FROM answer WHERE answer_id = :answer_id"
                    ),
                    {"answer_id": answer_id},
                )
                .mappings()
                .first()
            )
            if answer is None:
                raise ApiError(404, "not_found", "Answer not found")
            raw_prompt = None
            raw_response = None
            if answer["raw_prompt_ciphertext"] is not None and answer["raw_content_nonce"]:
                nonce_bytes = bytes(answer["raw_content_nonce"])
                prompt_nonce = nonce_bytes[:12] if len(nonce_bytes) >= 24 else nonce_bytes
                raw_prompt = cipher.decrypt(bytes(answer["raw_prompt_ciphertext"]), prompt_nonce)
            if answer["raw_response_ciphertext"] is not None and answer["raw_content_nonce"]:
                nonce_bytes = bytes(answer["raw_content_nonce"])
                response_nonce = nonce_bytes[12:24] if len(nonce_bytes) >= 24 else nonce_bytes
                raw_response = cipher.decrypt(
                    bytes(answer["raw_response_ciphertext"]), response_nonce
                )
            append_audit_event(
                connection,
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                action="raw_content.access",
                object_type="answer",
                object_id=answer_id,
                outcome="accessed",
                correlation_id=request_id,
            )
            return {
                "answer_id": answer_id,
                "grant_id": str(grant["grant_id"]),
                "raw_prompt": raw_prompt,
                "raw_response": raw_response,
                "redaction_applied": False,
            }

    @app.post("/api/v1/approvals", status_code=201)
    def create_approval(
        body: ApprovalCreateBody,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        try:
            require_tenant_capability(principal, "manage_quarantine")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="approval.request.create",
                object_type="approval_request",
                object_id="new",
                reason=exc.code,
                correlation_id=request_id,
            )
            raise
        now = datetime.now(UTC)
        expires_at = body.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at <= now:
            raise ApiError(422, "validation_error", "expires_at must be in the future")
        approval_id = (
            f"apr_{hashlib.sha256(f'{body.target_id}:{now.isoformat()}'.encode()).hexdigest()[:20]}"
        )
        try:
            with app.state.engine.begin() as connection:
                connection.execute(
                    text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                    {"tenant_id": principal.tenant_id},
                )
                connection.execute(text("SET LOCAL ROLE rag_approval_writer"))
                quarantine = (
                    connection.execute(
                        text(
                            "SELECT quarantine_id, state FROM quarantine_record "
                            "WHERE quarantine_id = :qid"
                        ),
                        {"qid": body.target_id},
                    )
                    .mappings()
                    .first()
                )
                if quarantine is None:
                    raise ApiError(404, "not_found", "Quarantine record not found")
                if quarantine["state"] != "open":
                    raise ApiError(409, "quarantine_not_open", "Quarantine record is not open")
                validation = connection.execute(
                    text(
                        "SELECT 1 FROM evidence_validation_record "
                        "WHERE bundle_id = :bundle_id AND result = 'pass'"
                    ),
                    {"bundle_id": body.evidence_bundle_id},
                ).scalar_one_or_none()
                if validation is None:
                    raise ApiError(
                        409,
                        "approval_evidence_missing",
                        "Evidence bundle has no passing validation record",
                    )
                try:
                    approval = create_approval_request(
                        connection,
                        approval_id=approval_id,
                        tenant_id=principal.tenant_id,
                        action_type=body.action_type,
                        target_type=body.target_type,
                        target_id=body.target_id,
                        requested_by=principal.actor_id,
                        expires_at=expires_at,
                        required_approvals=body.required_approvals,
                        approval_policy_version=body.approval_policy_version,
                        evidence_bundle_id=body.evidence_bundle_id,
                        proposed_action={
                            "quarantine_id": body.target_id,
                            "reason": body.reason,
                        },
                        required_roles=body.required_roles,
                        correlation_id=request_id,
                    )
                except ApprovalError as exc:
                    raise ApiError(422, "validation_error", str(exc)) from exc
                connection.execute(text("SET LOCAL ROLE rag_app"))
                connection.execute(
                    text(
                        "UPDATE quarantine_record SET approval_id = :approval_id "
                        "WHERE quarantine_id = :qid AND state = 'open'"
                    ),
                    {"approval_id": approval_id, "qid": body.target_id},
                )
                connection.execute(text("SET LOCAL ROLE rag_approval_writer"))
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="approval.request.created",
                    object_type="approval_request",
                    object_id=approval_id,
                    outcome="pending",
                    approval_id=approval_id,
                    correlation_id=request_id,
                )
                return _approval_dict(approval)
        except ApiError:
            raise
        except IntegrityError as exc:
            raise ApiError(409, "conflict", "Approval request could not be created") from exc
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Approval store unavailable") from exc

    @app.get("/api/v1/approvals")
    def list_approvals(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        page: Annotated[PageRequest, Depends(page_request)],
        state_filter: Annotated[str | None, Query(alias="state")] = None,
        action_type: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        environment: str | None = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        clauses = ["1 = 1"]
        params: dict[str, Any] = {"limit": page.limit + 1, "offset": page.offset}
        if state_filter:
            clauses.append("state = :state")
            params["state"] = state_filter
        if action_type:
            clauses.append("action_type = :action_type")
            params["action_type"] = action_type
        if target_type:
            clauses.append("target_type = :target_type")
            params["target_type"] = target_type
        if target_id:
            clauses.append("target_id = :target_id")
            params["target_id"] = target_id
        if environment:
            clauses.append("environment = :environment")
            params["environment"] = environment
        query = text(
            "SELECT * FROM approval_request WHERE "
            + " AND ".join(clauses)
            + " ORDER BY requested_at DESC, approval_id LIMIT :limit OFFSET :offset"
        )
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            rows = connection.execute(query, params).mappings().all()
        visible = [_approval_dict(row) for row in rows if _approval_visible(principal, row)]
        more = len(visible) > page.limit
        return {
            "items": visible[: page.limit],
            "next_cursor": encode_cursor(page.offset + page.limit) if more else None,
        }

    @app.get("/api/v1/approvals/{approval_id}")
    def get_approval(
        approval_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text("SELECT * FROM approval_request WHERE approval_id = :approval_id"),
                    {"approval_id": approval_id},
                )
                .mappings()
                .first()
            )
            if row is None or not _approval_visible(principal, row):
                raise ApiError(404, "not_found", "Approval request not found")
            decisions = (
                connection.execute(
                    text(
                        "SELECT decision_id, approver_id, decision, rationale, decided_at "
                        "FROM approval_decision WHERE approval_id = :approval_id "
                        "ORDER BY decided_at, decision_id"
                    ),
                    {"approval_id": approval_id},
                )
                .mappings()
                .all()
            )
            gates = (
                connection.execute(
                    text(
                        "SELECT ag.gate_id, ag.bound_at, gr.result FROM approval_gate ag "
                        "LEFT JOIN gate_result gr ON gr.gate_id = ag.gate_id "
                        "WHERE ag.approval_id = :approval_id ORDER BY ag.gate_id"
                    ),
                    {"approval_id": approval_id},
                )
                .mappings()
                .all()
            )
            payload = _approval_dict(row)
            payload.update(
                {
                    "decision_count": len(decisions),
                    "quorum_met": False,
                    "decisions": [
                        {
                            "decision_id": str(d["decision_id"]),
                            "approver_id": str(d["approver_id"]),
                            "decision": str(d["decision"]),
                            "rationale": str(d["rationale"]),
                            "decided_at": _iso(d["decided_at"]),
                        }
                        for d in decisions
                    ],
                    "gates": [
                        {
                            "gate_id": str(g["gate_id"]),
                            "bound_at": _iso(g["bound_at"]),
                            "result": g["result"],
                        }
                        for g in gates
                    ],
                    "evidence": (
                        _safe_evidence(connection, str(row["evidence_bundle_id"]))
                        if row["evidence_bundle_id"]
                        else None
                    ),
                }
            )
            approved_count = sum(1 for d in decisions if d["decision"] == "approve")
            payload["quorum_met"] = approved_count >= int(row["required_approvals"])
            return payload

    @app.get("/api/v1/approvals/{approval_id}/evidence")
    def get_approval_evidence(
        approval_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text(
                        "SELECT approval_id, requested_by, action_type, evidence_bundle_id "
                        "FROM approval_request WHERE approval_id = :approval_id"
                    ),
                    {"approval_id": approval_id},
                )
                .mappings()
                .first()
            )
            if row is None or not _approval_visible(principal, row):
                raise ApiError(404, "not_found", "Approval request not found")
            if not row["evidence_bundle_id"]:
                raise ApiError(404, "not_found", "Evidence bundle not found")
            evidence = _safe_evidence(connection, str(row["evidence_bundle_id"]))
            if evidence is None:
                raise ApiError(404, "not_found", "Evidence bundle not found")
            return evidence

    @app.get("/api/v1/evidence-bundles/{bundle_id}")
    def get_evidence_bundle(
        bundle_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        if not (
            "manage_evidence" in principal.capabilities
            or _auth_roles(principal, {"auditor", "tenant_admin"})
            or any(c.startswith("approve.") for c in principal.capabilities)
        ):
            raise ApiError(403, "insufficient_capability", "Required capability is not held")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            evidence = _safe_evidence(connection, bundle_id)
            if evidence is None:
                raise ApiError(404, "not_found", "Evidence bundle not found")
            return evidence

    @app.get("/api/v1/audit/events")
    def list_audit_events(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        page: Annotated[PageRequest, Depends(page_request)],
        action: str | None = None,
        object_type: str | None = None,
        object_id: str | None = None,
        approval_id: str | None = None,
        correlation_id: str | None = None,
        actor_id: str | None = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        try:
            _require_audit_access(principal)
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="audit.read",
                object_type="audit_event",
                object_id="list",
                reason=exc.code,
                correlation_id=getattr(request.state, "request_id", None),
            )
            raise
        clauses = ["1 = 1"]
        params: dict[str, Any] = {"limit": page.limit + 1, "offset": page.offset}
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
            + " ORDER BY chain_seq DESC LIMIT :limit OFFSET :offset"
        ).bindparams(bindparam("limit"))
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            rows = connection.execute(query, params).mappings().all()
        more = len(rows) > page.limit
        return {
            "items": [
                {
                    "event_id": str(r["event_id"]),
                    "chain_seq": int(r["chain_seq"]),
                    "occurred_at": _iso(r["occurred_at"]),
                    "actor_id": r["actor_id"],
                    "action": str(r["action"]),
                    "object_type": str(r["object_type"]),
                    "object_id": str(r["object_id"]),
                    "before_ref": r["before_ref"],
                    "after_ref": r["after_ref"],
                    "version_ids": r["version_ids"],
                    "correlation_id": r["correlation_id"],
                    "approval_id": r["approval_id"],
                    "outcome": str(r["outcome"]),
                    "previous_event_hash": str(r["previous_event_hash"]),
                    "event_hash": str(r["event_hash"]),
                }
                for r in rows[: page.limit]
            ],
            "next_cursor": encode_cursor(page.offset + page.limit) if more else None,
        }

    @app.get("/api/v1/audit/events/{event_id}")
    def get_audit_event(
        event_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        _require_audit_access(principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text(
                        "SELECT event_id, chain_seq, occurred_at, actor_id, action, object_type, "
                        "object_id, before_ref, after_ref, version_ids, correlation_id, "
                        "approval_id, outcome, previous_event_hash, event_hash "
                        "FROM audit_event WHERE event_id = :event_id"
                    ),
                    {"event_id": event_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                raise ApiError(404, "not_found", "Audit event not found")
            return {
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

    @app.get("/api/v1/audit/verifications")
    def get_audit_verifications(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        _require_audit_access(principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            current = verify_audit_chain(connection, principal.tenant_id)
            runs = (
                connection.execute(
                    text(
                        "SELECT verification_id, checked_count, result, first_mismatch_seq, "
                        "completed_at FROM audit_verification_run "
                        "ORDER BY started_at DESC LIMIT 20"
                    )
                )
                .mappings()
                .all()
            )
        return {
            "current": current,
            "items": [
                {
                    "verification_id": str(r["verification_id"]),
                    "checked_count": int(r["checked_count"]),
                    "result": str(r["result"]),
                    "first_mismatch_seq": r["first_mismatch_seq"],
                    "completed_at": _iso(r["completed_at"]),
                }
                for r in runs
            ],
        }

    @app.get("/api/v1/audit/anchors")
    def get_audit_anchors(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        _require_audit_access(principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            rows = (
                connection.execute(
                    text(
                        "SELECT anchor_id, chain_seq, head_hash, anchored_at, anchor_method "
                        "FROM audit_head_anchor ORDER BY anchored_at DESC LIMIT 20"
                    )
                )
                .mappings()
                .all()
            )
        return {
            "items": [
                {
                    "anchor_id": str(r["anchor_id"]),
                    "chain_seq": int(r["chain_seq"]),
                    "head_hash": str(r["head_hash"]),
                    "anchored_at": _iso(r["anchored_at"]),
                    "anchor_method": str(r["anchor_method"]),
                }
                for r in rows
            ]
        }
