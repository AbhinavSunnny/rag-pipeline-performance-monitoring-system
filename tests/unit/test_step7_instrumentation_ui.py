"""Unit tests for Step 7 UI helpers, action map and instrumentation hooks."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.app import create_app
from frontend.streamlit_app.api_client import ApiClient
from frontend.streamlit_app.ui_core import (
    ACTION_MAP,
    STATE_MATRIX,
    UI_STATES,
    action_supported,
    decision_plan,
    display_answer,
    display_evidence,
    session_timer,
)
from rag.config import Settings
from rag.instrumentation import (
    InMemorySpanExporter,
    configure_instrumentation,
    get_recent_spans,
    instrument_app,
)


def test_every_ui_action_has_an_approved_openapi_operation() -> None:
    schema = create_app(Settings()).openapi()
    paths = schema["paths"]
    missing = [name for name in ACTION_MAP if not action_supported(name, paths)]
    assert missing == []
    assert {"POST", "GET"} <= {spec["method"] for spec in ACTION_MAP.values()}
    assert ACTION_MAP["decide_approval"]["approval_bound"] is True
    assert "reauthentication proof" in ACTION_MAP["decide_approval"]["server_checks"]
    assert ACTION_MAP["release_quarantine"]["approval_bound"] is True
    assert action_supported("not_a_real_action", paths) is False


def test_state_matrix_covers_nine_states_for_each_view() -> None:
    assert len(UI_STATES) == 9
    assert STATE_MATRIX
    for view, states in STATE_MATRIX.items():
        assert set(states) == set(UI_STATES), view
        assert all(states[state] for state in UI_STATES)


def test_session_timer_warns_and_expires_from_server_metadata() -> None:
    now = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
    me = {
        "session": {
            "absolute_expires_at": (now + timedelta(seconds=300)).isoformat(),
            "warning_before_seconds": 60,
        }
    }
    active = session_timer(me, now=now)
    assert active["state"] == "normal"
    assert active["remaining_seconds"] == 300
    warning = session_timer(
        {
            "session": {
                "absolute_expires_at": (now + timedelta(seconds=30)).isoformat(),
                "warning_before_seconds": 60,
            }
        },
        now=now,
    )
    assert warning["state"] == "warning"
    expired = session_timer(
        {
            "session": {
                "absolute_expires_at": (now - timedelta(seconds=1)).isoformat(),
                "warning_before_seconds": 60,
            }
        },
        now=now,
    )
    assert expired["state"] == "expired"


def test_answer_display_handles_citations_abstention_conflict_and_no_raw() -> None:
    view = display_answer(
        {
            "answer_id": "ans_1",
            "status": "answered",
            "answer_text": "Retention is 30 days.",
            "conflict_detected": True,
            "citations": [
                {
                    "citation_id": "cit_1",
                    "doc_id": "doc_1",
                    "doc_version_id": "docv_1",
                    "chunk_id": "chk_1",
                    "char_start": 0,
                    "char_end": 10,
                    "snippet": "Retention is 30 days.",
                    "source": {"kind": "preloaded", "source_id": "src_1"},
                }
            ],
            "raw_prompt": "SECRET PROMPT",
            "raw_response": "SECRET RESPONSE",
        }
    )
    assert view["conflict"] is True
    assert view["conflict_message"]
    assert view["citations"][0]["citation_id"] == "cit_1"
    assert view["raw_content_visible"] is False
    assert "SECRET" not in str(view)
    abstained = display_answer(
        {"answer_id": "ans_2", "status": "abstained", "reason_code": "insufficient_evidence"}
    )
    assert abstained["abstained"] is True
    assert abstained["abstention_reason_code"] == "insufficient_evidence"
    assert abstained["answer_text"] == ""


def test_evidence_display_and_decision_plan_keep_redaction_and_server_checks() -> None:
    evidence = display_evidence(
        {
            "bundle_id": "bundle_1",
            "completeness_state": "validated",
            "redaction_policy_version": "redact-v1",
            "raw_prompt": "SECRET",
            "items": [
                {
                    "item_id": "ei_1",
                    "item_type": "log_excerpt",
                    "ref_type": "audit_event",
                    "ref_id": "evt_1",
                    "digest": "abc",
                    "validated": True,
                    "notes": "SECRET NOTE",
                }
            ],
        }
    )
    assert evidence["raw_content_included"] is False
    assert "SECRET" not in str(evidence)
    assert evidence["items"][0]["item_id"] == "ei_1"
    plan = decision_plan(
        {"approval_id": "apr_1", "state": "pending"},
        action="approve",
        rationale="reviewed",
        step_up_assertion="assertion-value",
    )
    assert plan["ok"] is True
    assert plan["steps"][0]["path"] == "/api/v1/session/reauthenticate"
    assert plan["server_enforces"]
    blocked = decision_plan(
        {"approval_id": "apr_1", "state": "approved"},
        action="approve",
        rationale="",
        step_up_assertion="",
    )
    assert blocked["ok"] is False
    assert "rationale is required" in blocked["errors"]


def test_api_client_never_exposes_token_in_repr_or_errors() -> None:
    client = ApiClient("http://127.0.0.1:1", access_token="super-secret-token")
    assert "super-secret-token" not in repr(client)
    assert client.has_token is True

    app = FastAPI()
    exporter = InMemorySpanExporter()
    configure_instrumentation(exporter)
    instrument_app(app)

    @app.get("/ping")
    def ping() -> dict[str, str]:
        return {"ok": "yes"}

    with TestClient(app) as test_client:
        response = test_client.get("/ping", headers={"Authorization": "Bearer super-secret"})
    assert response.status_code == 200
    spans = get_recent_spans()
    assert spans
    span = spans[-1]
    assert span.name == "HTTP request"
    assert span.attributes["http.request.method"] == "GET"
    assert span.attributes["http.response.status_code"] == 200
    assert span.attributes.get("http.route") == "/ping"
    assert "super-secret" not in str(span.as_dict())
    assert "authorization" not in str(span.as_dict()).lower()
