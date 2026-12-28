"""Streamlit thin-client slice for Project 08 (ITER-003 Step 7).

The approved frontend technology is Streamlit. This local profile's approved
dependency lock does not include Streamlit, so runtime rendering is documented
as a Step 7 environment gap; the API client and pure UI state/action helpers
are tested directly. No token is rendered, put into URLs or persisted in
browser storage: the session token is read server-side from the process
environment and kept in this module's server-side session state only.
"""

from __future__ import annotations

import json
import os
from typing import Any

try:  # pragma: no cover - optional until Streamlit is installed by owner approval
    import streamlit as st
except ModuleNotFoundError:  # pragma: no cover
    st = None  # type: ignore[assignment]

from frontend.streamlit_app.api_client import ApiClient, ApiError, SessionExpiredError
from frontend.streamlit_app.oidc_auth import authorization_redirect_html, parse_oidc_callback
from frontend.streamlit_app.ui_core import (
    STATE_MATRIX,
    UI_STATES,
    display_answer,
    display_evidence,
    session_timer,
    unsupported_gap_views,
)


def _st() -> Any:
    if st is None:
        raise RuntimeError("Streamlit is not installed in the approved local dependency lock")
    return st


def _client() -> ApiClient:
    ui = _st()
    if "api_client" not in ui.session_state:
        ui.session_state["api_client"] = ApiClient(
            access_token=os.environ.get("RAG_UI_ACCESS_TOKEN")
        )
    return ui.session_state["api_client"]


def _state_block(view: str, state: str, detail: str | None = None) -> None:
    ui = _st()
    message = STATE_MATRIX[view][state]
    if detail:
        message = f"{message} ({detail})"
    if state in ("error", "denied", "expired", "conflict", "dependency_degraded"):
        ui.error(message)
    elif state in ("loading", "empty", "unsupported"):
        ui.info(message)
    else:
        ui.caption(message)


def _handle_error(view: str, exc: Exception) -> None:
    ui = _st()
    if isinstance(exc, SessionExpiredError):
        ui.session_state.pop("api_client", None)
        _state_block(view, "expired", exc.code)
    elif isinstance(exc, ApiError) and exc.status_code == 403:
        _state_block(view, "denied", exc.code)
    elif isinstance(exc, ApiError) and exc.status_code == 409:
        _state_block(view, "conflict", exc.code)
    elif isinstance(exc, ApiError) and exc.status_code in (400, 422):
        _state_block(view, "error", exc.code)
    else:
        _state_block(view, "dependency_degraded", getattr(exc, "code", None))


def _query_params() -> dict[str, Any]:
    ui = _st()
    try:
        return dict(ui.query_params)
    except Exception:
        return {}


def _clear_query_params() -> None:
    ui = _st()
    try:
        ui.query_params.clear()
    except Exception:
        try:
            ui.experimental_set_query_params()
        except Exception:
            return


def _handle_oidc_callback(client: ApiClient) -> bool:
    ui = _st()
    params = parse_oidc_callback(_query_params())
    if not (params["state"] or params["code"] or params["error"]):
        return False
    try:
        if params["error"]:
            raise ApiError(400, "oidc_error", "Identity provider returned an error")
        if not params["state"] or not params["code"]:
            raise ApiError(400, "oidc_callback_invalid", "OIDC callback is missing state or code")
        client.complete_oidc_login(state=params["state"], code=params["code"])
    except Exception as exc:
        _clear_query_params()
        _handle_error("Overview", exc)
        return False
    _clear_query_params()
    ui.success("Signed in with OIDC.")
    return True


def _session_sidebar() -> dict[str, Any] | None:
    ui = _st()
    client = _client()
    ui.sidebar.header("Session")
    if not client.has_token:
        _state_block("Overview", "empty")
        ui.sidebar.caption(
            "Sign in with OIDC using the server-side session flow, or set "
            "RAG_UI_ACCESS_TOKEN in the Streamlit server environment."
        )
        if ui.sidebar.button("Sign in with OIDC", key="oidc_login"):
            try:
                auth_url = client.start_oidc_login()
            except Exception as exc:
                _handle_error("Overview", exc)
            else:
                ui.markdown(
                    authorization_redirect_html(auth_url),
                    unsafe_allow_html=True,
                )
                if hasattr(ui, "stop"):
                    ui.stop()
        return None
    try:
        me = client.me()
    except Exception as exc:
        _handle_error("Overview", exc)
        return None
    timer = session_timer(me)
    ui.sidebar.write(f"Actor: {me.get('actor_id')}")
    ui.sidebar.write(f"Tenant: {me.get('tenant_id')}")
    ui.sidebar.write(f"Roles: {', '.join(me.get('roles') or [])}")
    if timer["state"] == "warning":
        ui.sidebar.warning(timer["message"])
    elif timer["state"] == "expired":
        ui.sidebar.error(timer["message"])
    else:
        ui.sidebar.caption(timer["message"])
    if client.uses_session_cookie and ui.sidebar.button("Sign out", key="oidc_logout"):
        try:
            client.logout()
        except Exception as exc:
            _handle_error("Overview", exc)
        else:
            ui.session_state.pop("api_client", None)
            if hasattr(ui, "rerun"):
                ui.rerun()
    return me


def _render_overview(client: ApiClient, me: dict[str, Any] | None) -> None:
    ui = _st()
    ui.header("Overview")
    try:
        health = client.health()
        ready = client.ready()
    except Exception as exc:
        _handle_error("Overview", exc)
        return
    _state_block("Overview", "ready")
    ui.write({"health": health, "ready": ready})
    if me:
        ui.json(me)


def _render_kbs(client: ApiClient) -> None:
    ui = _st()
    ui.header("Knowledge Bases")
    try:
        data = client.list_knowledge_bases()
    except Exception as exc:
        _handle_error("Knowledge Bases", exc)
        return
    items = data.get("items") or []
    if not items:
        _state_block("Knowledge Bases", "empty")
    else:
        _state_block("Knowledge Bases", "ready")
        ui.dataframe(items, width="stretch")
    with ui.form("kb_create"):
        ui.caption("Create a production knowledge base (server checks capability and scope).")
        name = ui.text_input("Name", key="kb_name")
        classification = ui.selectbox(
            "Data classification", ["production", "evaluation", "test"], key="kb_class"
        )
        if ui.form_submit_button("Create knowledge base"):
            try:
                ui.json(client.create_knowledge_base(name=name, data_classification=classification))
            except Exception as exc:
                _handle_error("Knowledge Bases", exc)


def _render_documents(client: ApiClient, kbs: list[dict[str, Any]]) -> None:
    ui = _st()
    ui.header("Documents & Upload")
    if not kbs:
        _state_block("Documents & Upload", "empty", "no KNOWLEDGE BASE")
        return
    labels = {f"{k['name']} ({k['kb_id']})": k["kb_id"] for k in kbs}
    selected = ui.selectbox("Knowledge base", list(labels), key="upload_kb")
    kb_id = labels[selected]
    try:
        docs = client.list_documents(kb_id)
    except Exception as exc:
        _handle_error("Documents & Upload", exc)
        return
    items = docs.get("items") or []
    if not items:
        _state_block("Documents & Upload", "empty")
    else:
        _state_block("Documents & Upload", "ready")
        ui.dataframe(items, width="stretch")
    with ui.form("document_upload"):
        ui.caption("Upload a document (multipart; no raw content is echoed back).")
        title = ui.text_input("Title", key="doc_title")
        doc_type = ui.text_input("Document type", value="guide", key="doc_type")
        uploaded = ui.file_uploader("File", key="doc_file")
        if ui.form_submit_button("Upload"):
            if uploaded is None:
                ui.error("Choose a file first.")
            else:
                try:
                    ui.json(
                        client.upload_document(
                            kb_id,
                            title=title,
                            doc_type=doc_type,
                            filename=uploaded.name,
                            content=uploaded.getvalue(),
                            content_type=uploaded.type or "application/octet-stream",
                        )
                    )
                except Exception as exc:
                    _handle_error("Documents & Upload", exc)


def _render_document_detail(client: ApiClient) -> None:
    ui = _st()
    ui.header("Document detail")
    doc_id = ui.text_input("Document id", key="detail_doc_id")
    if not doc_id:
        _state_block("Document detail", "empty")
        return
    try:
        doc = client.get_document(doc_id)
        if doc.get("current_version_id"):
            chunks = client.get_chunks(doc_id)
        else:
            # Quarantined/blocked documents have no active version yet; keep the
            # document and quarantine context visible instead of failing the view.
            chunks = {"doc_id": doc_id, "doc_version_id": None, "items": []}
        quarantine = client.list_quarantine()
    except Exception as exc:
        _handle_error("Document detail", exc)
        return
    ui.subheader("Versions and lifecycle")
    ui.json({"document": doc, "chunks": chunks})
    ui.subheader("Quarantine")
    q_items = quarantine.get("items") or []
    if not q_items:
        _state_block("Document detail", "empty", "no quarantine records")
    else:
        ui.dataframe(q_items, width="stretch")
        with ui.form("quarantine_release"):
            ui.caption(
                "Release requires an approved APR-07 request; the server validates "
                "binding and evidence."
            )
            qid = ui.text_input("Quarantine id", key="qid")
            approval_id = ui.text_input("Approval id", key="release_approval")
            if ui.form_submit_button("Release quarantine"):
                try:
                    ui.json(client.release_quarantine(qid, approval_id))
                except Exception as exc:
                    _handle_error("Document detail", exc)
    with ui.form("quarantine_release_request"):
        ui.caption(
            "Request a quarantine-release approval using a validated evidence bundle; "
            "approval remains a separate server-checked decision."
        )
        req_qid = ui.text_input("Quarantine id", key="req_qid")
        bundle_id = ui.text_input("Evidence bundle id", key="req_bundle")
        policy_version = ui.text_input("Approval policy version", key="req_policy")
        approvals = ui.number_input("Required approvals", min_value=1, value=1, key="req_q")
        expires = ui.text_input("Expires at (ISO-8601)", key="req_expires")
        reason = ui.text_area("Release reason", key="req_reason")
        if ui.form_submit_button("Request release approval"):
            try:
                ui.json(
                    client.request_quarantine_release_approval(
                        quarantine_id=req_qid,
                        evidence_bundle_id=bundle_id,
                        approval_policy_version=policy_version,
                        required_approvals=int(approvals),
                        expires_at=expires,
                        reason=reason,
                    )
                )
            except Exception as exc:
                _handle_error("Document detail", exc)
    with ui.form("version_replace"):
        ui.caption("Replace with a new version; prior versions are retained.")
        title = ui.text_input("Title", key="version_title")
        doc_type = ui.text_input("Document type", value="guide", key="version_doc_type")
        uploaded = ui.file_uploader("New version file", key="version_file")
        if ui.form_submit_button("Upload new version"):
            if uploaded is None:
                ui.error("Choose a file first.")
            else:
                try:
                    ui.json(
                        client.create_document_version(
                            doc_id,
                            title=title,
                            doc_type=doc_type,
                            filename=uploaded.name,
                            content=uploaded.getvalue(),
                            content_type=uploaded.type or "application/octet-stream",
                        )
                    )
                except Exception as exc:
                    _handle_error("Document detail", exc)
    if ui.button("Re-index document"):
        try:
            ui.json(client.reindex_document(doc_id))
        except Exception as exc:
            _handle_error("Document detail", exc)
    _state_block("Document detail", "ready")


def _render_ask(client: ApiClient, kbs: list[dict[str, Any]]) -> None:
    ui = _st()
    ui.header("Ask & Answer")
    if not kbs:
        _state_block("Ask & Answer", "empty")
        return
    labels = {f"{k['name']} ({k['kb_id']})": k["kb_id"] for k in kbs}
    selected = ui.multiselect("KB scope", list(labels), key="ask_scope")
    question = ui.text_area("Question", key="ask_question")
    if ui.button("Ask") and question.strip():
        try:
            result = client.ask_question(question, [labels[s] for s in selected])
        except Exception as exc:
            _handle_error("Ask & Answer", exc)
            return
        answer = result
        if result.get("answer_id"):
            try:
                payload = client.get_answer(str(result["answer_id"]))
                claims_payload = client.get_answer_claims(str(result["answer_id"]))
                answer = payload["answer"] if isinstance(payload.get("answer"), dict) else payload
                if payload.get("citations") is not None and "citations" not in answer:
                    answer = {**answer, "citations": payload.get("citations") or []}
                claims = (
                    claims_payload.get("claims")
                    or payload.get("claims")
                    or claims_payload.get("items")
                    or []
                )
                view = display_answer(answer, claims)
            except Exception as exc:
                _handle_error("Ask & Answer", exc)
                return
        else:
            view = display_answer(result)
        if view["conflict"]:
            ui.warning(view["conflict_message"])
        if view["abstained"]:
            ui.info(f"Abstained: {view['abstention_reason']} ({view['abstention_reason_code']})")
        else:
            ui.success(view["answer_text"])
        if view["claims"]:
            ui.subheader("Claims and evidence")
            ui.dataframe(view["claims"], width="stretch")
        if view["citations"]:
            ui.subheader("Citations")
            for citation in view["citations"]:
                with ui.expander(str(citation["citation_id"])):
                    ui.write(
                        {
                            "document": citation["doc_id"],
                            "version": citation["doc_version_id"],
                            "char_range": [citation["char_start"], citation["char_end"]],
                            "source": citation["source"],
                            "snippet": citation["snippet"],
                        }
                    )
        if view["answer_id"]:
            with ui.form("flag_answer"):
                reason = ui.text_input("Flag reason", key="flag_reason")
                if ui.form_submit_button("Flag answer for review"):
                    try:
                        ui.json(client.flag_answer(str(view["answer_id"]), reason))
                    except Exception as exc:
                        _handle_error("Ask & Answer", exc)
            for claim in view["claims"]:
                if claim.get("claim_id"):
                    with ui.form(f"claim_review_{claim['claim_id']}"):
                        verdict = ui.selectbox(
                            "Claim verdict",
                            ["supported", "unsupported", "citation_mismatch"],
                            key=f"cv_{claim['claim_id']}",
                        )
                        if ui.form_submit_button("Record claim review"):
                            try:
                                ui.json(client.create_claim_review(str(claim["claim_id"]), verdict))
                            except Exception as exc:
                                _handle_error("Ask & Answer", exc)


def _render_suggestions(client: ApiClient, kbs: list[dict[str, Any]]) -> None:
    ui = _st()
    ui.header("Suggestions")
    if not kbs:
        _state_block("Suggestions", "empty")
        return
    labels = {f"{k['name']} ({k['kb_id']})": k["kb_id"] for k in kbs}
    kb_id = labels[ui.selectbox("Knowledge base", list(labels), key="suggest_kb")]
    try:
        data = client.list_suggestions(kb_id)
    except Exception as exc:
        _handle_error("Suggestions", exc)
        return
    items = data.get("items") or []
    if not items:
        _state_block("Suggestions", "empty")
        return
    _state_block("Suggestions", "ready")
    for item in items:
        with ui.expander(str(item.get("question_text") or item.get("suggestion_id"))):
            ui.write(item)
            if item.get("state") == "active" and ui.button(
                "Ask suggestion", key=f"ask_sugg_{item['suggestion_id']}"
            ):
                try:
                    ui.json(client.ask_suggestion(str(item["suggestion_id"])))
                except Exception as exc:
                    _handle_error("Suggestions", exc)


def _render_sources(client: ApiClient) -> None:
    ui = _st()
    ui.header("Sources")
    try:
        sources = client.list_sources()
        changes = client.list_source_changes()
    except Exception as exc:
        _handle_error("Sources", exc)
        return
    items = sources.get("items") or []
    if not items:
        _state_block("Sources", "empty")
    else:
        _state_block("Sources", "ready")
        ui.dataframe(items, width="stretch")
        for item in items:
            if ui.button(f"Sync {item['name']}", key=f"sync_{item['source_id']}"):
                try:
                    ui.json(client.sync_source(str(item["source_id"])))
                except Exception as exc:
                    _handle_error("Sources", exc)
    ui.subheader("Approval-bound registry changes")
    ui.dataframe(changes.get("items") or [], width="stretch")
    with ui.form("source_change"):
        ui.caption("Create a source-registry change; apply requires a server-approved request.")
        source_id = ui.text_input("Source id (optional for add_source)", key="chg_source")
        change_type = ui.selectbox(
            "Change type",
            ["add_source", "enable", "disable", "version_boundary_update", "licence_update"],
            key="chg_type",
        )
        payload_text = ui.text_area("Payload JSON", value="{}", key="chg_payload")
        policy_version = ui.text_input("Approval policy version", key="chg_policy")
        approvals = ui.number_input("Required approvals", min_value=1, value=1, key="chg_q")
        gate_ids = ui.text_input("Gate ids (comma separated)", key="chg_gates")
        if ui.form_submit_button("Create change"):
            try:
                body = {
                    "source_id": source_id or None,
                    "change_type": change_type,
                    "payload": json.loads(payload_text or "{}"),
                    "approval_policy_version": policy_version,
                    "required_approvals": int(approvals),
                    "gate_ids": [g.strip() for g in gate_ids.split(",") if g.strip()],
                }
                ui.json(client.create_source_change(body))
            except Exception as exc:
                _handle_error("Sources", exc)
    change_id = ui.text_input("Change id to apply", key="apply_change_id")
    if ui.button("Apply approved change"):
        try:
            ui.json(client.apply_source_change(change_id))
        except Exception as exc:
            _handle_error("Sources", exc)


def _render_evaluations(client: ApiClient, kbs: list[dict[str, Any]]) -> None:
    ui = _st()
    ui.header("Evaluations")
    eval_id = ui.text_input("Evaluation run id", key="eval_id")
    if ui.button("Open evaluation") and eval_id:
        try:
            ui.json(client.get_evaluation(eval_id))
            ui.json(client.get_evaluation_results(eval_id))
        except Exception as exc:
            _handle_error("Evaluations", exc)
            return
        ui.caption("Evaluation reports are generated by the isolated rag_eval service.")
        _state_block("Evaluations", "ready")
    else:
        _state_block("Evaluations", "empty")
    kb_labels = {f"{k['name']} ({k['kb_id']})": k["kb_id"] for k in kbs}
    with ui.form("eval_dataset_create"):
        ui.caption("Create an evaluation dataset (fixture/synthetic data only; no golden claim).")
        name = ui.text_input("Dataset name", key="ds_name")
        version = ui.text_input("Dataset version", value="v1", key="ds_version")
        kind = ui.selectbox("Dataset kind", ["fixture", "golden", "benchmark"], key="ds_kind")
        kb_choice = ui.selectbox("KB (optional)", ["none"] + list(kb_labels), key="ds_kb")
        cases_json = ui.text_area(
            "Cases JSON",
            value='[{"question": "What is retention?", "expected_outcome": "answered"}]',
            key="ds_cases",
        )
        if ui.form_submit_button("Create evaluation dataset"):
            try:
                body = {
                    "name": name,
                    "version": version,
                    "kind": kind,
                    "kb_id": None if kb_choice == "none" else kb_labels[kb_choice],
                    "cases": json.loads(cases_json),
                }
                ui.json(client.create_evaluation_dataset(body))
            except Exception as exc:
                _handle_error("Evaluations", exc)
    with ui.form("eval_run_create"):
        ui.caption(
            "Start an evaluation run against an exact index version with explicit thresholds."
        )
        dataset_id = ui.text_input("Dataset id", key="run_dataset")
        index_version_id = ui.text_input("Index version id", key="run_index")
        run_kb = ui.selectbox("Knowledge base", list(kb_labels), key="run_kb")
        thresholds = ui.text_area("Gate thresholds JSON", value="{}", key="run_thresholds")
        mode = ui.selectbox("Mode", ["answer", "retrieval-only", "end-to-end"], key="run_mode")
        if ui.form_submit_button("Start evaluation"):
            try:
                body = {
                    "dataset_id": dataset_id,
                    "index_version_id": index_version_id,
                    "kb_id": kb_labels[run_kb],
                    "gate_thresholds": json.loads(thresholds),
                    "mode": mode,
                }
                ui.json(client.run_evaluation(body))
            except Exception as exc:
                _handle_error("Evaluations", exc)


def _render_quality(client: ApiClient) -> None:
    ui = _st()
    ui.header("Quality review")
    try:
        samples = client.list_quality_samples()
    except Exception as exc:
        _handle_error("Quality review", exc)
        return
    items = samples.get("items") or []
    if not items:
        _state_block("Quality review", "empty")
        return
    _state_block("Quality review", "ready")
    ui.dataframe(items, width="stretch")
    with ui.form("quality_verdict"):
        sample_id = ui.text_input("Sample id", key="qv_sample")
        verdict = ui.selectbox(
            "Verdict", ["supported", "unsupported", "citation_mismatch"], key="qv_verdict"
        )
        note = ui.text_area("Note", key="qv_note")
        if ui.form_submit_button("Record verdict"):
            try:
                ui.json(client.quality_verdict(sample_id, verdict, note or None))
            except Exception as exc:
                _handle_error("Quality review", exc)


def _render_approvals(client: ApiClient) -> None:
    ui = _st()
    ui.header("Approvals")
    state_filter = ui.selectbox(
        "State",
        ["all", "pending", "approved", "rejected", "expired", "invalidated"],
        key="apr_state",
    )
    try:
        data = client.list_approvals(None if state_filter == "all" else state_filter)
    except Exception as exc:
        _handle_error("Approvals", exc)
        return
    items = data.get("items") or []
    if not items:
        _state_block("Approvals", "empty")
        return
    _state_block("Approvals", "ready")
    ui.dataframe(items, width="stretch")
    choice = ui.selectbox(
        "Open approval", [f"{i['approval_id']} — {i['action_type']}" for i in items], key="apr_pick"
    )
    approval_id = choice.split(" — ")[0]
    try:
        approval = client.get_approval(approval_id)
        evidence = client.get_approval_evidence(approval_id)
    except Exception as exc:
        _handle_error("Approvals", exc)
        return
    ui.subheader("Binding, gates, quorum and decisions")
    ui.json(approval)
    ui.subheader("Evidence (redaction-safe)")
    ui.json(display_evidence(evidence))
    with ui.form("approval_decision"):
        ui.caption(
            "Re-authentication and approval checks are enforced server-side; "
            "the browser never stores tokens."
        )
        decision = ui.selectbox("Decision", ["approve", "reject"], key="dec_choice")
        rationale = ui.text_area("Rationale", key="dec_rationale")
        assertion = ui.text_input(
            "Step-up assertion (dev server-side session)", type="password", key="step_up"
        )
        if ui.form_submit_button("Reauthenticate and submit decision"):
            try:
                reauth = client.reauthenticate(approval_id, assertion)
                result = client.decide_approval(
                    approval_id, decision, rationale, str(reauth["step_up_id"])
                )
                ui.json(result)
            except Exception as exc:
                _handle_error("Approvals", exc)
    with ui.form("approval_withdraw"):
        ui.caption(
            "Withdraw a pending request you own; server checks requester ownership and state."
        )
        withdraw_reason = ui.text_input("Withdrawal reason", key="withdraw_reason")
        if ui.form_submit_button("Withdraw request"):
            try:
                ui.json(client.withdraw_approval(approval_id, withdraw_reason))
            except Exception as exc:
                _handle_error("Approvals", exc)


def _render_audit(client: ApiClient) -> None:
    ui = _st()
    ui.header("Audit")
    try:
        events = client.list_audit_events(limit=50)
        verification = client.audit_verifications()
        anchors = client.audit_anchors()
    except Exception as exc:
        _handle_error("Audit", exc)
        return
    items = events.get("items") or []
    if not items:
        _state_block("Audit", "empty")
    else:
        _state_block("Audit", "ready")
        ui.dataframe(items, width="stretch")
    ui.subheader("Chain verification")
    current = verification.get("current") or {}
    if current.get("result") == "mismatch":
        _state_block("Audit", "conflict")
    else:
        ui.json(current)
    ui.subheader("Head anchors")
    ui.dataframe(anchors.get("items") or [], width="stretch")
    ui.subheader("Redacted audit export")
    with ui.form("audit_export"):
        action_filter = ui.text_input("Action filter (optional)", key="export_action")
        if ui.form_submit_button("Export redacted audit"):
            try:
                exported = client.audit_export(
                    **({"action": action_filter} if action_filter else {})
                )
                ui.json(
                    {
                        "format": exported.get("format"),
                        "redacted": exported.get("redacted"),
                        "export_event_id": exported.get("export_event_id"),
                        "chain": exported.get("chain"),
                    }
                )
                ui.dataframe(exported.get("items") or [], width="stretch")
            except Exception as exc:
                _handle_error("Audit", exc)


def _render_operations(client: ApiClient) -> None:
    ui = _st()
    ui.header("Operations")
    try:
        health = client.health_details()
        overview = client.operations_overview()
        gaps = client.telemetry_gaps()
        slo = client.slo_status()
    except Exception as exc:
        _handle_error("Operations", exc)
        return
    _state_block("Operations", "ready")
    ui.subheader("Service health")
    ui.json(health)
    ui.subheader("Operations overview (tenant-scoped, partial payload)")
    ui.json(overview)
    ui.subheader("SLO status")
    if slo.get("status") == "not_configured":
        _state_block("Operations", "conflict", str(slo.get("reason")))
    else:
        ui.json(slo)
    ui.subheader("Telemetry gaps")
    ui.dataframe(gaps.get("items") or [], width="stretch")
    ui.subheader("Metrics query")
    with ui.form("metrics_query"):
        metric_name = ui.text_input("Metric name (optional)", key="metrics_name")
        if ui.form_submit_button("Query metrics"):
            try:
                result = client.metrics_query(metric_name or None)
                ui.json(result)
                rows = []
                for item in result.get("items") or []:
                    value = item.get("value")
                    if isinstance(value, (int, float)):
                        rows.append({"metric": item["name"], "value": float(value)})
                if rows:
                    try:
                        import plotly.graph_objects as go
                    except ModuleNotFoundError:
                        ui.caption("Plotly is not installed; tabular metrics only.")
                    else:
                        figure = go.Figure(
                            data=[
                                go.Bar(
                                    x=[row["metric"] for row in rows],
                                    y=[row["value"] for row in rows],
                                )
                            ]
                        )
                        figure.update_layout(title="Local runtime metrics")
                        ui.plotly_chart(figure, width="stretch")
            except Exception as exc:
                _handle_error("Operations", exc)
    ui.subheader("Version registry")
    try:
        artifacts = client.list_artifacts()
        ui.dataframe(artifacts.get("items") or [], width="stretch")
    except Exception as exc:
        _handle_error("Operations", exc)
    with ui.form("artifact_diff"):
        left = ui.text_input("Left artifact id", key="diff_left")
        right = ui.text_input("Right artifact id", key="diff_right")
        if ui.form_submit_button("Show version diff"):
            try:
                ui.json(client.artifact_diff(left, right))
            except Exception as exc:
                _handle_error("Operations", exc)


def _render_governance(client: ApiClient) -> None:
    ui = _st()
    ui.header("Config & Governance")
    ui.caption(
        "Raw-content grant lifecycle (APR-06); config-change/retention policy APIs remain "
        "later-step work and no policy values are invented."
    )
    with ui.form("raw_grant_request"):
        scope_type = ui.selectbox(
            "Scope type", ["tenant", "knowledge_base", "source"], key="grant_scope_type"
        )
        scope_id = ui.text_input("Scope id", key="grant_scope_id")
        purpose = ui.text_input("Purpose", key="grant_purpose")
        expires_at = ui.text_input("Expires at (ISO-8601)", key="grant_expires")
        policy_version = ui.text_input("Approval policy version", key="grant_policy")
        approvals = ui.number_input("Required approvals", min_value=1, value=1, key="grant_q")
        roles = ui.text_input("Required roles (comma separated)", key="grant_roles")
        if ui.form_submit_button("Request raw-content grant"):
            try:
                ui.json(
                    client.request_raw_content_grant(
                        {
                            "scope_type": scope_type,
                            "scope_id": scope_id,
                            "purpose": purpose,
                            "expires_at": expires_at,
                            "approval_policy_version": policy_version,
                            "required_approvals": int(approvals),
                            "required_roles": [
                                item.strip() for item in roles.split(",") if item.strip()
                            ],
                        }
                    )
                )
            except Exception as exc:
                _handle_error("Config & Governance", exc)
    grant_id = ui.text_input("Grant id", key="lookup_grant_id")
    if ui.button("View raw-content grant"):
        try:
            ui.json(client.get_raw_content_grant(grant_id))
            _state_block("Config & Governance", "ready")
        except Exception as exc:
            _handle_error("Config & Governance", exc)
    if ui.button("Revoke raw-content grant"):
        try:
            ui.json(client.revoke_raw_content_grant(grant_id))
        except Exception as exc:
            _handle_error("Config & Governance", exc)


def _render_alerts(client: ApiClient) -> None:
    ui = _st()
    ui.header("Alerts")
    try:
        alerts = client.list_alerts()
    except Exception as exc:
        _handle_error("Alerts", exc)
        return
    items = alerts.get("items") or []
    ui.dataframe(items, width="stretch")
    if not items:
        _state_block("Alerts", "empty")
    alert_id = ui.text_input("Alert id", key="alert_detail_id")
    if ui.button("Open alert") and alert_id:
        try:
            ui.json(client.get_alert(alert_id))
            _state_block("Alerts", "ready")
        except Exception as exc:
            _handle_error("Alerts", exc)
    with ui.form("alert_transition"):
        ui.caption("Lifecycle transitions are server-validated and append-only audited.")
        target = ui.selectbox(
            "Transition", ["acknowledged", "investigating", "resolved", "closed"], key="alert_to"
        )
        note = ui.text_input("Transition note", key="alert_note")
        if ui.form_submit_button("Apply transition"):
            try:
                ui.json(client.transition_alert(alert_id, target, note or None))
            except Exception as exc:
                _handle_error("Alerts", exc)
    with ui.form("alert_disposition"):
        ui.caption("Disposition: true positive / false positive / benign with cause category.")
        label = ui.selectbox(
            "Disposition", ["true_positive", "false_positive", "benign"], key="disp_label"
        )
        cause = ui.text_input("Cause category", key="disp_cause")
        disp_note = ui.text_input("Disposition note", key="disp_note")
        if ui.form_submit_button("Record disposition"):
            try:
                ui.json(client.dispose_alert(alert_id, label, cause, disp_note or None))
            except Exception as exc:
                _handle_error("Alerts", exc)
    ui.subheader("Suppression manager (mandatory expiry)")
    try:
        suppressions = client.list_suppressions()
        ui.dataframe(suppressions.get("items") or [], width="stretch")
    except Exception as exc:
        _handle_error("Alerts", exc)
    with ui.form("suppression_create"):
        ui.caption("Creates an APR-04 approval request; no open-ended suppression is accepted.")
        scope_type = ui.selectbox("Scope type", ["rule", "service", "alert"], key="sup_scope")
        scope_id = ui.text_input("Scope id", key="sup_scope_id")
        justification = ui.text_input("Justification", key="sup_reason")
        starts_at = ui.text_input("Starts at (ISO-8601)", key="sup_start")
        expires_at = ui.text_input("Expires at (ISO-8601)", key="sup_expires")
        policy = ui.text_input("Approval policy version", key="sup_policy")
        approvals = ui.number_input("Required approvals", min_value=1, value=1, key="sup_q")
        roles = ui.text_input("Required roles (comma separated)", key="sup_roles")
        if ui.form_submit_button("Request suppression"):
            try:
                ui.json(
                    client.create_suppression(
                        {
                            "scope_type": scope_type,
                            "scope_id": scope_id,
                            "justification": justification,
                            "starts_at": starts_at,
                            "expires_at": expires_at,
                            "approval_policy_version": policy,
                            "required_approvals": int(approvals),
                            "required_roles": [
                                item.strip() for item in roles.split(",") if item.strip()
                            ],
                        }
                    )
                )
            except Exception as exc:
                _handle_error("Alerts", exc)
    suppression_id = ui.text_input("Suppression id", key="sup_id")
    if ui.button("View suppression") and suppression_id:
        try:
            ui.json(client.get_suppression(suppression_id))
        except Exception as exc:
            _handle_error("Alerts", exc)
    with ui.form("suppression_extend"):
        ui.caption("Extension creates a fresh APR-04 approval request and new suppression window.")
        new_expiry = ui.text_input("New expires at (ISO-8601)", key="sup_new_expiry")
        ext_reason = ui.text_input("Extension justification", key="sup_ext_reason")
        ext_policy = ui.text_input("Approval policy version", key="sup_ext_policy")
        ext_approvals = ui.number_input("Required approvals", min_value=1, value=1, key="sup_ext_q")
        ext_roles = ui.text_input("Required roles (comma separated)", key="sup_ext_roles")
        if ui.form_submit_button("Request extension"):
            try:
                ui.json(
                    client.extend_suppression(
                        suppression_id,
                        {
                            "new_expires_at": new_expiry,
                            "justification": ext_reason,
                            "approval_policy_version": ext_policy,
                            "required_approvals": int(ext_approvals),
                            "required_roles": [
                                item.strip() for item in ext_roles.split(",") if item.strip()
                            ],
                        },
                    )
                )
            except Exception as exc:
                _handle_error("Alerts", exc)
    revoke_reason = ui.text_input("Revocation reason", key="sup_revoke_reason")
    if ui.button("Revoke suppression") and suppression_id:
        try:
            ui.json(client.revoke_suppression(suppression_id, revoke_reason))
        except Exception as exc:
            _handle_error("Alerts", exc)


def _render_detection(client: ApiClient) -> None:
    ui = _st()
    ui.header("Detection rules & baselines")
    try:
        rules = client.list_alert_rules()
        ui.subheader("Alert rules")
        ui.dataframe(rules.get("items") or [], width="stretch")
        baselines = client.list_baselines()
        ui.subheader("Approved baselines")
        ui.dataframe(baselines.get("items") or [], width="stretch")
    except Exception as exc:
        _handle_error("Detection", exc)
        return
    with ui.form("rule_create"):
        ui.caption(
            "Rule changes require APR-03 config-change approval; rules stay disabled until applied."
        )
        signal = ui.text_input("Signal / metric", key="rule_signal")
        rule_type = ui.selectbox("Rule type", ["threshold", "baseline", "trend"], key="rule_type")
        policy = ui.text_area(
            "Threshold policy JSON (service/runbook_link required)",
            value='{"operator": ">=", "threshold": 1, "service": "rag-api", '
            '"runbook_link": "https://runbooks.example.test/rag"}',
            key="rule_policy",
        )
        window = ui.number_input("Window seconds", min_value=1, value=300, key="rule_window")
        severity = ui.selectbox(
            "Severity", ["critical", "high", "medium", "low", "info"], key="rule_severity"
        )
        policy_version = ui.text_input("Approval policy version", key="rule_policy_version")
        approvals = ui.number_input("Required approvals", min_value=1, value=1, key="rule_q")
        roles = ui.text_input("Required roles (comma separated)", key="rule_roles")
        expires_at = ui.text_input("Approval expires at (ISO-8601)", key="rule_expires")
        environment = ui.selectbox(
            "Environment", ["development", "staging", "production"], key="rule_env"
        )
        if ui.form_submit_button("Request rule change"):
            try:
                ui.json(
                    client.create_alert_rule(
                        {
                            "signal": signal,
                            "rule_type": rule_type,
                            "threshold_policy": json.loads(policy),
                            "window_seconds": int(window),
                            "severity": severity,
                            "approval_policy_version": policy_version,
                            "required_approvals": int(approvals),
                            "required_roles": [
                                item.strip() for item in roles.split(",") if item.strip()
                            ],
                            "expires_at": expires_at,
                            "environment": environment,
                        }
                    )
                )
            except Exception as exc:
                _handle_error("Detection", exc)
    with ui.form("baseline_create"):
        ui.caption("Approved baselines are immutable; metrics must be explicit and measured.")
        service = ui.text_input("Service", key="base_service")
        env = ui.selectbox("Environment", ["development", "staging", "production"], key="base_env")
        workload = ui.text_input("Workload ref", key="base_workload")
        version_scope = ui.text_input("Version scope JSON", value="{}", key="base_scope")
        metrics = ui.text_area(
            "Metrics JSON", value='{"rag.http.server.requests": 1.0}', key="base_metrics"
        )
        if ui.form_submit_button("Create approved baseline"):
            try:
                ui.json(
                    client.create_baseline(
                        {
                            "service": service,
                            "environment": env,
                            "version_scope": json.loads(version_scope),
                            "workload_ref": workload,
                            "metrics": json.loads(metrics),
                        }
                    )
                )
            except Exception as exc:
                _handle_error("Detection", exc)
    ui.subheader("Config change apply")
    change_id = ui.text_input("Config change id", key="cfg_change_id")
    if ui.button("Open config change") and change_id:
        try:
            ui.json(client.get_config_change(change_id))
        except Exception as exc:
            _handle_error("Detection", exc)
    if ui.button("Apply approved config change") and change_id:
        try:
            ui.json(client.apply_config_change(change_id))
        except Exception as exc:
            _handle_error("Detection", exc)


def _render_incidents(client: ApiClient) -> None:
    ui = _st()
    ui.header("Incidents & evidence")
    try:
        incidents = client.list_incidents()
        ui.dataframe(incidents.get("items") or [], width="stretch")
        if not incidents.get("items"):
            _state_block("Incidents", "empty")
    except Exception as exc:
        _handle_error("Incidents", exc)
        return
    incident_id = ui.text_input("Incident id", key="incident_id")
    if ui.button("Open incident") and incident_id:
        try:
            detail = client.get_incident(incident_id)
            ui.json(detail)
            _state_block("Incidents", "ready")
            timeline = detail.get("timeline") or []
            if timeline:
                try:
                    import plotly.graph_objects as go

                    figure = go.Figure(
                        data=[
                            go.Scatter(
                                x=[item["occurred_at"] for item in timeline],
                                y=[item["event_type"] for item in timeline],
                                mode="markers",
                                marker={"size": 10},
                            )
                        ]
                    )
                    figure.update_layout(title="Incident timeline events")
                    ui.plotly_chart(figure, width="stretch")
                except ModuleNotFoundError:
                    ui.caption("Plotly is not installed; timeline table shown above.")
        except Exception as exc:
            _handle_error("Incidents", exc)
    with ui.form("incident_create"):
        ui.caption("Create an incident; alert_triggered requires at least one linked alert id.")
        title = ui.text_input("Title", key="inc_title")
        severity = ui.selectbox(
            "Severity", ["critical", "high", "medium", "low", "info"], key="inc_sev"
        )
        origin = ui.selectbox(
            "Origin", ["manually_reported", "system_detected", "alert_triggered"], key="inc_origin"
        )
        alert_ids = ui.text_input("Alert ids (comma separated)", key="inc_alerts")
        services = ui.text_input("Affected services (comma separated)", key="inc_services")
        impact = ui.text_area("Impact summary", key="inc_impact")
        if ui.form_submit_button("Create incident"):
            try:
                body = {
                    "title": title,
                    "severity": severity,
                    "origin": origin,
                    "alert_ids": [x.strip() for x in alert_ids.split(",") if x.strip()],
                    "services": [{"service": x.strip()} for x in services.split(",") if x.strip()],
                    "impact_summary": impact or None,
                }
                ui.json(client.create_incident(body))
            except Exception as exc:
                _handle_error("Incidents", exc)
    with ui.form("incident_annotation"):
        ui.caption("Annotations are append-only and added to the ordered timeline.")
        note_type = ui.selectbox(
            "Note type",
            ["finding", "root_cause", "contributing_factor", "impact"],
            key="ann_type",
        )
        note_body = ui.text_area("Annotation body", key="ann_body")
        if ui.form_submit_button("Add annotation"):
            try:
                ui.json(
                    client.add_incident_annotation(
                        incident_id, {"note_type": note_type, "body": note_body}
                    )
                )
            except Exception as exc:
                _handle_error("Incidents", exc)
    with ui.form("incident_corrective_action"):
        ui.caption("Corrective/preventive actions have an owner and tracked state.")
        description = ui.text_input("Action description", key="act_desc")
        owner = ui.text_input("Owner actor id", key="act_owner")
        if ui.form_submit_button("Create corrective action"):
            try:
                ui.json(
                    client.create_corrective_action(
                        incident_id,
                        {"description": description, "owner_actor_id": owner},
                    )
                )
            except Exception as exc:
                _handle_error("Incidents", exc)
    action_id = ui.text_input("Corrective action id", key="act_id")
    action_state = ui.selectbox(
        "Action state", ["in_progress", "done", "verified", "dismissed"], key="act_state"
    )
    if ui.button("Update corrective action") and incident_id and action_id:
        try:
            ui.json(
                client.update_corrective_action(incident_id, action_id, {"state": action_state})
            )
        except Exception as exc:
            _handle_error("Incidents", exc)
    ui.subheader("Evidence bundles")
    with ui.form("evidence_bundle_create"):
        ui.caption("Validated bundles are immutable; export requires a validated bundle.")
        policy_version = ui.text_input("Redaction policy version", key="evb_policy")
        if ui.form_submit_button("Create evidence bundle"):
            try:
                ui.json(
                    client.create_evidence_bundle(
                        incident_id, {"redaction_policy_version": policy_version}
                    )
                )
            except Exception as exc:
                _handle_error("Incidents", exc)
    bundle_id = ui.text_input("Evidence bundle id", key="evb_id")
    if ui.button("Open evidence bundle") and bundle_id:
        try:
            ui.json(client.get_evidence_bundle(bundle_id))
        except Exception as exc:
            _handle_error("Incidents", exc)
    with ui.form("evidence_item_add"):
        ui.caption("Add a permitted validated reference while the bundle is pending.")
        item_type = ui.selectbox(
            "Item type",
            ["audit_event", "config_change", "approval_record", "stored_object"],
            key="evi_type",
        )
        ref_type = ui.text_input("Reference type", key="evi_ref_type")
        ref_id = ui.text_input("Reference id", key="evi_ref_id")
        digest = ui.text_input("Digest (optional)", key="evi_digest")
        if ui.form_submit_button("Add evidence item"):
            try:
                ui.json(
                    client.add_evidence_item(
                        bundle_id,
                        {
                            "item_type": item_type,
                            "ref_type": ref_type,
                            "ref_id": ref_id,
                            "digest": digest or None,
                        },
                    )
                )
            except Exception as exc:
                _handle_error("Incidents", exc)
    if ui.button("Validate evidence bundle") and bundle_id:
        try:
            ui.json(client.validate_evidence_bundle(bundle_id))
        except Exception as exc:
            _handle_error("Incidents", exc)
    with ui.form("evidence_export"):
        ui.caption("Redacted export by default; raw export needs approval_id and active grant_id.")
        policy_version = ui.text_input(
            "Export redaction policy version (optional)", key="export_policy"
        )
        include_raw = ui.checkbox("Include raw content (requires approval/grant)", key="export_raw")
        approval_id = ui.text_input("Raw approval id (optional)", key="export_approval")
        grant_id = ui.text_input("Raw grant id (optional)", key="export_grant")
        if ui.form_submit_button("Export evidence"):
            try:
                ui.json(
                    client.export_evidence_bundle(
                        bundle_id,
                        {
                            "redaction_policy_version": policy_version or None,
                            "include_raw_content": bool(include_raw),
                            "approval_id": approval_id or None,
                            "grant_id": grant_id or None,
                        },
                    )
                )
            except Exception as exc:
                _handle_error("Incidents", exc)


def _render_releases(client: ApiClient) -> None:
    ui = _st()
    ui.header("Releases & Rollbacks")
    try:
        items = client.list_releases().get("items") or []
        state = "ready" if items else "empty"
        _state_block("Releases & Rollbacks", state)
        ui.json(items)
    except Exception as exc:
        _handle_error("Releases & Rollbacks", exc)
        return
    with ui.form("create_release"):
        ui.subheader("Request promotion")
        candidate_id = ui.text_input("Release candidate id", key="rel_candidate")
        environment = ui.selectbox(
            "Environment", ["development", "staging", "production"], key="rel_env"
        )
        stage = ui.text_input("Stage (optional)", key="rel_stage")
        policy_version = ui.text_input("Approval policy version", key="rel_policy")
        required = ui.number_input(
            "Required approvals", min_value=1, max_value=5, value=1, key="rel_req"
        )
        expires = ui.text_input("Approval expiry (ISO8601)", key="rel_exp")
        if ui.form_submit_button("Request release"):
            body: dict[str, Any] = {
                "candidate_id": candidate_id,
                "environment": environment,
                "stage": stage or None,
                "approval_policy_version": policy_version,
                "required_approvals": int(required),
                "expires_at": expires,
            }
            try:
                ui.json(client.create_release(body))
            except Exception as exc:
                _handle_error("Releases & Rollbacks", exc)
    with ui.form("verify_release"):
        ui.subheader("Verify deployment (read-only probes)")
        release_id = ui.text_input("Release id", key="verify_release_id")
        if ui.form_submit_button("Run verification"):
            try:
                ui.json(
                    client.verify_release(
                        release_id,
                        {
                            "checks": [{"name": "operator_attestation", "passed": True}],
                            "include_read_only_probes": True,
                        },
                    )
                )
            except Exception as exc:
                _handle_error("Releases & Rollbacks", exc)
    with ui.form("request_rollback"):
        ui.subheader("Request rollback")
        source = ui.text_input("Release id", key="rb_source")
        target = ui.text_input("Known-good target release id", key="rb_target")
        policy_version = ui.text_input("Approval policy version", key="rb_policy")
        required = ui.number_input(
            "Required approvals", min_value=1, max_value=5, value=2, key="rb_req"
        )
        expires = ui.text_input("Approval expiry (ISO8601)", key="rb_exp")
        if ui.form_submit_button("Request rollback"):
            try:
                ui.json(
                    client.create_rollback(
                        {
                            "release_id": source,
                            "target_release_id": target,
                            "approval_policy_version": policy_version,
                            "required_approvals": int(required),
                            "expires_at": expires,
                        }
                    )
                )
            except Exception as exc:
                _handle_error("Releases & Rollbacks", exc)


def main() -> None:
    ui = _st()
    ui.set_page_config(page_title="RAG Pipeline Operations", layout="wide")
    ui.title("RAG Pipeline Performance Monitoring")
    with ui.expander("Implemented UI states and documented gaps"):
        ui.write({"states": list(UI_STATES), "views": sorted(STATE_MATRIX)})
        ui.json(unsupported_gap_views())
    client = _client()
    _handle_oidc_callback(client)
    me = _session_sidebar()
    page = ui.sidebar.radio(
        "View",
        [
            "Overview",
            "Knowledge Bases",
            "Documents & Upload",
            "Document detail",
            "Ask & Answer",
            "Suggestions",
            "Sources",
            "Evaluations",
            "Quality review",
            "Approvals",
            "Audit",
            "Alerts",
            "Incidents",
            "Detection",
            "Operations",
            "Config & Governance",
            "Releases & Rollbacks",
        ],
        key="nav",
    )
    kbs: list[dict[str, Any]] = []
    if page != "Overview" and client.has_token:
        try:
            kbs = client.list_knowledge_bases().get("items") or []
        except Exception as exc:
            _handle_error("Knowledge Bases", exc)
    if page == "Overview":
        _render_overview(client, me)
    elif page == "Knowledge Bases":
        _render_kbs(client)
    elif page == "Documents & Upload":
        _render_documents(client, kbs)
    elif page == "Document detail":
        _render_document_detail(client)
    elif page == "Ask & Answer":
        _render_ask(client, kbs)
    elif page == "Suggestions":
        _render_suggestions(client, kbs)
    elif page == "Sources":
        _render_sources(client)
    elif page == "Evaluations":
        _render_evaluations(client, kbs)
    elif page == "Quality review":
        _render_quality(client)
    elif page == "Approvals":
        _render_approvals(client)
    elif page == "Audit":
        _render_audit(client)
    elif page == "Alerts":
        _render_alerts(client)
    elif page == "Incidents":
        _render_incidents(client)
    elif page == "Detection":
        _render_detection(client)
    elif page == "Operations":
        _render_operations(client)
    elif page == "Config & Governance":
        _render_governance(client)
    elif page == "Releases & Rollbacks":
        _render_releases(client)


if __name__ == "__main__":
    main()
