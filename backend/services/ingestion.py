"""Step 4 local ingestion pipeline and services.

Implements upload job creation, validation/extraction/chunking/embedding/index
construction/index validation-activation stages with PostgreSQL checkpoints,
idempotent stage records, deterministic test embeddings, quarantine/DLQ,
recovery reconciliation, document lifecycle events and local object storage.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, Engine, text

from backend.api.context import scoped_connection
from backend.services.embedding import EMBEDDING_DIMENSIONS, deterministic_embedding, vector_literal
from backend.services.object_store import LocalFilesystemObjectStore, ObjectStore, sha256_hex
from backend.services.parsers import ParserError, resolve_parser
from backend.services.tokenization import count_tokens

STAGES = (
    "validation",
    "extraction",
    "chunking",
    "embedding",
    "index_construction",
    "index_validation_activation",
)
TERMINAL_ITEM_STATES = ("indexed", "quarantined", "failed", "duplicate")


class IngestionError(RuntimeError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


class QuotaExceeded(IngestionError):
    pass


@dataclass(frozen=True)
class PipelineConfig:
    chunk_size_chars: int = 400
    chunk_overlap_chars: int = 40
    embedding_dimensions: int = 16
    embedding_model_name: str = "deterministic-test-embedding-model"
    embedding_model_version: str = "test-v1"
    tokenizer_encoding: str | None = None

    def __post_init__(self) -> None:
        if self.chunk_size_chars <= 0:
            raise ValueError("chunk_size_chars must be positive")
        if self.chunk_overlap_chars < 0 or self.chunk_overlap_chars >= self.chunk_size_chars:
            raise ValueError("chunk_overlap_chars must be in [0, chunk_size_chars)")
        if self.embedding_dimensions <= 0:
            raise ValueError("embedding_dimensions must be positive")


@dataclass(frozen=True)
class QuotaLimits:
    max_file_bytes: int | None = None
    max_documents: int | None = None
    max_total_bytes: int | None = None


@dataclass(frozen=True)
class UploadFileInput:
    filename: str
    content_type: str | None
    data: bytes


@dataclass(frozen=True)
class UploadRequest:
    title: str
    doc_type: str
    metadata: dict[str, Any] = field(default_factory=dict)
    version_label: str | None = None
    files: tuple[UploadFileInput, ...] = ()


@dataclass(frozen=True)
class SourcePageInput:
    filename: str
    content_type: str | None
    data: bytes
    title: str
    doc_type: str
    source_id: str
    source_version_id: str
    snapshot_id: str
    snapshot_page_id: str
    source_page_id: str
    canonical_url: str
    page_checksum: str
    fetched_at: datetime
    licence_spdx: str
    licence_reference: str
    source_version_label: str


@dataclass(frozen=True)
class ChunkDraft:
    chunk_index: int
    char_start: int
    char_end: int
    text: str
    heading_path: str | None


@dataclass
class StageOutcome:
    output: dict[str, Any]
    quarantine: tuple[str, str] | None = None
    duplicate: bool = False


def _now() -> datetime:
    return datetime.now(UTC)


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str)


def _heading_before(text: str, position: int) -> str | None:
    headings: list[str] = []
    for line in text[:position].splitlines():
        match = re.match(r"^\s{0,3}#{1,6}\s+(.+)$", line)
        if match:
            headings.append(match.group(1).strip())
    return " > ".join(headings) if headings else None


def chunk_text(text: str, *, chunk_size_chars: int, chunk_overlap_chars: int) -> list[ChunkDraft]:
    """Split text into deterministic offset-preserving chunks."""

    drafts: list[ChunkDraft] = []
    if not text.strip():
        return drafts
    length = len(text)
    start = 0
    index = 0
    while start < length:
        end = min(length, start + chunk_size_chars)
        if end < length:
            window = text[start:end]
            break_pos = -1
            for separator in ("\n\n", "\n", ". ", " "):
                pos = window.rfind(separator)
                if pos > 0:
                    break_pos = pos + len(separator)
                    break
            if break_pos >= chunk_size_chars // 2:
                end = start + break_pos
        piece = text[start:end]
        if piece.strip():
            drafts.append(
                ChunkDraft(
                    chunk_index=index,
                    char_start=start,
                    char_end=end,
                    text=piece,
                    heading_path=_heading_before(text, end if start == 0 else start),
                )
            )
            index += 1
        if end >= length:
            break
        next_start = max(start + 1, end - chunk_overlap_chars)
        start = next_start
    return drafts


class IngestionService:
    def __init__(
        self,
        engine: Engine,
        object_store: ObjectStore,
        *,
        config: PipelineConfig | None = None,
        quotas: QuotaLimits | None = None,
        max_attempts: int = 3,
        telemetry_sink: Any = None,
    ) -> None:
        self.engine = engine
        self.object_store = object_store
        self.config = config or PipelineConfig()
        self.telemetry_sink = telemetry_sink
        if self.config.embedding_dimensions != EMBEDDING_DIMENSIONS:
            raise ValueError(
                f"local retrieval schema expects {EMBEDDING_DIMENSIONS}-dimension test embeddings"
            )
        self.quotas = quotas or QuotaLimits()
        self.max_attempts = max_attempts

    def _scope(self, tenant_id: str) -> AbstractContextManager[Connection]:
        return scoped_connection(self.engine, tenant_id, "rag_app")

    @staticmethod
    def _new_id(prefix: str) -> str:
        return f"{prefix}_{uuid.uuid4().hex}"

    def _store_object(
        self,
        connection: Connection,
        tenant_id: str,
        data: bytes,
        *,
        content_type: str | None,
        actor_id: str,
        suffix: str,
    ) -> tuple[str, str]:
        key = f"tenant/{tenant_id}/{suffix}"
        digest = sha256_hex(data)
        self.object_store.put_bytes(key, data)
        connection.execute(
            text(
                """
                INSERT INTO stored_object (
                    object_key, scope, tenant_id, digest_alg, digest, size_bytes,
                    content_type, encryption_policy, encryption_key_id,
                    encryption_key_version, created_by
                ) VALUES (
                    :object_key, 'tenant', :tenant_id, 'sha256', :digest, :size_bytes,
                    :content_type, 'local_dev_only', 'local-dev', 'v1', :created_by
                )
                """
            ),
            {
                "object_key": key,
                "tenant_id": tenant_id,
                "digest": digest,
                "size_bytes": len(data),
                "content_type": content_type,
                "created_by": actor_id,
            },
        )
        return key, digest

    def _lifecycle(
        self,
        connection: Connection,
        *,
        doc_id: str,
        from_state: str | None,
        to_state: str,
        actor_id: str | None,
        reason_code: str | None = None,
        approval_id: str | None = None,
    ) -> None:
        connection.execute(
            text(
                """
                INSERT INTO document_lifecycle_event (
                    event_id, doc_id, from_state, to_state, actor_id,
                    reason_code, approval_id, occurred_at
                ) VALUES (
                    :event_id, :doc_id, :from_state, :to_state, :actor_id,
                    :reason_code, :approval_id, clock_timestamp()
                )
                """
            ),
            {
                "event_id": self._new_id("dle"),
                "doc_id": doc_id,
                "from_state": from_state,
                "to_state": to_state,
                "actor_id": actor_id,
                "reason_code": reason_code,
                "approval_id": approval_id,
            },
        )

    def _audit(
        self,
        connection: Connection,
        *,
        tenant_id: str,
        actor_id: str | None,
        action: str,
        object_type: str,
        object_id: str,
        outcome: str,
        version_ids: dict[str, Any] | None = None,
        correlation_id: str | None = None,
    ) -> None:
        from backend.db.audit import append_audit_event

        append_audit_event(
            connection,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action=action,
            object_type=object_type,
            object_id=object_id,
            outcome=outcome,
            version_ids=version_ids or {},
            correlation_id=correlation_id,
        )

    def create_upload_job(
        self,
        connection: Connection,
        *,
        tenant_id: str,
        kb_id: str,
        actor_id: str,
        upload: UploadRequest,
        correlation_id: str | None = None,
        version_doc_id: str | None = None,
    ) -> dict[str, Any]:
        kb = (
            connection.execute(
                text(
                    "SELECT kb_id, data_classification, name FROM knowledge_base "
                    "WHERE kb_id = :kb_id AND tenant_id = :tenant_id"
                ),
                {"kb_id": kb_id, "tenant_id": tenant_id},
            )
            .mappings()
            .first()
        )
        if kb is None:
            raise IngestionError("unknown_kb", "knowledge base was not found in tenant")
        if not upload.files:
            raise IngestionError("missing_field", "at least one file is required")
        if version_doc_id is not None and len(upload.files) != 1:
            raise IngestionError(
                "validation_error", "document version replacement accepts exactly one file"
            )
        if not upload.title.strip() or not upload.doc_type.strip():
            raise IngestionError("missing_metadata", "title and doc_type are required")
        if not isinstance(upload.metadata, dict):
            raise IngestionError("validation_error", "metadata must be an object")

        if self.quotas.max_file_bytes is not None:
            for file in upload.files:
                if len(file.data) > self.quotas.max_file_bytes:
                    raise QuotaExceeded("quota_exceeded", "file exceeds configured size limit")
        if self.quotas.max_documents is not None:
            existing_docs = connection.execute(
                text(
                    "SELECT count(DISTINCT d.doc_id) FROM document d "
                    "JOIN document_kb dk ON dk.doc_id = d.doc_id "
                    "WHERE dk.kb_id = :kb_id AND d.tenant_id = :tenant_id "
                    "AND d.deleted_at IS NULL"
                ),
                {"kb_id": kb_id, "tenant_id": tenant_id},
            ).scalar_one()
            if int(existing_docs) + len(upload.files) > self.quotas.max_documents:
                raise QuotaExceeded("quota_exceeded", "KB document count limit exceeded")
        if self.quotas.max_total_bytes is not None:
            existing_bytes = connection.execute(
                text(
                    "SELECT coalesce(sum(dv.size_bytes), 0) FROM document_version dv "
                    "JOIN document_kb dk ON dk.doc_id = dv.doc_id "
                    "WHERE dk.kb_id = :kb_id AND dv.tenant_id = :tenant_id"
                ),
                {"kb_id": kb_id, "tenant_id": tenant_id},
            ).scalar_one()
            incoming = sum(len(file.data) for file in upload.files)
            if int(existing_bytes) + incoming > self.quotas.max_total_bytes:
                raise QuotaExceeded("quota_exceeded", "KB storage limit exceeded")

        if version_doc_id is not None:
            linked = (
                connection.execute(
                    text(
                        """
                    SELECT d.doc_id, d.deleted_at
                    FROM document d
                    JOIN document_kb dk ON dk.doc_id = d.doc_id
                    WHERE d.doc_id = :doc_id AND d.tenant_id = :tenant_id
                      AND dk.kb_id = :kb_id
                    """
                    ),
                    {"doc_id": version_doc_id, "tenant_id": tenant_id, "kb_id": kb_id},
                )
                .mappings()
                .first()
            )
            if linked is None:
                raise IngestionError("not_found", "document was not found in this knowledge base")
            if linked["deleted_at"] is not None:
                raise IngestionError("validation_error", "deleted documents cannot be versioned")

        job_id = self._new_id("job")
        workflow_id = self._new_id("wf")
        connection.execute(
            text(
                """
                INSERT INTO workflow_run (
                    workflow_id, tenant_id, workflow_type, subject_type,
                    subject_id, state, current_step
                ) VALUES (
                    :workflow_id, :tenant_id, 'ingestion', 'job_run',
                    :job_id, 'queued', 'queued'
                )
                """
            ),
            {"workflow_id": workflow_id, "tenant_id": tenant_id, "job_id": job_id},
        )
        connection.execute(
            text(
                """
                INSERT INTO job_run (
                    job_id, tenant_id, job_type, kb_id, workflow_id, triggered_by
                ) VALUES (
                    :job_id, :tenant_id, 'upload_ingestion', :kb_id, :workflow_id, :actor_id
                )
                """
            ),
            {
                "job_id": job_id,
                "tenant_id": tenant_id,
                "kb_id": kb_id,
                "workflow_id": workflow_id,
                "actor_id": actor_id,
            },
        )
        items: list[dict[str, Any]] = []
        for file in upload.files:
            item_id = self._new_id("item")
            object_key = f"uploads/{tenant_id}/{job_id}/{item_id}/original"
            self.object_store.put_bytes(object_key, file.data)
            digest = sha256_hex(file.data)
            inputs_ref = {
                "filename": file.filename,
                "content_type": file.content_type,
                "title": upload.title,
                "doc_type": upload.doc_type,
                "metadata": upload.metadata,
                "version_label": upload.version_label,
                "object_key": object_key,
                "size_bytes": len(file.data),
                "content_digest": digest,
            }
            if version_doc_id is not None:
                inputs_ref["version_doc_id"] = version_doc_id
            connection.execute(
                text(
                    """
                    INSERT INTO job_item (
                        item_id, job_id, item_type, current_stage, state
                    ) VALUES (
                        :item_id, :job_id, 'document', 'validation', 'received'
                    )
                    """
                ),
                {"item_id": item_id, "job_id": job_id},
            )
            connection.execute(
                text(
                    """
                    INSERT INTO job_stage (
                        stage_id, item_id, job_id, stage, status, attempt,
                        idempotency_key, inputs_ref
                    ) VALUES (
                        :stage_id, :item_id, :job_id, 'validation', 'pending', 1,
                        :idempotency_key, CAST(:inputs_ref AS jsonb)
                    )
                    """
                ),
                {
                    "stage_id": self._new_id("stage"),
                    "item_id": item_id,
                    "job_id": job_id,
                    "idempotency_key": f"stage:{item_id}:validation:1",
                    "inputs_ref": _json(inputs_ref),
                },
            )
            items.append({"item_id": item_id, "filename": file.filename, "state": "received"})
        self._audit(
            connection,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="ingestion.upload.created",
            object_type="job_run",
            object_id=job_id,
            outcome="queued",
            version_ids={"workflow_id": workflow_id, "item_count": len(items)},
            correlation_id=correlation_id,
        )
        return {"job_id": job_id, "workflow_id": workflow_id, "kb_id": kb_id, "items": items}

    def create_source_job(
        self,
        connection: Connection,
        *,
        tenant_id: str,
        kb_id: str,
        actor_id: str,
        source_id: str,
        source_version_id: str,
        snapshot_id: str,
        pages: list[SourcePageInput],
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        if not pages:
            raise IngestionError("missing_field", "source sync has no pages")
        kb = (
            connection.execute(
                text(
                    "SELECT kb_id FROM knowledge_base WHERE kb_id = :kb_id "
                    "AND tenant_id = :tenant_id"
                ),
                {"kb_id": kb_id, "tenant_id": tenant_id},
            )
            .scalars()
            .first()
        )
        if kb is None:
            raise IngestionError("unknown_kb", "knowledge base was not found in tenant")
        job_id = self._new_id("job")
        workflow_id = self._new_id("wf")
        connection.execute(
            text(
                """
                INSERT INTO workflow_run (
                    workflow_id, tenant_id, workflow_type, subject_type,
                    subject_id, state, current_step
                ) VALUES (
                    :workflow_id, :tenant_id, 'source_sync', 'job_run',
                    :job_id, 'queued', 'queued'
                )
                """
            ),
            {"workflow_id": workflow_id, "tenant_id": tenant_id, "job_id": job_id},
        )
        connection.execute(
            text(
                """
                INSERT INTO job_run (
                    job_id, tenant_id, job_type, kb_id, source_id, snapshot_id,
                    workflow_id, triggered_by
                ) VALUES (
                    :job_id, :tenant_id, 'preload_sync', :kb_id, :source_id,
                    :snapshot_id, :workflow_id, :actor_id
                )
                """
            ),
            {
                "job_id": job_id,
                "tenant_id": tenant_id,
                "kb_id": kb_id,
                "source_id": source_id,
                "snapshot_id": snapshot_id,
                "workflow_id": workflow_id,
                "actor_id": actor_id,
            },
        )
        items: list[dict[str, Any]] = []
        for page in pages:
            item_id = self._new_id("item")
            object_key = f"uploads/{tenant_id}/{job_id}/{item_id}/original"
            self.object_store.put_bytes(object_key, page.data)
            digest = sha256_hex(page.data)
            inputs_ref: dict[str, Any] = {
                "filename": page.filename,
                "content_type": page.content_type,
                "title": page.title,
                "doc_type": page.doc_type,
                "metadata": {},
                "object_key": object_key,
                "size_bytes": len(page.data),
                "content_digest": digest,
                "source_id": page.source_id,
                "source_version_id": page.source_version_id,
                "snapshot_id": page.snapshot_id,
                "snapshot_page_id": page.snapshot_page_id,
                "source_page_id": page.source_page_id,
                "canonical_url": page.canonical_url,
                "page_checksum": page.page_checksum,
                "fetched_at": page.fetched_at.isoformat(),
                "licence_spdx": page.licence_spdx,
                "licence_reference": page.licence_reference,
                "source_version_label": page.source_version_label,
            }
            connection.execute(
                text(
                    """
                    INSERT INTO job_item (
                        item_id, job_id, item_type, snapshot_page_id,
                        current_stage, state
                    ) VALUES (
                        :item_id, :job_id, 'snapshot_page', :snapshot_page_id,
                        'validation', 'received'
                    )
                    """
                ),
                {
                    "item_id": item_id,
                    "job_id": job_id,
                    "snapshot_page_id": page.snapshot_page_id,
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO job_stage (
                        stage_id, item_id, job_id, stage, status, attempt,
                        idempotency_key, inputs_ref
                    ) VALUES (
                        :stage_id, :item_id, :job_id, 'validation', 'pending', 1,
                        :idempotency_key, CAST(:inputs_ref AS jsonb)
                    )
                    """
                ),
                {
                    "stage_id": self._new_id("stage"),
                    "item_id": item_id,
                    "job_id": job_id,
                    "idempotency_key": f"stage:{item_id}:validation:1",
                    "inputs_ref": _json(inputs_ref),
                },
            )
            items.append({"item_id": item_id, "filename": page.filename, "state": "received"})
        self._audit(
            connection,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="source.sync.job_created",
            object_type="job_run",
            object_id=job_id,
            outcome="queued",
            version_ids={
                "workflow_id": workflow_id,
                "source_id": source_id,
                "source_version_id": source_version_id,
                "snapshot_id": snapshot_id,
                "item_count": len(items),
            },
            correlation_id=correlation_id,
        )
        return {
            "job_id": job_id,
            "workflow_id": workflow_id,
            "kb_id": kb_id,
            "source_id": source_id,
            "snapshot_id": snapshot_id,
            "items": items,
        }

    def _latest_stage(
        self, connection: Connection, item_id: str, stage: str
    ) -> dict[str, Any] | None:
        row = (
            connection.execute(
                text(
                    """
                    SELECT * FROM job_stage
                    WHERE item_id = :item_id AND stage = :stage
                    ORDER BY attempt DESC LIMIT 1
                    """
                ),
                {"item_id": item_id, "stage": stage},
            )
            .mappings()
            .first()
        )
        return dict(row) if row else None

    def _begin_stage(
        self, connection: Connection, item_id: str, job_id: str, stage: str
    ) -> dict[str, Any]:
        pending = (
            connection.execute(
                text(
                    """
                    SELECT * FROM job_stage
                    WHERE item_id = :item_id AND stage = :stage AND status = 'pending'
                    ORDER BY attempt DESC LIMIT 1
                    """
                ),
                {"item_id": item_id, "stage": stage},
            )
            .mappings()
            .first()
        )
        if pending is not None:
            connection.execute(
                text(
                    "UPDATE job_stage SET status = 'running', started_at = now(), "
                    "error_code = NULL, error_detail = NULL WHERE stage_id = :stage_id"
                ),
                {"stage_id": pending["stage_id"]},
            )
            return dict(pending)
        max_attempt = connection.execute(
            text(
                "SELECT coalesce(max(attempt), 0) FROM job_stage "
                "WHERE item_id = :item_id AND stage = :stage"
            ),
            {"item_id": item_id, "stage": stage},
        ).scalar_one()
        previous_failed = (
            connection.execute(
                text(
                    """
                    SELECT stage_id FROM job_stage
                    WHERE item_id = :item_id AND stage = :stage AND status = 'failed'
                    ORDER BY attempt DESC LIMIT 1
                    """
                ),
                {"item_id": item_id, "stage": stage},
            )
            .scalars()
            .first()
        )
        attempt = int(max_attempt) + 1
        stage_id = self._new_id("stage")
        connection.execute(
            text(
                """
                INSERT INTO job_stage (
                    stage_id, item_id, job_id, stage, status, attempt,
                    idempotency_key, inputs_ref, started_at, supersedes_stage_id
                ) VALUES (
                    :stage_id, :item_id, :job_id, :stage, 'running', :attempt,
                    :idempotency_key, '{}'::jsonb, now(), :supersedes
                )
                """
            ),
            {
                "stage_id": stage_id,
                "item_id": item_id,
                "job_id": job_id,
                "stage": stage,
                "attempt": attempt,
                "idempotency_key": f"stage:{item_id}:{stage}:{attempt}",
                "supersedes": previous_failed,
            },
        )
        return {
            "stage_id": stage_id,
            "item_id": item_id,
            "job_id": job_id,
            "stage": stage,
            "attempt": attempt,
            "inputs_ref": {},
        }

    def _finish_stage_success(
        self, connection: Connection, stage_id: str, output: dict[str, Any]
    ) -> None:
        connection.execute(
            text(
                """
                UPDATE job_stage
                SET status = 'succeeded', output_ref = CAST(:output AS jsonb),
                    completed_at = now(), checkpoint_ref = :stage_id,
                    error_code = NULL, error_detail = NULL
                WHERE stage_id = :stage_id
                """
            ),
            {"stage_id": stage_id, "output": _json(output)},
        )

    def _mark_stage_failed(
        self, connection: Connection, stage_id: str, code: str, detail: str
    ) -> None:
        connection.execute(
            text(
                """
                UPDATE job_stage
                SET status = 'failed', error_code = :code, error_detail = :detail,
                    completed_at = now()
                WHERE stage_id = :stage_id
                """
            ),
            {"stage_id": stage_id, "code": code, "detail": detail},
        )

    def _ensure_pipeline_configs(
        self, connection: Connection, tenant_id: str, actor_id: str
    ) -> dict[str, str]:
        chunking_id = f"cfg_chunk_{tenant_id}"
        embedding_id = f"cfg_embed_{tenant_id}"
        artifact_id = f"art_embed_{tenant_id}"
        chunk_digest = hashlib.sha256(
            _json(
                {
                    "chunk_size_chars": self.config.chunk_size_chars,
                    "chunk_overlap_chars": self.config.chunk_overlap_chars,
                }
            ).encode()
        ).hexdigest()
        connection.execute(
            text(
                """
                INSERT INTO config_version (
                    config_version_id, tenant_id, config_type, version_no,
                    parameters, digest, created_by
                ) VALUES (
                    :id, :tenant_id, 'chunking', 1, CAST(:parameters AS jsonb),
                    :digest, :created_by
                )
                ON CONFLICT (tenant_id, config_type, version_no) DO NOTHING
                """
            ),
            {
                "id": chunking_id,
                "tenant_id": tenant_id,
                "parameters": _json(
                    {
                        "chunk_size_chars": self.config.chunk_size_chars,
                        "chunk_overlap_chars": self.config.chunk_overlap_chars,
                    }
                ),
                "digest": chunk_digest,
                "created_by": actor_id,
            },
        )
        chunking_row = (
            connection.execute(
                text(
                    "SELECT config_version_id FROM config_version WHERE tenant_id = :tenant_id "
                    "AND config_type = 'chunking' AND version_no = 1"
                ),
                {"tenant_id": tenant_id},
            )
            .scalars()
            .one()
        )
        embed_params = {
            "embedding_model": self.config.embedding_model_name,
            "embedding_model_version": self.config.embedding_model_version,
            "dimensions": self.config.embedding_dimensions,
        }
        embed_digest = hashlib.sha256(_json(embed_params).encode()).hexdigest()
        connection.execute(
            text(
                """
                INSERT INTO config_version (
                    config_version_id, tenant_id, config_type, version_no,
                    parameters, digest, created_by
                ) VALUES (
                    :id, :tenant_id, 'embedding', 1, CAST(:parameters AS jsonb),
                    :digest, :created_by
                )
                ON CONFLICT (tenant_id, config_type, version_no) DO NOTHING
                """
            ),
            {
                "id": embedding_id,
                "tenant_id": tenant_id,
                "parameters": _json(embed_params),
                "digest": embed_digest,
                "created_by": actor_id,
            },
        )
        embedding_row = (
            connection.execute(
                text(
                    "SELECT config_version_id FROM config_version WHERE tenant_id = :tenant_id "
                    "AND config_type = 'embedding' AND version_no = 1"
                ),
                {"tenant_id": tenant_id},
            )
            .scalars()
            .one()
        )
        connection.execute(
            text(
                """
                INSERT INTO artifact (
                    artifact_id, tenant_id, artifact_type, name, version_label,
                    digest, created_by, attributes
                ) VALUES (
                    :id, :tenant_id, 'embedding_model', :name, :version_label,
                    :digest, :created_by, CAST(:attributes AS jsonb)
                )
                ON CONFLICT (tenant_id, artifact_type, name, version_label, digest) DO NOTHING
                """
            ),
            {
                "id": artifact_id,
                "tenant_id": tenant_id,
                "name": self.config.embedding_model_name,
                "version_label": self.config.embedding_model_version,
                "digest": embed_digest,
                "created_by": actor_id,
                "attributes": _json({"test_provider": True}),
            },
        )
        artifact_row = (
            connection.execute(
                text(
                    "SELECT artifact_id FROM artifact WHERE tenant_id = :tenant_id "
                    "AND artifact_type = 'embedding_model' AND name = :name "
                    "AND version_label = :version_label"
                ),
                {
                    "tenant_id": tenant_id,
                    "name": self.config.embedding_model_name,
                    "version_label": self.config.embedding_model_version,
                },
            )
            .scalars()
            .one()
        )
        return {
            "chunking_config_version_id": str(chunking_row),
            "embedding_config_version_id": str(embedding_row),
            "embedding_model_artifact_id": str(artifact_row),
        }

    def _quarantine(
        self,
        connection: Connection,
        *,
        tenant_id: str,
        item_id: str,
        reason_code: str,
        detail: str,
        doc_id: str | None = None,
        doc_version_id: str | None = None,
    ) -> str:
        quarantine_id = self._new_id("quar")
        connection.execute(
            text(
                """
                INSERT INTO quarantine_record (
                    quarantine_id, doc_id, doc_version_id, item_id,
                    reason_code, detail, state
                ) VALUES (
                    :quarantine_id, :doc_id, :doc_version_id, :item_id,
                    :reason_code, :detail, 'open'
                )
                """
            ),
            {
                "quarantine_id": quarantine_id,
                "doc_id": doc_id,
                "doc_version_id": doc_version_id,
                "item_id": item_id,
                "reason_code": reason_code,
                "detail": detail,
            },
        )
        connection.execute(
            text(
                """
                UPDATE job_item
                SET state = 'quarantined', error_code = :reason_code,
                    error_detail = :detail, completed_at = now()
                WHERE item_id = :item_id
                """
            ),
            {"reason_code": reason_code, "detail": detail, "item_id": item_id},
        )
        return quarantine_id

    def _item_context(
        self, connection: Connection, item_id: str
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        item = (
            connection.execute(
                text("SELECT * FROM job_item WHERE item_id = :item_id"),
                {"item_id": item_id},
            )
            .mappings()
            .first()
        )
        if item is None:
            raise IngestionError("not_found", "job item not found")
        job = (
            connection.execute(
                text("SELECT * FROM job_run WHERE job_id = :job_id"),
                {"job_id": item["job_id"]},
            )
            .mappings()
            .one()
        )
        return dict(item), dict(job)

    def _stage_validation(
        self,
        connection: Connection,
        item_id: str,
        job_id: str,
        actor_id: str,
        tenant_id: str,
        inputs: dict[str, Any],
    ) -> StageOutcome:
        item, job = self._item_context(connection, item_id)
        filename = str(inputs.get("filename", ""))
        content_type = inputs.get("content_type")
        object_key = str(inputs.get("object_key", ""))
        if not item_id or not object_key:
            raise IngestionError("internal_error", "missing validation inputs")
        try:
            data = self.object_store.get_bytes(object_key)
        except Exception:
            self._quarantine(
                connection,
                tenant_id=tenant_id,
                item_id=item_id,
                reason_code="file_unavailable",
                detail="uploaded file could not be read",
            )
            return StageOutcome(
                output={}, quarantine=("file_unavailable", "uploaded file unreadable")
            )
        if not data:
            self.object_store.delete(object_key)
            self._quarantine(
                connection,
                tenant_id=tenant_id,
                item_id=item_id,
                reason_code="empty_file",
                detail="file is empty",
            )
            return StageOutcome(output={}, quarantine=("empty_file", "file is empty"))
        if not filename:
            self.object_store.delete(object_key)
            self._quarantine(
                connection,
                tenant_id=tenant_id,
                item_id=item_id,
                reason_code="missing_metadata",
                detail="filename is required",
            )
            return StageOutcome(output={}, quarantine=("missing_metadata", "filename is required"))
        title = str(inputs.get("title", "")).strip()
        doc_type = str(inputs.get("doc_type", "")).strip()
        if not title or not doc_type:
            self.object_store.delete(object_key)
            self._quarantine(
                connection,
                tenant_id=tenant_id,
                item_id=item_id,
                reason_code="missing_metadata",
                detail="title and doc_type are required",
            )
            return StageOutcome(
                output={}, quarantine=("missing_metadata", "title and doc_type are required")
            )
        try:
            parser = resolve_parser(filename, content_type)
        except ParserError as exc:
            self.object_store.delete(object_key)
            self._quarantine(
                connection,
                tenant_id=tenant_id,
                item_id=item_id,
                reason_code=exc.code,
                detail=str(exc),
            )
            return StageOutcome(output={}, quarantine=(exc.code, str(exc)))
        if self.quotas.max_file_bytes is not None and len(data) > self.quotas.max_file_bytes:
            self.object_store.delete(object_key)
            self._quarantine(
                connection,
                tenant_id=tenant_id,
                item_id=item_id,
                reason_code="file_too_large",
                detail="file exceeds configured size limit",
            )
            return StageOutcome(
                output={}, quarantine=("file_too_large", "file exceeds configured size limit")
            )
        digest = sha256_hex(data)
        duplicate = (
            connection.execute(
                text(
                    """
                    SELECT dv.doc_id, dv.doc_version_id
                    FROM document_version dv
                    JOIN document_kb dk ON dk.doc_id = dv.doc_id
                    JOIN document d ON d.doc_id = dv.doc_id
                    WHERE dv.tenant_id = :tenant_id AND dk.kb_id = :kb_id
                      AND dv.content_digest = :digest AND d.deleted_at IS NULL
                    ORDER BY dv.created_at LIMIT 1
                    """
                ),
                {"tenant_id": tenant_id, "digest": digest, "kb_id": job["kb_id"]},
            )
            .mappings()
            .first()
        )
        if duplicate is not None:
            self.object_store.delete(object_key)
            connection.execute(
                text(
                    """
                    UPDATE job_item
                    SET state = 'duplicate', error_code = 'duplicate_document',
                        error_detail = 'unchanged content already ingested',
                        doc_id = :doc_id, doc_version_id = :doc_version_id,
                        current_stage = 'validation', completed_at = now()
                    WHERE item_id = :item_id
                    """
                ),
                {
                    "doc_id": duplicate["doc_id"],
                    "doc_version_id": duplicate["doc_version_id"],
                    "item_id": item_id,
                },
            )
            return StageOutcome(
                output={"duplicate": True, "doc_id": duplicate["doc_id"]},
                duplicate=True,
            )

        stored_object_key, _ = self._store_object(
            connection,
            tenant_id,
            data,
            content_type=content_type,
            actor_id=actor_id,
            suffix=f"uploads/{job_id}/{item_id}/original",
        )
        kb_id = str(job["kb_id"])
        classification = connection.execute(
            text("SELECT data_classification FROM knowledge_base WHERE kb_id = :kb_id"),
            {"kb_id": kb_id},
        ).scalar_one()
        source_id = inputs.get("source_id")
        source_page_id = inputs.get("source_page_id")
        is_source = bool(source_id and source_page_id)
        version_doc_id = inputs.get("version_doc_id")
        is_version = bool(version_doc_id)
        existing_doc = None
        if is_source:
            existing_doc = (
                connection.execute(
                    text(
                        """
                        SELECT doc_id, current_version_id, lifecycle_state
                        FROM document
                        WHERE tenant_id = :tenant_id AND source_id = :source_id
                          AND source_page_id = :source_page_id
                        """
                    ),
                    {
                        "tenant_id": tenant_id,
                        "source_id": source_id,
                        "source_page_id": source_page_id,
                    },
                )
                .mappings()
                .first()
            )
        elif is_version:
            existing_doc = (
                connection.execute(
                    text(
                        """
                        SELECT doc_id, current_version_id, lifecycle_state
                        FROM document
                        WHERE tenant_id = :tenant_id AND doc_id = :doc_id
                          AND deleted_at IS NULL
                        """
                    ),
                    {"tenant_id": tenant_id, "doc_id": version_doc_id},
                )
                .mappings()
                .first()
            )
            if existing_doc is None:
                raise IngestionError("not_found", "document was not found in tenant")
        doc_version_id = self._new_id("docv")
        if existing_doc is not None:
            doc_id = str(existing_doc["doc_id"])
            next_version_no = int(
                connection.execute(
                    text(
                        "SELECT coalesce(max(version_no), 0) + 1 FROM document_version "
                        "WHERE doc_id = :doc_id"
                    ),
                    {"doc_id": doc_id},
                ).scalar_one()
            )
            connection.execute(
                text(
                    """
                    INSERT INTO document_version (
                        doc_version_id, doc_id, tenant_id, version_no, original_filename,
                        upload_channel, uploaded_by_actor_id, content_digest, mime_type,
                        size_bytes, original_file_object_key, job_id,
                        supersedes_version_id, created_by
                    ) VALUES (
                        :doc_version_id, :doc_id, :tenant_id, :version_no, :filename,
                        :upload_channel, :uploaded_by, :digest, :mime_type,
                        :size_bytes, :object_key, :job_id,
                        :supersedes, :created_by
                    )
                    """
                ),
                {
                    "doc_version_id": doc_version_id,
                    "doc_id": doc_id,
                    "tenant_id": tenant_id,
                    "version_no": next_version_no,
                    "filename": filename,
                    "upload_channel": "preloaded" if is_source else "api",
                    "uploaded_by": actor_id,
                    "digest": digest,
                    "mime_type": content_type,
                    "size_bytes": len(data),
                    "object_key": stored_object_key,
                    "job_id": job_id,
                    "supersedes": existing_doc["current_version_id"],
                    "created_by": actor_id,
                },
            )
            current_state = str(existing_doc["lifecycle_state"])
            connection.execute(
                text("UPDATE document SET lifecycle_state = 'validated' WHERE doc_id = :doc_id"),
                {"doc_id": doc_id},
            )
            self._lifecycle(
                connection,
                doc_id=doc_id,
                from_state=current_state,
                to_state="validated",
                actor_id=actor_id,
                reason_code=(
                    "source_update_validated" if is_source else "version_replacement_validated"
                ),
            )
        else:
            doc_id = self._new_id("doc")
            connection.execute(
                text(
                    """
                    INSERT INTO document (
                        doc_id, tenant_id, data_classification, source_id, source_page_id,
                        title, doc_type, owner_actor_id, lifecycle_state, created_by
                    ) VALUES (
                        :doc_id, :tenant_id, :classification, :source_id, :source_page_id,
                        :title, :doc_type, :owner, 'received', :created_by
                    )
                    """
                ),
                {
                    "doc_id": doc_id,
                    "tenant_id": tenant_id,
                    "classification": classification,
                    "source_id": source_id,
                    "source_page_id": source_page_id,
                    "title": title,
                    "doc_type": doc_type,
                    "owner": actor_id,
                    "created_by": actor_id,
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO document_version (
                        doc_version_id, doc_id, tenant_id, version_no, original_filename,
                        upload_channel, uploaded_by_actor_id, content_digest, mime_type,
                        size_bytes, original_file_object_key, job_id, created_by
                    ) VALUES (
                        :doc_version_id, :doc_id, :tenant_id, 1, :filename,
                        :upload_channel, :uploaded_by, :digest, :mime_type,
                        :size_bytes, :object_key, :job_id, :created_by
                    )
                    """
                ),
                {
                    "doc_version_id": doc_version_id,
                    "doc_id": doc_id,
                    "tenant_id": tenant_id,
                    "filename": filename,
                    "upload_channel": "preloaded" if is_source else "api",
                    "uploaded_by": actor_id,
                    "digest": digest,
                    "mime_type": content_type,
                    "size_bytes": len(data),
                    "object_key": stored_object_key,
                    "job_id": job_id,
                    "created_by": actor_id,
                },
            )
            connection.execute(
                text(
                    "INSERT INTO document_kb (doc_id, kb_id, linked_by) "
                    "VALUES (:doc_id, :kb_id, :actor_id) ON CONFLICT DO NOTHING"
                ),
                {"doc_id": doc_id, "kb_id": kb_id, "actor_id": actor_id},
            )
            metadata = inputs.get("metadata") or {}
            if isinstance(metadata, dict):
                for meta_key, meta_value in metadata.items():
                    value_text = (
                        meta_value
                        if isinstance(meta_value, str)
                        else json.dumps(meta_value, sort_keys=True)
                    )
                    connection.execute(
                        text(
                            """
                            INSERT INTO document_metadata (
                                doc_version_id, meta_key, meta_value, value_type
                            ) VALUES (
                                :doc_version_id, :meta_key, :meta_value, :value_type
                            )
                            """
                        ),
                        {
                            "doc_version_id": doc_version_id,
                            "meta_key": str(meta_key),
                            "meta_value": value_text,
                            "value_type": "json"
                            if isinstance(meta_value, (dict, list))
                            else "boolean"
                            if isinstance(meta_value, bool)
                            else "number"
                            if isinstance(meta_value, (int, float))
                            else "text",
                        },
                    )
            self._lifecycle(
                connection,
                doc_id=doc_id,
                from_state=None,
                to_state="received",
                actor_id=actor_id,
                reason_code="source_sync_created" if is_source else "upload_created",
            )
            connection.execute(
                text("UPDATE document SET lifecycle_state = 'validated' WHERE doc_id = :doc_id"),
                {"doc_id": doc_id},
            )
            self._lifecycle(
                connection,
                doc_id=doc_id,
                from_state="received",
                to_state="validated",
                actor_id=actor_id,
                reason_code="validation_passed",
            )
        if is_source:
            connection.execute(
                text(
                    """
                    INSERT INTO document_provenance (
                        doc_version_id, tenant_id, source_id, source_version_id,
                        snapshot_id, snapshot_page_id, source_page_id, canonical_url,
                        anchor, page_checksum, fetched_at, licence_spdx,
                        licence_reference, source_version_label
                    ) VALUES (
                        :doc_version_id, :tenant_id, :source_id, :source_version_id,
                        :snapshot_id, :snapshot_page_id, :source_page_id, :canonical_url,
                        NULL, :page_checksum, CAST(:fetched_at AS timestamptz),
                        :licence_spdx, :licence_reference, :source_version_label
                    )
                    """
                ),
                {
                    "doc_version_id": doc_version_id,
                    "tenant_id": tenant_id,
                    "source_id": source_id,
                    "source_version_id": inputs.get("source_version_id"),
                    "snapshot_id": inputs.get("snapshot_id"),
                    "snapshot_page_id": inputs.get("snapshot_page_id"),
                    "source_page_id": source_page_id,
                    "canonical_url": inputs.get("canonical_url"),
                    "page_checksum": inputs.get("page_checksum") or digest,
                    "fetched_at": inputs.get("fetched_at") or _now().isoformat(),
                    "licence_spdx": inputs.get("licence_spdx") or "",
                    "licence_reference": inputs.get("licence_reference") or "",
                    "source_version_label": inputs.get("source_version_label") or "",
                },
            )
        connection.execute(
            text(
                """
                UPDATE job_item
                SET doc_id = :doc_id, doc_version_id = :doc_version_id,
                    current_stage = 'validation', state = 'processing'
                WHERE item_id = :item_id
                """
            ),
            {"doc_id": doc_id, "doc_version_id": doc_version_id, "item_id": item_id},
        )
        return StageOutcome(
            output={
                "doc_id": doc_id,
                "doc_version_id": doc_version_id,
                "object_key": stored_object_key,
                "content_digest": digest,
                "parser": parser.name,
            }
        )

    def _stage_extraction(
        self,
        connection: Connection,
        item_id: str,
        job_id: str,
        actor_id: str,
        tenant_id: str,
    ) -> StageOutcome:
        item, _ = self._item_context(connection, item_id)
        doc_id = item["doc_id"]
        doc_version_id = item["doc_version_id"]
        if not doc_id or not doc_version_id:
            raise IngestionError("internal_error", "validation output missing")
        version = (
            connection.execute(
                text("SELECT * FROM document_version WHERE doc_version_id = :id"),
                {"id": doc_version_id},
            )
            .mappings()
            .one()
        )
        try:
            data = self.object_store.get_bytes(version["original_file_object_key"])
            parser = resolve_parser(version["original_filename"], version["mime_type"])
            parsed = parser.parse(data)
        except ParserError as exc:
            return self._quarantine_document_stage(
                connection,
                tenant_id=tenant_id,
                item_id=item_id,
                doc_id=doc_id,
                doc_version_id=doc_version_id,
                reason_code=exc.code,
                detail=str(exc),
                actor_id=actor_id,
            )
        except Exception:
            return self._quarantine_document_stage(
                connection,
                tenant_id=tenant_id,
                item_id=item_id,
                doc_id=doc_id,
                doc_version_id=doc_version_id,
                reason_code="extraction_failed",
                detail="document extraction failed",
                actor_id=actor_id,
            )
        if not parsed.text.strip():
            return self._quarantine_document_stage(
                connection,
                tenant_id=tenant_id,
                item_id=item_id,
                doc_id=doc_id,
                doc_version_id=doc_version_id,
                reason_code="empty_extraction",
                detail="no usable text was extracted",
                actor_id=actor_id,
            )
        text_key, _ = self._store_object(
            connection,
            tenant_id,
            parsed.text.encode("utf-8"),
            content_type="text/plain; charset=utf-8",
            actor_id=actor_id,
            suffix=f"documents/{doc_id}/{doc_version_id}/extracted.txt",
        )
        connection.execute(
            text(
                """
                UPDATE document_version
                SET extracted_text_object_key = :key, extraction_status = 'extracted',
                    parser_name = :parser_name, parser_version = :parser_version,
                    page_count = :page_count, char_count = :char_count,
                    extraction_warnings = CAST(:warnings AS jsonb)
                WHERE doc_version_id = :doc_version_id
                """
            ),
            {
                "key": text_key,
                "parser_name": parsed.parser_name,
                "parser_version": parsed.parser_version,
                "page_count": parsed.page_count,
                "char_count": parsed.char_count,
                "warnings": _json(parsed.warnings),
                "doc_version_id": doc_version_id,
            },
        )
        current = connection.execute(
            text("SELECT lifecycle_state FROM document WHERE doc_id = :doc_id"),
            {"doc_id": doc_id},
        ).scalar_one()
        connection.execute(
            text("UPDATE document SET lifecycle_state = 'extracted' WHERE doc_id = :doc_id"),
            {"doc_id": doc_id},
        )
        self._lifecycle(
            connection,
            doc_id=doc_id,
            from_state=str(current),
            to_state="extracted",
            actor_id=actor_id,
            reason_code="extraction_passed",
        )
        connection.execute(
            text("UPDATE job_item SET current_stage = 'extraction' WHERE item_id = :item_id"),
            {"item_id": item_id},
        )
        return StageOutcome(
            output={
                "extracted_text_object_key": text_key,
                "parser_name": parsed.parser_name,
                "parser_version": parsed.parser_version,
                "page_count": parsed.page_count,
                "char_count": parsed.char_count,
            }
        )

    def _quarantine_document_stage(
        self,
        connection: Connection,
        *,
        tenant_id: str,
        item_id: str,
        doc_id: str,
        doc_version_id: str,
        reason_code: str,
        detail: str,
        actor_id: str,
    ) -> StageOutcome:
        connection.execute(
            text(
                "UPDATE document_version SET extraction_status = 'failed' "
                "WHERE doc_version_id = :id"
            ),
            {"id": doc_version_id},
        )
        current = connection.execute(
            text("SELECT lifecycle_state FROM document WHERE doc_id = :doc_id"),
            {"doc_id": doc_id},
        ).scalar_one()
        connection.execute(
            text("UPDATE document SET lifecycle_state = 'quarantined' WHERE doc_id = :doc_id"),
            {"doc_id": doc_id},
        )
        self._lifecycle(
            connection,
            doc_id=doc_id,
            from_state=str(current),
            to_state="quarantined",
            actor_id=actor_id,
            reason_code=reason_code,
        )
        self._quarantine(
            connection,
            tenant_id=tenant_id,
            item_id=item_id,
            reason_code=reason_code,
            detail=detail,
            doc_id=doc_id,
            doc_version_id=doc_version_id,
        )
        return StageOutcome(output={}, quarantine=(reason_code, detail))

    def _stage_chunking(
        self,
        connection: Connection,
        item_id: str,
        job_id: str,
        actor_id: str,
        tenant_id: str,
    ) -> StageOutcome:
        item, _ = self._item_context(connection, item_id)
        doc_id = item["doc_id"]
        doc_version_id = item["doc_version_id"]
        version = (
            connection.execute(
                text("SELECT * FROM document_version WHERE doc_version_id = :id"),
                {"id": doc_version_id},
            )
            .mappings()
            .one()
        )
        if not version["extracted_text_object_key"]:
            raise IngestionError("internal_error", "extracted text missing")
        extracted_text = self.object_store.get_bytes(version["extracted_text_object_key"]).decode(
            "utf-8"
        )
        drafts = chunk_text(
            extracted_text,
            chunk_size_chars=self.config.chunk_size_chars,
            chunk_overlap_chars=self.config.chunk_overlap_chars,
        )
        if not drafts:
            return self._quarantine_document_stage(
                connection,
                tenant_id=tenant_id,
                item_id=item_id,
                doc_id=doc_id,
                doc_version_id=doc_version_id,
                reason_code="empty_extraction",
                detail="no chunks could be produced",
                actor_id=actor_id,
            )
        configs = self._ensure_pipeline_configs(connection, tenant_id, actor_id)
        chunk_ids: list[str] = []
        for draft in drafts:
            chunk_id = self._new_id("chunk")
            chunk_key, _ = self._store_object(
                connection,
                tenant_id,
                draft.text.encode("utf-8"),
                content_type="text/plain; charset=utf-8",
                actor_id=actor_id,
                suffix=f"chunks/{doc_version_id}/{draft.chunk_index}.txt",
            )
            connection.execute(
                text(
                    """
                    INSERT INTO chunk (
                        chunk_id, doc_version_id, tenant_id, chunk_index,
                        content_hash, char_start, char_end, text_object_key,
                        heading_path, token_count
                    ) VALUES (
                        :chunk_id, :doc_version_id, :tenant_id, :chunk_index,
                        :content_hash, :char_start, :char_end, :text_object_key,
                        :heading_path, :token_count
                    )
                    """
                ),
                {
                    "chunk_id": chunk_id,
                    "doc_version_id": doc_version_id,
                    "tenant_id": tenant_id,
                    "chunk_index": draft.chunk_index,
                    "content_hash": hashlib.sha256(draft.text.encode()).hexdigest(),
                    "char_start": draft.char_start,
                    "char_end": draft.char_end,
                    "text_object_key": chunk_key,
                    "heading_path": draft.heading_path,
                    "token_count": max(1, count_tokens(draft.text, self.config.tokenizer_encoding)),
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO chunk_search (chunk_id, tenant_id, doc_version_id, content)
                    VALUES (:chunk_id, :tenant_id, :doc_version_id, :content)
                    ON CONFLICT (chunk_id) DO UPDATE SET content = EXCLUDED.content
                    """
                ),
                {
                    "chunk_id": chunk_id,
                    "tenant_id": tenant_id,
                    "doc_version_id": doc_version_id,
                    "content": draft.text,
                },
            )
            chunk_ids.append(chunk_id)
        connection.execute(
            text(
                "UPDATE document_version SET chunking_config_version_id = :cfg "
                "WHERE doc_version_id = :id"
            ),
            {"cfg": configs["chunking_config_version_id"], "id": doc_version_id},
        )
        current = connection.execute(
            text("SELECT lifecycle_state FROM document WHERE doc_id = :doc_id"),
            {"doc_id": doc_id},
        ).scalar_one()
        connection.execute(
            text("UPDATE document SET lifecycle_state = 'chunked' WHERE doc_id = :doc_id"),
            {"doc_id": doc_id},
        )
        self._lifecycle(
            connection,
            doc_id=doc_id,
            from_state=str(current),
            to_state="chunked",
            actor_id=actor_id,
            reason_code="chunking_passed",
        )
        connection.execute(
            text("UPDATE job_item SET current_stage = 'chunking' WHERE item_id = :item_id"),
            {"item_id": item_id},
        )
        return StageOutcome(
            output={
                "chunk_ids": chunk_ids,
                "chunk_count": len(chunk_ids),
                "chunking_config_version_id": configs["chunking_config_version_id"],
            }
        )

    def _stage_embedding(
        self,
        connection: Connection,
        item_id: str,
        job_id: str,
        actor_id: str,
        tenant_id: str,
    ) -> StageOutcome:
        item, _ = self._item_context(connection, item_id)
        doc_version_id = item["doc_version_id"]
        configs = self._ensure_pipeline_configs(connection, tenant_id, actor_id)
        chunks = (
            connection.execute(
                text(
                    "SELECT chunk_id, content_hash, text_object_key FROM chunk "
                    "WHERE doc_version_id = :id ORDER BY chunk_index"
                ),
                {"id": doc_version_id},
            )
            .mappings()
            .all()
        )
        embedding_ids: list[str] = []
        for chunk in chunks:
            embedding_id = self._new_id("emb")
            chunk_text = self.object_store.get_bytes(chunk["text_object_key"]).decode("utf-8")
            vector = deterministic_embedding(chunk_text, self.config.embedding_dimensions)
            vector_key, _ = self._store_object(
                connection,
                tenant_id,
                _json({"chunk_id": chunk["chunk_id"], "vector": vector}).encode("utf-8"),
                content_type="application/json",
                actor_id=actor_id,
                suffix=f"embeddings/{doc_version_id}/{chunk['chunk_id']}.json",
            )
            connection.execute(
                text(
                    """
                    INSERT INTO embedding (
                        embedding_id, chunk_id, embedding_model_version_id,
                        embedding_config_version_id, dimensions, vector_key,
                        embedding_vector
                    ) VALUES (
                        :embedding_id, :chunk_id, :model_id, :config_id,
                        :dimensions, :vector_key, CAST(:embedding_vector AS vector)
                    )
                    """
                ),
                {
                    "embedding_id": embedding_id,
                    "chunk_id": chunk["chunk_id"],
                    "model_id": configs["embedding_model_artifact_id"],
                    "config_id": configs["embedding_config_version_id"],
                    "dimensions": self.config.embedding_dimensions,
                    "vector_key": vector_key,
                    "embedding_vector": vector_literal(vector),
                },
            )
            embedding_ids.append(embedding_id)
        connection.execute(
            text(
                "UPDATE document_version SET embedding_config_version_id = :cfg "
                "WHERE doc_version_id = :id"
            ),
            {"cfg": configs["embedding_config_version_id"], "id": doc_version_id},
        )
        current = connection.execute(
            text("SELECT lifecycle_state FROM document WHERE doc_id = :doc_id"),
            {"doc_id": item["doc_id"]},
        ).scalar_one()
        connection.execute(
            text("UPDATE document SET lifecycle_state = 'embedded' WHERE doc_id = :doc_id"),
            {"doc_id": item["doc_id"]},
        )
        self._lifecycle(
            connection,
            doc_id=item["doc_id"],
            from_state=str(current),
            to_state="embedded",
            actor_id=actor_id,
            reason_code="embedding_passed",
        )
        connection.execute(
            text("UPDATE job_item SET current_stage = 'embedding' WHERE item_id = :item_id"),
            {"item_id": item_id},
        )
        return StageOutcome(
            output={
                "embedding_ids": embedding_ids,
                "embedding_config_version_id": configs["embedding_config_version_id"],
                "embedding_model_artifact_id": configs["embedding_model_artifact_id"],
                "embedding_provider": "deterministic-test-provider",
            }
        )

    def _stage_index_construction(
        self,
        connection: Connection,
        item_id: str,
        job_id: str,
        actor_id: str,
        tenant_id: str,
    ) -> StageOutcome:
        item, job = self._item_context(connection, item_id)
        doc_id = item["doc_id"]
        doc_version_id = item["doc_version_id"]
        configs = self._ensure_pipeline_configs(connection, tenant_id, actor_id)
        rows = (
            connection.execute(
                text(
                    """
                    SELECT e.embedding_id, e.chunk_id, c.chunk_index, c.content_hash
                    FROM chunk c
                    JOIN embedding e ON e.chunk_id = c.chunk_id
                    WHERE c.doc_version_id = :doc_version_id
                      AND e.embedding_model_version_id = :model_id
                      AND e.embedding_config_version_id = :config_id
                    ORDER BY c.chunk_index
                    """
                ),
                {
                    "doc_version_id": doc_version_id,
                    "model_id": configs["embedding_model_artifact_id"],
                    "config_id": configs["embedding_config_version_id"],
                },
            )
            .mappings()
            .all()
        )
        if not rows:
            raise IngestionError("no_chunks", "no chunk embeddings available for indexing")
        next_version_no = connection.execute(
            text(
                """
                    SELECT coalesce(max(version_no), 0) + 1 FROM index_version
                    WHERE kb_id = :kb_id AND coalesce(doc_id, '') = coalesce(:doc_id, '')
                    """
            ),
            {"kb_id": job["kb_id"], "doc_id": doc_id},
        ).scalar_one()
        manifest_digest = hashlib.sha256(
            _json(
                [
                    {
                        "chunk_id": row["chunk_id"],
                        "embedding_id": row["embedding_id"],
                        "content_hash": row["content_hash"],
                    }
                    for row in rows
                ]
            ).encode()
        ).hexdigest()
        index_version_id = self._new_id("idx")
        classification = connection.execute(
            text("SELECT data_classification FROM knowledge_base WHERE kb_id = :kb_id"),
            {"kb_id": job["kb_id"]},
        ).scalar_one()
        connection.execute(
            text(
                """
                INSERT INTO index_version (
                    index_version_id, tenant_id, kb_id, data_classification, doc_id,
                    version_no, chunking_config_version_id,
                    embedding_config_version_id, state, manifest_digest
                ) VALUES (
                    :index_version_id, :tenant_id, :kb_id, :classification, :doc_id,
                    :version_no, :chunking_id, :embedding_id, 'building', :manifest
                )
                """
            ),
            {
                "index_version_id": index_version_id,
                "tenant_id": tenant_id,
                "kb_id": job["kb_id"],
                "classification": classification,
                "doc_id": doc_id,
                "version_no": int(next_version_no),
                "chunking_id": configs["chunking_config_version_id"],
                "embedding_id": configs["embedding_config_version_id"],
                "manifest": manifest_digest,
            },
        )
        for row in rows:
            connection.execute(
                text(
                    """
                    INSERT INTO index_version_chunk (
                        index_version_id, chunk_id, embedding_id, status
                    ) VALUES (
                        :index_version_id, :chunk_id, :embedding_id, 'indexed'
                    )
                    """
                ),
                {
                    "index_version_id": index_version_id,
                    "chunk_id": row["chunk_id"],
                    "embedding_id": row["embedding_id"],
                },
            )
        connection.execute(
            text("UPDATE index_version SET state = 'validating' WHERE index_version_id = :id"),
            {"id": index_version_id},
        )
        connection.execute(
            text(
                "UPDATE job_item SET current_stage = 'index_construction' WHERE item_id = :item_id"
            ),
            {"item_id": item_id},
        )
        return StageOutcome(
            output={
                "index_version_id": index_version_id,
                "version_no": int(next_version_no),
                "chunk_count": len(rows),
                "manifest_digest": manifest_digest,
            }
        )

    def _stage_index_validation_activation(
        self,
        connection: Connection,
        item_id: str,
        job_id: str,
        actor_id: str,
        tenant_id: str,
    ) -> StageOutcome:
        item, job = self._item_context(connection, item_id)
        doc_id = item["doc_id"]
        doc_version_id = item["doc_version_id"]
        previous = self._latest_stage(connection, item_id, "index_validation_activation")
        index_version_id = None
        if previous is not None:
            index_version_id = (previous.get("inputs_ref") or {}).get("index_version_id")
        if not index_version_id:
            construction = self._latest_stage(connection, item_id, "index_construction")
            if construction is not None:
                output = construction.get("output_ref") or {}
                index_version_id = output.get("index_version_id")
        if not index_version_id:
            index_row = (
                connection.execute(
                    text(
                        "SELECT index_version_id FROM index_version WHERE doc_id = :doc_id "
                        "ORDER BY version_no DESC LIMIT 1"
                    ),
                    {"doc_id": doc_id},
                )
                .scalars()
                .first()
            )
            index_version_id = index_row
        if not index_version_id:
            raise IngestionError("index_missing", "index version was not constructed")
        index_version = (
            connection.execute(
                text("SELECT * FROM index_version WHERE index_version_id = :id"),
                {"id": index_version_id},
            )
            .mappings()
            .one()
        )
        members = (
            connection.execute(
                text(
                    """
                    SELECT ivc.chunk_id, ivc.embedding_id, c.tenant_id, c.doc_version_id
                    FROM index_version_chunk ivc
                    JOIN chunk c ON c.chunk_id = ivc.chunk_id
                    JOIN embedding e ON e.embedding_id = ivc.embedding_id
                    WHERE ivc.index_version_id = :index_version_id
                    """
                ),
                {"index_version_id": index_version_id},
            )
            .mappings()
            .all()
        )
        open_quarantine = connection.execute(
            text(
                """
                    SELECT count(*) FROM quarantine_record
                    WHERE state = 'open' AND (doc_id = :doc_id OR doc_version_id = :version_id)
                    """
            ),
            {"doc_id": doc_id, "version_id": doc_version_id},
        ).scalar_one()
        valid = (
            len(members) > 0
            and int(open_quarantine) == 0
            and all(
                member["tenant_id"] == tenant_id and member["doc_version_id"] == doc_version_id
                for member in members
            )
        )
        report = {
            "index_version_id": index_version_id,
            "chunk_count": len(members),
            "open_quarantine": int(open_quarantine),
            "valid": valid,
            "validated_at": _now().isoformat(),
        }
        report_key, report_digest = self._store_object(
            connection,
            tenant_id,
            _json(report).encode("utf-8"),
            content_type="application/json",
            actor_id=actor_id,
            suffix=f"index_reports/{index_version_id}.json",
        )
        if not valid:
            connection.execute(
                text(
                    "UPDATE index_version SET validation_result = 'fail', state = 'failed', "
                    "validation_report_object_key = :report_key WHERE index_version_id = :id"
                ),
                {"report_key": report_key, "id": index_version_id},
            )
            raise IngestionError("index_validation_failed", "index validation failed")
        connection.execute(
            text(
                """
                UPDATE index_version
                SET state = 'superseded', superseded_at = now()
                WHERE kb_id = :kb_id AND coalesce(doc_id, '') = coalesce(:doc_id, '')
                  AND state = 'active' AND index_version_id <> :index_version_id
                """
            ),
            {
                "kb_id": index_version["kb_id"],
                "doc_id": doc_id,
                "index_version_id": index_version_id,
            },
        )
        connection.execute(
            text(
                """
                UPDATE index_version
                SET state = 'active', validation_result = 'pass',
                    validated_at = now(), activated_at = now(),
                    validation_report_object_key = :report_key
                WHERE index_version_id = :index_version_id
                """
            ),
            {"report_key": report_key, "index_version_id": index_version_id},
        )
        current = connection.execute(
            text("SELECT lifecycle_state FROM document WHERE doc_id = :doc_id"),
            {"doc_id": doc_id},
        ).scalar_one()
        connection.execute(
            text(
                "UPDATE document SET current_version_id = :version_id, "
                "lifecycle_state = 'indexed' WHERE doc_id = :doc_id"
            ),
            {"version_id": doc_version_id, "doc_id": doc_id},
        )
        self._lifecycle(
            connection,
            doc_id=doc_id,
            from_state=str(current),
            to_state="indexed",
            actor_id=actor_id,
            reason_code="index_activated",
        )
        connection.execute(
            text(
                """
                UPDATE job_item
                SET state = 'indexed', current_stage = 'index_validation_activation',
                    completed_at = now(), error_code = NULL, error_detail = NULL
                WHERE item_id = :item_id
                """
            ),
            {"item_id": item_id},
        )
        return StageOutcome(
            output={
                "index_version_id": index_version_id,
                "validation_report_object_key": report_key,
                "validation_report_digest": report_digest,
                "chunk_count": len(members),
            }
        )

    def _run_stage(
        self,
        item_id: str,
        tenant_id: str,
        stage: str,
        actor_id: str,
        *,
        fail_stage: str | None = None,
    ) -> str:
        try:
            with self._scope(tenant_id) as connection:
                item = (
                    connection.execute(
                        text("SELECT * FROM job_item WHERE item_id = :item_id"),
                        {"item_id": item_id},
                    )
                    .mappings()
                    .first()
                )
                if item is None:
                    return "not_found"
                if item["state"] in TERMINAL_ITEM_STATES:
                    return str(item["state"])
                succeeded = connection.execute(
                    text(
                        "SELECT 1 FROM job_stage WHERE item_id = :item_id "
                        "AND stage = :stage AND status = 'succeeded' LIMIT 1"
                    ),
                    {"item_id": item_id, "stage": stage},
                ).first()
                if succeeded is not None:
                    connection.execute(
                        text("UPDATE job_item SET current_stage = :stage WHERE item_id = :item_id"),
                        {"stage": stage, "item_id": item_id},
                    )
                    return "skipped"
                if fail_stage == stage:
                    raise IngestionError("injected_failure", f"injected failure at {stage}")
                stage_row = self._begin_stage(connection, item_id, item["job_id"], stage)
                if stage == "validation":
                    inputs = stage_row.get("inputs_ref") or {}
                    if not inputs:
                        latest = self._latest_stage(connection, item_id, "validation")
                        inputs = (latest or {}).get("inputs_ref") or {}
                    outcome = self._stage_validation(
                        connection,
                        item_id,
                        item["job_id"],
                        actor_id,
                        tenant_id,
                        inputs,
                    )
                elif stage == "extraction":
                    outcome = self._stage_extraction(
                        connection, item_id, item["job_id"], actor_id, tenant_id
                    )
                elif stage == "chunking":
                    outcome = self._stage_chunking(
                        connection, item_id, item["job_id"], actor_id, tenant_id
                    )
                elif stage == "embedding":
                    outcome = self._stage_embedding(
                        connection, item_id, item["job_id"], actor_id, tenant_id
                    )
                elif stage == "index_construction":
                    outcome = self._stage_index_construction(
                        connection, item_id, item["job_id"], actor_id, tenant_id
                    )
                else:
                    outcome = self._stage_index_validation_activation(
                        connection, item_id, item["job_id"], actor_id, tenant_id
                    )
                if outcome.quarantine is not None:
                    code, detail = outcome.quarantine
                    self._mark_stage_failed(connection, stage_row["stage_id"], code, detail)
                    self._audit(
                        connection,
                        tenant_id=tenant_id,
                        actor_id=actor_id,
                        action="ingestion.item.quarantined",
                        object_type="job_item",
                        object_id=item_id,
                        outcome="quarantined",
                        version_ids={"stage": stage, "reason_code": code},
                    )
                    return "quarantined"
                self._finish_stage_success(connection, stage_row["stage_id"], outcome.output)
                return "duplicate" if outcome.duplicate else "succeeded"
        except IngestionError as exc:
            self._record_stage_failure(item_id, tenant_id, stage, exc.code, exc.detail, actor_id)
            return "failed"
        except Exception as exc:
            self._record_stage_failure(
                item_id,
                tenant_id,
                stage,
                "internal_error",
                str(exc)[:500],
                actor_id,
            )
            return "failed"

    def _record_stage_failure(
        self,
        item_id: str,
        tenant_id: str,
        stage: str,
        code: str,
        detail: str,
        actor_id: str,
    ) -> None:
        with self._scope(tenant_id) as connection:
            item, job = self._item_context(connection, item_id)
            latest = self._latest_stage(connection, item_id, stage)
            attempt = int(latest["attempt"]) if latest else 0
            pending = (
                connection.execute(
                    text(
                        "SELECT * FROM job_stage WHERE item_id = :item_id AND stage = :stage "
                        "AND status IN ('running', 'pending') ORDER BY attempt DESC LIMIT 1"
                    ),
                    {"item_id": item_id, "stage": stage},
                )
                .mappings()
                .first()
            )
            if pending is not None:
                self._mark_stage_failed(connection, str(pending["stage_id"]), code, detail)
                used_attempt = int(pending["attempt"])
            else:
                used_attempt = attempt + 1
                previous_failed = (
                    connection.execute(
                        text(
                            "SELECT stage_id FROM job_stage WHERE item_id = :item_id "
                            "AND stage = :stage AND status = 'failed' ORDER BY attempt DESC LIMIT 1"
                        ),
                        {"item_id": item_id, "stage": stage},
                    )
                    .scalars()
                    .first()
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO job_stage (
                            stage_id, item_id, job_id, stage, status, attempt,
                            idempotency_key, inputs_ref, error_code, error_detail,
                            started_at, completed_at, supersedes_stage_id
                        ) VALUES (
                            :stage_id, :item_id, :job_id, :stage, 'failed', :attempt,
                            :idempotency_key, '{}'::jsonb, :code, :detail,
                            now(), now(), :supersedes
                        )
                        """
                    ),
                    {
                        "stage_id": self._new_id("stage"),
                        "item_id": item_id,
                        "job_id": job["job_id"],
                        "stage": stage,
                        "attempt": used_attempt,
                        "idempotency_key": f"stage:{item_id}:{stage}:{used_attempt}",
                        "code": code,
                        "detail": detail,
                        "supersedes": previous_failed,
                    },
                )
            new_attempts = int(item["attempt_count"]) + 1
            connection.execute(
                text(
                    """
                    UPDATE job_item
                    SET state = 'failed', current_stage = :stage, attempt_count = :attempts,
                        error_code = :code, error_detail = :detail, completed_at = now()
                    WHERE item_id = :item_id
                    """
                ),
                {
                    "stage": stage,
                    "attempts": new_attempts,
                    "code": code,
                    "detail": detail,
                    "item_id": item_id,
                },
            )
            connection.execute(
                text(
                    """
                    UPDATE workflow_run
                    SET state = 'failed', error_code = :code, current_step = :stage,
                        ended_at = now()
                    WHERE workflow_id = :workflow_id
                    """
                ),
                {
                    "code": code,
                    "stage": stage,
                    "workflow_id": job["workflow_id"],
                },
            )
            if new_attempts >= self.max_attempts:
                existing_dlq = connection.execute(
                    text(
                        "SELECT 1 FROM dead_letter_record WHERE tenant_id = :tenant_id "
                        "AND source_type = 'job_item' AND source_ref = :item_id "
                        "AND resolved_at IS NULL"
                    ),
                    {"tenant_id": tenant_id, "item_id": item_id},
                ).first()
                if existing_dlq is None:
                    connection.execute(
                        text(
                            """
                            INSERT INTO dead_letter_record (
                                dlq_id, tenant_id, source_type, source_ref,
                                error_code, error_detail, attempts
                            ) VALUES (
                                :dlq_id, :tenant_id, 'job_item', :source_ref,
                                :error_code, :error_detail, :attempts
                            )
                            """
                        ),
                        {
                            "dlq_id": self._new_id("dlq"),
                            "tenant_id": tenant_id,
                            "source_ref": item_id,
                            "error_code": code,
                            "error_detail": detail,
                            "attempts": new_attempts,
                        },
                    )
            self._audit(
                connection,
                tenant_id=tenant_id,
                actor_id=actor_id,
                action="ingestion.stage.failed",
                object_type="job_item",
                object_id=item_id,
                outcome="failed",
                version_ids={"stage": stage, "attempt": used_attempt, "error_code": code},
            )

    def _finalize_job(self, tenant_id: str, job_id: str, actor_id: str | None) -> None:
        with self._scope(tenant_id) as connection:
            job = (
                connection.execute(
                    text("SELECT * FROM job_run WHERE job_id = :job_id"),
                    {"job_id": job_id},
                )
                .mappings()
                .one()
            )
            states = (
                connection.execute(
                    text("SELECT state FROM job_item WHERE job_id = :job_id"),
                    {"job_id": job_id},
                )
                .scalars()
                .all()
            )
            if not states or any(state not in TERMINAL_ITEM_STATES for state in states):
                return
            failed = any(state == "failed" for state in states)
            connection.execute(
                text("UPDATE job_run SET completed_at = now() WHERE job_id = :job_id"),
                {"job_id": job_id},
            )
            connection.execute(
                text(
                    """
                    UPDATE workflow_run
                    SET state = :state, ended_at = now(), error_code = NULL
                    WHERE workflow_id = :workflow_id
                    """
                ),
                {
                    "state": "failed" if failed else "completed",
                    "workflow_id": job["workflow_id"],
                },
            )
            connection.execute(
                text(
                    "UPDATE workflow_run SET current_step = 'completed' "
                    "WHERE workflow_id = :workflow_id AND state = 'completed'"
                ),
                {"workflow_id": job["workflow_id"]},
            )
            self._audit(
                connection,
                tenant_id=tenant_id,
                actor_id=actor_id,
                action="ingestion.job.completed",
                object_type="job_run",
                object_id=job_id,
                outcome="failed" if failed else "completed",
                version_ids={"workflow_id": job["workflow_id"], "item_count": len(states)},
            )

    def process_item(
        self,
        item_id: str,
        tenant_id: str,
        *,
        actor_id: str | None = None,
        fail_stage: str | None = None,
    ) -> dict[str, Any]:
        with self._scope(tenant_id) as connection:
            item = (
                connection.execute(
                    text("SELECT * FROM job_item WHERE item_id = :item_id"),
                    {"item_id": item_id},
                )
                .mappings()
                .first()
            )
            if item is None:
                raise IngestionError("not_found", "job item not found")
            job = (
                connection.execute(
                    text("SELECT * FROM job_run WHERE job_id = :job_id"),
                    {"job_id": item["job_id"]},
                )
                .mappings()
                .one()
            )
            tenant = connection.execute(
                text("SELECT tenant_id FROM job_run WHERE job_id = :job_id"),
                {"job_id": item["job_id"]},
            ).scalar_one()
            if actor_id is None:
                actor_id = str(job["triggered_by"] or "system")
            if item["state"] in TERMINAL_ITEM_STATES:
                return {"item_id": item_id, "state": item["state"]}
            connection.execute(
                text(
                    "UPDATE workflow_run SET state = 'running', "
                    "started_at = coalesce(started_at, now()), "
                    "ended_at = NULL, error_code = NULL WHERE workflow_id = :workflow_id"
                ),
                {"workflow_id": job["workflow_id"]},
            )
            connection.execute(
                text("UPDATE job_item SET state = 'processing' WHERE item_id = :item_id"),
                {"item_id": item_id},
            )
        for stage in STAGES:
            result = self._run_stage(item_id, tenant, stage, actor_id, fail_stage=fail_stage)
            if self.telemetry_sink is not None:
                try:
                    self.telemetry_sink(stage, str(result), tenant)
                except Exception:
                    pass
            if result in ("failed", "quarantined", "duplicate", "indexed"):
                break
        self._finalize_job(tenant, str(job["job_id"]), actor_id)
        with self._scope(tenant) as connection:
            state = connection.execute(
                text("SELECT state FROM job_item WHERE item_id = :item_id"),
                {"item_id": item_id},
            ).scalar_one()
            if str(state) in ("indexed", "duplicate", "quarantined"):
                connection.execute(
                    text(
                        "UPDATE dead_letter_record SET resolved_at = now(), resolved_by = :actor "
                        "WHERE tenant_id = :tenant_id AND source_type = 'job_item' "
                        "AND source_ref = :item_id AND resolved_at IS NULL"
                    ),
                    {"actor": actor_id, "tenant_id": tenant, "item_id": item_id},
                )
        return {"item_id": item_id, "state": str(state)}

    def resume_item(
        self,
        item_id: str,
        tenant_id: str,
        actor_id: str | None = None,
        *,
        fail_stage: str | None = None,
    ) -> dict[str, Any]:
        with self._scope(tenant_id) as connection:
            item = (
                connection.execute(
                    text("SELECT * FROM job_item WHERE item_id = :item_id"),
                    {"item_id": item_id},
                )
                .mappings()
                .first()
            )
            if item is None:
                raise IngestionError("not_found", "job item not found")
            if item["state"] != "failed":
                return {"item_id": item_id, "state": str(item["state"])}
            job = (
                connection.execute(
                    text("SELECT * FROM job_run WHERE job_id = :job_id"),
                    {"job_id": item["job_id"]},
                )
                .mappings()
                .one()
            )
            connection.execute(
                text(
                    """
                    UPDATE workflow_run
                    SET state = 'running', resume_count = resume_count + 1,
                        last_resumed_at = now(), ended_at = NULL, error_code = NULL
                    WHERE workflow_id = :workflow_id
                    """
                ),
                {"workflow_id": job["workflow_id"]},
            )
            connection.execute(
                text(
                    """
                    UPDATE job_item
                    SET state = 'processing', error_code = NULL,
                        error_detail = NULL, completed_at = NULL
                    WHERE item_id = :item_id
                    """
                ),
                {"item_id": item_id},
            )
            job_id = str(job["job_id"])
            workflow_id = str(job["workflow_id"])
        result = self.process_item(item_id, tenant_id, actor_id=actor_id, fail_stage=fail_stage)
        if result["state"] == "indexed":
            self.reconcile_job(
                job_id,
                tenant_id,
                trigger="recovery",
                actor_id=actor_id,
                workflow_id=workflow_id,
            )
        return result

    def reconcile_job(
        self,
        job_id: str,
        tenant_id: str,
        *,
        trigger: str = "manual",
        actor_id: str | None = None,
        workflow_id: str | None = None,
    ) -> dict[str, Any]:
        with self._scope(tenant_id) as connection:
            job = (
                connection.execute(
                    text("SELECT * FROM job_run WHERE job_id = :job_id"),
                    {"job_id": job_id},
                )
                .mappings()
                .first()
            )
            if job is None:
                raise IngestionError("not_found", "job not found")
            started = _now()
            records_checked = int(
                connection.execute(
                    text(
                        """
                        SELECT
                          (SELECT count(*) FROM document_version WHERE job_id = :job_id) +
                          (SELECT count(*) FROM chunk c JOIN document_version dv
                             ON dv.doc_version_id = c.doc_version_id WHERE dv.job_id = :job_id) +
                          (SELECT count(*) FROM embedding e JOIN chunk c
                             ON c.chunk_id = e.chunk_id JOIN document_version dv
                             ON dv.doc_version_id = c.doc_version_id WHERE dv.job_id = :job_id) +
                          (SELECT count(*) FROM index_version iv
                             WHERE iv.doc_id IN (
                               SELECT DISTINCT dv.doc_id FROM document_version dv
                               WHERE dv.job_id = :job_id
                             ))
                        """
                    ),
                    {"job_id": job_id},
                ).scalar_one()
            )
            duplicates_found = int(
                connection.execute(
                    text(
                        """
                        SELECT count(*) FROM (
                            SELECT c.doc_version_id, c.chunk_index, count(*)
                            FROM chunk c JOIN document_version dv
                              ON dv.doc_version_id = c.doc_version_id
                            WHERE dv.job_id = :job_id
                            GROUP BY c.doc_version_id, c.chunk_index
                            HAVING count(*) > 1
                        ) x
                        """
                    ),
                    {"job_id": job_id},
                ).scalar_one()
            )
            missing_found = int(
                connection.execute(
                    text(
                        """
                        SELECT count(*) FROM document d
                        JOIN document_version dv ON dv.doc_id = d.doc_id
                        WHERE dv.job_id = :job_id AND d.lifecycle_state = 'indexed'
                          AND NOT EXISTS (
                            SELECT 1 FROM index_version iv
                            WHERE iv.doc_id = d.doc_id AND iv.state = 'active'
                          )
                        """
                    ),
                    {"job_id": job_id},
                ).scalar_one()
            )
            inconsistencies_found = int(
                connection.execute(
                    text(
                        """
                        SELECT count(*) FROM index_version iv
                        WHERE iv.doc_id IN (
                            SELECT DISTINCT dv.doc_id FROM document_version dv
                            WHERE dv.job_id = :job_id
                        )
                          AND (
                            (iv.state = 'active' AND iv.validation_result <> 'pass')
                            OR (iv.state = 'active' AND NOT EXISTS (
                                SELECT 1 FROM index_version_chunk ivc
                                WHERE ivc.index_version_id = iv.index_version_id
                            ))
                          )
                        """
                    ),
                    {"job_id": job_id},
                ).scalar_one()
            )
            status = (
                "pass"
                if duplicates_found == 0 and missing_found == 0 and inconsistencies_found == 0
                else "fail"
            )
            report = {
                "job_id": job_id,
                "records_checked": records_checked,
                "duplicates_found": duplicates_found,
                "missing_found": missing_found,
                "inconsistencies_found": inconsistencies_found,
                "status": status,
            }
            report_key, report_digest = self._store_object(
                connection,
                tenant_id,
                _json(report).encode("utf-8"),
                content_type="application/json",
                actor_id=actor_id or "system",
                suffix=f"reconciliation/{job_id}/{uuid.uuid4().hex}.json",
            )
            recon_id = self._new_id("recon")
            connection.execute(
                text(
                    """
                    INSERT INTO reconciliation_record (
                        recon_id, tenant_id, trigger, kb_id, job_id, workflow_id,
                        started_at, completed_at, records_checked, duplicates_found,
                        missing_found, inconsistencies_found, report_object_key,
                        report_digest, status
                    ) VALUES (
                        :recon_id, :tenant_id, :trigger, :kb_id, :job_id, :workflow_id,
                        :started_at, now(), :records_checked, :duplicates_found,
                        :missing_found, :inconsistencies_found, :report_key,
                        :report_digest, :status
                    )
                    """
                ),
                {
                    "recon_id": recon_id,
                    "tenant_id": tenant_id,
                    "trigger": trigger,
                    "kb_id": job["kb_id"],
                    "job_id": job_id,
                    "workflow_id": workflow_id or job["workflow_id"],
                    "started_at": started,
                    "records_checked": records_checked,
                    "duplicates_found": duplicates_found,
                    "missing_found": missing_found,
                    "inconsistencies_found": inconsistencies_found,
                    "report_key": report_key,
                    "report_digest": report_digest,
                    "status": status,
                },
            )
            self._audit(
                connection,
                tenant_id=tenant_id,
                actor_id=actor_id,
                action="ingestion.reconciliation.completed",
                object_type="reconciliation_record",
                object_id=recon_id,
                outcome=status,
                version_ids=report,
            )
            return {
                "recon_id": recon_id,
                **report,
            }

    def reindex_document(
        self,
        doc_id: str,
        tenant_id: str,
        actor_id: str,
    ) -> dict[str, Any]:
        with self._scope(tenant_id) as connection:
            document = (
                connection.execute(
                    text("SELECT * FROM document WHERE doc_id = :doc_id"),
                    {"doc_id": doc_id},
                )
                .mappings()
                .first()
            )
            if document is None or not document["current_version_id"]:
                raise IngestionError("not_found", "document has no indexed version")
            kb = (
                connection.execute(
                    text("SELECT kb_id FROM document_kb WHERE doc_id = :doc_id LIMIT 1"),
                    {"doc_id": doc_id},
                )
                .scalars()
                .first()
            )
            if kb is None:
                raise IngestionError("unknown_kb", "document has no knowledge base")
            doc_version_id = document["current_version_id"]
            configs = self._ensure_pipeline_configs(connection, tenant_id, actor_id)
            rows = (
                connection.execute(
                    text(
                        """
                        SELECT e.embedding_id, e.chunk_id, c.chunk_index, c.content_hash
                        FROM chunk c
                        JOIN embedding e ON e.chunk_id = c.chunk_id
                        WHERE c.doc_version_id = :doc_version_id
                          AND e.embedding_model_version_id = :model_id
                          AND e.embedding_config_version_id = :config_id
                        ORDER BY c.chunk_index
                        """
                    ),
                    {
                        "doc_version_id": doc_version_id,
                        "model_id": configs["embedding_model_artifact_id"],
                        "config_id": configs["embedding_config_version_id"],
                    },
                )
                .mappings()
                .all()
            )
            if not rows:
                raise IngestionError("no_chunks", "no chunk embeddings available for reindex")
            next_version_no = connection.execute(
                text(
                    "SELECT coalesce(max(version_no), 0) + 1 FROM index_version "
                    "WHERE kb_id = :kb_id AND coalesce(doc_id, '') = coalesce(:doc_id, '')"
                ),
                {"kb_id": kb, "doc_id": doc_id},
            ).scalar_one()
            manifest_digest = hashlib.sha256(
                _json(
                    [
                        {
                            "chunk_id": row["chunk_id"],
                            "embedding_id": row["embedding_id"],
                            "content_hash": row["content_hash"],
                        }
                        for row in rows
                    ]
                ).encode()
            ).hexdigest()
            index_version_id = self._new_id("idx")
            connection.execute(
                text(
                    """
                    INSERT INTO index_version (
                        index_version_id, tenant_id, kb_id, data_classification, doc_id,
                        version_no, chunking_config_version_id,
                        embedding_config_version_id, state, manifest_digest
                    ) VALUES (
                        :index_version_id, :tenant_id, :kb_id, :classification, :doc_id,
                        :version_no, :chunking_id, :embedding_id, 'validating', :manifest
                    )
                    """
                ),
                {
                    "index_version_id": index_version_id,
                    "tenant_id": tenant_id,
                    "kb_id": kb,
                    "classification": document["data_classification"],
                    "doc_id": doc_id,
                    "version_no": int(next_version_no),
                    "chunking_id": configs["chunking_config_version_id"],
                    "embedding_id": configs["embedding_config_version_id"],
                    "manifest": manifest_digest,
                },
            )
            for row in rows:
                connection.execute(
                    text(
                        """
                        INSERT INTO index_version_chunk (
                            index_version_id, chunk_id, embedding_id, status
                        ) VALUES (
                            :index_version_id, :chunk_id, :embedding_id, 'indexed'
                        )
                        """
                    ),
                    {
                        "index_version_id": index_version_id,
                        "chunk_id": row["chunk_id"],
                        "embedding_id": row["embedding_id"],
                    },
                )
            report = {
                "index_version_id": index_version_id,
                "chunk_count": len(rows),
                "reindex": True,
                "valid": True,
            }
            report_key, _ = self._store_object(
                connection,
                tenant_id,
                _json(report).encode("utf-8"),
                content_type="application/json",
                actor_id=actor_id,
                suffix=f"index_reports/{index_version_id}.json",
            )
            connection.execute(
                text(
                    """
                    UPDATE index_version
                    SET state = 'superseded', superseded_at = now()
                    WHERE kb_id = :kb_id AND coalesce(doc_id, '') = coalesce(:doc_id, '')
                      AND state = 'active' AND index_version_id <> :index_version_id
                    """
                ),
                {"kb_id": kb, "doc_id": doc_id, "index_version_id": index_version_id},
            )
            connection.execute(
                text(
                    """
                    UPDATE index_version
                    SET state = 'active', validation_result = 'pass',
                        validated_at = now(), activated_at = now(),
                        validation_report_object_key = :report_key
                    WHERE index_version_id = :index_version_id
                    """
                ),
                {"report_key": report_key, "index_version_id": index_version_id},
            )
            self._audit(
                connection,
                tenant_id=tenant_id,
                actor_id=actor_id,
                action="document.reindexed",
                object_type="document",
                object_id=doc_id,
                outcome="indexed",
                version_ids={
                    "index_version_id": index_version_id,
                    "version_no": int(next_version_no),
                    "chunk_count": len(rows),
                },
            )
            return {
                "doc_id": doc_id,
                "index_version_id": index_version_id,
                "version_no": int(next_version_no),
                "chunk_count": len(rows),
            }


def make_local_store(path: str) -> LocalFilesystemObjectStore:
    return LocalFilesystemObjectStore(Path(path))
