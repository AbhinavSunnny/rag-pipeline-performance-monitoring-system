"""Unit tests for ITER-004 Step 3 detection policies and notifications."""

from __future__ import annotations

import pytest

from backend.services.alerts import (
    AlertError,
    LocalTestSink,
    NotificationDispatcher,
    evaluate_rule_policy,
)


def test_threshold_policy_requires_explicit_operator_and_threshold() -> None:
    assert evaluate_rule_policy("threshold", {"operator": ">=", "threshold": 5}, 5.0, None)
    assert not evaluate_rule_policy("threshold", {"operator": ">", "threshold": 5}, 5.0, None)
    assert evaluate_rule_policy("threshold", {"operator": "<=", "threshold": 0.2}, 0.1, None)
    with pytest.raises(AlertError):
        evaluate_rule_policy("threshold", {"threshold": 5}, 5.0, None)
    with pytest.raises(AlertError):
        evaluate_rule_policy("threshold", {"operator": "!=", "threshold": 5}, 5.0, None)


def test_baseline_and_trend_policies_fail_closed_without_required_data() -> None:
    assert evaluate_rule_policy(
        "baseline",
        {"deviation_percent": 20, "direction": "above"},
        121.0,
        100.0,
    )
    assert not evaluate_rule_policy(
        "baseline",
        {"deviation_percent": 20, "direction": "above"},
        119.0,
        100.0,
    )
    with pytest.raises(AlertError):
        evaluate_rule_policy("baseline", {"deviation_percent": 20, "direction": "above"}, 120, None)
    assert evaluate_rule_policy(
        "trend", {"trend_delta": 10, "direction": "increase"}, 115.0, None, 100.0
    )
    assert evaluate_rule_policy(
        "trend", {"trend_delta": 10, "direction": "decrease"}, 90.0, None, 100.0
    )
    assert not evaluate_rule_policy(
        "trend", {"trend_delta": 10, "direction": "decrease"}, 95.0, None, 100.0
    )
    with pytest.raises(AlertError):
        evaluate_rule_policy("trend", {"trend_delta": 10, "direction": "increase"}, 115, None, None)
    with pytest.raises(AlertError):
        evaluate_rule_policy("unknown", {}, 1.0, None)


def test_notification_dispatcher_retries_and_reports_failures() -> None:
    class FlakyAdapter:
        def __init__(self) -> None:
            self.calls = 0

        def send(self, alert: object) -> dict[str, str]:
            self.calls += 1
            if self.calls < 2:
                raise RuntimeError("temporary")
            return {"status": "sent"}

    sink = LocalTestSink()
    flaky = FlakyAdapter()
    dispatcher = NotificationDispatcher([flaky, sink], max_attempts=3, backoff_seconds=0)
    results = dispatcher.dispatch({"alert_id": "a1", "severity": "high", "service": "rag-api"})
    assert [item["status"] for item in results] == ["sent", "sent"]
    assert flaky.calls == 2
    assert sink.messages[0]["alert_id"] == "a1"

    class BrokenAdapter:
        def send(self, alert: object) -> dict[str, str]:
            raise RuntimeError("down")

    failed = NotificationDispatcher([BrokenAdapter()], max_attempts=2, backoff_seconds=0).dispatch(
        {"alert_id": "a2"}
    )
    assert failed[0]["status"] == "failed"
    assert failed[0]["error"] == "RuntimeError"
    assert failed[0]["attempt"] == 2
