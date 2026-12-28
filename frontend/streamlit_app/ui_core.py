"""Pure UI state, accessibility and action-mapping helpers for the Streamlit slice."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

UI_STATES = (
    "loading",
    "empty",
    "ready",
    "error",
    "denied",
    "expired",
    "dependency_degraded",
    "conflict",
    "unsupported",
)

STATE_MATRIX: dict[str, dict[str, str]] = {
    "Overview": {
        "loading": "Checking /health, /ready and identity.",
        "empty": "No identity session; sign in with OIDC or configure the server-side dev session.",
        "ready": "API health, readiness and session summary are visible.",
        "error": "Health check failed; retry without exposing server internals.",
        "denied": "Session lacks access to the requested view.",
        "expired": "Session expired; reauthenticate or sign in again.",
        "dependency_degraded": "Database or API dependency is degraded; retry later.",
        "conflict": "Identity changed; refresh session metadata.",
        "unsupported": "Observability stack is not configured in this local slice.",
    },
    "Knowledge Bases": {
        "loading": "Loading authorised knowledge bases.",
        "empty": "No authorised knowledge bases.",
        "ready": "Knowledge bases and scoped actions are visible.",
        "error": "Knowledge-base request failed.",
        "denied": "Knowledge base is outside the authorised scope.",
        "expired": "Session expired; reauthenticate.",
        "dependency_degraded": "Database dependency degraded.",
        "conflict": "Knowledge base name conflicts with an existing item.",
        "unsupported": "Knowledge-base deletion is not implemented in this slice.",
    },
    "Documents & Upload": {
        "loading": "Loading documents and job state.",
        "empty": "No documents in the selected knowledge base.",
        "ready": "Documents, upload form and job progress are visible.",
        "error": "Document list or upload failed.",
        "denied": "Upload capability or KB scope denied.",
        "expired": "Session expired; reauthenticate.",
        "dependency_degraded": "Ingestion or dispatcher dependency degraded.",
        "conflict": "Duplicate document content or idempotency conflict.",
        "unsupported": "Bulk archive and bulk re-index are not implemented in this slice.",
    },
    "Document detail": {
        "loading": "Loading document versions, chunks and quarantine records.",
        "empty": "Document has no chunks yet.",
        "ready": "Versions, chunks, reindex, replace-version and release controls are visible.",
        "error": "Document detail request failed.",
        "denied": "Document is outside authorised KB scope.",
        "expired": "Session expired; reauthenticate.",
        "dependency_degraded": "Document dependency degraded.",
        "conflict": "Duplicate content or version conflict.",
        "unsupported": "Quarantine release requires an approved APR-07 request.",
    },
    "Ask & Answer": {
        "loading": "Submitting question and loading answer trace.",
        "empty": "No answer yet.",
        "ready": "Answer, claims, citations, abstention reason and conflict warning are visible.",
        "error": "Question request failed.",
        "denied": "Question scope is outside authorised KBs.",
        "expired": "Session expired; reauthenticate.",
        "dependency_degraded": "Answering provider is degraded.",
        "conflict": "Conflicting evidence detected; answer displays conflict banner.",
        "unsupported": "Raw prompt/response display requires an active raw-content grant.",
    },
    "Suggestions": {
        "loading": "Loading suggestions.",
        "empty": "No suggestions for this KB.",
        "ready": "Active suggestions and ask action are visible.",
        "error": "Suggestion request failed.",
        "denied": "Suggestion is outside authorised scope.",
        "expired": "Session expired; reauthenticate.",
        "dependency_degraded": "Suggestion dependency degraded.",
        "conflict": "Suggestion is stale and cannot be asked.",
        "unsupported": "No generation controls in this slice.",
    },
    "Sources": {
        "loading": "Loading source registry and status events.",
        "empty": "No sources registered.",
        "ready": "Source status, sync and approval-bound change state are visible.",
        "error": "Source request failed.",
        "denied": "Source management capability denied.",
        "expired": "Session expired; reauthenticate.",
        "dependency_degraded": "Fixture source store degraded.",
        "conflict": "Registry change requires approval or is already applied.",
        "unsupported": "Real network ingestion is not implemented; fixture sources only.",
    },
    "Evaluations": {
        "loading": "Loading evaluation run.",
        "empty": "No evaluation run selected.",
        "ready": "Evaluation metrics, gate and report summary are visible.",
        "error": "Evaluation request failed.",
        "denied": "Evaluation access denied.",
        "expired": "Session expired; reauthenticate.",
        "dependency_degraded": "Evaluation database degraded.",
        "conflict": "Evaluation run is outside tenant scope.",
        "unsupported": "Golden-set management is not implemented; fixture datasets only.",
    },
    "Approvals": {
        "loading": "Loading approval queue and detail.",
        "empty": "No approval requests visible for this identity.",
        "ready": "Binding, gates, evidence, quorum and decision controls are visible.",
        "error": "Approval request failed.",
        "denied": "Approval is not visible to this identity.",
        "expired": "Session expired or approval expired; reauthenticate/refresh.",
        "dependency_degraded": "Approval dependency degraded.",
        "conflict": "Approval binding mismatch or quorum not met.",
        "unsupported": "Withdraw is not enabled in this slice; server still enforces all checks.",
    },
    "Quality review": {
        "loading": "Loading quality-review samples.",
        "empty": "No open flagged answers.",
        "ready": "Flagged answers, claim reviews and verdict controls are visible.",
        "error": "Quality-review request failed.",
        "denied": "review_claims capability denied.",
        "expired": "Session expired; reauthenticate.",
        "dependency_degraded": "Quality store degraded.",
        "conflict": "Sample was already reviewed.",
        "unsupported": "Automated sampling policy is not implemented; open flags form the queue.",
    },
    "Audit": {
        "loading": "Loading audit events and chain verification.",
        "empty": "No audit events match the filter.",
        "ready": "Events, chain verification and anchors are visible.",
        "error": "Audit request failed.",
        "denied": "view_audit capability or auditor role denied.",
        "expired": "Session expired; reauthenticate.",
        "dependency_degraded": "Audit store degraded.",
        "conflict": "Audit chain mismatch reported; escalate to operator.",
        "unsupported": (
            "Redacted audit export is available; raw payload export requires approval "
            "and is not enabled in this slice."
        ),
    },
    "Operations": {
        "loading": "Loading health details, telemetry gaps, SLO status and metrics.",
        "empty": "No metrics or telemetry gaps for the current selection.",
        "ready": "Operations health, gaps, metrics and version registry are visible.",
        "error": "Operations request failed.",
        "denied": "view_operations or query_telemetry capability denied.",
        "expired": "Session expired; reauthenticate.",
        "dependency_degraded": "Telemetry exporter or database dependency degraded.",
        "conflict": "SLO policy is not configured; no invented burn-rate values.",
        "unsupported": (
            "Persistent metrics/log/trace store query is not wired in this slice; "
            "local runtime metrics only."
        ),
    },
    "Alerts": {
        "loading": "Loading alerts, transitions, dispositions and suppression manager.",
        "empty": "No alerts match the filter.",
        "ready": "Alerts, runbook links, transitions, dispositions and suppressions are visible.",
        "error": "Alert request failed.",
        "denied": "manage_alerts or approve.alert_suppression capability denied.",
        "expired": "Session expired; reauthenticate.",
        "dependency_degraded": "Alert store degraded.",
        "conflict": "Invalid transition or duplicate disposition; refresh state.",
        "unsupported": (
            "Auto-expiry evaluates on the server; no open-ended suppression is accepted."
        ),
    },
    "Incidents": {
        "loading": (
            "Loading incidents, timeline, annotations, corrective actions and evidence bundles."
        ),
        "empty": "No incidents match the filter.",
        "ready": "Incident detail, timeline, actions and evidence workbench are visible.",
        "error": "Incident/evidence request failed.",
        "denied": "manage_incidents, manage_evidence or export.evidence capability denied.",
        "expired": "Session expired; reauthenticate.",
        "dependency_degraded": "Incident or evidence store degraded.",
        "conflict": "Evidence bundle validation/export or transition conflict.",
        "unsupported": (
            "Raw evidence export requires an active raw-content grant and approval; "
            "redacted export only otherwise."
        ),
    },
    "Detection": {
        "loading": "Loading alert rules, baselines and configuration changes.",
        "empty": "No alert rules or baselines yet.",
        "ready": "Rules, baselines and approval-bound config changes are visible.",
        "error": "Detection configuration request failed.",
        "denied": "manage_alerts or manage_baselines capability denied.",
        "expired": "Session expired; reauthenticate.",
        "dependency_degraded": "Rule/baseline store degraded.",
        "conflict": "Rule change requires approved config change before enablement.",
        "unsupported": "PromQL store evaluation is not wired locally; runtime metrics only.",
    },
    "Releases & Rollbacks": {
        "loading": "Loading releases and rollback state.",
        "empty": "No releases or rollbacks recorded for this tenant.",
        "ready": "Release list, promotion, verification and rollback controls are visible.",
        "error": "Release or rollback request failed.",
        "denied": "Release/rollback capability or approval binding denied.",
        "expired": "Session expired; reauthenticate.",
        "dependency_degraded": "Release or evidence store degraded.",
        "conflict": "Approval required or release state changed; refresh before retrying.",
        "unsupported": "Bulk re-index is not implemented; no approved bulk action contract exists.",
    },
    "Config & Governance": {
        "loading": "Loading raw-content grants and governance controls.",
        "empty": "No raw-content grants visible.",
        "ready": "Raw-content grant request, view and revoke controls are visible.",
        "error": "Governance request failed.",
        "denied": "Approval/raw-content capability or ownership denied.",
        "expired": "Session expired; reauthenticate.",
        "dependency_degraded": "Approval or raw-content store degraded.",
        "conflict": "Grant state changed; refresh before revoking.",
        "unsupported": (
            "Config change/retention policy APIs remain Step 6 work; no policy values invented."
        ),
    },
}

ACTION_MAP: dict[str, dict[str, Any]] = {
    "list_releases": {"method": "GET", "path": "/api/v1/releases"},
    "create_release": {"method": "POST", "path": "/api/v1/releases", "approval_bound": True},
    "get_release": {"method": "GET", "path": "/api/v1/releases/{release_id}"},
    "verify_release": {"method": "POST", "path": "/api/v1/releases/{release_id}/verify"},
    "create_rollback": {"method": "POST", "path": "/api/v1/rollbacks", "approval_bound": True},
    "get_rollback": {"method": "GET", "path": "/api/v1/rollbacks/{rollback_id}"},
    "request_document_deletion": {
        "method": "POST",
        "path": "/api/v1/documents/{doc_id}/deletion-requests",
        "approval_bound": True,
    },
    "list_retention_policies": {"method": "GET", "path": "/api/v1/retention-policies"},
    "open_overview": {"method": "GET", "path": "/api/v1/me", "approval_bound": False},
    "list_knowledge_bases": {"method": "GET", "path": "/api/v1/knowledge-bases"},
    "create_knowledge_base": {"method": "POST", "path": "/api/v1/knowledge-bases"},
    "list_documents": {"method": "GET", "path": "/api/v1/knowledge-bases/{kb_id}/documents"},
    "upload_document": {"method": "POST", "path": "/api/v1/knowledge-bases/{kb_id}/documents"},
    "get_document": {"method": "GET", "path": "/api/v1/documents/{doc_id}"},
    "replace_document_version": {
        "method": "POST",
        "path": "/api/v1/documents/{doc_id}/versions",
    },
    "reindex_document": {"method": "POST", "path": "/api/v1/documents/{doc_id}/reindex"},
    "list_quarantine": {"method": "GET", "path": "/api/v1/quarantine"},
    "release_quarantine": {
        "method": "POST",
        "path": "/api/v1/quarantine/{quarantine_id}/release",
        "approval_bound": True,
        "server_checks": ["approval binding", "approved request", "evidence validation"],
    },
    "ask_question": {"method": "POST", "path": "/api/v1/questions"},
    "get_answer": {"method": "GET", "path": "/api/v1/answers/{answer_id}"},
    "flag_answer": {"method": "POST", "path": "/api/v1/answers/{answer_id}/flags"},
    "claim_review": {"method": "POST", "path": "/api/v1/claims/{claim_id}/reviews"},
    "list_quality_samples": {"method": "GET", "path": "/api/v1/quality-review/samples"},
    "quality_verdict": {
        "method": "POST",
        "path": "/api/v1/quality-review/samples/{sample_id}/verdict",
    },
    "list_suggestions": {
        "method": "GET",
        "path": "/api/v1/knowledge-bases/{kb_id}/suggestions",
    },
    "ask_suggestion": {"method": "POST", "path": "/api/v1/suggestions/{suggestion_id}/ask"},
    "list_sources": {"method": "GET", "path": "/api/v1/sources"},
    "sync_source": {"method": "POST", "path": "/api/v1/sources/{source_id}/sync"},
    "list_source_changes": {"method": "GET", "path": "/api/v1/source-registry-changes"},
    "create_source_change": {"method": "POST", "path": "/api/v1/source-registry-changes"},
    "apply_source_change": {
        "method": "POST",
        "path": "/api/v1/source-registry-changes/{change_id}/apply",
        "approval_bound": True,
        "server_checks": ["approval binding", "quorum", "expiry", "gates", "target snapshot"],
    },
    "get_evaluation": {"method": "GET", "path": "/api/v1/evaluations/{eval_run_id}"},
    "request_approval": {"method": "POST", "path": "/api/v1/approvals"},
    "list_approvals": {"method": "GET", "path": "/api/v1/approvals"},
    "get_approval": {"method": "GET", "path": "/api/v1/approvals/{approval_id}"},
    "get_approval_evidence": {
        "method": "GET",
        "path": "/api/v1/approvals/{approval_id}/evidence",
    },
    "reauthenticate": {"method": "POST", "path": "/api/v1/session/reauthenticate"},
    "decide_approval": {
        "method": "POST",
        "path": "/api/v1/approvals/{approval_id}/decisions",
        "approval_bound": True,
        "server_checks": [
            "reauthentication proof",
            "capability",
            "role",
            "quorum",
            "separation of duties",
            "gates",
            "evidence",
            "binding",
        ],
    },
    "list_audit_events": {"method": "GET", "path": "/api/v1/audit/events"},
    "audit_verifications": {
        "method": "GET",
        "path": "/api/v1/audit/verifications",
    },
    "audit_anchors": {"method": "GET", "path": "/api/v1/audit/anchors"},
    "request_raw_content_grant": {"method": "POST", "path": "/api/v1/raw-content-grants"},
    "get_raw_content_grant": {
        "method": "GET",
        "path": "/api/v1/raw-content-grants/{grant_id}",
    },
    "revoke_raw_content_grant": {
        "method": "POST",
        "path": "/api/v1/raw-content-grants/{grant_id}/revoke",
    },
    "health_details": {"method": "GET", "path": "/api/v1/health/details"},
    "operations_overview": {"method": "GET", "path": "/api/v1/operations/overview"},
    "metrics_query": {"method": "GET", "path": "/api/v1/metrics/query"},
    "telemetry_gaps": {"method": "GET", "path": "/api/v1/telemetry/gaps"},
    "slo_status": {"method": "GET", "path": "/api/v1/slo/status"},
    "list_artifacts": {"method": "GET", "path": "/api/v1/artifacts"},
    "get_artifact": {"method": "GET", "path": "/api/v1/artifacts/{artifact_id}"},
    "artifact_diff": {"method": "GET", "path": "/api/v1/artifact-diffs"},
    "withdraw_approval": {
        "method": "POST",
        "path": "/api/v1/approvals/{approval_id}/withdraw",
        "approval_bound": True,
        "server_checks": ["requester ownership", "pending state", "audit"],
    },
    "audit_export": {
        "method": "GET",
        "path": "/api/v1/audit/export",
        "approval_bound": True,
        "server_checks": ["export.evidence capability", "chain verification", "export audit"],
    },
    "create_evaluation_dataset": {"method": "POST", "path": "/api/v1/evaluation-datasets"},
    "run_evaluation": {"method": "POST", "path": "/api/v1/evaluations"},
    "get_evaluation_results": {
        "method": "GET",
        "path": "/api/v1/evaluations/{eval_run_id}/results",
    },
    "get_evaluation_report": {
        "method": "GET",
        "path": "/api/v1/evaluations/{eval_run_id}/report",
    },
    "list_alerts": {"method": "GET", "path": "/api/v1/alerts"},
    "get_alert": {"method": "GET", "path": "/api/v1/alerts/{alert_id}"},
    "transition_alert": {
        "method": "POST",
        "path": "/api/v1/alerts/{alert_id}/transitions",
        "server_checks": ["manage_alerts", "transition rules", "audit"],
    },
    "dispose_alert": {
        "method": "POST",
        "path": "/api/v1/alerts/{alert_id}/dispositions",
        "server_checks": ["manage_alerts", "reviewer uniqueness", "audit"],
    },
    "list_alert_rules": {"method": "GET", "path": "/api/v1/alert-rules"},
    "create_alert_rule": {
        "method": "POST",
        "path": "/api/v1/alert-rules",
        "approval_bound": True,
        "server_checks": ["manage_alerts", "APR-03 config change approval", "validation gate"],
    },
    "patch_alert_rule": {
        "method": "PATCH",
        "path": "/api/v1/alert-rules/{rule_id}",
        "approval_bound": True,
        "server_checks": ["manage_alerts", "APR-03 config change approval"],
    },
    "get_config_change": {"method": "GET", "path": "/api/v1/config-changes/{change_id}"},
    "apply_config_change": {
        "method": "POST",
        "path": "/api/v1/config-changes/{change_id}/apply",
        "approval_bound": True,
        "server_checks": ["manage_alerts", "approved binding", "audit"],
    },
    "list_baselines": {"method": "GET", "path": "/api/v1/baselines"},
    "create_baseline": {
        "method": "POST",
        "path": "/api/v1/baselines",
        "server_checks": ["manage_baselines", "immutable approved baseline", "audit"],
    },
    "list_suppressions": {"method": "GET", "path": "/api/v1/alert-suppressions"},
    "get_suppression": {"method": "GET", "path": "/api/v1/alert-suppressions/{suppression_id}"},
    "create_suppression": {
        "method": "POST",
        "path": "/api/v1/alert-suppressions",
        "approval_bound": True,
        "server_checks": ["approve.alert_suppression", "APR-04 approval", "mandatory expiry"],
    },
    "extend_suppression": {
        "method": "POST",
        "path": "/api/v1/alert-suppressions/{suppression_id}/extend",
        "approval_bound": True,
        "server_checks": ["fresh APR-04 approval", "mandatory expiry", "audit"],
    },
    "revoke_suppression": {
        "method": "POST",
        "path": "/api/v1/alert-suppressions/{suppression_id}/revoke",
        "server_checks": ["manage_alerts", "audit"],
    },
    "list_incidents": {"method": "GET", "path": "/api/v1/incidents"},
    "create_incident": {
        "method": "POST",
        "path": "/api/v1/incidents",
        "server_checks": ["manage_incidents", "origin integrity", "audit"],
    },
    "get_incident": {"method": "GET", "path": "/api/v1/incidents/{incident_id}"},
    "add_incident_annotation": {
        "method": "POST",
        "path": "/api/v1/incidents/{incident_id}/annotations",
        "server_checks": ["manage_incidents", "append-only", "timeline", "audit"],
    },
    "create_corrective_action": {
        "method": "POST",
        "path": "/api/v1/incidents/{incident_id}/corrective-actions",
        "server_checks": ["manage_incidents", "audit"],
    },
    "update_corrective_action": {
        "method": "PATCH",
        "path": "/api/v1/incidents/{incident_id}/corrective-actions/{action_id}",
        "server_checks": ["manage_incidents", "audit"],
    },
    "create_evidence_bundle": {
        "method": "POST",
        "path": "/api/v1/incidents/{incident_id}/evidence-bundles",
        "server_checks": ["manage_evidence", "audit"],
    },
    "get_evidence_bundle": {"method": "GET", "path": "/api/v1/evidence-bundles/{bundle_id}"},
    "add_evidence_item": {
        "method": "POST",
        "path": "/api/v1/evidence-bundles/{bundle_id}/items",
        "server_checks": ["manage_evidence", "pending/incomplete bundle only", "audit"],
    },
    "validate_evidence_bundle": {
        "method": "POST",
        "path": "/api/v1/evidence-bundles/{bundle_id}/validate",
        "server_checks": ["manage_evidence", "validated references", "immutability"],
    },
    "export_evidence_bundle": {
        "method": "POST",
        "path": "/api/v1/evidence-bundles/{bundle_id}/export",
        "approval_bound": True,
        "server_checks": ["export.evidence", "validated bundle", "raw approval/grant", "audit"],
    },
}


def parse_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def session_timer(me: dict[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
    """Derive the session warning/expiry state from /api/v1/me metadata."""
    now = now or datetime.now(UTC)
    session = me.get("session") or {}
    expires_raw = session.get("absolute_expires_at")
    warning_before = int(session.get("warning_before_seconds") or 0)
    if not expires_raw:
        return {"state": "expired", "remaining_seconds": 0, "message": "Session expired"}
    expires_at = parse_iso(str(expires_raw))
    remaining = max(0, int((expires_at - now).total_seconds()))
    if remaining <= 0:
        return {
            "state": "expired",
            "remaining_seconds": 0,
            "message": "Session expired — reauthenticate to continue.",
        }
    if warning_before and remaining <= warning_before:
        return {
            "state": "warning",
            "remaining_seconds": remaining,
            "message": f"Session expires in {remaining}s — save work and reauthenticate.",
        }
    return {
        "state": "normal",
        "remaining_seconds": remaining,
        "message": f"Session active for {remaining}s.",
    }


def display_answer(
    answer: dict[str, Any],
    claims: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build an answer view model with citation, abstention and conflict states."""
    status = str(answer.get("status") or "abstained")
    conflict = bool(answer.get("conflict_detected")) or bool(answer.get("conflicts"))
    reason_code = answer.get("reason_code") or answer.get("abstention_reason_code")
    citations = list(answer.get("citations") or [])
    claims_view = []
    for claim in claims or answer.get("claims") or []:
        claims_view.append(
            {
                "claim_id": claim.get("claim_id"),
                "claim_text": claim.get("claim_text") or claim.get("text"),
                "verdict": claim.get("verdict") or "unsupported",
                "evidence": [
                    {
                        "chunk_id": item.get("chunk_id"),
                        "citation_id": item.get("citation_id"),
                        "support_type": item.get("support_type"),
                    }
                    for item in (claim.get("evidence") or claim.get("answer_claim_evidence") or [])
                ],
            }
        )
    return {
        "answer_id": answer.get("answer_id"),
        "status": status,
        "answer_text": answer.get("answer_text") or "",
        "abstained": status == "abstained",
        "abstention_reason_code": reason_code if status == "abstained" else None,
        "abstention_reason": (
            "Answer withheld because the evidence was insufficient or ambiguous."
            if status == "abstained"
            else None
        ),
        "conflict": conflict,
        "conflict_message": (
            "Conflicting evidence was detected across sources; review citations "
            "before relying on the answer."
            if conflict
            else None
        ),
        "claims": claims_view,
        "citations": [
            {
                "citation_id": c.get("citation_id"),
                "doc_id": c.get("doc_id"),
                "doc_version_id": c.get("doc_version_id"),
                "chunk_id": c.get("chunk_id"),
                "char_start": c.get("char_start"),
                "char_end": c.get("char_end"),
                "snippet": c.get("snippet"),
                "source": c.get("source"),
                "licence_spdx": c.get("licence_spdx"),
            }
            for c in citations
        ],
        "raw_content_visible": False,
    }


def display_evidence(evidence: dict[str, Any] | None) -> dict[str, Any]:
    """Redaction-safe evidence display; raw payload fields are never surfaced."""
    if not evidence:
        return {"items": [], "state": "empty", "raw_content_included": False}
    return {
        "bundle_id": evidence.get("bundle_id"),
        "completeness_state": evidence.get("completeness_state"),
        "redaction_policy_version": evidence.get("redaction_policy_version"),
        "validation": evidence.get("validation"),
        "items": [
            {
                "item_id": item.get("item_id"),
                "item_type": item.get("item_type"),
                "ref_type": item.get("ref_type"),
                "ref_id": item.get("ref_id"),
                "digest": item.get("digest"),
                "validated": bool(item.get("validated")),
            }
            for item in (evidence.get("items") or [])
        ],
        "raw_content_included": False,
        "state": "ready",
    }


def decision_plan(
    approval: dict[str, Any],
    *,
    action: str,
    rationale: str,
    step_up_assertion: str,
) -> dict[str, Any]:
    """Describe the two server-checked steps for an approval decision."""
    errors = []
    if action not in ("approve", "reject"):
        errors.append("decision must be approve or reject")
    if not rationale.strip():
        errors.append("rationale is required")
    if not step_up_assertion.strip():
        errors.append("step-up assertion is required")
    if approval.get("state") != "pending":
        errors.append("approval is not pending")
    return {
        "ok": not errors,
        "errors": errors,
        "approval_id": approval.get("approval_id"),
        "steps": [
            {
                "action": "reauthenticate",
                "method": "POST",
                "path": "/api/v1/session/reauthenticate",
            },
            {
                "action": "decide_approval",
                "method": "POST",
                "path": f"/api/v1/approvals/{approval.get('approval_id')}/decisions",
            },
        ],
        "server_enforces": ACTION_MAP["decide_approval"]["server_checks"],
    }


def action_supported(action_name: str, openapi_paths: dict[str, Any]) -> bool:
    spec = ACTION_MAP.get(action_name)
    if spec is None:
        return False
    path_spec = openapi_paths.get(spec["path"])
    if not isinstance(path_spec, dict):
        return False
    return spec["method"].lower() in path_spec


def unsupported_gap_views() -> dict[str, str]:
    return {
        "Archive/restore": "Approved API exists but not wired into this slice.",
        "Incidents": "No incident API/service implemented in ITER-003 Steps 1-6.",
        "Config & Governance": "Config/retention/alert-rule APIs not implemented in this slice.",
        "Raw-content access UI": "API exists; raw display intentionally gated and omitted.",
        "Withdraw approval UI": (
            "Withdraw API not implemented; decision path remains server-checked."
        ),
    }


def sample_timestamp(minutes: int) -> str:
    return (datetime.now(UTC) + timedelta(minutes=minutes)).isoformat()
