"""Server-side HTTP client for the Streamlit thin client.

Bearer tokens, opaque OIDC session cookies and CSRF tokens are held only in
the server-side client/session object and are never rendered, placed in URLs,
persisted in browser storage or included in exception messages.
"""

from __future__ import annotations

import os
import uuid
from typing import Any

import httpx

from frontend.streamlit_app.oidc_auth import (
    DEFAULT_PENDING_LOGINS,
    PendingLoginStore,
    state_from_authorization_url,
)


class ApiError(RuntimeError):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(f"{status_code} {code}: {message}")
        self.status_code = status_code
        self.code = code
        self.message = message


class SessionExpiredError(ApiError):
    pass


class ApiClient:
    def __init__(
        self,
        base_url: str | None = None,
        *,
        access_token: str | None = None,
        timeout: float = 30.0,
        pending_logins: PendingLoginStore | None = None,
    ) -> None:
        self.base_url = (base_url or os.environ.get("RAG_API_URL", "http://127.0.0.1:8000")).rstrip(
            "/"
        )
        self._access_token = access_token
        self._timeout = timeout
        self._session_cookie: str | None = None
        self._csrf_token: str | None = None
        self._pending_logins = pending_logins or DEFAULT_PENDING_LOGINS

    def __repr__(self) -> str:
        return (
            f"ApiClient(base_url={self.base_url!r}, token=<redacted>, "
            "session=<redacted>, csrf=<redacted>)"
        )

    @property
    def has_token(self) -> bool:
        return bool(self._access_token or self._session_cookie)

    @property
    def has_session_cookie(self) -> bool:
        return bool(self._session_cookie)

    @property
    def uses_session_cookie(self) -> bool:
        return bool(self._session_cookie and not self._access_token)

    def set_token(self, token: str | None) -> None:
        self._access_token = token

    def start_oidc_login(self) -> str:
        """Start server-side OIDC login and return the IdP redirect URL only."""

        try:
            response = httpx.request(
                "GET",
                f"{self.base_url}/api/v1/auth/oidc/login",
                headers={"Accept": "application/json"},
                timeout=self._timeout,
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            raise ApiError(0, "network_error", "API is unreachable") from exc
        if response.status_code >= 400:
            try:
                payload = response.json()
            except ValueError:
                payload = None
            self._raise_response_error(response, payload)
        location = response.headers.get("location")
        if response.status_code not in (301, 302, 303, 307, 308) or not location:
            raise ApiError(502, "oidc_login_failed", "OIDC login did not return a redirect")
        binding_cookie = response.cookies.get("rag_oidc_login")
        state = state_from_authorization_url(location)
        if not binding_cookie or not state:
            raise ApiError(502, "oidc_login_failed", "OIDC login state was not established")
        self._pending_logins.put(state, binding_cookie)
        return location

    def complete_oidc_login(self, *, state: str, code: str) -> dict[str, Any]:
        """Complete the callback server-side and keep session state in memory only."""

        if not state or not code:
            raise ApiError(400, "oidc_callback_invalid", "OIDC callback is missing state or code")
        binding_cookie = self._pending_logins.pop(state)
        if not binding_cookie:
            raise ApiError(
                400,
                "oidc_state_invalid",
                "OIDC login state is missing, expired or already used",
            )
        try:
            response = httpx.request(
                "GET",
                f"{self.base_url}/api/v1/auth/oidc/callback",
                params={"state": state, "code": code},
                headers={
                    "Accept": "application/json",
                    "Cookie": f"rag_oidc_login={binding_cookie}",
                },
                timeout=self._timeout,
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            raise ApiError(0, "network_error", "API is unreachable") from exc
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if response.status_code >= 400:
            self._raise_response_error(response, payload)
        if not isinstance(payload, dict):
            raise ApiError(502, "oidc_callback_failed", "Invalid OIDC callback response")
        session_cookie = response.cookies.get("rag_session")
        csrf_token = payload.get("csrf_token")
        if not session_cookie or not isinstance(csrf_token, str) or not csrf_token:
            raise ApiError(502, "oidc_callback_failed", "OIDC session was not established")
        self._session_cookie = session_cookie
        self._csrf_token = csrf_token
        self._access_token = None
        return {
            "status": payload.get("status", "authenticated"),
            "session_id": payload.get("session_id"),
            "actor_id": payload.get("actor_id"),
            "tenant_id": payload.get("tenant_id"),
            "issuer": payload.get("issuer"),
            "expires_at": payload.get("expires_at"),
        }

    def logout(self) -> dict[str, Any]:
        """Revoke the server-side session (when cookie-based) and clear local state."""

        if self._session_cookie:
            headers: dict[str, str] = {
                "Accept": "application/json",
                "Cookie": f"rag_session={self._session_cookie}",
            }
            if self._csrf_token:
                headers["X-CSRF-Token"] = self._csrf_token
            try:
                response = httpx.request(
                    "POST",
                    f"{self.base_url}/api/v1/auth/logout",
                    headers=headers,
                    timeout=self._timeout,
                    follow_redirects=False,
                )
            except httpx.HTTPError as exc:
                raise ApiError(0, "network_error", "API is unreachable") from exc
            try:
                payload = response.json()
            except ValueError:
                payload = None
            if response.status_code >= 400:
                self._raise_response_error(response, payload)
            self._session_cookie = None
            self._csrf_token = None
            return {"status": "logged_out"}
        self._access_token = None
        return {"status": "logged_out"}

    def _headers(
        self, idempotency_key: str | None = None, *, method: str = "GET"
    ) -> dict[str, str]:
        headers: dict[str, str] = {"Accept": "application/json"}
        if self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
        elif self._session_cookie:
            headers["Cookie"] = f"rag_session={self._session_cookie}"
            if method.upper() not in ("GET", "HEAD", "OPTIONS", "TRACE") and self._csrf_token:
                headers["X-CSRF-Token"] = self._csrf_token
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    def _raise_response_error(self, response: httpx.Response, payload: Any) -> None:
        error = (payload or {}).get("error", {}) if isinstance(payload, dict) else {}
        code = str(error.get("code", "http_error"))
        message = str(error.get("message", "Request failed"))
        if response.status_code == 401 and code in (
            "token_expired",
            "token_invalid",
            "session_expired",
            "unauthorized",
            "unauthenticated",
        ):
            raise SessionExpiredError(response.status_code, code, message)
        raise ApiError(response.status_code, code, message)

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        authenticated: bool = True,
    ) -> Any:
        headers = self._headers(idempotency_key, method=method)
        if not authenticated:
            headers.pop("Authorization", None)
            headers.pop("Cookie", None)
            headers.pop("X-CSRF-Token", None)
        try:
            response = httpx.request(
                method,
                f"{self.base_url}{path}",
                headers=headers,
                json=json_body,
                params=params,
                files=files,
                data=data,
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise ApiError(0, "network_error", "API is unreachable") from exc
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if response.status_code >= 400:
            self._raise_response_error(response, payload)
        return payload

    def get(self, path: str, **kwargs: Any) -> Any:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> Any:
        kwargs.setdefault("idempotency_key", str(uuid.uuid4()))
        return self.request("POST", path, **kwargs)

    def patch(self, path: str, **kwargs: Any) -> Any:
        return self.request("PATCH", path, **kwargs)

    def health(self) -> dict[str, Any]:
        return self.get("/health", authenticated=False)

    def ready(self) -> dict[str, Any]:
        return self.get("/ready", authenticated=False)

    def me(self) -> dict[str, Any]:
        return self.get("/api/v1/me")

    def list_knowledge_bases(self, *, limit: int = 50) -> dict[str, Any]:
        return self.get("/api/v1/knowledge-bases", params={"limit": limit})

    def create_knowledge_base(self, name: str, data_classification: str) -> dict[str, Any]:
        return self.post(
            "/api/v1/knowledge-bases",
            json_body={"name": name, "data_classification": data_classification},
        )

    def list_documents(self, kb_id: str, *, limit: int = 50) -> dict[str, Any]:
        return self.get(f"/api/v1/knowledge-bases/{kb_id}/documents", params={"limit": limit})

    def upload_document(
        self,
        kb_id: str,
        *,
        title: str,
        doc_type: str,
        filename: str,
        content: bytes,
        content_type: str = "text/plain",
        metadata: dict[str, Any] | None = None,
        version_label: str | None = None,
    ) -> dict[str, Any]:
        form: dict[str, Any] = {"title": title, "doc_type": doc_type}
        if metadata:
            import json

            form["metadata"] = json.dumps(metadata, sort_keys=True)
        if version_label:
            form["version_label"] = version_label
        return self.post(
            f"/api/v1/knowledge-bases/{kb_id}/documents",
            data=form,
            files={"files": (filename, content, content_type)},
        )

    def get_document(self, doc_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/documents/{doc_id}")

    def create_document_version(
        self,
        doc_id: str,
        *,
        title: str,
        doc_type: str,
        filename: str,
        content: bytes,
        content_type: str = "text/plain",
        version_label: str | None = None,
    ) -> dict[str, Any]:
        form: dict[str, Any] = {"title": title, "doc_type": doc_type}
        if version_label:
            form["version_label"] = version_label
        return self.post(
            f"/api/v1/documents/{doc_id}/versions",
            data=form,
            files={"files": (filename, content, content_type)},
        )

    def reindex_document(self, doc_id: str) -> dict[str, Any]:
        return self.post(f"/api/v1/documents/{doc_id}/reindex")

    def get_chunks(self, doc_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/documents/{doc_id}/chunks")

    def list_quarantine(self) -> dict[str, Any]:
        return self.get("/api/v1/quarantine")

    def release_quarantine(self, quarantine_id: str, approval_id: str) -> dict[str, Any]:
        return self.post(
            f"/api/v1/quarantine/{quarantine_id}/release",
            json_body={"approval_id": approval_id},
        )

    def ask_question(self, question: str, kb_scope: list[str]) -> dict[str, Any]:
        return self.post(
            "/api/v1/questions", json_body={"question": question, "kb_scope": kb_scope}
        )

    def get_answer(self, answer_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/answers/{answer_id}")

    def get_answer_claims(self, answer_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/answers/{answer_id}/claims")

    def flag_answer(self, answer_id: str, reason: str) -> dict[str, Any]:
        return self.post(f"/api/v1/answers/{answer_id}/flags", json_body={"reason": reason})

    def create_claim_review(
        self, claim_id: str, verdict: str, note: str | None = None
    ) -> dict[str, Any]:
        return self.post(
            f"/api/v1/claims/{claim_id}/reviews",
            json_body={"verdict": verdict, "note": note},
        )

    def list_quality_samples(self) -> dict[str, Any]:
        return self.get("/api/v1/quality-review/samples")

    def quality_verdict(
        self, sample_id: str, verdict: str, note: str | None = None
    ) -> dict[str, Any]:
        return self.post(
            f"/api/v1/quality-review/samples/{sample_id}/verdict",
            json_body={"verdict": verdict, "note": note},
        )

    def list_suggestions(self, kb_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/knowledge-bases/{kb_id}/suggestions")

    def ask_suggestion(self, suggestion_id: str) -> dict[str, Any]:
        return self.post(f"/api/v1/suggestions/{suggestion_id}/ask")

    def list_sources(self) -> dict[str, Any]:
        return self.get("/api/v1/sources")

    def get_source(self, source_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/sources/{source_id}")

    def sync_source(self, source_id: str) -> dict[str, Any]:
        return self.post(f"/api/v1/sources/{source_id}/sync", json_body={})

    def list_source_changes(self) -> dict[str, Any]:
        return self.get("/api/v1/source-registry-changes")

    def create_source_change(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.post("/api/v1/source-registry-changes", json_body=body)

    def apply_source_change(self, change_id: str) -> dict[str, Any]:
        return self.post(f"/api/v1/source-registry-changes/{change_id}/apply", json_body={})

    def get_evaluation(self, eval_run_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/evaluations/{eval_run_id}")

    def request_quarantine_release_approval(
        self,
        *,
        quarantine_id: str,
        evidence_bundle_id: str,
        approval_policy_version: str,
        required_approvals: int,
        expires_at: str,
        reason: str,
        required_roles: list[str] | None = None,
    ) -> dict[str, Any]:
        return self.post(
            "/api/v1/approvals",
            json_body={
                "action_type": "quarantine_release",
                "target_type": "quarantine_record",
                "target_id": quarantine_id,
                "evidence_bundle_id": evidence_bundle_id,
                "approval_policy_version": approval_policy_version,
                "required_approvals": required_approvals,
                "required_roles": required_roles or [],
                "expires_at": expires_at,
                "reason": reason,
            },
        )

    def list_approvals(self, state: str | None = None) -> dict[str, Any]:
        params = {"state": state} if state else None
        return self.get("/api/v1/approvals", params=params)

    def get_approval(self, approval_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/approvals/{approval_id}")

    def get_approval_evidence(self, approval_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/approvals/{approval_id}/evidence")

    def reauthenticate(self, approval_id: str, step_up_assertion: str) -> dict[str, Any]:
        return self.post(
            "/api/v1/session/reauthenticate",
            json_body={"approval_id": approval_id, "step_up_assertion": step_up_assertion},
        )

    def decide_approval(
        self, approval_id: str, decision: str, rationale: str, step_up_id: str
    ) -> dict[str, Any]:
        return self.post(
            f"/api/v1/approvals/{approval_id}/decisions",
            json_body={
                "decision": decision,
                "rationale": rationale,
                "step_up_id": step_up_id,
            },
        )

    def health_details(self) -> dict[str, Any]:
        return self.get("/api/v1/health/details")

    def operations_overview(self, environment: str | None = None) -> dict[str, Any]:
        return self.get(
            "/api/v1/operations/overview",
            params={"environment": environment} if environment else None,
        )

    def metrics_query(
        self,
        name: str | None = None,
        label_key: str | None = None,
        label_value: str | None = None,
    ) -> dict[str, Any]:
        params = {
            key: value
            for key, value in (
                ("name", name),
                ("label_key", label_key),
                ("label_value", label_value),
            )
            if value
        }
        return self.get("/api/v1/metrics/query", params=params or None)

    def telemetry_gaps(self) -> dict[str, Any]:
        return self.get("/api/v1/telemetry/gaps")

    def slo_status(self) -> dict[str, Any]:
        return self.get("/api/v1/slo/status")

    def list_artifacts(self, artifact_type: str | None = None) -> dict[str, Any]:
        return self.get(
            "/api/v1/artifacts",
            params={"artifact_type": artifact_type} if artifact_type else None,
        )

    def get_artifact(self, artifact_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/artifacts/{artifact_id}")

    def artifact_diff(self, left: str, right: str) -> dict[str, Any]:
        return self.get("/api/v1/artifact-diffs", params={"left": left, "right": right})

    def withdraw_approval(self, approval_id: str, reason: str) -> dict[str, Any]:
        return self.post(f"/api/v1/approvals/{approval_id}/withdraw", json_body={"reason": reason})

    def audit_export(self, **filters: Any) -> dict[str, Any]:
        return self.get("/api/v1/audit/export", params=filters or None)

    def create_evaluation_dataset(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.post("/api/v1/evaluation-datasets", json_body=body)

    def run_evaluation(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.post("/api/v1/evaluations", json_body=body)

    def get_evaluation_results(self, eval_run_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/evaluations/{eval_run_id}/results")

    def get_evaluation_report(self, eval_run_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/evaluations/{eval_run_id}/report")

    def request_raw_content_grant(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.post("/api/v1/raw-content-grants", json_body=body)

    def get_raw_content_grant(self, grant_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/raw-content-grants/{grant_id}")

    def revoke_raw_content_grant(self, grant_id: str) -> dict[str, Any]:
        return self.post(f"/api/v1/raw-content-grants/{grant_id}/revoke", json_body={})

    def list_alerts(self, **filters: Any) -> dict[str, Any]:
        return self.get("/api/v1/alerts", params=filters or None)

    def get_alert(self, alert_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/alerts/{alert_id}")

    def transition_alert(
        self, alert_id: str, to_state: str, note: str | None = None
    ) -> dict[str, Any]:
        return self.post(
            f"/api/v1/alerts/{alert_id}/transitions",
            json_body={"to_state": to_state, "note": note or None},
        )

    def dispose_alert(
        self, alert_id: str, label: str, cause_category: str, note: str | None = None
    ) -> dict[str, Any]:
        return self.post(
            f"/api/v1/alerts/{alert_id}/dispositions",
            json_body={"label": label, "cause_category": cause_category, "note": note or None},
        )

    def list_alert_rules(self) -> dict[str, Any]:
        return self.get("/api/v1/alert-rules")

    def create_alert_rule(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.post("/api/v1/alert-rules", json_body=body)

    def patch_alert_rule(self, rule_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.patch(f"/api/v1/alert-rules/{rule_id}", json_body=body)

    def get_config_change(self, change_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/config-changes/{change_id}")

    def apply_config_change(self, change_id: str) -> dict[str, Any]:
        return self.post(f"/api/v1/config-changes/{change_id}/apply", json_body={})

    def list_baselines(self, service: str | None = None) -> dict[str, Any]:
        return self.get(
            "/api/v1/baselines",
            params={"service": service} if service else None,
        )

    def create_baseline(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.post("/api/v1/baselines", json_body=body)

    def list_suppressions(self) -> dict[str, Any]:
        return self.get("/api/v1/alert-suppressions")

    def get_suppression(self, suppression_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/alert-suppressions/{suppression_id}")

    def create_suppression(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.post("/api/v1/alert-suppressions", json_body=body)

    def extend_suppression(self, suppression_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.post(f"/api/v1/alert-suppressions/{suppression_id}/extend", json_body=body)

    def revoke_suppression(self, suppression_id: str, reason: str) -> dict[str, Any]:
        return self.post(
            f"/api/v1/alert-suppressions/{suppression_id}/revoke",
            json_body={"reason": reason},
        )

    def list_incidents(self, **filters: Any) -> dict[str, Any]:
        return self.get("/api/v1/incidents", params=filters or None)

    def create_incident(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.post("/api/v1/incidents", json_body=body)

    def get_incident(self, incident_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/incidents/{incident_id}")

    def add_incident_annotation(self, incident_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.post(f"/api/v1/incidents/{incident_id}/annotations", json_body=body)

    def create_corrective_action(self, incident_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.post(f"/api/v1/incidents/{incident_id}/corrective-actions", json_body=body)

    def update_corrective_action(
        self, incident_id: str, action_id: str, body: dict[str, Any]
    ) -> dict[str, Any]:
        return self.patch(
            f"/api/v1/incidents/{incident_id}/corrective-actions/{action_id}", json_body=body
        )

    def create_evidence_bundle(self, incident_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.post(f"/api/v1/incidents/{incident_id}/evidence-bundles", json_body=body)

    def get_evidence_bundle(self, bundle_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/evidence-bundles/{bundle_id}")

    def add_evidence_item(self, bundle_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.post(f"/api/v1/evidence-bundles/{bundle_id}/items", json_body=body)

    def validate_evidence_bundle(self, bundle_id: str) -> dict[str, Any]:
        return self.post(f"/api/v1/evidence-bundles/{bundle_id}/validate", json_body={})

    def export_evidence_bundle(self, bundle_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.post(f"/api/v1/evidence-bundles/{bundle_id}/export", json_body=body)

    def list_audit_events(self, **filters: Any) -> dict[str, Any]:
        return self.get("/api/v1/audit/events", params=filters or None)

    def audit_verifications(self) -> dict[str, Any]:
        return self.get("/api/v1/audit/verifications")

    def audit_anchors(self) -> dict[str, Any]:
        return self.get("/api/v1/audit/anchors")

    def list_releases(self) -> dict[str, Any]:
        return self.get("/api/v1/releases")

    def create_release(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.post("/api/v1/releases", json_body=body)

    def get_release(self, release_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/releases/{release_id}")

    def verify_release(self, release_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.post(f"/api/v1/releases/{release_id}/verify", json_body=body)

    def create_rollback(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.post("/api/v1/rollbacks", json_body=body)

    def get_rollback(self, rollback_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/rollbacks/{rollback_id}")

    def request_document_deletion(self, doc_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.post(f"/api/v1/documents/{doc_id}/deletion-requests", json_body=body)

    def list_retention_policies(self) -> dict[str, Any]:
        return self.get("/api/v1/retention-policies")
