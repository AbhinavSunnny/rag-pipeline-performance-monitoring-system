"""ITER-004 Step 3 detection, alerting and notification services."""

from __future__ import annotations

import smtplib
import time
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import Any

import httpx
from sqlalchemy import Connection, Engine, text

from backend.db.audit import append_audit_event


class AlertError(ValueError):
    def __init__(self, code: str, detail: str, *, status_code: int = 422) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.status_code = status_code


class LocalTestSink:
    """Local notification sink used by tests and local profile."""

    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []

    def send(self, alert: Mapping[str, Any]) -> dict[str, Any]:
        record = {
            "adapter": "local_test_sink",
            "alert_id": str(alert.get("alert_id")),
            "severity": str(alert.get("severity")),
            "service": str(alert.get("service")),
            "status": "sent",
        }
        self.messages.append(record)
        return record


class WebhookNotifier:
    """Vendor-neutral outgoing webhook adapter with bounded retries."""

    def __init__(self, url: str, *, timeout_seconds: float = 5.0) -> None:
        self.url = url
        self.timeout_seconds = timeout_seconds

    def send(self, alert: Mapping[str, Any]) -> dict[str, Any]:
        response = httpx.post(
            self.url,
            json={
                "alert_id": alert.get("alert_id"),
                "severity": alert.get("severity"),
                "service": alert.get("service"),
                "metric": alert.get("metric"),
                "observed_value": alert.get("observed_value"),
                "baseline_value": alert.get("baseline_value"),
                "window_start": alert.get("window_start"),
                "window_end": alert.get("window_end"),
                "runbook_link": alert.get("runbook_link"),
            },
            timeout=self.timeout_seconds,
        )
        if response.status_code >= 400:
            raise RuntimeError(f"webhook_status_{response.status_code}")
        return {"adapter": "webhook", "alert_id": alert.get("alert_id"), "status": "sent"}


class SmtpNotifier:
    """SMTP notification adapter using environment-provided configuration only."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        sender: str,
        recipients: list[str],
        username: str | None = None,
        password: str | None = None,
        use_tls: bool = True,
    ) -> None:
        self.host = host
        self.port = port
        self.sender = sender
        self.recipients = recipients
        self.username = username
        self.password = password
        self.use_tls = use_tls

    def send(self, alert: Mapping[str, Any]) -> dict[str, Any]:
        message = EmailMessage()
        message["Subject"] = (
            f"[{alert.get('severity')}] RAG alert {alert.get('alert_id')} — {alert.get('service')}"
        )
        message["From"] = self.sender
        message["To"] = ", ".join(self.recipients)
        message.set_content(
            "\n".join(
                [
                    f"Alert: {alert.get('alert_id')}",
                    f"Severity: {alert.get('severity')}",
                    f"Service: {alert.get('service')}",
                    f"Metric: {alert.get('metric')}",
                    f"Observed: {alert.get('observed_value')}",
                    f"Baseline: {alert.get('baseline_value')}",
                    f"Runbook: {alert.get('runbook_link')}",
                ]
            )
        )
        with smtplib.SMTP(self.host, self.port, timeout=10) as smtp:
            if self.use_tls:
                smtp.starttls()
            if self.username and self.password:
                smtp.login(self.username, self.password)
            smtp.send_message(message)
        return {"adapter": "smtp", "alert_id": alert.get("alert_id"), "status": "sent"}


class NotificationDispatcher:
    """Retries each adapter and records failures without breaking serving."""

    def __init__(
        self,
        adapters: list[Any] | None = None,
        *,
        max_attempts: int = 3,
        backoff_seconds: float = 0.01,
    ) -> None:
        self.adapters = adapters or []
        self.max_attempts = max(1, max_attempts)
        self.backoff_seconds = max(0.0, backoff_seconds)
        self.deliveries: list[dict[str, Any]] = []

    def dispatch(self, alert: Mapping[str, Any]) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for adapter in self.adapters:
            name = adapter.__class__.__name__
            last_error: str | None = None
            for attempt in range(1, self.max_attempts + 1):
                try:
                    result = adapter.send(alert)
                    entry = {
                        "adapter": name,
                        "alert_id": alert.get("alert_id"),
                        "attempt": attempt,
                        "status": "sent",
                        "result": result,
                    }
                    results.append(entry)
                    self.deliveries.append(entry)
                    last_error = None
                    break
                except Exception as exc:
                    last_error = exc.__class__.__name__
                    if attempt < self.max_attempts:
                        time.sleep(self.backoff_seconds)
            if last_error is not None:
                entry = {
                    "adapter": name,
                    "alert_id": alert.get("alert_id"),
                    "attempt": self.max_attempts,
                    "status": "failed",
                    "error": last_error,
                }
                results.append(entry)
                self.deliveries.append(entry)
        return results


def evaluate_rule_policy(
    rule_type: str,
    policy: Mapping[str, Any],
    observed: float,
    baseline: float | None,
    previous: float | None = None,
) -> bool:
    """Evaluate a rule's explicit policy; no hidden thresholds are assumed."""
    if rule_type == "threshold":
        threshold = policy.get("threshold")
        operator = policy.get("operator")
        if not isinstance(threshold, (int, float)) or isinstance(threshold, bool):
            raise AlertError("invalid_policy", "threshold policy requires numeric threshold")
        if operator not in (">", ">=", "<", "<=", "=="):
            raise AlertError("invalid_policy", "threshold policy requires operator")
        if operator == ">":
            return observed > threshold
        if operator == ">=":
            return observed >= threshold
        if operator == "<":
            return observed < threshold
        if operator == "<=":
            return observed <= threshold
        return observed == threshold
    if rule_type == "baseline":
        deviation = policy.get("deviation_percent")
        direction = policy.get("direction")
        if baseline is None:
            raise AlertError("missing_baseline", "baseline rule requires a baseline value")
        if not isinstance(deviation, (int, float)) or direction not in ("above", "below"):
            raise AlertError(
                "invalid_policy", "baseline policy requires deviation_percent and direction"
            )
        if direction == "above":
            return observed > baseline * (1 + float(deviation) / 100.0)
        return observed < baseline * (1 - float(deviation) / 100.0)
    if rule_type == "trend":
        delta = policy.get("trend_delta")
        direction = policy.get("direction")
        reference = previous if previous is not None else baseline
        if reference is None:
            raise AlertError("missing_previous", "trend rule requires previous/baseline value")
        if not isinstance(delta, (int, float)) or direction not in ("increase", "decrease"):
            raise AlertError("invalid_trend_policy", "trend policy requires trend_delta/direction")
        if direction == "increase":
            return observed - reference >= float(delta)
        return reference - observed >= float(delta)
    raise AlertError("invalid_rule_type", "unsupported rule_type")


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _metric_values(snapshot: Mapping[str, Any]) -> dict[str, float]:
    values: dict[str, float] = {}
    for name, metric in snapshot.items():
        for point in metric.get("data_points") or []:
            value = point.get("value")
            if isinstance(value, bool):
                continue
            if isinstance(value, (int, float)):
                values[name] = float(value)
            elif isinstance(value, dict) and value.get("count"):
                count = float(value["count"])
                total = value.get("sum")
                if isinstance(total, (int, float)) and count > 0:
                    values[name] = float(total) / count
    return values


class AlertService:
    """Evaluates enabled alert rules against local runtime/configured metric values."""

    def __init__(
        self,
        engine: Engine,
        *,
        metric_provider: Callable[[str], float | None] | None = None,
        notifier: NotificationDispatcher | None = None,
    ) -> None:
        self.engine = engine
        self.metric_provider = metric_provider
        self.notifier = notifier or NotificationDispatcher()

    def _scope(self, tenant_id: str) -> Any:
        from backend.api.context import scoped_connection

        return scoped_connection(self.engine, tenant_id, "rag_app")

    def expire_suppressions(self, connection: Connection, tenant_id: str) -> int:
        rows = (
            connection.execute(
                text(
                    """
                    UPDATE alert_suppression
                    SET state = 'expired', ended_at = expires_at, end_reason = 'expiry_auto_restore'
                    WHERE tenant_id = :tenant_id
                      AND state IN ('scheduled', 'active')
                      AND expires_at <= now()
                    RETURNING suppression_id
                    """
                ),
                {"tenant_id": tenant_id},
            )
            .scalars()
            .all()
        )
        for suppression_id in rows:
            append_audit_event(
                connection,
                tenant_id=tenant_id,
                actor_id=None,
                action="alert_suppression.expired",
                object_type="alert_suppression",
                object_id=str(suppression_id),
                outcome="expired",
            )
        return len(rows)

    def evaluate_tenant(
        self,
        tenant_id: str,
        *,
        metrics_snapshot: Mapping[str, Any] | None = None,
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        now = now or datetime.now(UTC)
        if self.metric_provider is not None:
            values: dict[str, float] = {}
        else:
            values = _metric_values(metrics_snapshot or {})
        results: list[dict[str, Any]] = []
        with self._scope(tenant_id) as connection:
            self.expire_suppressions(connection, tenant_id)
            rules = (
                connection.execute(
                    text(
                        "SELECT * FROM alert_rule WHERE tenant_id = :tenant_id AND enabled = true "
                        "ORDER BY rule_id"
                    ),
                    {"tenant_id": tenant_id},
                )
                .mappings()
                .all()
            )
            for rule in rules:
                rule_id = str(rule["rule_id"])
                signal = str(rule["signal"])
                policy = dict(rule["threshold_policy"] or {})
                service = str(policy.get("service") or "")
                runbook_link = str(policy.get("runbook_link") or "")
                if not service or not runbook_link:
                    results.append(
                        {
                            "rule_id": rule_id,
                            "status": "invalid_policy",
                            "reason": "threshold_policy requires service and runbook_link",
                        }
                    )
                    continue
                if self.metric_provider is not None:
                    observed = self.metric_provider(signal)
                else:
                    observed = values.get(signal)
                if observed is None:
                    results.append(
                        {
                            "rule_id": rule_id,
                            "status": "no_data",
                            "signal": signal,
                            "reason": "metric value unavailable; no alert fabricated",
                        }
                    )
                    continue
                baseline_id = policy.get("baseline_id")
                baseline_value: float | None = policy.get("baseline_value")
                baseline_row = None
                if baseline_id:
                    baseline_row = (
                        connection.execute(
                            text(
                                "SELECT baseline_id, metrics FROM baseline_record "
                                "WHERE baseline_id = :baseline_id AND status = 'approved'"
                            ),
                            {"baseline_id": baseline_id},
                        )
                        .mappings()
                        .first()
                    )
                    if baseline_row is None:
                        results.append(
                            {
                                "rule_id": rule_id,
                                "status": "missing_baseline",
                                "reason": "approved baseline not found",
                            }
                        )
                        continue
                    baseline_metrics = baseline_row["metrics"] or {}
                    if isinstance(baseline_metrics.get(signal), (int, float)):
                        baseline_value = float(baseline_metrics[signal])
                try:
                    fired = evaluate_rule_policy(
                        str(rule["rule_type"]),
                        policy,
                        float(observed),
                        baseline_value,
                        policy.get("previous_value"),
                    )
                except AlertError as exc:
                    results.append(
                        {"rule_id": rule_id, "status": "invalid_policy", "reason": exc.detail}
                    )
                    continue
                if not fired:
                    results.append({"rule_id": rule_id, "status": "ok", "observed": observed})
                    continue
                active_suppression = (
                    connection.execute(
                        text(
                            """
                            SELECT suppression_id, scope_type FROM alert_suppression
                            WHERE tenant_id = :tenant_id
                              AND state IN ('scheduled', 'active')
                              AND starts_at <= :now AND expires_at > :now
                              AND (
                                  (scope_type = 'rule' AND rule_id = :rule_id)
                                  OR (scope_type = 'service' AND service = :service)
                              )
                            LIMIT 1
                            """
                        ),
                        {
                            "tenant_id": tenant_id,
                            "now": now,
                            "rule_id": rule_id,
                            "service": service,
                        },
                    )
                    .mappings()
                    .first()
                )
                if active_suppression is not None:
                    results.append(
                        {
                            "rule_id": rule_id,
                            "status": "suppressed",
                            "suppression_id": str(active_suppression["suppression_id"]),
                            "observed": observed,
                        }
                    )
                    continue
                window_seconds = int(rule["window_seconds"])
                window_start = now - timedelta(seconds=window_seconds)
                dedupe_key = f"{rule_id}:{signal}"
                existing = connection.execute(
                    text(
                        """
                        SELECT alert_id FROM alert
                        WHERE tenant_id = :tenant_id AND rule_id = :rule_id
                          AND dedupe_key = :dedupe_key
                          AND state IN ('open', 'acknowledged', 'investigating')
                          AND window_end > :window_start
                        LIMIT 1
                        """
                    ),
                    {
                        "tenant_id": tenant_id,
                        "rule_id": rule_id,
                        "dedupe_key": dedupe_key,
                        "window_start": window_start,
                    },
                ).scalar_one_or_none()
                if existing is not None:
                    results.append(
                        {
                            "rule_id": rule_id,
                            "status": "deduplicated",
                            "alert_id": str(existing),
                            "observed": observed,
                        }
                    )
                    continue
                alert_id = _new_id("alert")
                version_ids = dict(policy.get("version_ids") or {"service_version": "0.1.0"})
                stage = policy.get("stage") or "local"
                alert = {
                    "alert_id": alert_id,
                    "tenant_id": tenant_id,
                    "rule_id": rule_id,
                    "severity": str(rule["severity"]),
                    "service": service,
                    "version_ids": version_ids,
                    "stage": str(stage),
                    "metric": signal,
                    "observed_value": float(observed),
                    "baseline_value": baseline_value,
                    "baseline_id": baseline_id,
                    "window_start": window_start,
                    "window_end": now,
                    "runbook_link": runbook_link,
                    "dedupe_key": dedupe_key,
                    "state": "open",
                }
                inserted = connection.execute(
                    text(
                        """
                        INSERT INTO alert (
                            alert_id, tenant_id, rule_id, severity, service, version_ids,
                            stage, metric, observed_value, baseline_value, baseline_id,
                            window_start, window_end, runbook_link, dedupe_key, state
                        ) VALUES (
                            :alert_id, :tenant_id, :rule_id, :severity, :service,
                            CAST(:version_ids AS jsonb), :stage, :metric, :observed_value,
                            :baseline_value, :baseline_id, :window_start, :window_end,
                            :runbook_link, :dedupe_key, 'open'
                        ) ON CONFLICT (rule_id, dedupe_key, window_start) DO NOTHING
                        RETURNING alert_id
                        """
                    ),
                    {**alert, "version_ids": __import__("json").dumps(version_ids, sort_keys=True)},
                ).scalar_one_or_none()
                if inserted is None:
                    results.append({"rule_id": rule_id, "status": "deduplicated"})
                    continue
                append_audit_event(
                    connection,
                    tenant_id=tenant_id,
                    actor_id=None,
                    action="alert.triggered",
                    object_type="alert",
                    object_id=alert_id,
                    outcome="open",
                    version_ids={"rule_id": rule_id, "metric": signal},
                )
                deliveries = self.notifier.dispatch(alert)
                for delivery in deliveries:
                    append_audit_event(
                        connection,
                        tenant_id=tenant_id,
                        actor_id=None,
                        action=(
                            "alert.notification.sent"
                            if delivery["status"] == "sent"
                            else "alert.notification.failed"
                        ),
                        object_type="alert",
                        object_id=alert_id,
                        outcome=delivery["status"],
                        version_ids={"adapter": delivery["adapter"]},
                    )
                results.append(
                    {
                        "rule_id": rule_id,
                        "status": "triggered",
                        "alert_id": alert_id,
                        "observed": observed,
                        "deliveries": deliveries,
                    }
                )
        return results
