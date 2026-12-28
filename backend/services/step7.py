"""Step 7 deferred ingestion, quality-review and raw-content operations."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Connection, text

from backend.db.approvals import ApprovalError, assert_approval_valid
from backend.db.audit import append_audit_event


class Step7Error(ValueError):
    """Business error translated to an API response by the Step 7 routes."""

    def __init__(self, code: str, detail: str, *, status_code: int = 409) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.status_code = status_code


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def release_quarantine(
    connection: Connection,
    *,
    tenant_id: str,
    actor_id: str,
    quarantine_id: str,
    approval_id: str,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    record = (
        connection.execute(
            text(
                "SELECT quarantine_id, state, approval_id FROM quarantine_record "
                "WHERE quarantine_id = :qid FOR UPDATE"
            ),
            {"qid": quarantine_id},
        )
        .mappings()
        .first()
    )
    if record is None:
        raise Step7Error("not_found", "quarantine record not found", status_code=404)
    if record["state"] != "open":
        raise Step7Error("quarantine_not_open", "quarantine record is not open")
    approval = (
        connection.execute(
            text(
                "SELECT approval_id, action_type, target_type, target_id, state, "
                "evidence_bundle_id, tenant_id FROM approval_request "
                "WHERE approval_id = :approval_id"
            ),
            {"approval_id": approval_id},
        )
        .mappings()
        .first()
    )
    if approval is None:
        raise Step7Error("approval_not_found", "approval request not found")
    if approval["tenant_id"] != tenant_id:
        raise Step7Error("approval_not_found", "approval request not found")
    bundle_id = approval["evidence_bundle_id"]
    if bundle_id is None:
        raise Step7Error("approval_evidence_missing", "approval has no evidence bundle")
    validated = connection.execute(
        text(
            "SELECT 1 FROM evidence_validation_record WHERE bundle_id = :bundle_id "
            "AND result = 'pass'"
        ),
        {"bundle_id": bundle_id},
    ).scalar_one_or_none()
    if validated is None:
        raise Step7Error(
            "approval_evidence_missing", "evidence bundle has no passing validation record"
        )
    try:
        assert_approval_valid(
            connection,
            approval_id=approval_id,
            action_type="quarantine_release",
            target_type="quarantine_record",
            target_id=quarantine_id,
            evidence_bundle_id=str(bundle_id),
        )
    except ApprovalError as exc:
        raise Step7Error("approval_invalid", str(exc), status_code=409) from exc
    connection.execute(
        text(
            "UPDATE quarantine_record SET state = 'released', resolved_by = :actor_id, "
            "approval_id = :approval_id, resolved_at = now() "
            "WHERE quarantine_id = :qid"
        ),
        {"actor_id": actor_id, "approval_id": approval_id, "qid": quarantine_id},
    )
    append_audit_event(
        connection,
        tenant_id=tenant_id,
        actor_id=actor_id,
        action="quarantine.release",
        object_type="quarantine_record",
        object_id=quarantine_id,
        outcome="released",
        approval_id=approval_id,
        correlation_id=correlation_id,
    )
    return {
        "quarantine_id": quarantine_id,
        "state": "released",
        "approval_id": approval_id,
        "resolved_by": actor_id,
    }


def create_answer_flag(
    connection: Connection,
    *,
    tenant_id: str,
    actor_id: str,
    answer_id: str,
    reason: str,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    answer = (
        connection.execute(
            text("SELECT answer_id FROM answer WHERE answer_id = :answer_id"),
            {"answer_id": answer_id},
        )
        .scalars()
        .first()
    )
    if answer is None:
        raise Step7Error("not_found", "answer not found", status_code=404)
    flag_id = _new_id("flag")
    connection.execute(
        text(
            "INSERT INTO answer_flag (flag_id, answer_id, tenant_id, actor_id, reason) "
            "VALUES (:flag_id, :answer_id, :tenant_id, :actor_id, :reason)"
        ),
        {
            "flag_id": flag_id,
            "answer_id": answer_id,
            "tenant_id": tenant_id,
            "actor_id": actor_id,
            "reason": reason.strip(),
        },
    )
    append_audit_event(
        connection,
        tenant_id=tenant_id,
        actor_id=actor_id,
        action="answer.flag.created",
        object_type="answer",
        object_id=answer_id,
        outcome="flagged",
        correlation_id=correlation_id,
    )
    return {
        "flag_id": flag_id,
        "answer_id": answer_id,
        "state": "open",
        "reason": reason.strip(),
    }


def create_claim_review(
    connection: Connection,
    *,
    tenant_id: str,
    reviewer_id: str,
    claim_id: str | None = None,
    answer_id: str | None = None,
    verdict: str,
    note: str | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    if claim_id is not None:
        row = (
            connection.execute(
                text("SELECT claim_id, answer_id FROM answer_claim WHERE claim_id = :claim_id"),
                {"claim_id": claim_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            raise Step7Error("not_found", "claim not found", status_code=404)
        answer_id = str(row["answer_id"])
    if answer_id is None:
        raise Step7Error("validation_error", "claim_id or answer_id is required", status_code=422)
    answer = (
        connection.execute(
            text("SELECT answer_id FROM answer WHERE answer_id = :answer_id"),
            {"answer_id": answer_id},
        )
        .scalars()
        .first()
    )
    if answer is None:
        raise Step7Error("not_found", "answer not found", status_code=404)
    review_id = _new_id("review")
    connection.execute(
        text(
            "INSERT INTO answer_claim_review (review_id, claim_id, answer_id, tenant_id, "
            "reviewer_id, verdict, note) VALUES (:review_id, :claim_id, :answer_id, "
            ":tenant_id, :reviewer_id, :verdict, :note)"
        ),
        {
            "review_id": review_id,
            "claim_id": claim_id,
            "answer_id": answer_id,
            "tenant_id": tenant_id,
            "reviewer_id": reviewer_id,
            "verdict": verdict,
            "note": note,
        },
    )
    append_audit_event(
        connection,
        tenant_id=tenant_id,
        actor_id=reviewer_id,
        action="claim.review.recorded",
        object_type="answer_claim" if claim_id else "answer",
        object_id=claim_id or answer_id,
        outcome="recorded",
        correlation_id=correlation_id,
    )
    return {
        "review_id": review_id,
        "claim_id": claim_id,
        "answer_id": answer_id,
        "verdict": verdict,
        "note": note,
    }


def list_quality_samples(
    connection: Connection,
    *,
    limit: int,
    offset: int,
) -> list[dict[str, Any]]:
    rows = (
        connection.execute(
            text(
                """
                SELECT f.flag_id, f.answer_id, f.reason, f.state, f.created_at,
                       q.question_text
                FROM answer_flag f
                JOIN answer a ON a.answer_id = f.answer_id
                JOIN question q ON q.request_id = a.request_id
                WHERE f.state = 'open'
                ORDER BY f.created_at, f.flag_id
                LIMIT :limit OFFSET :offset
                """
            ),
            {"limit": limit, "offset": offset},
        )
        .mappings()
        .all()
    )
    return [
        {
            "sample_id": str(row["flag_id"]),
            "flag_id": str(row["flag_id"]),
            "answer_id": str(row["answer_id"]),
            "question_text": str(row["question_text"]),
            "reason": str(row["reason"]),
            "state": str(row["state"]),
            "created_at": str(row["created_at"]),
        }
        for row in rows
    ]


def record_quality_verdict(
    connection: Connection,
    *,
    tenant_id: str,
    reviewer_id: str,
    sample_id: str,
    verdict: str,
    note: str | None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    flag = (
        connection.execute(
            text(
                "SELECT flag_id, answer_id, state FROM answer_flag "
                "WHERE flag_id = :flag_id FOR UPDATE"
            ),
            {"flag_id": sample_id},
        )
        .mappings()
        .first()
    )
    if flag is None:
        raise Step7Error("not_found", "quality review sample not found", status_code=404)
    if flag["state"] != "open":
        raise Step7Error("sample_not_open", "quality review sample is already resolved")
    review = create_claim_review(
        connection,
        tenant_id=tenant_id,
        reviewer_id=reviewer_id,
        answer_id=str(flag["answer_id"]),
        verdict=verdict,
        note=note,
        correlation_id=correlation_id,
    )
    connection.execute(
        text(
            "UPDATE answer_flag SET state = 'reviewed', resolved_at = now() "
            "WHERE flag_id = :flag_id"
        ),
        {"flag_id": sample_id},
    )
    return {"sample_id": sample_id, **review}


def active_raw_grant(
    connection: Connection,
    *,
    tenant_id: str,
    actor_id: str,
    answer_id: str,
) -> dict[str, Any] | None:
    context = (
        connection.execute(
            text(
                """
                SELECT a.request_id, a.raw_content_key_id
                FROM answer a WHERE a.answer_id = :answer_id
                """
            ),
            {"answer_id": answer_id},
        )
        .mappings()
        .first()
    )
    if context is None:
        raise Step7Error("not_found", "answer not found", status_code=404)
    kb_ids = [
        str(k)
        for k in connection.execute(
            text("SELECT kb_id FROM question_kb_scope WHERE request_id = :request_id"),
            {"request_id": context["request_id"]},
        )
        .scalars()
        .all()
    ]
    source_ids = [
        str(s)
        for s in connection.execute(
            text(
                """
                SELECT DISTINCT d.source_id
                FROM citation c
                JOIN document d ON d.doc_id = c.doc_id
                WHERE c.answer_id = :answer_id AND d.source_id IS NOT NULL
                """
            ),
            {"answer_id": answer_id},
        )
        .scalars()
        .all()
    ]
    grants = (
        connection.execute(
            text(
                """
                SELECT grant_id, scope_type, scope_id, expires_at
                FROM raw_content_grant
                WHERE tenant_id = :tenant_id AND actor_id = :actor_id
                  AND state = 'active' AND starts_at <= now() AND expires_at > now()
                ORDER BY expires_at DESC
                """
            ),
            {"tenant_id": tenant_id, "actor_id": actor_id},
        )
        .mappings()
        .all()
    )
    for grant in grants:
        if grant["scope_type"] == "tenant" and str(grant["scope_id"]) == tenant_id:
            return dict(grant)
        if grant["scope_type"] == "knowledge_base" and str(grant["scope_id"]) in kb_ids:
            return dict(grant)
        if grant["scope_type"] == "source" and str(grant["scope_id"]) in source_ids:
            return dict(grant)
    return None
