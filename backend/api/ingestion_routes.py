"""Step 4 knowledge-base, document, job, quarantine and re-index routes."""

from __future__ import annotations

import hashlib
import json
import uuid
from email.parser import BytesParser
from email.policy import default as email_policy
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
from backend.api.limits import enforce_rate_limit
from backend.api.pagination import PageRequest, encode_cursor, page_request
from backend.db.audit import append_audit_event
from backend.services.ingestion import (
    IngestionError,
    IngestionService,
    PipelineConfig,
    QuotaExceeded,
    UploadFileInput,
    UploadRequest,
)
from backend.services.object_store import LocalFilesystemObjectStore


class KnowledgeBaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    data_classification: Literal["production", "evaluation", "test"] = "production"


def _resolve_service(app: FastAPI) -> IngestionService:
    service: IngestionService | None = getattr(app.state, "ingestion_service", None)
    if service is None:
        settings = app.state.settings
        runtime = getattr(app.state, "telemetry_runtime", None)
        service = IngestionService(
            app.state.engine,
            LocalFilesystemObjectStore(settings.object_store_path),
            config=PipelineConfig(tokenizer_encoding=settings.tokenizer_encoding),
            telemetry_sink=getattr(runtime, "record_ingestion_stage", None),
        )
        app.state.ingestion_service = service
    return service


def _service(request: Request) -> IngestionService:
    return _resolve_service(request.app)


def _map_ingestion_error(exc: IngestionError) -> ApiError:
    if isinstance(exc, QuotaExceeded) or exc.code == "quota_exceeded":
        return ApiError(413, "quota_exceeded", "Knowledge base quota exceeded")
    if exc.code == "unknown_kb" or exc.code == "not_found":
        return ApiError(404, "not_found", "Resource not found")
    if exc.code in ("missing_metadata", "validation_error", "missing_field"):
        return ApiError(422, "validation_error", exc.detail)
    return ApiError(409, "ingestion_error", exc.detail)


def _require_role(principal: Principal, roles: set[str]) -> None:
    if not roles.intersection(principal.roles):
        raise ApiError(403, "insufficient_capability", "Required role is not held")


def _require_kb_access(principal: Principal, kb_id: str) -> None:
    if kb_id not in principal.authorized_kb_ids:
        raise ApiError(403, "forbidden_scope", "Knowledge base is outside the authorised scope")


def _parse_multipart(
    content_type: str, body: bytes
) -> tuple[dict[str, list[str]], list[UploadFileInput]]:
    if (
        not content_type.lower().startswith("multipart/form-data")
        or "boundary=" not in content_type
    ):
        raise ApiError(
            400,
            "malformed_request",
            "Content-Type must be multipart/form-data with a boundary",
        )
    header = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode()
    try:
        message = BytesParser(policy=email_policy).parsebytes(header + body)
    except Exception as exc:
        raise ApiError(400, "malformed_request", "Multipart body could not be parsed") from exc
    if not message.is_multipart():
        raise ApiError(400, "malformed_request", "Multipart body is invalid")
    fields: dict[str, list[str]] = {}
    files: list[UploadFileInput] = []
    for part in message.iter_parts():
        if part.get_content_disposition() != "form-data":
            continue
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        filename = part.get_filename()
        raw_payload = part.get_payload(decode=True)
        if isinstance(raw_payload, bytes):
            payload = raw_payload
        elif isinstance(raw_payload, str):
            payload = raw_payload.encode()
        else:
            payload = b""
        if filename is not None:
            files.append(
                UploadFileInput(
                    filename=filename,
                    content_type=part.get_content_type(),
                    data=payload,
                )
            )
        else:
            fields.setdefault(str(name), []).append(payload.decode("utf-8", errors="replace"))
    return fields, files


def _first(fields: dict[str, list[str]], *names: str) -> str | None:
    for name in names:
        values = fields.get(name)
        if values:
            return values[0]
    return None


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return str(value.isoformat())
    return str(value)


def _kb_dict(row: Any) -> dict[str, Any]:
    return {
        "kb_id": str(row["kb_id"]),
        "tenant_id": str(row["tenant_id"]),
        "name": str(row["name"]),
        "data_classification": str(row["data_classification"]),
        "created_at": _iso(row["created_at"]),
        "created_by": row["created_by"],
    }


def register_ingestion_routes(app: FastAPI) -> None:
    @app.get("/api/v1/knowledge-bases")
    def list_knowledge_bases(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        page: Annotated[PageRequest, Depends(page_request)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        kb_ids = list(principal.authorized_kb_ids)
        if not kb_ids:
            return {"items": [], "next_cursor": None}
        query = text(
            """
            SELECT kb_id, tenant_id, name, data_classification, created_at, created_by
            FROM knowledge_base
            WHERE kb_id IN :kb_ids
            ORDER BY kb_id
            LIMIT :limit OFFSET :offset
            """
        ).bindparams(bindparam("kb_ids", expanding=True))
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            rows = (
                connection.execute(
                    query,
                    {
                        "kb_ids": kb_ids,
                        "limit": page.limit + 1,
                        "offset": page.offset,
                    },
                )
                .mappings()
                .all()
            )
        more = len(rows) > page.limit
        items = [_kb_dict(row) for row in rows[: page.limit]]
        return {
            "items": items,
            "next_cursor": encode_cursor(page.offset + page.limit) if more else None,
        }

    @app.post("/api/v1/knowledge-bases", status_code=201)
    def create_knowledge_base(
        body: KnowledgeBaseCreate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        try:
            require_tenant_capability(principal, "manage_kb")
            _require_role(principal, {"kb_admin", "tenant_admin"})
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="knowledge_base.create",
                object_type="knowledge_base",
                object_id="new",
                reason=exc.code,
                correlation_id=request_id,
            )
            raise
        kb_id = f"kb_{uuid.uuid4().hex}"
        try:
            with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
                connection.execute(
                    text(
                        """
                        INSERT INTO knowledge_base (
                            kb_id, tenant_id, name, data_classification, created_by
                        ) VALUES (
                            :kb_id, :tenant_id, :name, :classification, :created_by
                        )
                        """
                    ),
                    {
                        "kb_id": kb_id,
                        "tenant_id": principal.tenant_id,
                        "name": body.name.strip(),
                        "classification": body.data_classification,
                        "created_by": principal.actor_id,
                    },
                )
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="knowledge_base.create",
                    object_type="knowledge_base",
                    object_id=kb_id,
                    outcome="created",
                    correlation_id=request_id,
                    version_ids={"data_classification": body.data_classification},
                )
                row = (
                    connection.execute(
                        text(
                            "SELECT kb_id, tenant_id, name, data_classification, "
                            "created_at, created_by FROM knowledge_base WHERE kb_id = :kb_id"
                        ),
                        {"kb_id": kb_id},
                    )
                    .mappings()
                    .one()
                )
        except IntegrityError as exc:
            raise ApiError(409, "conflict", "Knowledge base name already exists") from exc
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Knowledge base store unavailable") from exc
        return _kb_dict(row)

    @app.get("/api/v1/knowledge-bases/{kb_id}")
    def get_knowledge_base(
        kb_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        _require_kb_access(principal, kb_id)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text(
                        "SELECT kb_id, tenant_id, name, data_classification, "
                        "created_at, created_by FROM knowledge_base WHERE kb_id = :kb_id"
                    ),
                    {"kb_id": kb_id},
                )
                .mappings()
                .first()
            )
        if row is None:
            raise ApiError(404, "not_found", "Knowledge base not found")
        return _kb_dict(row)

    @app.get("/api/v1/knowledge-bases/{kb_id}/quota")
    def get_knowledge_base_quota(
        kb_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        _require_kb_access(principal, kb_id)
        service = _service(request)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            counts = (
                connection.execute(
                    text(
                        """
                        SELECT
                          (SELECT count(DISTINCT d.doc_id) FROM document d
                             JOIN document_kb dk ON dk.doc_id = d.doc_id
                             WHERE dk.kb_id = :kb_id AND d.deleted_at IS NULL) AS documents,
                          (SELECT coalesce(sum(dv.size_bytes), 0) FROM document_version dv
                             JOIN document_kb dk ON dk.doc_id = dv.doc_id
                             WHERE dk.kb_id = :kb_id) AS total_bytes
                        """
                    ),
                    {"kb_id": kb_id},
                )
                .mappings()
                .one()
            )
        return {
            "kb_id": kb_id,
            "documents": int(counts["documents"]),
            "total_bytes": int(counts["total_bytes"]),
            "limits": {
                "max_file_bytes": service.quotas.max_file_bytes,
                "max_documents": service.quotas.max_documents,
                "max_total_bytes": service.quotas.max_total_bytes,
            },
        }

    @app.get("/api/v1/knowledge-bases/{kb_id}/documents")
    def list_kb_documents(
        kb_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        page: Annotated[PageRequest, Depends(page_request)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        _require_kb_access(principal, kb_id)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            rows = (
                connection.execute(
                    text(
                        """
                        SELECT d.doc_id, d.title, d.doc_type, d.lifecycle_state,
                               d.current_version_id, d.data_classification, d.created_at
                        FROM document d
                        JOIN document_kb dk ON dk.doc_id = d.doc_id
                        WHERE dk.kb_id = :kb_id AND d.deleted_at IS NULL
                        ORDER BY d.created_at DESC, d.doc_id
                        LIMIT :limit OFFSET :offset
                        """
                    ),
                    {"kb_id": kb_id, "limit": page.limit + 1, "offset": page.offset},
                )
                .mappings()
                .all()
            )
        more = len(rows) > page.limit
        items = [
            {
                "doc_id": str(row["doc_id"]),
                "title": row["title"],
                "doc_type": row["doc_type"],
                "lifecycle_state": row["lifecycle_state"],
                "current_version_id": row["current_version_id"],
                "data_classification": row["data_classification"],
                "created_at": _iso(row["created_at"]),
            }
            for row in rows[: page.limit]
        ]
        return {
            "items": items,
            "next_cursor": encode_cursor(page.offset + page.limit) if more else None,
        }

    @app.post("/api/v1/knowledge-bases/{kb_id}/documents", status_code=202, name="upload_documents")
    async def upload_documents_async(
        kb_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        try:
            require_tenant_capability(principal, "upload_document")
            _require_kb_access(principal, kb_id)
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="document.upload",
                object_type="knowledge_base",
                object_id=kb_id,
                reason=exc.code,
                correlation_id=request_id,
            )
            raise
        content_type = request.headers.get("content-type", "")
        body_bytes = await request.body()
        fields, files = _parse_multipart(content_type, body_bytes)
        title = (_first(fields, "title") or "").strip()
        doc_type = (_first(fields, "doc_type") or "").strip()
        if not title or not doc_type:
            raise ApiError(
                422,
                "missing_field",
                "title and doc_type form fields are required",
                details=[{"field": "title/doc_type", "reason": "required"}],
            )
        if not files:
            raise ApiError(
                422,
                "missing_field",
                "at least one file part is required",
                details=[{"field": "files", "reason": "required"}],
            )
        metadata_raw = _first(fields, "metadata")
        metadata: dict[str, Any] = {}
        if metadata_raw:
            try:
                parsed_metadata = json.loads(metadata_raw)
            except json.JSONDecodeError as exc:
                raise ApiError(
                    422,
                    "validation_error",
                    "metadata must be valid JSON",
                    details=[{"field": "metadata", "reason": "invalid JSON"}],
                ) from exc
            if not isinstance(parsed_metadata, dict):
                raise ApiError(
                    422,
                    "validation_error",
                    "metadata must be a JSON object",
                    details=[{"field": "metadata", "reason": "must be object"}],
                )
            metadata = parsed_metadata
        version_label = _first(fields, "version_label")
        key = normalize_key(idempotency_key)
        payload_hash = request_hash(
            {
                "kb_id": kb_id,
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
                    for file in files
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
                        files=tuple(files),
                    ),
                    correlation_id=request_id,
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
        # Dispatch after the job transaction commits. PostgreSQL remains the
        # source of truth; Celery/Valkey is only the work dispatcher.
        for item in job["items"]:
            try:
                _dispatch(app, str(item["item_id"]), principal.tenant_id, principal.actor_id)
            except Exception:
                pass
        return job

    @app.get("/api/v1/documents/{doc_id}")
    def get_document(
        doc_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            doc = (
                connection.execute(
                    text("SELECT * FROM document WHERE doc_id = :doc_id"),
                    {"doc_id": doc_id},
                )
                .mappings()
                .first()
            )
            if doc is None:
                raise ApiError(404, "not_found", "Document not found")
            kb_ids = (
                connection.execute(
                    text("SELECT kb_id FROM document_kb WHERE doc_id = :doc_id"),
                    {"doc_id": doc_id},
                )
                .scalars()
                .all()
            )
            if not any(str(kb) in principal.authorized_kb_ids for kb in kb_ids):
                raise ApiError(404, "not_found", "Document not found")
            versions = (
                connection.execute(
                    text(
                        """
                        SELECT doc_version_id, version_no, original_filename, content_digest,
                               mime_type, size_bytes, page_count, char_count,
                               extraction_status, parser_name, parser_version,
                               job_id, created_at
                        FROM document_version WHERE doc_id = :doc_id
                        ORDER BY version_no DESC
                        """
                    ),
                    {"doc_id": doc_id},
                )
                .mappings()
                .all()
            )
            lifecycle = (
                connection.execute(
                    text(
                        """
                        SELECT event_id, from_state, to_state, actor_id, reason_code,
                               approval_id, occurred_at
                        FROM document_lifecycle_event WHERE doc_id = :doc_id
                        ORDER BY occurred_at, event_id
                        """
                    ),
                    {"doc_id": doc_id},
                )
                .mappings()
                .all()
            )
        return {
            "doc_id": str(doc["doc_id"]),
            "title": doc["title"],
            "doc_type": doc["doc_type"],
            "data_classification": doc["data_classification"],
            "lifecycle_state": doc["lifecycle_state"],
            "current_version_id": doc["current_version_id"],
            "kb_ids": [str(kb) for kb in kb_ids],
            "created_at": _iso(doc["created_at"]),
            "versions": [
                {
                    "doc_version_id": str(v["doc_version_id"]),
                    "version_no": v["version_no"],
                    "original_filename": v["original_filename"],
                    "content_digest": v["content_digest"],
                    "mime_type": v["mime_type"],
                    "size_bytes": v["size_bytes"],
                    "page_count": v["page_count"],
                    "char_count": v["char_count"],
                    "extraction_status": v["extraction_status"],
                    "parser_name": v["parser_name"],
                    "parser_version": v["parser_version"],
                    "job_id": v["job_id"],
                    "created_at": _iso(v["created_at"]),
                }
                for v in versions
            ],
            "lifecycle_events": [
                {
                    "event_id": event["event_id"],
                    "from_state": event["from_state"],
                    "to_state": event["to_state"],
                    "actor_id": event["actor_id"],
                    "reason_code": event["reason_code"],
                    "approval_id": event["approval_id"],
                    "occurred_at": _iso(event["occurred_at"]),
                }
                for event in lifecycle
            ],
        }

    @app.get("/api/v1/documents/{doc_id}/chunks")
    def list_document_chunks(
        doc_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        version_id: str | None = Query(default=None),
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
            if not any(str(kb) in principal.authorized_kb_ids for kb in kb_ids):
                raise ApiError(404, "not_found", "Document not found")
            current_version = (
                version_id
                or connection.execute(
                    text("SELECT current_version_id FROM document WHERE doc_id = :doc_id"),
                    {"doc_id": doc_id},
                ).scalar_one_or_none()
            )
            if current_version is None:
                raise ApiError(404, "not_found", "Document version not found")
            chunks = (
                connection.execute(
                    text(
                        """
                        SELECT chunk_id, chunk_index, content_hash, char_start, char_end,
                               heading_path, token_count
                        FROM chunk WHERE doc_version_id = :doc_version_id
                        ORDER BY chunk_index
                        """
                    ),
                    {"doc_version_id": current_version},
                )
                .mappings()
                .all()
            )
        return {
            "doc_id": doc_id,
            "doc_version_id": current_version,
            "items": [
                {
                    "chunk_id": str(chunk["chunk_id"]),
                    "chunk_index": chunk["chunk_index"],
                    "content_hash": chunk["content_hash"],
                    "char_start": chunk["char_start"],
                    "char_end": chunk["char_end"],
                    "heading_path": chunk["heading_path"],
                    "token_count": chunk["token_count"],
                }
                for chunk in chunks
            ],
        }

    @app.post("/api/v1/documents/{doc_id}/reindex", status_code=202)
    def reindex_document(
        doc_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        try:
            require_tenant_capability(principal, "manage_document")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="document.reindex",
                object_type="document",
                object_id=doc_id,
                reason=exc.code,
                correlation_id=request_id,
            )
            raise
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            kb_ids = (
                connection.execute(
                    text("SELECT kb_id FROM document_kb WHERE doc_id = :doc_id"),
                    {"doc_id": doc_id},
                )
                .scalars()
                .all()
            )
        if not any(str(kb) in principal.authorized_kb_ids for kb in kb_ids):
            raise ApiError(404, "not_found", "Document not found")
        try:
            return _service(request).reindex_document(
                doc_id, principal.tenant_id, principal.actor_id
            )
        except IngestionError as exc:
            raise _map_ingestion_error(exc) from exc
        except SQLAlchemyError as exc:
            raise ApiError(503, "dependency_degraded", "Ingestion store unavailable") from exc

    @app.get("/api/v1/jobs")
    def list_jobs(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        page: Annotated[PageRequest, Depends(page_request)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        kb_ids = list(principal.authorized_kb_ids)
        if not kb_ids:
            return {"items": [], "next_cursor": None}
        query = text(
            """
            SELECT j.job_id, j.job_type, j.kb_id, j.workflow_id, j.triggered_by,
                   j.created_at, j.completed_at, w.state AS workflow_state,
                   w.current_step, w.resume_count
            FROM job_run j
            JOIN workflow_run w ON w.workflow_id = j.workflow_id
            WHERE j.kb_id IN :kb_ids
            ORDER BY j.created_at DESC, j.job_id
            LIMIT :limit OFFSET :offset
            """
        ).bindparams(bindparam("kb_ids", expanding=True))
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            rows = (
                connection.execute(
                    query,
                    {"kb_ids": kb_ids, "limit": page.limit + 1, "offset": page.offset},
                )
                .mappings()
                .all()
            )
        more = len(rows) > page.limit
        return {
            "items": [
                {
                    "job_id": str(row["job_id"]),
                    "job_type": row["job_type"],
                    "kb_id": row["kb_id"],
                    "workflow_id": row["workflow_id"],
                    "triggered_by": row["triggered_by"],
                    "created_at": _iso(row["created_at"]),
                    "completed_at": _iso(row["completed_at"]),
                    "workflow_state": row["workflow_state"],
                    "current_step": row["current_step"],
                    "resume_count": row["resume_count"],
                }
                for row in rows[: page.limit]
            ],
            "next_cursor": encode_cursor(page.offset + page.limit) if more else None,
        }

    @app.get("/api/v1/jobs/{job_id}")
    def get_job(
        job_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            job = (
                connection.execute(
                    text(
                        """
                        SELECT j.*, w.state AS workflow_state, w.current_step,
                               w.resume_count, w.started_at AS workflow_started_at,
                               w.ended_at AS workflow_ended_at, w.error_code AS workflow_error_code
                        FROM job_run j JOIN workflow_run w ON w.workflow_id = j.workflow_id
                        WHERE j.job_id = :job_id
                        """
                    ),
                    {"job_id": job_id},
                )
                .mappings()
                .first()
            )
            if job is None:
                raise ApiError(404, "not_found", "Job not found")
            if str(job["kb_id"]) not in principal.authorized_kb_ids:
                raise ApiError(404, "not_found", "Job not found")
            items = (
                connection.execute(
                    text(
                        """
                        SELECT i.item_id, i.item_type, i.doc_id, i.doc_version_id,
                               i.current_stage, i.state, i.attempt_count,
                               i.error_code, i.error_detail, i.created_at,
                               i.completed_at,
                               (SELECT count(*) FROM job_stage s
                                WHERE s.item_id = i.item_id) AS stage_count
                        FROM job_item i WHERE i.job_id = :job_id
                        ORDER BY i.created_at, i.item_id
                        """
                    ),
                    {"job_id": job_id},
                )
                .mappings()
                .all()
            )
        return {
            "job_id": str(job["job_id"]),
            "job_type": job["job_type"],
            "kb_id": job["kb_id"],
            "workflow_id": job["workflow_id"],
            "triggered_by": job["triggered_by"],
            "created_at": _iso(job["created_at"]),
            "completed_at": _iso(job["completed_at"]),
            "workflow": {
                "state": job["workflow_state"],
                "current_step": job["current_step"],
                "resume_count": job["resume_count"],
                "started_at": _iso(job["workflow_started_at"]),
                "ended_at": _iso(job["workflow_ended_at"]),
                "error_code": job["workflow_error_code"],
            },
            "items": [
                {
                    "item_id": str(item["item_id"]),
                    "item_type": item["item_type"],
                    "doc_id": item["doc_id"],
                    "doc_version_id": item["doc_version_id"],
                    "current_stage": item["current_stage"],
                    "state": item["state"],
                    "attempt_count": item["attempt_count"],
                    "error_code": item["error_code"],
                    "error_detail": item["error_detail"],
                    "stage_count": int(item["stage_count"]),
                    "created_at": _iso(item["created_at"]),
                    "completed_at": _iso(item["completed_at"]),
                }
                for item in items
            ],
        }

    @app.get("/api/v1/jobs/{job_id}/stages")
    def get_job_stages(
        job_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            job_kb = connection.execute(
                text("SELECT kb_id FROM job_run WHERE job_id = :job_id"),
                {"job_id": job_id},
            ).scalar_one_or_none()
            if job_kb is None or str(job_kb) not in principal.authorized_kb_ids:
                raise ApiError(404, "not_found", "Job not found")
            rows = (
                connection.execute(
                    text(
                        """
                        SELECT s.stage_id, s.item_id, s.stage, s.status, s.attempt,
                               s.idempotency_key, s.inputs_ref, s.output_ref,
                               s.checkpoint_ref, s.error_code, s.error_detail,
                               s.started_at, s.completed_at, s.supersedes_stage_id
                        FROM job_stage s
                        WHERE s.job_id = :job_id
                        ORDER BY s.item_id, s.attempt, s.stage
                        """
                    ),
                    {"job_id": job_id},
                )
                .mappings()
                .all()
            )
        return {
            "job_id": job_id,
            "items": [
                {
                    "stage_id": str(row["stage_id"]),
                    "item_id": row["item_id"],
                    "stage": row["stage"],
                    "status": row["status"],
                    "attempt": row["attempt"],
                    "idempotency_key": row["idempotency_key"],
                    "output_ref": row["output_ref"],
                    "checkpoint_ref": row["checkpoint_ref"],
                    "error_code": row["error_code"],
                    "error_detail": row["error_detail"],
                    "started_at": _iso(row["started_at"]),
                    "completed_at": _iso(row["completed_at"]),
                    "supersedes_stage_id": row["supersedes_stage_id"],
                }
                for row in rows
            ],
        }

    @app.post("/api/v1/jobs/{job_id}/resume", status_code=202)
    def resume_job(
        job_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        request_id = getattr(request.state, "request_id", None)
        try:
            require_tenant_capability(principal, "manage_document")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="ingestion.job.resume",
                object_type="job_run",
                object_id=job_id,
                reason=exc.code,
                correlation_id=request_id,
            )
            raise
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            job_kb = connection.execute(
                text("SELECT kb_id FROM job_run WHERE job_id = :job_id"),
                {"job_id": job_id},
            ).scalar_one_or_none()
            if job_kb is None or str(job_kb) not in principal.authorized_kb_ids:
                raise ApiError(404, "not_found", "Job not found")
            failed_items = (
                connection.execute(
                    text(
                        "SELECT item_id FROM job_item WHERE job_id = :job_id AND state = 'failed' "
                        "ORDER BY item_id"
                    ),
                    {"job_id": job_id},
                )
                .scalars()
                .all()
            )
        service = _service(request)
        results = [
            service.resume_item(str(item_id), principal.tenant_id, actor_id=principal.actor_id)
            for item_id in failed_items
        ]
        return {"job_id": job_id, "items": results}

    @app.post("/api/v1/jobs/{job_id}/reconcile", status_code=200)
    def reconcile_job(
        job_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        try:
            require_tenant_capability(principal, "manage_document")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="ingestion.job.reconcile",
                object_type="job_run",
                object_id=job_id,
                reason=exc.code,
                correlation_id=getattr(request.state, "request_id", None),
            )
            raise
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            job_kb = connection.execute(
                text("SELECT kb_id FROM job_run WHERE job_id = :job_id"),
                {"job_id": job_id},
            ).scalar_one_or_none()
            if job_kb is None or str(job_kb) not in principal.authorized_kb_ids:
                raise ApiError(404, "not_found", "Job not found")
        try:
            return _service(request).reconcile_job(
                job_id,
                principal.tenant_id,
                trigger="manual",
                actor_id=principal.actor_id,
            )
        except IngestionError as exc:
            raise _map_ingestion_error(exc) from exc

    @app.get("/api/v1/quarantine")
    def list_quarantine(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        page: Annotated[PageRequest, Depends(page_request)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        try:
            require_tenant_capability(principal, "manage_quarantine")
        except ApiError as exc:
            append_denied_audit(
                app.state.engine,
                principal,
                action="quarantine.list",
                object_type="quarantine_record",
                object_id="list",
                reason=exc.code,
                correlation_id=getattr(request.state, "request_id", None),
            )
            raise
        kb_ids = list(principal.authorized_kb_ids)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            rows = (
                connection.execute(
                    text(
                        """
                        SELECT q.quarantine_id, q.doc_id, q.doc_version_id, q.item_id,
                               q.reason_code, q.detail, q.state, q.created_at,
                               j.kb_id
                        FROM quarantine_record q
                        LEFT JOIN job_item i ON i.item_id = q.item_id
                        LEFT JOIN job_run j ON j.job_id = i.job_id
                        ORDER BY q.created_at DESC, q.quarantine_id
                        LIMIT :limit OFFSET :offset
                        """
                    ),
                    {"limit": page.limit + 1, "offset": page.offset},
                )
                .mappings()
                .all()
            )
        filtered = [row for row in rows if row["kb_id"] is None or str(row["kb_id"]) in kb_ids]
        more = len(filtered) > page.limit
        return {
            "items": [
                {
                    "quarantine_id": str(row["quarantine_id"]),
                    "doc_id": row["doc_id"],
                    "doc_version_id": row["doc_version_id"],
                    "item_id": row["item_id"],
                    "kb_id": row["kb_id"],
                    "reason_code": row["reason_code"],
                    "detail": row["detail"],
                    "state": row["state"],
                    "created_at": _iso(row["created_at"]),
                }
                for row in filtered[: page.limit]
            ],
            "next_cursor": encode_cursor(page.offset + page.limit) if more else None,
        }


def _dispatch(app: FastAPI, item_id: str, tenant_id: str, actor_id: str) -> None:
    dispatcher = getattr(app.state, "ingestion_dispatcher", None)
    if dispatcher is not None:
        dispatcher(item_id, tenant_id, actor_id)
        return
    settings = app.state.settings
    if settings.ingestion_eager:
        _resolve_service(app).process_item(item_id, tenant_id, actor_id=actor_id)
        return
    from backend.services.celery_tasks import process_item_task

    process_item_task.delay(item_id, tenant_id, actor_id)
