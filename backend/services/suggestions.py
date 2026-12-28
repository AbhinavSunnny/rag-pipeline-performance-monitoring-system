"""Step 6 question suggestions: generation, validation via answering path, stale refresh."""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, text

from backend.api.context import scoped_connection
from backend.db.audit import append_audit_event
from backend.services.answering import AnsweringService

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_IS_PATTERN = re.compile(
    r"(?i)^(?P<article>the\s+)?(?P<subj>[A-Za-z0-9][A-Za-z0-9\s\-]{4,80}?)\s+"
    r"(?P<verb>is|are)\s+(?P<val>[^.;]{2,140})[.;]?$"
)


def _now() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


class SuggestionService:
    def __init__(
        self,
        engine: Engine,
        answering: AnsweringService,
        *,
        telemetry_sink: Any = None,
    ) -> None:
        self.engine = engine
        self.answering = answering
        self.telemetry_sink = telemetry_sink

    def _candidate_questions(self, content: str) -> list[str]:
        questions: list[str] = []
        for sentence in _SENTENCE_SPLIT.split(content):
            sentence = sentence.strip()
            if ": " in sentence:
                sentence = sentence.split(": ", 1)[1].strip()
            match = _IS_PATTERN.match(sentence)
            if not match:
                continue
            subject = match.group("subj").strip()
            article = (match.group("article") or "").strip().lower()
            verb = match.group("verb").lower()
            if not subject:
                continue
            phrase = f"{article} {subject}".strip()
            question = f"What {verb} {phrase}?"
            if question not in questions:
                questions.append(question)
        return questions

    def generate_suggestions(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        kb_id: str,
        doc_id: str | None = None,
        max_suggestions: int = 10,
    ) -> dict[str, Any]:
        if max_suggestions < 1:
            raise ValueError("max_suggestions must be positive")
        job_id = _new_id("job")
        workflow_id = _new_id("wf")
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            kb = connection.execute(
                text(
                    "SELECT kb_id FROM knowledge_base WHERE kb_id = :kb_id "
                    "AND tenant_id = :tenant_id"
                ),
                {"kb_id": kb_id, "tenant_id": tenant_id},
            ).scalar_one_or_none()
            if kb is None:
                raise ValueError("unknown_kb")
            connection.execute(
                text(
                    """
                    INSERT INTO workflow_run (
                        workflow_id, tenant_id, workflow_type, subject_type,
                        subject_id, state, current_step
                    ) VALUES (
                        :workflow_id, :tenant_id, 'suggestion', 'knowledge_base',
                        :kb_id, 'running', 'generating'
                    )
                    """
                ),
                {"workflow_id": workflow_id, "tenant_id": tenant_id, "kb_id": kb_id},
            )
            connection.execute(
                text(
                    """
                    INSERT INTO job_run (
                        job_id, tenant_id, job_type, kb_id, workflow_id, triggered_by
                    ) VALUES (
                        :job_id, :tenant_id, 'suggestion_generation', :kb_id,
                        :workflow_id, :actor_id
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
            clause = "AND d.doc_id = :doc_id" if doc_id else ""
            params: dict[str, Any] = {"tenant_id": tenant_id, "kb_id": kb_id}
            if doc_id:
                params["doc_id"] = doc_id
            # Explicit active-index/current-document query.
            # Explicit active-index/current-document query (keeps the SQL readable).
            rows = (
                connection.execute(
                    text(
                        f"""
                        SELECT DISTINCT d.doc_id, d.title, c.chunk_id, c.doc_version_id,
                               c.chunk_index, cs.content
                        FROM index_version iv
                        JOIN index_version_chunk ivc
                          ON ivc.index_version_id = iv.index_version_id
                         AND ivc.status = 'indexed'
                        JOIN chunk c ON c.chunk_id = ivc.chunk_id
                        JOIN document_version dv ON dv.doc_version_id = c.doc_version_id
                        JOIN document d ON d.doc_id = dv.doc_id
                        JOIN chunk_search cs ON cs.chunk_id = c.chunk_id
                        WHERE iv.tenant_id = :tenant_id AND iv.kb_id = :kb_id
                          AND iv.state = 'active' AND iv.validation_result = 'pass'
                          AND iv.data_classification = 'production'
                          AND d.tenant_id = :tenant_id
                          AND d.data_classification = 'production'
                          AND d.deleted_at IS NULL AND d.lifecycle_state = 'indexed'
                          AND c.doc_version_id = d.current_version_id
                          AND NOT EXISTS (
                              SELECT 1 FROM quarantine_record qr
                              WHERE qr.state = 'open'
                                AND (qr.doc_id = d.doc_id OR qr.doc_version_id = dv.doc_version_id)
                          )
                          {clause}
                        ORDER BY d.doc_id, c.chunk_index
                        """
                    ),
                    params,
                )
                .mappings()
                .all()
            )
            existing = {
                (str(row["doc_version_id"]), str(row["question_text"]).lower())
                for row in connection.execute(
                    text(
                        "SELECT doc_version_id, question_text FROM suggestion "
                        "WHERE tenant_id = :tenant_id AND kb_id = :kb_id "
                        "AND state = 'active' AND doc_version_id IS NOT NULL"
                    ),
                    {"tenant_id": tenant_id, "kb_id": kb_id},
                )
                .mappings()
                .all()
            }
        generated: list[dict[str, Any]] = []
        discarded = 0
        seen: set[tuple[str, str]] = set()
        for chunk in rows:
            if len(generated) >= max_suggestions:
                break
            for question in self._candidate_questions(str(chunk["content"])):
                if len(generated) >= max_suggestions:
                    break
                key = (str(chunk["doc_version_id"]), question.lower())
                if key in seen or key in existing:
                    continue
                seen.add(key)
                try:
                    response = self.answering.ask(
                        tenant_id=tenant_id,
                        actor_id=actor_id,
                        question=question,
                        kb_ids=[kb_id],
                        origin="suggestion",
                    )
                except Exception:
                    discarded += 1
                    continue
                citations = response.get("citations") or []
                if (
                    response.get("status") != "answered"
                    or not citations
                    or not any(
                        citation.get("chunk_id") == str(chunk["chunk_id"]) for citation in citations
                    )
                ):
                    discarded += 1
                    continue
                suggestion_id = _new_id("sug")
                validation_id = _new_id("sval")
                evidence_set = response.get("evidence_set") or {}
                with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
                    connection.execute(
                        text(
                            """
                            INSERT INTO suggestion (
                                suggestion_id, tenant_id, kb_id, scope, doc_version_id,
                                question_text, confidence, state, job_id,
                                model_version_id, prompt_version_id
                            ) VALUES (
                                :suggestion_id, :tenant_id, :kb_id, 'document',
                                :doc_version_id, :question_text, 0.9, 'active',
                                :job_id, :model_version_id, :prompt_version_id
                            )
                            """
                        ),
                        {
                            "suggestion_id": suggestion_id,
                            "tenant_id": tenant_id,
                            "kb_id": kb_id,
                            "doc_version_id": chunk["doc_version_id"],
                            "question_text": question,
                            "job_id": job_id,
                            "model_version_id": (response.get("versions") or {}).get(
                                "model_version_id"
                            ),
                            "prompt_version_id": (response.get("versions") or {}).get(
                                "prompt_version_id"
                            ),
                        },
                    )
                    connection.execute(
                        text(
                            """
                            INSERT INTO suggestion_validation (
                                validation_id, suggestion_id, job_id, config_version_id,
                                thresholds_snapshot, top_score, coverage_score,
                                decision, reason_code
                            ) VALUES (
                                :validation_id, :suggestion_id, :job_id, :config_id,
                                CAST(:thresholds AS jsonb), :top_score, :coverage_score,
                                'sufficient', NULL
                            )
                            """
                        ),
                        {
                            "validation_id": validation_id,
                            "suggestion_id": suggestion_id,
                            "job_id": job_id,
                            "config_id": evidence_set.get("config_version_id"),
                            "thresholds": json.dumps(
                                evidence_set.get("thresholds_snapshot") or {}, sort_keys=True
                            ),
                            "top_score": float(evidence_set.get("top_score", 0.0)),
                            "coverage_score": float(evidence_set.get("coverage_score", 0.0)),
                        },
                    )
                    for citation in citations:
                        connection.execute(
                            text(
                                """
                                INSERT INTO suggestion_evidence (
                                    suggestion_id, chunk_id, doc_version_id,
                                    support_score, validation_id, validated
                                ) VALUES (
                                    :suggestion_id, :chunk_id, :doc_version_id,
                                    1.0, :validation_id, true
                                )
                                ON CONFLICT (suggestion_id, chunk_id) DO NOTHING
                                """
                            ),
                            {
                                "suggestion_id": suggestion_id,
                                "chunk_id": citation["chunk_id"],
                                "doc_version_id": citation["doc_version_id"],
                                "validation_id": validation_id,
                            },
                        )
                    connection.execute(
                        text(
                            "UPDATE question SET suggestion_id = :suggestion_id "
                            "WHERE request_id = :request_id"
                        ),
                        {
                            "suggestion_id": suggestion_id,
                            "request_id": response["request_id"],
                        },
                    )
                    append_audit_event(
                        connection,
                        tenant_id=tenant_id,
                        actor_id=actor_id,
                        action="suggestion.created",
                        object_type="suggestion",
                        object_id=suggestion_id,
                        outcome="active",
                        version_ids={
                            "kb_id": kb_id,
                            "doc_version_id": str(chunk["doc_version_id"]),
                            "job_id": job_id,
                            "question_text": question,
                        },
                    )
                generated.append(
                    {
                        "suggestion_id": suggestion_id,
                        "kb_id": kb_id,
                        "doc_version_id": chunk["doc_version_id"],
                        "doc_id": chunk["doc_id"],
                        "question_text": question,
                        "state": "active",
                        "evidence_chunk_ids": [citation["chunk_id"] for citation in citations],
                    }
                )
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            connection.execute(
                text("UPDATE job_run SET completed_at = now() WHERE job_id = :job_id"),
                {"job_id": job_id},
            )
            connection.execute(
                text(
                    "UPDATE workflow_run SET state = 'completed', current_step = 'completed', "
                    "ended_at = now() WHERE workflow_id = :workflow_id"
                ),
                {"workflow_id": workflow_id},
            )
            append_audit_event(
                connection,
                tenant_id=tenant_id,
                actor_id=actor_id,
                action="suggestion.generation.completed",
                object_type="job_run",
                object_id=job_id,
                outcome="completed",
                version_ids={
                    "workflow_id": workflow_id,
                    "kb_id": kb_id,
                    "generated": len(generated),
                    "discarded": discarded,
                },
            )
        if self.telemetry_sink is not None:
            try:
                self.telemetry_sink("completed")
            except Exception:
                pass
        return {
            "job_id": job_id,
            "workflow_id": workflow_id,
            "kb_id": kb_id,
            "generated": generated,
            "discarded": discarded,
        }

    def mark_stale_for_document_version(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        doc_id: str,
        new_doc_version_id: str,
        reason: str = "doc_version_superseded",
    ) -> int:
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            old_versions = (
                connection.execute(
                    text(
                        "SELECT doc_version_id FROM document_version "
                        "WHERE doc_id = :doc_id AND doc_version_id <> :new_id"
                    ),
                    {"doc_id": doc_id, "new_id": new_doc_version_id},
                )
                .scalars()
                .all()
            )
            marked = 0
            for version_id in old_versions:
                affected = (
                    connection.execute(
                        text(
                            "UPDATE suggestion SET state = 'stale', invalidated_at = now(), "
                            "invalidated_reason = :reason WHERE tenant_id = :tenant_id "
                            "AND doc_version_id = :doc_version_id AND state = 'active' "
                            "RETURNING suggestion_id"
                        ),
                        {
                            "reason": reason,
                            "tenant_id": tenant_id,
                            "doc_version_id": version_id,
                        },
                    )
                    .scalars()
                    .all()
                )
                for suggestion_id in affected:
                    marked += 1
                    append_audit_event(
                        connection,
                        tenant_id=tenant_id,
                        actor_id=actor_id,
                        action="suggestion.stale",
                        object_type="suggestion",
                        object_id=str(suggestion_id),
                        outcome="stale",
                        version_ids={
                            "doc_id": doc_id,
                            "old_doc_version_id": version_id,
                            "new_doc_version_id": new_doc_version_id,
                            "reason": reason,
                        },
                    )
        return marked

    def list_suggestions(
        self,
        *,
        tenant_id: str,
        kb_id: str,
        doc_id: str | None = None,
    ) -> list[dict[str, Any]]:
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            doc_clause = ""
            params: dict[str, Any] = {"tenant_id": tenant_id, "kb_id": kb_id}
            if doc_id:
                doc_clause = (
                    "AND s.doc_version_id IN (SELECT doc_version_id FROM document_version "
                    "WHERE doc_id = :doc_id)"
                )
                params["doc_id"] = doc_id
            rows = (
                connection.execute(
                    text(
                        f"""
                        SELECT s.*, d.title
                        FROM suggestion s
                        LEFT JOIN document_version dv ON dv.doc_version_id = s.doc_version_id
                        LEFT JOIN document d ON d.doc_id = dv.doc_id
                        WHERE s.tenant_id = :tenant_id AND s.kb_id = :kb_id
                          {doc_clause}
                        ORDER BY s.created_at DESC, s.suggestion_id
                        """
                    ),
                    params,
                )
                .mappings()
                .all()
            )
            result: list[dict[str, Any]] = []
            for row in rows:
                evidence = (
                    connection.execute(
                        text(
                            """
                            SELECT se.chunk_id, se.doc_version_id, se.support_score,
                                   se.validated, se.validation_id
                            FROM suggestion_evidence se
                            WHERE se.suggestion_id = :suggestion_id
                            ORDER BY se.chunk_id
                            """
                        ),
                        {"suggestion_id": row["suggestion_id"]},
                    )
                    .mappings()
                    .all()
                )
                result.append(
                    {
                        "suggestion_id": str(row["suggestion_id"]),
                        "kb_id": row["kb_id"],
                        "scope": row["scope"],
                        "doc_version_id": row["doc_version_id"],
                        "doc_id": (
                            str(
                                connection.execute(
                                    text(
                                        "SELECT doc_id FROM document_version "
                                        "WHERE doc_version_id = :id"
                                    ),
                                    {"id": row["doc_version_id"]},
                                ).scalar_one_or_none()
                            )
                            if row["doc_version_id"]
                            else None
                        ),
                        "question_text": row["question_text"],
                        "confidence": row["confidence"],
                        "state": row["state"],
                        "invalidated_at": (
                            str(row["invalidated_at"]) if row["invalidated_at"] else None
                        ),
                        "invalidated_reason": row["invalidated_reason"],
                        "created_at": str(row["created_at"]),
                        "job_id": row["job_id"],
                        "evidence": [
                            {
                                "chunk_id": str(item["chunk_id"]),
                                "doc_version_id": item["doc_version_id"],
                                "support_score": item["support_score"],
                                "validated": bool(item["validated"]),
                                "validation_id": item["validation_id"],
                            }
                            for item in evidence
                        ],
                    }
                )
            return result

    def ask_suggestion(
        self, *, tenant_id: str, actor_id: str, suggestion_id: str
    ) -> dict[str, Any] | None:
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text("SELECT * FROM suggestion WHERE suggestion_id = :id"),
                    {"id": suggestion_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            if row["state"] != "active":
                raise ValueError("suggestion_not_active")
            evidence = (
                connection.execute(
                    text(
                        "SELECT chunk_id FROM suggestion_evidence "
                        "WHERE suggestion_id = :id AND validated = true"
                    ),
                    {"id": suggestion_id},
                )
                .scalars()
                .all()
            )
            if not evidence:
                raise ValueError("suggestion_has_no_validated_evidence")
            kb_id = str(row["kb_id"])
            question = str(row["question_text"])
        return self.answering.ask(
            tenant_id=tenant_id,
            actor_id=actor_id,
            question=question,
            kb_ids=[kb_id],
            origin="suggestion",
            suggestion_id=suggestion_id,
        )
