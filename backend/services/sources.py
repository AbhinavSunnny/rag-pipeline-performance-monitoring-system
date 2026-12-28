"""Source registry, licence gate, snapshot manifest and page diff.

Supports the ITER-006 Step 2 approved real HTTPS sources (PostgreSQL,
Prometheus, OpenTelemetry) through the allow-listed connector path, while
keeping local `fixture://...` directories as regression coverage only. FastAPI
and Docker remain deferred, disabled pending candidates and are never fetched.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import Connection, Engine, text

from backend.api.context import scoped_connection
from backend.api.idempotency import lookup_idempotent, save_idempotent
from backend.db.approvals import (
    ApprovalError,
    add_approval_gate,
    assert_approval_valid,
    create_approval_request,
)
from backend.db.audit import append_audit_event
from backend.services.ingestion import IngestionError, IngestionService, SourcePageInput
from backend.services.object_store import ObjectStore, sha256_hex
from backend.services.source_fetch import (
    APPROVED_HTTPS_ALLOWLIST,
    APPROVED_REAL_SOURCES,
    DEFERRED_SOURCES,
    SNAPSHOT_MAX_PAGE_BYTES,
    SNAPSHOT_MAX_PAGES,
    SNAPSHOT_MAX_TOTAL_BYTES,
    HttpsFetcher,
    SourceFetchError,
    SourcePage,
    fetch_real_source,
    resolve_approved_spec,
    validate_source_url,
)

APPROVED_FIVE = {"FastAPI", "PostgreSQL", "Docker", "OpenTelemetry", "Prometheus"}
FIXTURE_PREFIX = "fixture://"
_CONTENT_TYPES = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".html": "text/html",
    ".htm": "text/html",
    ".csv": "text/csv",
    ".json": "application/json",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


class SourceError(RuntimeError):
    def __init__(self, code: str, detail: str, status_code: int = 422) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.status_code = status_code


class SourceLicenceError(SourceError):
    pass


class SourceApprovalRequiredError(SourceError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return str(value.isoformat()).replace("+00:00", "Z")
    return str(value)


class SourceService:
    def __init__(
        self,
        engine: Engine,
        object_store: ObjectStore,
        fixture_root: Path,
        *,
        dns_resolver: Callable[[str], list[str]] | None = None,
    ) -> None:
        self.engine = engine
        self.object_store = object_store
        self.fixture_root = fixture_root
        self._dns_resolver = dns_resolver

    def _resolve_fixture(self, canonical_location: str) -> Path:
        if not canonical_location.startswith(FIXTURE_PREFIX):
            raise SourceError(
                "unsupported_source_location",
                "only local fixture:// locations are allowed in Step 6",
            )
        relative = canonical_location[len(FIXTURE_PREFIX) :]
        if not relative or "\\" in relative or relative.startswith("/"):
            raise SourceError("invalid_fixture_location", "fixture location is invalid")
        parts = relative.split("/")
        if any(part in ("", ".", "..") for part in parts):
            raise SourceError("invalid_fixture_location", "fixture path traversal is not allowed")
        root = self.fixture_root.resolve()
        target = (root / Path(*parts)).resolve()
        if target != root and root not in target.parents:
            raise SourceError("invalid_fixture_location", "fixture path escapes fixture root")
        return target

    def _validate_fixture_location(self, canonical_location: str) -> None:
        fixture_path = self._resolve_fixture(canonical_location)
        if not fixture_path.is_dir():
            raise SourceError("source_unavailable", "fixture source directory does not exist")

    def _validate_source_location(self, canonical_location: str) -> None:
        if canonical_location.startswith(FIXTURE_PREFIX):
            self._validate_fixture_location(canonical_location)
            return
        if canonical_location.startswith("https://"):
            try:
                validate_source_url(canonical_location, dns_resolver=self._dns_resolver)
            except SourceFetchError as exc:
                raise SourceError(exc.code, exc.detail) from exc
            return
        raise SourceError(
            "unsupported_source_location",
            "only fixture:// or allow-listed HTTPS source locations are allowed",
        )

    def _validate_https_registration(
        self,
        *,
        name: str,
        canonical_location: str,
        version_label: str,
        commit_sha: str | None,
        licence_spdx: str | None,
        licence_reference: str | None,
        enabled: bool,
    ) -> None:
        real = APPROVED_REAL_SOURCES.get(name)
        deferred = DEFERRED_SOURCES.get(name)
        if real is None and deferred is None:
            raise SourceApprovalRequiredError(
                "registry_change_approval_required",
                "only the five approved source candidates can be registered",
            )
        if real is not None:
            if canonical_location.rstrip("/") != real.canonical_location.rstrip("/"):
                raise SourceError(
                    "unapproved_source_location",
                    "canonical HTTPS location does not match the approved source",
                )
            if version_label != real.version_label or commit_sha != real.commit_sha:
                raise SourceError(
                    "pin_mismatch",
                    "version label and commit SHA must match the approved immutable pin",
                )
            if (
                str(licence_spdx or "").strip() != real.licence_spdx
                or str(licence_reference or "").strip() != real.licence_reference
            ):
                raise SourceLicenceError(
                    "licence_mismatch",
                    "licence SPDX and reference must match the approved source licence",
                )
            return
        assert deferred is not None
        if canonical_location.rstrip("/") != deferred.canonical_location.rstrip("/"):
            raise SourceError(
                "unapproved_source_location",
                "canonical HTTPS location does not match the deferred candidate metadata",
            )
        if version_label != deferred.version_label or commit_sha != deferred.commit_sha:
            raise SourceError(
                "pin_mismatch",
                "version label and commit SHA must match the deferred candidate metadata",
            )
        if enabled:
            raise SourceApprovalRequiredError(
                "source_deferred",
                f"{name} is formally deferred and cannot be enabled or fetched",
            )
        if str(licence_spdx or "").strip() or str(licence_reference or "").strip():
            raise SourceLicenceError(
                "licence_unverified",
                "deferred source documentation licence is unverified and must not be recorded",
            )

    def _require_tenant_kb(self, connection: Connection, tenant_id: str, kb_id: str) -> None:
        exists = connection.execute(
            text("SELECT 1 FROM knowledge_base WHERE kb_id = :kb_id AND tenant_id = :tenant_id"),
            {"kb_id": kb_id, "tenant_id": tenant_id},
        ).first()
        if exists is None:
            raise SourceError("unknown_kb", "target knowledge base was not found")

    def _get_source_row(self, connection: Connection, tenant_id: str, source_id: str) -> Any:
        row = (
            connection.execute(
                text(
                    "SELECT * FROM source WHERE source_id = :source_id AND tenant_id = :tenant_id"
                ),
                {"source_id": source_id, "tenant_id": tenant_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            raise SourceError("not_found", "Source not found", status_code=404)
        return row

    def _load_source(
        self, connection: Connection, tenant_id: str, source_id: str
    ) -> dict[str, Any]:
        row = self._get_source_row(connection, tenant_id, source_id)
        versions = (
            connection.execute(
                text(
                    "SELECT source_version_id, version_label, commit_sha, snapshot_date, "
                    "verification_state, licence_snapshot FROM source_version "
                    "WHERE source_id = :source_id ORDER BY version_label"
                ),
                {"source_id": source_id},
            )
            .mappings()
            .all()
        )
        enablements = (
            connection.execute(
                text(
                    "SELECT kb_id, enabled, enabled_by, created_at, disabled_at "
                    "FROM tenant_source_enablement WHERE source_id = :source_id "
                    "ORDER BY kb_id"
                ),
                {"source_id": source_id},
            )
            .mappings()
            .all()
        )
        result = self._source_dict(row)
        result["versions"] = [
            {
                "source_version_id": str(v["source_version_id"]),
                "version_label": v["version_label"],
                "commit_sha": v["commit_sha"],
                "snapshot_date": str(v["snapshot_date"]) if v["snapshot_date"] else None,
                "verification_state": v["verification_state"],
                "licence_snapshot": v["licence_snapshot"],
            }
            for v in versions
        ]
        result["enablements"] = [
            {
                "kb_id": e["kb_id"],
                "enabled": bool(e["enabled"]),
                "enabled_by": e["enabled_by"],
                "created_at": _iso(e["created_at"]),
                "disabled_at": _iso(e["disabled_at"]),
            }
            for e in enablements
        ]
        return result

    def _insert_fixture_source(
        self,
        connection: Connection,
        *,
        tenant_id: str,
        actor_id: str,
        fields: dict[str, Any],
        approval_id: str | None = None,
        initial_enabled: bool = False,
    ) -> tuple[str, str]:
        required = {
            "name": fields.get("name"),
            "publisher": fields.get("publisher"),
            "canonical_location": fields.get("canonical_location"),
            "update_cadence": fields.get("update_cadence"),
            "allowed_use_note": fields.get("allowed_use_note"),
            "version_label": fields.get("version_label"),
            "target_kb_id": fields.get("target_kb_id"),
        }
        missing = [key for key, value in required.items() if not str(value or "").strip()]
        if missing:
            raise SourceError(
                "missing_field", f"missing required source fields: {', '.join(missing)}"
            )
        canonical_location = str(fields["canonical_location"])
        if canonical_location.startswith("https://"):
            try:
                validate_source_url(canonical_location, dns_resolver=self._dns_resolver)
            except SourceFetchError as exc:
                raise SourceError(exc.code, exc.detail) from exc
            self._validate_https_registration(
                name=str(fields["name"]),
                canonical_location=canonical_location,
                version_label=str(fields["version_label"]),
                commit_sha=fields.get("commit_sha"),
                licence_spdx=fields.get("licence_spdx"),
                licence_reference=fields.get("licence_reference"),
                enabled=bool(initial_enabled),
            )
        else:
            self._validate_fixture_location(canonical_location)
        self._require_tenant_kb(connection, tenant_id, str(fields["target_kb_id"]))
        existing_name = connection.execute(
            text(
                "SELECT 1 FROM source WHERE scope = 'tenant' AND tenant_id = :tenant_id "
                "AND name = :name"
            ),
            {"tenant_id": tenant_id, "name": fields["name"]},
        ).first()
        if existing_name is not None:
            raise SourceError("source_name_conflict", "a source with this name already exists")
        if initial_enabled and not (
            str(fields.get("licence_spdx") or "").strip()
            and str(fields.get("licence_reference") or "").strip()
        ):
            raise SourceLicenceError(
                "licence_required",
                "source cannot be enabled without a verified licence SPDX and reference",
            )
        source_id = _new_id("src")
        version_id = _new_id("srcv")
        licence_present = bool(
            fields.get("licence_spdx")
            and str(fields.get("licence_spdx")).strip()
            and fields.get("licence_reference")
            and str(fields.get("licence_reference")).strip()
        )
        status = "verified" if licence_present else "pending_verification"
        connection.execute(
            text(
                """
                INSERT INTO source (
                    source_id, scope, tenant_id, name, publisher, owner_actor_id,
                    canonical_location, update_cadence, staleness_tolerance_seconds,
                    pinned_policy, licence_spdx, licence_reference,
                    licence_verified_at, licence_verified_by, allowed_use_note,
                    enabled, status
                ) VALUES (
                    :source_id, 'tenant', :tenant_id, :name, :publisher, :actor,
                    :canonical_location, :update_cadence, :tolerance,
                    'hold', :licence_spdx, :licence_reference,
                    CASE WHEN :licence_present THEN now() ELSE NULL END,
                    CASE WHEN :licence_present THEN :actor ELSE NULL END,
                    :allowed_use_note, false, :status
                )
                """
            ),
            {
                "source_id": source_id,
                "tenant_id": tenant_id,
                "name": fields["name"],
                "publisher": fields["publisher"],
                "actor": actor_id,
                "canonical_location": fields["canonical_location"],
                "update_cadence": fields["update_cadence"],
                "tolerance": fields.get("staleness_tolerance_seconds"),
                "licence_spdx": fields.get("licence_spdx"),
                "licence_reference": fields.get("licence_reference"),
                "licence_present": licence_present,
                "allowed_use_note": fields["allowed_use_note"],
                "status": status,
            },
        )
        connection.execute(
            text(
                """
                INSERT INTO source_version (
                    source_version_id, source_id, version_label, commit_sha,
                    snapshot_date, verification_state, verified_by, verified_at,
                    licence_snapshot
                ) VALUES (
                    :version_id, :source_id, :version_label, :commit_sha,
                    CAST(:snapshot_date AS date), :verification_state,
                    CASE WHEN :verified THEN :actor ELSE NULL END,
                    CASE WHEN :verified THEN now() ELSE NULL END,
                    :licence_snapshot
                )
                """
            ),
            {
                "version_id": version_id,
                "source_id": source_id,
                "version_label": fields["version_label"],
                "commit_sha": fields.get("commit_sha"),
                "snapshot_date": fields.get("snapshot_date"),
                "verification_state": "verified" if licence_present else "pending",
                "verified": licence_present,
                "actor": actor_id,
                "licence_snapshot": (
                    f"{fields['licence_spdx']} | {fields['licence_reference']}"
                    if licence_present
                    else None
                ),
            },
        )
        connection.execute(
            text(
                """
                INSERT INTO tenant_source_enablement (
                    tenant_id, source_id, kb_id, enabled, enabled_by
                ) VALUES (
                    :tenant_id, :source_id, :kb_id, false, :actor
                )
                """
            ),
            {
                "tenant_id": tenant_id,
                "source_id": source_id,
                "kb_id": fields["target_kb_id"],
                "actor": actor_id,
            },
        )
        if initial_enabled:
            self._apply_enable_disable(
                connection,
                tenant_id=tenant_id,
                actor_id=actor_id,
                source_id=source_id,
                enabled=True,
            )
        append_audit_event(
            connection,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="source.registry.registered",
            object_type="source",
            object_id=source_id,
            outcome="registered",
            approval_id=approval_id,
            version_ids={
                "source_version_id": version_id,
                "version_label": fields["version_label"],
                "licence_spdx": fields.get("licence_spdx"),
                "target_kb_id": fields["target_kb_id"],
                "approval_id": approval_id,
            },
        )
        return source_id, version_id

    def _apply_enable_disable(
        self,
        connection: Connection,
        *,
        tenant_id: str,
        actor_id: str,
        source_id: str,
        enabled: bool,
        kb_id: str | None = None,
    ) -> None:
        source = self._get_source_row(connection, tenant_id, source_id)
        if enabled:
            if not (
                str(source["licence_spdx"] or "").strip()
                and str(source["licence_reference"] or "").strip()
            ):
                raise SourceLicenceError(
                    "licence_required",
                    "source cannot be enabled without a verified licence SPDX and reference",
                )
            canonical_location = str(source["canonical_location"] or "")
            if canonical_location.startswith("https://"):
                spec = APPROVED_REAL_SOURCES.get(str(source["name"]))
                if spec is None:
                    raise SourceLicenceError(
                        "source_not_approved",
                        "only the three approved active real sources can be enabled",
                    )
                verified = connection.execute(
                    text(
                        "SELECT 1 FROM source_version WHERE source_id = :source_id "
                        "AND version_label = :label AND commit_sha = :commit "
                        "AND verification_state = 'verified' LIMIT 1"
                    ),
                    {
                        "source_id": source_id,
                        "label": spec.version_label,
                        "commit": spec.commit_sha,
                    },
                ).first()
            else:
                verified = connection.execute(
                    text(
                        "SELECT 1 FROM source_version WHERE source_id = :source_id "
                        "AND verification_state = 'verified' LIMIT 1"
                    ),
                    {"source_id": source_id},
                ).first()
            if verified is None:
                raise SourceLicenceError(
                    "licence_required", "source has no verified pinned version"
                )
            status = "verified"
        else:
            status = "disabled"
        connection.execute(
            text(
                "UPDATE source SET enabled = :enabled, status = :status, updated_at = now() "
                "WHERE source_id = :source_id"
            ),
            {"enabled": enabled, "status": status, "source_id": source_id},
        )
        params: dict[str, Any] = {
            "tenant_id": tenant_id,
            "source_id": source_id,
            "enabled": enabled,
            "actor": actor_id,
        }
        clause = ""
        if kb_id is not None:
            self._require_tenant_kb(connection, tenant_id, kb_id)
            connection.execute(
                text(
                    """
                    INSERT INTO tenant_source_enablement (
                        tenant_id, source_id, kb_id, enabled, enabled_by, disabled_at
                    ) VALUES (
                        :tenant_id, :source_id, :kb_id, :enabled, :actor,
                        CASE WHEN :enabled THEN NULL ELSE now() END
                    )
                    ON CONFLICT (tenant_id, source_id, kb_id) DO UPDATE SET
                        enabled = EXCLUDED.enabled,
                        enabled_by = EXCLUDED.enabled_by,
                        disabled_at = EXCLUDED.disabled_at
                    """
                ),
                {**params, "kb_id": kb_id},
            )
            clause = "AND kb_id = :kb_id"
            params["kb_id"] = kb_id
        connection.execute(
            text(
                "UPDATE tenant_source_enablement SET enabled = :enabled, "
                "enabled_by = :actor, disabled_at = CASE WHEN :enabled THEN NULL "
                f"ELSE now() END WHERE tenant_id = :tenant_id AND source_id = :source_id {clause}"
            ),
            params,
        )

    def register_fixture_source(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        name: str,
        publisher: str,
        canonical_location: str,
        update_cadence: str,
        licence_spdx: str | None,
        licence_reference: str | None,
        allowed_use_note: str,
        version_label: str,
        target_kb_id: str,
        commit_sha: str | None = None,
        snapshot_date: str | None = None,
        enabled: bool = False,
        staleness_tolerance_seconds: int | None = None,
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        if name not in APPROVED_FIVE:
            raise SourceApprovalRequiredError(
                "registry_change_approval_required",
                "adding a source outside the five approved sources requires an approved "
                "POST /source-registry-changes add_source change",
            )
        fields = {
            "name": name,
            "publisher": publisher,
            "canonical_location": canonical_location,
            "update_cadence": update_cadence,
            "licence_spdx": licence_spdx,
            "licence_reference": licence_reference,
            "allowed_use_note": allowed_use_note,
            "version_label": version_label,
            "target_kb_id": target_kb_id,
            "commit_sha": commit_sha,
            "snapshot_date": snapshot_date,
            "staleness_tolerance_seconds": staleness_tolerance_seconds,
        }
        if enabled and (not licence_spdx or not licence_spdx.strip() or not licence_reference):
            raise SourceLicenceError(
                "licence_required",
                "source cannot be enabled without a verified licence SPDX and reference",
            )
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            source_id, _ = self._insert_fixture_source(
                connection,
                tenant_id=tenant_id,
                actor_id=actor_id,
                fields=fields,
                approval_id=approval_id,
                initial_enabled=enabled,
            )
        return self.get_source(tenant_id, source_id) or {}

    def set_source_enabled(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        source_id: str,
        kb_id: str,
        enabled: bool,
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            self._get_source_row(connection, tenant_id, source_id)
            self._apply_enable_disable(
                connection,
                tenant_id=tenant_id,
                actor_id=actor_id,
                source_id=source_id,
                enabled=enabled,
                kb_id=kb_id,
            )
            append_audit_event(
                connection,
                tenant_id=tenant_id,
                actor_id=actor_id,
                action="source.registry.enabled" if enabled else "source.registry.disabled",
                object_type="source",
                object_id=source_id,
                outcome="enabled" if enabled else "disabled",
                approval_id=approval_id,
                version_ids={"kb_id": kb_id, "approval_id": approval_id},
            )
        return self.get_source(tenant_id, source_id) or {}

    def _normalize_change_payload(
        self,
        connection: Connection,
        tenant_id: str,
        change_type: str,
        source_id: str | None,
        payload: dict[str, Any],
    ) -> tuple[str | None, dict[str, Any], Any]:
        if not isinstance(payload, dict):
            raise SourceError("invalid_payload", "source registry change payload must be an object")
        if change_type == "add_source":
            if source_id is not None:
                raise SourceError("invalid_payload", "add_source must not include source_id")
            allowed = {
                "name",
                "publisher",
                "canonical_location",
                "update_cadence",
                "licence_spdx",
                "licence_reference",
                "allowed_use_note",
                "version_label",
                "commit_sha",
                "snapshot_date",
                "target_kb_id",
                "staleness_tolerance_seconds",
                "enabled",
            }
            unknown = set(payload) - allowed
            if unknown:
                raise SourceError(
                    "invalid_payload", f"unknown add_source fields: {sorted(unknown)}"
                )
            missing = [
                key
                for key in (
                    "name",
                    "publisher",
                    "canonical_location",
                    "update_cadence",
                    "allowed_use_note",
                    "version_label",
                    "target_kb_id",
                )
                if not str(payload.get(key) or "").strip()
            ]
            if missing:
                raise SourceError("missing_field", f"missing required fields: {', '.join(missing)}")
            canonical_location = str(payload["canonical_location"])
            self._validate_source_location(canonical_location)
            if canonical_location.startswith("https://"):
                self._validate_https_registration(
                    name=str(payload["name"]),
                    canonical_location=canonical_location,
                    version_label=str(payload["version_label"]),
                    commit_sha=payload.get("commit_sha"),
                    licence_spdx=payload.get("licence_spdx"),
                    licence_reference=payload.get("licence_reference"),
                    enabled=bool(payload.get("enabled", False)),
                )
            self._require_tenant_kb(connection, tenant_id, str(payload["target_kb_id"]))
            normalized = {key: payload[key] for key in allowed if key in payload}
            normalized["enabled"] = bool(payload.get("enabled", False))
            if normalized["enabled"] and not (
                str(normalized.get("licence_spdx") or "").strip()
                and str(normalized.get("licence_reference") or "").strip()
            ):
                raise SourceLicenceError(
                    "licence_required",
                    "source cannot be enabled without a verified licence SPDX and reference",
                )
            return None, normalized, None
        if not source_id:
            raise SourceError("missing_field", "source_id is required for this change type")
        source = self._get_source_row(connection, tenant_id, source_id)
        if change_type == "enable":
            if payload.get("enabled", True) is not True:
                raise SourceError("invalid_payload", "enable change requires enabled=true")
            if (
                str(source["canonical_location"] or "").startswith("https://")
                and str(source["name"]) not in APPROVED_REAL_SOURCES
            ):
                raise SourceApprovalRequiredError(
                    "source_deferred",
                    "deferred real sources cannot be enabled",
                )
            normalized = {"enabled": True}
            if payload.get("kb_id") is not None:
                self._require_tenant_kb(connection, tenant_id, str(payload["kb_id"]))
                normalized["kb_id"] = payload["kb_id"]
            unknown = set(payload) - {"enabled", "kb_id"}
            if unknown:
                raise SourceError("invalid_payload", f"unknown fields: {sorted(unknown)}")
            return source_id, normalized, source
        if change_type == "disable":
            if payload.get("enabled", False) is not False:
                raise SourceError("invalid_payload", "disable change requires enabled=false")
            normalized = {"enabled": False}
            if payload.get("kb_id") is not None:
                self._require_tenant_kb(connection, tenant_id, str(payload["kb_id"]))
                normalized["kb_id"] = payload["kb_id"]
            unknown = set(payload) - {"enabled", "kb_id"}
            if unknown:
                raise SourceError("invalid_payload", f"unknown fields: {sorted(unknown)}")
            return source_id, normalized, source
        if change_type == "version_boundary_update":
            allowed = {"version_label", "commit_sha", "snapshot_date"}
            unknown = set(payload) - allowed
            if unknown:
                raise SourceError("invalid_payload", f"unknown fields: {sorted(unknown)}")
            if not str(payload.get("version_label") or "").strip():
                raise SourceError("missing_field", "version_label is required")
            if not (
                str(source["licence_spdx"] or "").strip()
                and str(source["licence_reference"] or "").strip()
            ):
                raise SourceLicenceError(
                    "licence_required", "version update requires a verified licence"
                )
            canonical_location = str(source["canonical_location"] or "")
            if canonical_location.startswith("https://"):
                spec = APPROVED_REAL_SOURCES.get(str(source["name"]))
                if spec is None:
                    raise SourceError(
                        "source_not_approved",
                        "deferred sources cannot receive a version update",
                    )
                if (
                    str(payload.get("version_label")) != spec.version_label
                    or payload.get("commit_sha") != spec.commit_sha
                ):
                    raise SourceError(
                        "pin_mismatch",
                        "version update must match the approved immutable pin",
                    )
            return source_id, {key: payload[key] for key in allowed if key in payload}, source
        if change_type == "licence_update":
            if (
                not str(payload.get("licence_spdx") or "").strip()
                or not str(payload.get("licence_reference") or "").strip()
            ):
                raise SourceLicenceError(
                    "licence_required", "licence SPDX and reference are both required"
                )
            allowed = {"licence_spdx", "licence_reference"}
            unknown = set(payload) - allowed
            if unknown:
                raise SourceError("invalid_payload", f"unknown fields: {sorted(unknown)}")
            if str(source["canonical_location"] or "").startswith("https://"):
                spec = APPROVED_REAL_SOURCES.get(str(source["name"]))
                if spec is None:
                    raise SourceError(
                        "source_not_approved", "deferred sources cannot receive a licence update"
                    )
                if (
                    str(payload.get("licence_spdx") or "").strip() != spec.licence_spdx
                    or str(payload.get("licence_reference") or "").strip() != spec.licence_reference
                ):
                    raise SourceLicenceError(
                        "licence_mismatch",
                        "licence update must match the approved source licence",
                    )
            return source_id, dict(payload), source
        if change_type == "corpus_boundary":
            allowed = {"allowed_use_note"}
            unknown = set(payload) - allowed
            if unknown:
                raise SourceError("invalid_payload", f"unknown fields: {sorted(unknown)}")
            if not str(payload.get("allowed_use_note") or "").strip():
                raise SourceError("missing_field", "allowed_use_note is required")
            return source_id, dict(payload), source
        raise SourceError("invalid_change_type", "unsupported source registry change type")

    def _digests(
        self,
        change_type: str,
        source_id: str | None,
        source: Any,
        payload: dict[str, Any],
    ) -> tuple[str | None, str]:
        if source is None:
            before = None
        else:
            before_obj = {
                "source_id": source["source_id"],
                "enabled": bool(source["enabled"]),
                "status": source["status"],
                "licence_spdx": source["licence_spdx"],
                "licence_reference": source["licence_reference"],
                "allowed_use_note": source["allowed_use_note"],
            }
            before = hashlib.sha256(
                json.dumps(before_obj, sort_keys=True, separators=(",", ":"), default=str).encode()
            ).hexdigest()
        after_obj = {
            "change_type": change_type,
            "source_id": source_id,
            "payload": payload,
        }
        after = hashlib.sha256(
            json.dumps(after_obj, sort_keys=True, separators=(",", ":"), default=str).encode()
        ).hexdigest()
        return before, after

    def _change_select(self) -> str:
        return (
            "SELECT c.*, ar.state AS approval_state, ar.proposed_action AS proposed_action "
            "FROM source_registry_change c "
            "LEFT JOIN approval_request ar ON ar.approval_id = c.approval_id "
        )

    def _change_dict(self, row: Any) -> dict[str, Any]:
        proposed = row.get("proposed_action") if hasattr(row, "get") else None
        if isinstance(proposed, str):
            try:
                proposed = json.loads(proposed)
            except Exception:
                proposed = None
        payload = proposed.get("payload") if isinstance(proposed, dict) else None
        return {
            "change_id": str(row["change_id"]),
            "source_id": row["source_id"],
            "change_type": row["change_type"],
            "before_digest": row["before_digest"],
            "after_digest": row["after_digest"],
            "requested_by": row["requested_by"],
            "approval_id": row["approval_id"],
            "approval_state": row.get("approval_state"),
            "state": row["state"],
            "payload": payload,
            "effective_at": _iso(row["effective_at"]),
            "applied_at": _iso(row["applied_at"]),
            "changed_at": _iso(row["changed_at"]),
            "note": row["note"],
        }

    def create_registry_change(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        change_type: str,
        payload: dict[str, Any],
        approval_policy_version: str,
        required_approvals: int,
        required_roles: list[str] | None = None,
        gate_ids: list[str] | None = None,
        environment: str = "development",
        expires_at: datetime,
        source_id: str | None = None,
        note: str | None = None,
        effective_at: str | None = None,
        idempotency_key: str | None = None,
        payload_hash: str | None = None,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        allowed_types = {
            "add_source",
            "enable",
            "disable",
            "version_boundary_update",
            "licence_update",
            "corpus_boundary",
        }
        if change_type not in allowed_types:
            raise SourceError("invalid_change_type", "unsupported source registry change type")
        if idempotency_key is not None and payload_hash is None:
            raise SourceError("idempotency_required", "payload hash is required for idempotency")
        if not approval_policy_version or not str(approval_policy_version).strip():
            raise SourceError("missing_field", "approval_policy_version is required")
        if required_approvals < 1:
            raise SourceError("invalid_payload", "required_approvals must be >= 1")
        change_id = _new_id("srcchg")
        approval_id = _new_id("apr")
        with self.engine.begin() as connection:
            connection.execute(
                text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                {"tenant_id": tenant_id},
            )
            connection.execute(text("SET LOCAL ROLE rag_app"))
            if idempotency_key is not None and payload_hash is not None:
                existing = lookup_idempotent(
                    connection,
                    tenant_id=tenant_id,
                    key=idempotency_key,
                    payload_hash=payload_hash,
                )
                if existing is not None:
                    return existing
            source_id_norm, normalized, source = self._normalize_change_payload(
                connection, tenant_id, change_type, source_id, payload
            )
            before_digest, after_digest = self._digests(
                change_type, source_id_norm, source, normalized
            )
            snapshot = {
                "change_id": change_id,
                "scope": "tenant",
                "tenant_id": tenant_id,
                "source_id": source_id_norm,
                "change_type": change_type,
                "before_digest": before_digest,
                "after_digest": after_digest,
            }
            proposed_action = {**snapshot, "payload": normalized}
            if not gate_ids:
                raise SourceError(
                    "approval_gate_required",
                    "at least one existing passing gate_result id is required",
                )
            connection.execute(text("SET LOCAL ROLE rag_approval_writer"))
            try:
                for gate_id in gate_ids:
                    gate = (
                        connection.execute(
                            text(
                                "SELECT gate_id, result, tenant_id FROM gate_result "
                                "WHERE gate_id = :gate_id"
                            ),
                            {"gate_id": gate_id},
                        )
                        .mappings()
                        .first()
                    )
                    if gate is None or gate["tenant_id"] != tenant_id:
                        raise SourceError(
                            "invalid_gate",
                            "gate_result does not exist or is outside the tenant",
                        )
                    if gate["result"] != "pass":
                        raise SourceError("gate_not_passed", "gate_result did not pass")
                create_approval_request(
                    connection,
                    approval_id=approval_id,
                    tenant_id=tenant_id,
                    action_type="source_registry_change",
                    target_type="source_registry_change",
                    target_id=change_id,
                    requested_by=actor_id,
                    expires_at=expires_at,
                    required_approvals=required_approvals,
                    approval_policy_version=approval_policy_version,
                    proposed_action=proposed_action,
                    target_snapshot=snapshot,
                    required_roles=required_roles or [],
                    correlation_id=correlation_id,
                )
                for gate_id in gate_ids:
                    add_approval_gate(connection, approval_id=approval_id, gate_id=gate_id)
            except ApprovalError as exc:
                raise SourceError("invalid_approval_request", str(exc)) from exc
            connection.execute(text("SET LOCAL ROLE rag_app"))
            connection.execute(
                text(
                    """
                    INSERT INTO source_registry_change (
                        change_id, source_id, change_type, before_digest, after_digest,
                        requested_by, approval_id, state, scope, tenant_id,
                        effective_at, note
                    ) VALUES (
                        :change_id, :source_id, :change_type, :before_digest, :after_digest,
                        :actor, :approval_id, 'pending_approval', 'tenant', :tenant_id,
                        CAST(:effective_at AS timestamptz), :note
                    )
                    """
                ),
                {
                    "change_id": change_id,
                    "source_id": source_id_norm,
                    "change_type": change_type,
                    "before_digest": before_digest,
                    "after_digest": after_digest,
                    "actor": actor_id,
                    "approval_id": approval_id,
                    "tenant_id": tenant_id,
                    "effective_at": effective_at,
                    "note": note,
                },
            )
            row = (
                connection.execute(
                    text(self._change_select() + "WHERE c.change_id = :change_id"),
                    {"change_id": change_id},
                )
                .mappings()
                .first()
            )
            result = self._change_dict(row)
            append_audit_event(
                connection,
                tenant_id=tenant_id,
                actor_id=actor_id,
                action="source.registry.change.created",
                object_type="source_registry_change",
                object_id=change_id,
                outcome="pending_approval",
                approval_id=approval_id,
                correlation_id=correlation_id,
                version_ids={
                    "source_id": source_id_norm,
                    "change_type": change_type,
                    "before_digest": before_digest,
                    "after_digest": after_digest,
                },
            )
            if idempotency_key is not None and payload_hash is not None:
                save_idempotent(
                    connection,
                    tenant_id=tenant_id,
                    key=idempotency_key,
                    payload_hash=payload_hash,
                    result=result,
                )
        return result

    def get_registry_change(self, tenant_id: str, change_id: str) -> dict[str, Any] | None:
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text(
                        self._change_select() + "WHERE c.change_id = :id AND c.scope = 'tenant' "
                        "AND c.tenant_id = :tenant_id"
                    ),
                    {"id": change_id, "tenant_id": tenant_id},
                )
                .mappings()
                .first()
            )
        return None if row is None else self._change_dict(row)

    def list_registry_changes(
        self, tenant_id: str, source_id: str | None = None
    ) -> list[dict[str, Any]]:
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            params: dict[str, Any] = {"tenant_id": tenant_id}
            clause = ""
            if source_id:
                clause = "AND c.source_id = :source_id"
                params["source_id"] = source_id
            rows = (
                connection.execute(
                    text(
                        self._change_select()
                        + "WHERE c.scope = 'tenant' AND c.tenant_id = :tenant_id "
                        + f"{clause} ORDER BY c.changed_at DESC, c.change_id"
                    ),
                    params,
                )
                .mappings()
                .all()
            )
        return [self._change_dict(row) for row in rows]

    def apply_registry_change(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        change_id: str,
        approval_id: str | None = None,
        idempotency_key: str | None = None,
        payload_hash: str | None = None,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        if idempotency_key is not None and payload_hash is None:
            raise SourceError("idempotency_required", "payload hash is required for idempotency")
        with self.engine.begin() as connection:
            connection.execute(
                text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                {"tenant_id": tenant_id},
            )
            connection.execute(text("SET LOCAL ROLE rag_app"))
            if idempotency_key is not None and payload_hash is not None:
                existing = lookup_idempotent(
                    connection,
                    tenant_id=tenant_id,
                    key=idempotency_key,
                    payload_hash=payload_hash,
                )
                if existing is not None:
                    return existing
            change = (
                connection.execute(
                    text(
                        self._change_select() + "WHERE c.change_id = :id AND c.scope = 'tenant' "
                        "AND c.tenant_id = :tenant_id FOR UPDATE OF c"
                    ),
                    {"id": change_id, "tenant_id": tenant_id},
                )
                .mappings()
                .first()
            )
            if change is None:
                raise SourceError("not_found", "Registry change not found", status_code=404)
            if change["state"] == "applied":
                raise SourceError(
                    "change_already_applied", "Registry change is already applied", 409
                )
            if change["state"] != "pending_approval":
                raise SourceError(
                    "change_not_pending", "Registry change is not pending approval", 409
                )
            if approval_id is not None and approval_id != change["approval_id"]:
                raise SourceApprovalRequiredError(
                    "approval_binding_mismatch",
                    "approval_id does not match the registry change record",
                )
            try:
                approval = assert_approval_valid(
                    connection,
                    approval_id=str(change["approval_id"]),
                    action_type="source_registry_change",
                    target_type="source_registry_change",
                    target_id=change_id,
                )
            except ApprovalError as exc:
                raise SourceApprovalRequiredError("approval_required", str(exc)) from exc
            proposed = approval.get("proposed_action") or {}
            if isinstance(proposed, str):
                proposed = json.loads(proposed)
            payload = proposed.get("payload") if isinstance(proposed, dict) else None
            if not isinstance(payload, dict):
                raise SourceApprovalRequiredError(
                    "approval_binding_mismatch", "approval request has no change payload"
                )
            change_type = str(change["change_type"])
            applied_source_id: str | None = (
                str(change["source_id"]) if change["source_id"] else None
            )
            if change_type == "add_source":
                initial_enabled = bool(payload.get("enabled", False))
                fields = {key: value for key, value in payload.items() if key != "enabled"}
                applied_source_id, _ = self._insert_fixture_source(
                    connection,
                    tenant_id=tenant_id,
                    actor_id=actor_id,
                    fields=fields,
                    approval_id=str(change["approval_id"]),
                    initial_enabled=initial_enabled,
                )
            elif change_type in ("enable", "disable"):
                assert applied_source_id is not None
                self._apply_enable_disable(
                    connection,
                    tenant_id=tenant_id,
                    actor_id=actor_id,
                    source_id=applied_source_id,
                    enabled=bool(payload.get("enabled", change_type == "enable")),
                    kb_id=payload.get("kb_id"),
                )
            elif change_type == "version_boundary_update":
                assert applied_source_id is not None
                source = self._get_source_row(connection, tenant_id, applied_source_id)
                if not (
                    str(source["licence_spdx"] or "").strip()
                    and str(source["licence_reference"] or "").strip()
                ):
                    raise SourceLicenceError(
                        "licence_required", "version update requires a verified licence"
                    )
                if str(source["canonical_location"] or "").startswith("https://"):
                    spec = APPROVED_REAL_SOURCES.get(str(source["name"]))
                    if spec is None:
                        raise SourceError(
                            "source_not_approved",
                            "deferred sources cannot receive a version update",
                        )
                    if (
                        str(payload.get("version_label")) != spec.version_label
                        or payload.get("commit_sha") != spec.commit_sha
                    ):
                        raise SourceError(
                            "pin_mismatch",
                            "version update must match the approved immutable pin",
                        )
                existing_version = connection.execute(
                    text(
                        "SELECT source_version_id FROM source_version "
                        "WHERE source_id = :source_id AND version_label = :label"
                    ),
                    {"source_id": applied_source_id, "label": payload["version_label"]},
                ).first()
                if existing_version is None:
                    version_id = _new_id("srcv")
                    connection.execute(
                        text(
                            """
                            INSERT INTO source_version (
                                source_version_id, source_id, version_label, commit_sha,
                                snapshot_date, verification_state, verified_by, verified_at,
                                licence_snapshot
                            ) VALUES (
                                :version_id, :source_id, :label, :commit_sha,
                                CAST(:snapshot_date AS date), 'verified', :actor, now(),
                                :licence_snapshot
                            )
                            """
                        ),
                        {
                            "version_id": version_id,
                            "source_id": applied_source_id,
                            "label": payload["version_label"],
                            "commit_sha": payload.get("commit_sha"),
                            "snapshot_date": payload.get("snapshot_date"),
                            "actor": actor_id,
                            "licence_snapshot": (
                                f"{source['licence_spdx']} | {source['licence_reference']}"
                            ),
                        },
                    )
                    append_audit_event(
                        connection,
                        tenant_id=tenant_id,
                        actor_id=actor_id,
                        action="source.version.verified",
                        object_type="source_version",
                        object_id=version_id,
                        outcome="verified",
                        approval_id=str(change["approval_id"]),
                        version_ids={
                            "source_id": applied_source_id,
                            "version_label": payload["version_label"],
                        },
                    )
            elif change_type == "licence_update":
                assert applied_source_id is not None
                spdx = str(payload.get("licence_spdx") or "").strip()
                reference = str(payload.get("licence_reference") or "").strip()
                if not spdx or not reference:
                    raise SourceLicenceError(
                        "licence_required", "licence SPDX and reference are both required"
                    )
                current_source = self._get_source_row(connection, tenant_id, applied_source_id)
                if str(current_source["canonical_location"] or "").startswith("https://"):
                    spec = APPROVED_REAL_SOURCES.get(str(current_source["name"]))
                    if spec is None:
                        raise SourceError(
                            "source_not_approved",
                            "deferred sources cannot receive a licence update",
                        )
                    if spdx != spec.licence_spdx or reference != spec.licence_reference:
                        raise SourceLicenceError(
                            "licence_mismatch",
                            "licence update must match the approved source licence",
                        )
                connection.execute(
                    text(
                        """
                        UPDATE source SET licence_spdx = :spdx, licence_reference = :reference,
                            licence_verified_at = now(), licence_verified_by = :actor,
                            updated_at = now()
                        WHERE source_id = :source_id
                        """
                    ),
                    {
                        "spdx": spdx,
                        "reference": reference,
                        "actor": actor_id,
                        "source_id": applied_source_id,
                    },
                )
            elif change_type == "corpus_boundary":
                assert applied_source_id is not None
                connection.execute(
                    text(
                        "UPDATE source SET allowed_use_note = :note, updated_at = now() "
                        "WHERE source_id = :source_id"
                    ),
                    {"note": payload["allowed_use_note"], "source_id": applied_source_id},
                )
            else:
                raise SourceError("invalid_change_type", "unsupported source registry change type")
            connection.execute(
                text(
                    "UPDATE source_registry_change SET state = 'applied', "
                    "applied_at = now() WHERE change_id = :id"
                ),
                {"id": change_id},
            )
            updated_change = (
                connection.execute(
                    text(self._change_select() + "WHERE c.change_id = :change_id"),
                    {"change_id": change_id},
                )
                .mappings()
                .first()
            )
            source_result = (
                self._load_source(connection, tenant_id, applied_source_id)
                if applied_source_id
                else None
            )
            result = {
                "change": self._change_dict(updated_change),
                "source": source_result,
            }
            append_audit_event(
                connection,
                tenant_id=tenant_id,
                actor_id=actor_id,
                action="source.registry.change.applied",
                object_type="source_registry_change",
                object_id=change_id,
                outcome="applied",
                approval_id=str(change["approval_id"]),
                correlation_id=correlation_id,
                version_ids={
                    "source_id": applied_source_id,
                    "change_type": change_type,
                    "before_digest": change["before_digest"],
                    "after_digest": change["after_digest"],
                },
            )
            if idempotency_key is not None and payload_hash is not None:
                save_idempotent(
                    connection,
                    tenant_id=tenant_id,
                    key=idempotency_key,
                    payload_hash=payload_hash,
                    result=result,
                )
        return result

    def _approval_change(
        self,
        connection: Connection,
        *,
        tenant_id: str,
        approval_id: str,
        expected_source_id: str | None,
        expected_fields: dict[str, Any] | None = None,
        expected_kb_id: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        approval = (
            connection.execute(
                text(
                    "SELECT approval_id, target_type, target_id, state, proposed_action "
                    "FROM approval_request WHERE approval_id = :approval_id "
                    "AND tenant_id = :tenant_id"
                ),
                {"approval_id": approval_id, "tenant_id": tenant_id},
            )
            .mappings()
            .first()
        )
        if (
            approval is None
            or approval["target_type"] != "source_registry_change"
            or approval["state"] != "approved"
        ):
            raise SourceApprovalRequiredError(
                "registry_change_approval_required",
                "an approved source_registry_change request is required",
            )
        change_id = str(approval["target_id"])
        change = (
            connection.execute(
                text(
                    "SELECT * FROM source_registry_change WHERE change_id = :id "
                    "AND scope = 'tenant' AND tenant_id = :tenant_id"
                ),
                {"id": change_id, "tenant_id": tenant_id},
            )
            .mappings()
            .first()
        )
        if change is None:
            raise SourceApprovalRequiredError(
                "approval_binding_mismatch", "approval request does not target a tenant change"
            )
        if expected_source_id is not None and str(change["source_id"] or "") != expected_source_id:
            raise SourceApprovalRequiredError(
                "approval_binding_mismatch", "approval change targets a different source"
            )
        proposed = approval["proposed_action"] or {}
        if isinstance(proposed, str):
            proposed = json.loads(proposed)
        payload = proposed.get("payload") if isinstance(proposed, dict) else None
        if not isinstance(payload, dict):
            raise SourceApprovalRequiredError(
                "approval_binding_mismatch", "approval request has no source change payload"
            )
        if expected_fields:
            for key, value in expected_fields.items():
                if value is not None and payload.get(key) != value:
                    raise SourceApprovalRequiredError(
                        "approval_binding_mismatch",
                        f"requested field {key!r} does not match the approved change",
                    )
        if expected_kb_id is not None and payload.get("kb_id") not in (None, expected_kb_id):
            raise SourceApprovalRequiredError(
                "approval_binding_mismatch", "approved change targets a different knowledge base"
            )
        return change_id, payload

    def apply_change_for_approval(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        approval_id: str,
        expected_source_id: str | None = None,
        expected_fields: dict[str, Any] | None = None,
        expected_kb_id: str | None = None,
        idempotency_key: str | None = None,
        payload_hash: str | None = None,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            change_id, _ = self._approval_change(
                connection,
                tenant_id=tenant_id,
                approval_id=approval_id,
                expected_source_id=expected_source_id,
                expected_fields=expected_fields,
                expected_kb_id=expected_kb_id,
            )
        return self.apply_registry_change(
            tenant_id=tenant_id,
            actor_id=actor_id,
            change_id=change_id,
            approval_id=approval_id,
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            correlation_id=correlation_id,
        )

    def _source_dict(self, row: Any) -> dict[str, Any]:
        return {
            "source_id": str(row["source_id"]),
            "scope": row["scope"],
            "name": row["name"],
            "publisher": row["publisher"],
            "owner_actor_id": row["owner_actor_id"],
            "canonical_location": row["canonical_location"],
            "update_cadence": row["update_cadence"],
            "staleness_tolerance_seconds": row["staleness_tolerance_seconds"],
            "pinned_policy": row["pinned_policy"],
            "licence_spdx": row["licence_spdx"],
            "licence_reference": row["licence_reference"],
            "licence_verified_at": _iso(row["licence_verified_at"]),
            "allowed_use_note": row["allowed_use_note"],
            "enabled": bool(row["enabled"]),
            "status": row["status"],
            "last_checked_at": _iso(row["last_checked_at"]),
            "next_check_at": _iso(row["next_check_at"]),
        }

    def get_source(self, tenant_id: str, source_id: str) -> dict[str, Any] | None:
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text("SELECT * FROM source WHERE source_id = :source_id"),
                    {"source_id": source_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            versions = (
                connection.execute(
                    text(
                        "SELECT source_version_id, version_label, commit_sha, snapshot_date, "
                        "verification_state, licence_snapshot FROM source_version "
                        "WHERE source_id = :source_id ORDER BY version_label"
                    ),
                    {"source_id": source_id},
                )
                .mappings()
                .all()
            )
            enablements = (
                connection.execute(
                    text(
                        "SELECT kb_id, enabled, enabled_by, created_at, disabled_at "
                        "FROM tenant_source_enablement WHERE source_id = :source_id "
                        "ORDER BY kb_id"
                    ),
                    {"source_id": source_id},
                )
                .mappings()
                .all()
            )
        result = self._source_dict(row)
        result["versions"] = [
            {
                "source_version_id": str(v["source_version_id"]),
                "version_label": v["version_label"],
                "commit_sha": v["commit_sha"],
                "snapshot_date": str(v["snapshot_date"]) if v["snapshot_date"] else None,
                "verification_state": v["verification_state"],
                "licence_snapshot": v["licence_snapshot"],
            }
            for v in versions
        ]
        result["enablements"] = [
            {
                "kb_id": e["kb_id"],
                "enabled": bool(e["enabled"]),
                "enabled_by": e["enabled_by"],
                "created_at": _iso(e["created_at"]),
                "disabled_at": _iso(e["disabled_at"]),
            }
            for e in enablements
        ]
        return result

    def list_sources(self, tenant_id: str) -> list[dict[str, Any]]:
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            rows = (
                connection.execute(text("SELECT * FROM source ORDER BY name, source_id"))
                .mappings()
                .all()
            )
        return [self._source_dict(row) for row in rows]

    def list_status_events(
        self, tenant_id: str, source_id: str | None = None
    ) -> list[dict[str, Any]]:
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            params: dict[str, Any] = {}
            clause = ""
            if source_id:
                clause = "WHERE source_id = :source_id"
                params["source_id"] = source_id
            rows = (
                connection.execute(
                    text(
                        "SELECT event_id, source_id, tenant_id, status, error_code, detail, "
                        "job_id, observed_at FROM source_status_event "
                        f"{clause} ORDER BY observed_at DESC, event_id"
                    ),
                    params,
                )
                .mappings()
                .all()
            )
        return [
            {
                "event_id": str(row["event_id"]),
                "source_id": row["source_id"],
                "tenant_id": row["tenant_id"],
                "status": row["status"],
                "error_code": row["error_code"],
                "detail": row["detail"],
                "job_id": row["job_id"],
                "observed_at": _iso(row["observed_at"]),
            }
            for row in rows
        ]

    def refresh_staleness(self, tenant_id: str) -> int:
        now = _now()
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            rows = (
                connection.execute(
                    text(
                        "SELECT source_id, status, last_checked_at, staleness_tolerance_seconds "
                        "FROM source WHERE tenant_id = :tenant_id AND enabled = true "
                        "AND staleness_tolerance_seconds IS NOT NULL"
                    ),
                    {"tenant_id": tenant_id},
                )
                .mappings()
                .all()
            )
            marked = 0
            for row in rows:
                last_checked = row["last_checked_at"]
                tolerance = int(row["staleness_tolerance_seconds"])
                if (
                    last_checked is not None
                    and row["status"] != "stale"
                    and now - last_checked > timedelta(seconds=tolerance)
                ):
                    connection.execute(
                        text(
                            "UPDATE source SET status = 'stale', updated_at = now() "
                            "WHERE source_id = :source_id"
                        ),
                        {"source_id": row["source_id"]},
                    )
                    connection.execute(
                        text(
                            """
                            INSERT INTO source_status_event (
                                event_id, source_id, tenant_id, status, error_code, detail
                            ) VALUES (
                                :event_id, :source_id, :tenant_id, 'stale',
                                'staleness_tolerance_exceeded', 'source check is overdue'
                            )
                            """
                        ),
                        {
                            "event_id": _new_id("sse"),
                            "source_id": row["source_id"],
                            "tenant_id": tenant_id,
                        },
                    )
                    append_audit_event(
                        connection,
                        tenant_id=tenant_id,
                        actor_id=None,
                        action="source.status.stale",
                        object_type="source",
                        object_id=str(row["source_id"]),
                        outcome="stale",
                        version_ids={"tolerance_seconds": tolerance},
                    )
                    marked += 1
        return marked

    def _read_fixture_pages(self, source: Any) -> list[SourcePage]:
        target = self._resolve_fixture(str(source["canonical_location"]))
        if not target.is_dir():
            raise SourceError("source_unavailable", "fixture source directory does not exist")
        files = sorted(
            path for path in target.rglob("*") if path.is_file() and not path.name.startswith(".")
        )
        if not files:
            raise SourceError("empty_source", "fixture source has no pages")
        pages: list[SourcePage] = []
        for path in files:
            if any(part == ".." for part in path.parts):
                raise SourceError("invalid_fixture_location", "fixture path is invalid")
            relative = path.relative_to(target).as_posix()
            content = path.read_bytes()
            digest = sha256_hex(content)
            pages.append(
                SourcePage(
                    canonical_url=f"fixture://{source['source_id']}/{relative}",
                    title=path.stem.replace("_", " ").replace("-", " "),
                    filename=path.name,
                    mime_type=_CONTENT_TYPES.get(path.suffix.lower(), "application/octet-stream"),
                    content=content,
                    digest=digest,
                    doc_type=path.suffix.lstrip(".") or "txt",
                )
            )
        return pages

    def _validate_real_pages(self, pages: tuple[SourcePage, ...]) -> None:
        if not pages:
            raise SourceError("empty_source", "approved source snapshot has no pages")
        if len(pages) > SNAPSHOT_MAX_PAGES:
            raise SourceError("page_limit_exceeded", "snapshot exceeds the approved page limit")
        total = 0
        for page in pages:
            if len(page.content) > SNAPSHOT_MAX_PAGE_BYTES:
                raise SourceError("page_too_large", "page exceeds the approved per-page limit")
            total += len(page.content)
            if total > SNAPSHOT_MAX_TOTAL_BYTES:
                raise SourceError(
                    "snapshot_too_large", "snapshot exceeds the approved total byte limit"
                )
            parsed = urlsplit(page.canonical_url)
            if parsed.scheme != "https" or (parsed.hostname or "").lower() not in (
                APPROVED_HTTPS_ALLOWLIST
            ):
                raise SourceError(
                    "host_not_allowed", "snapshot page URL is outside the approved HTTPS allow-list"
                )
            if sha256_hex(page.content) != page.digest:
                raise SourceError(
                    "digest_mismatch", "snapshot page digest does not match retrieved content"
                )

    def _store_raw_object(
        self,
        connection: Connection,
        tenant_id: str,
        actor_id: str,
        data: bytes,
        suffix: str,
    ) -> str:
        key = f"tenant/{tenant_id}/sources/{suffix}"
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
                    'application/octet-stream', 'local_dev_only', 'local-dev', 'v1', :created_by
                )
                """
            ),
            {
                "object_key": key,
                "tenant_id": tenant_id,
                "digest": digest,
                "size_bytes": len(data),
                "created_by": actor_id,
            },
        )
        return key


class SourceSyncService(SourceService):
    def __init__(
        self,
        engine: Engine,
        object_store: ObjectStore,
        fixture_root: Path,
        ingestion: IngestionService,
        *,
        fetcher: HttpsFetcher | None = None,
        dns_resolver: Callable[[str], list[str]] | None = None,
    ) -> None:
        super().__init__(engine, object_store, fixture_root, dns_resolver=dns_resolver)
        self.ingestion = ingestion
        self.fetcher = fetcher or HttpsFetcher(dns_resolver=dns_resolver)

    def _record_source_failure(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        source_id: str,
        code: str,
        detail: str,
        job_id: str | None = None,
    ) -> None:
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            connection.execute(
                text(
                    "UPDATE source SET status = 'failed', last_checked_at = now(), "
                    "updated_at = now() WHERE source_id = :source_id"
                ),
                {"source_id": source_id},
            )
            connection.execute(
                text(
                    """
                    INSERT INTO source_status_event (
                        event_id, source_id, tenant_id, status, error_code, detail, job_id
                    ) VALUES (
                        :event_id, :source_id, :tenant_id, 'failed',
                        :error_code, :detail, :job_id
                    )
                    """
                ),
                {
                    "event_id": _new_id("sse"),
                    "source_id": source_id,
                    "tenant_id": tenant_id,
                    "error_code": code,
                    "detail": detail,
                    "job_id": job_id,
                },
            )
            append_audit_event(
                connection,
                tenant_id=tenant_id,
                actor_id=actor_id,
                action="source.sync.failed",
                object_type="source",
                object_id=source_id,
                outcome="failed",
                version_ids={"error_code": code, "job_id": job_id},
            )

    def sync_source(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        source_id: str,
        version_label: str | None = None,
        commit_sha: str | None = None,
        snapshot_date: str | None = None,
    ) -> dict[str, Any]:
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            source = (
                connection.execute(
                    text(
                        "SELECT * FROM source WHERE source_id = :source_id "
                        "AND tenant_id = :tenant_id"
                    ),
                    {"source_id": source_id, "tenant_id": tenant_id},
                )
                .mappings()
                .first()
            )
            if source is None:
                raise SourceError("not_found", "Source not found", status_code=404)
            enablement = (
                connection.execute(
                    text(
                        "SELECT kb_id, enabled FROM tenant_source_enablement "
                        "WHERE tenant_id = :tenant_id AND source_id = :source_id "
                        "ORDER BY kb_id LIMIT 1"
                    ),
                    {"tenant_id": tenant_id, "source_id": source_id},
                )
                .mappings()
                .first()
            )
            if not source["enabled"] or enablement is None or not enablement["enabled"]:
                raise SourceError("source_disabled", "Source is not enabled")
            if (
                not (source["licence_spdx"] or "").strip()
                or not (source["licence_reference"] or "").strip()
            ):
                raise SourceLicenceError(
                    "licence_required", "Source ingestion requires a verified licence"
                )
            canonical_location = str(source["canonical_location"] or "")
            is_https = canonical_location.startswith("https://")
            approval_id: str | None = None
            if is_https:
                if version_label is not None or commit_sha is not None:
                    try:
                        resolve_approved_spec(
                            str(source["name"]),
                            canonical_location,
                            version_label or "",
                            commit_sha,
                        )
                    except SourceFetchError as exc:
                        raise SourceError(exc.code, exc.detail) from exc
                approved_change = (
                    connection.execute(
                        text(
                            "SELECT c.change_id, c.approval_id FROM source_registry_change c "
                            "JOIN approval_request ar ON ar.approval_id = c.approval_id "
                            "WHERE c.scope = 'tenant' AND c.tenant_id = :tenant_id "
                            "AND c.state = 'applied' AND ar.state = 'approved' "
                            "AND c.change_type IN ('add_source', 'version_boundary_update') "
                            "AND (c.source_id = :source_id OR ("
                            "c.change_type = 'add_source' "
                            "AND ar.proposed_action->'payload'->>'name' = :source_name "
                            "AND ar.proposed_action->'payload'->>'canonical_location' "
                            "= :canonical_location)) "
                            "ORDER BY c.applied_at DESC NULLS LAST, c.changed_at DESC LIMIT 1"
                        ),
                        {
                            "source_id": source_id,
                            "tenant_id": tenant_id,
                            "source_name": str(source["name"]),
                            "canonical_location": canonical_location,
                        },
                    )
                    .mappings()
                    .first()
                )
                if approved_change is None:
                    raise SourceApprovalRequiredError(
                        "approval_required",
                        "real source synchronisation requires an applied approved "
                        "source_registry_change",
                    )
                approval_id = str(approved_change["approval_id"])
            kb_id = str(enablement["kb_id"])
            if version_label:
                version = (
                    connection.execute(
                        text(
                            "SELECT * FROM source_version WHERE source_id = :source_id "
                            "AND version_label = :version_label AND "
                            "(commit_sha = :commit_sha "
                            "OR (commit_sha IS NULL AND :commit_sha IS NULL))"
                        ),
                        {
                            "source_id": source_id,
                            "version_label": version_label,
                            "commit_sha": commit_sha,
                        },
                    )
                    .mappings()
                    .first()
                )
                if version is None:
                    version_id = _new_id("srcv")
                    connection.execute(
                        text(
                            """
                            INSERT INTO source_version (
                                source_version_id, source_id, version_label, commit_sha,
                                snapshot_date, verification_state, verified_by,
                                verified_at, licence_snapshot
                            ) VALUES (
                                :version_id, :source_id, :version_label, :commit_sha,
                                CAST(:snapshot_date AS date), 'verified', :actor, now(),
                                :licence_snapshot
                            )
                            """
                        ),
                        {
                            "version_id": version_id,
                            "source_id": source_id,
                            "version_label": version_label,
                            "commit_sha": commit_sha,
                            "snapshot_date": snapshot_date,
                            "actor": actor_id,
                            "licence_snapshot": (
                                f"{source['licence_spdx']} | {source['licence_reference']}"
                            ),
                        },
                    )
                    append_audit_event(
                        connection,
                        tenant_id=tenant_id,
                        actor_id=actor_id,
                        action="source.version.verified",
                        object_type="source_version",
                        object_id=version_id,
                        outcome="verified",
                        version_ids={"source_id": source_id, "version_label": version_label},
                    )
                    version = (
                        connection.execute(
                            text("SELECT * FROM source_version WHERE source_version_id = :id"),
                            {"id": version_id},
                        )
                        .mappings()
                        .one()
                    )
            else:
                version = (
                    connection.execute(
                        text(
                            "SELECT * FROM source_version WHERE source_id = :source_id "
                            "AND verification_state = 'verified' "
                            "ORDER BY verified_at DESC NULLS LAST LIMIT 1"
                        ),
                        {"source_id": source_id},
                    )
                    .mappings()
                    .first()
                )
            if version is None or version["verification_state"] != "verified":
                raise SourceLicenceError(
                    "licence_required", "Source has no verified pinned version"
                )
            if is_https:
                try:
                    spec = resolve_approved_spec(
                        str(source["name"]),
                        canonical_location,
                        str(version["version_label"]),
                        (str(version["commit_sha"]) if version["commit_sha"] else None),
                    )
                except SourceFetchError as exc:
                    raise SourceError(exc.code, exc.detail) from exc
                if (
                    str(source["licence_spdx"]) != spec.licence_spdx
                    or str(source["licence_reference"]) != spec.licence_reference
                ):
                    raise SourceLicenceError(
                        "licence_mismatch",
                        "source licence metadata does not match the approved source licence",
                    )
            failure_code: str | None = None
            failure_detail: str | None = None
            fetched_artefacts: tuple[Any, ...] = ()
            discovered_count = 0
            truncated = False
            notes: dict[str, Any] = {}
            pages: list[SourcePage] = []
            if is_https:
                try:
                    fetched = fetch_real_source(
                        name=str(source["name"]),
                        canonical_location=canonical_location,
                        version_label=str(version["version_label"]),
                        commit_sha=(str(version["commit_sha"]) if version["commit_sha"] else None),
                        fetcher=self.fetcher,
                    )
                    self._validate_real_pages(fetched.pages)
                    pages = list(fetched.pages)
                    fetched_artefacts = fetched.artefacts
                    discovered_count = fetched.discovered_page_count
                    truncated = fetched.truncated
                    notes = {
                        **fetched.notes,
                        "selected_page_count": fetched.selected_page_count,
                        "truncated": fetched.truncated,
                    }
                except SourceFetchError as exc:
                    failure_code = exc.code
                    failure_detail = exc.detail
                except SourceError as exc:
                    failure_code = exc.code
                    failure_detail = exc.detail
            else:
                try:
                    pages = self._read_fixture_pages(source)
                    discovered_count = len(pages)
                except SourceError as exc:
                    failure_code = exc.code
                    failure_detail = exc.detail
            source_meta = dict(source)
            version_meta = dict(version)
            kb_meta = kb_id
            previous = (
                connection.execute(
                    text(
                        "SELECT * FROM snapshot WHERE source_id = :source_id "
                        "ORDER BY started_at DESC LIMIT 1"
                    ),
                    {"source_id": source_id},
                )
                .mappings()
                .first()
            )
        if failure_code is not None:
            self._record_source_failure(
                tenant_id=tenant_id,
                actor_id=actor_id,
                source_id=source_id,
                code=failure_code,
                detail=failure_detail or "source unavailable",
            )
            raise SourceError(failure_code, failure_detail or "source unavailable")
        manifest_entries: list[dict[str, Any]] = [
            {"url": p.canonical_url, "digest": p.digest} for p in pages
        ]
        for artefact in fetched_artefacts:
            manifest_entries.append(
                {
                    "artefact": artefact.name,
                    "url": artefact.canonical_url,
                    "digest": artefact.digest,
                }
            )
        manifest_digest = hashlib.sha256(
            json.dumps(manifest_entries, sort_keys=True).encode()
        ).hexdigest()
        if previous is not None and previous["manifest_digest"] == manifest_digest:
            with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
                tolerance = source_meta["staleness_tolerance_seconds"]
                next_check = _now() + timedelta(seconds=int(tolerance)) if tolerance else None
                connection.execute(
                    text(
                        "UPDATE source SET status = 'indexed', last_checked_at = now(), "
                        "next_check_at = :next_check, updated_at = now() "
                        "WHERE source_id = :source_id"
                    ),
                    {"next_check": next_check, "source_id": source_id},
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO source_status_event (
                            event_id, source_id, tenant_id, status, detail
                        ) VALUES (
                            :event_id, :source_id, :tenant_id, 'indexed',
                            'unchanged source content'
                        )
                        """
                    ),
                    {
                        "event_id": _new_id("sse"),
                        "source_id": source_id,
                        "tenant_id": tenant_id,
                    },
                )
                append_audit_event(
                    connection,
                    tenant_id=tenant_id,
                    actor_id=actor_id,
                    action="source.sync.unchanged",
                    object_type="source",
                    object_id=source_id,
                    outcome="unchanged",
                    version_ids={
                        "snapshot_id": previous["snapshot_id"],
                        "manifest_digest": manifest_digest,
                    },
                )
            return {
                "source_id": source_id,
                "snapshot_id": str(previous["snapshot_id"]),
                "source_version_id": str(previous["source_version_id"]),
                "unchanged": True,
                "pages_added": 0,
                "pages_changed": 0,
                "pages_removed": 0,
                "job_id": None,
                "items": [],
                "status": "indexed",
            }

        snapshot_id = _new_id("snap")
        started_at = _now()
        page_rows: list[dict[str, Any]] = []
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO snapshot (
                        snapshot_id, source_id, source_version_id, status, page_count,
                        manifest_digest, source_version_label_snapshot,
                        licence_spdx_snapshot, licence_reference_snapshot,
                        verification_state_snapshot, started_at, previous_snapshot_id
                    ) VALUES (
                        :snapshot_id, :source_id, :source_version_id, 'partial', :page_count,
                        :manifest_digest, :version_label,
                        :licence_spdx, :licence_reference,
                        :verification_state, :started_at, :previous_snapshot_id
                    )
                    """
                ),
                {
                    "snapshot_id": snapshot_id,
                    "source_id": source_id,
                    "source_version_id": version_meta["source_version_id"],
                    "page_count": len(pages),
                    "manifest_digest": manifest_digest,
                    "version_label": version_meta["version_label"],
                    "licence_spdx": source_meta["licence_spdx"],
                    "licence_reference": source_meta["licence_reference"],
                    "verification_state": version_meta["verification_state"],
                    "started_at": started_at,
                    "previous_snapshot_id": (
                        previous["snapshot_id"] if previous is not None else None
                    ),
                },
            )
            artefact_manifest: list[dict[str, Any]] = []
            for artefact in fetched_artefacts:
                artefact_key = self._store_raw_object(
                    connection,
                    tenant_id,
                    actor_id,
                    artefact.content,
                    f"{source_id}/{snapshot_id}/artefacts/{Path(artefact.name).name}",
                )
                artefact_manifest.append(
                    {
                        "name": artefact.name,
                        "canonical_url": artefact.canonical_url,
                        "mime_type": artefact.mime_type,
                        "digest": artefact.digest,
                        "size_bytes": len(artefact.content),
                        "object_key": artefact_key,
                    }
                )
            manifest_payload = {
                "manifest_version": 1,
                "source_id": source_id,
                "source_name": str(source_meta["name"]),
                "source_version_id": str(version_meta["source_version_id"]),
                "version_label": str(version_meta["version_label"]),
                "commit_sha": version_meta.get("commit_sha"),
                "snapshot_date": (
                    str(version_meta["snapshot_date"])
                    if version_meta.get("snapshot_date")
                    else None
                ),
                "snapshot_id": snapshot_id,
                "created_at": _iso(started_at),
                "manifest_digest": manifest_digest,
                "licence": {
                    "spdx": source_meta["licence_spdx"],
                    "reference": source_meta["licence_reference"],
                    "attribution": source_meta["allowed_use_note"],
                },
                "snapshot_limits": {
                    "max_pages": SNAPSHOT_MAX_PAGES,
                    "max_page_bytes": SNAPSHOT_MAX_PAGE_BYTES,
                    "max_total_bytes": SNAPSHOT_MAX_TOTAL_BYTES,
                },
                "discovered_page_count": discovered_count,
                "selected_page_count": len(pages),
                "truncated": truncated,
                "notes": notes,
                "artefacts": artefact_manifest,
                "pages": sorted(
                    [
                        {
                            "canonical_url": page.canonical_url,
                            "title": page.title,
                            "filename": page.filename,
                            "mime_type": page.mime_type,
                            "doc_type": page.doc_type,
                            "digest": page.digest,
                            "size_bytes": len(page.content),
                            "http_status": 200,
                        }
                        for page in pages
                    ],
                    key=lambda item: str(item["canonical_url"]),
                ),
            }
            manifest_key = self._store_raw_object(
                connection,
                tenant_id,
                actor_id,
                json.dumps(manifest_payload, sort_keys=True, indent=2).encode(),
                f"{source_id}/{snapshot_id}/manifest.json",
            )
            for page in pages:
                existing_page = (
                    connection.execute(
                        text(
                            "SELECT page_id FROM source_page WHERE source_id = :source_id "
                            "AND canonical_url = :canonical_url"
                        ),
                        {"source_id": source_id, "canonical_url": page.canonical_url},
                    )
                    .scalars()
                    .first()
                )
                page_id = str(existing_page) if existing_page else _new_id("page")
                if existing_page is None:
                    connection.execute(
                        text(
                            """
                            INSERT INTO source_page (
                                page_id, source_id, canonical_url, title,
                                first_seen_snapshot_id
                            ) VALUES (
                                :page_id, :source_id, :canonical_url, :title,
                                :snapshot_id
                            )
                            """
                        ),
                        {
                            "page_id": page_id,
                            "source_id": source_id,
                            "canonical_url": page.canonical_url,
                            "title": page.title,
                            "snapshot_id": snapshot_id,
                        },
                    )
                snapshot_page_id = _new_id("sp")
                raw_key = self._store_raw_object(
                    connection,
                    tenant_id,
                    actor_id,
                    page.content,
                    f"{source_id}/{snapshot_id}/{Path(page.filename).name}",
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO snapshot_page (
                            snapshot_page_id, snapshot_id, page_id, canonical_url, title,
                            http_status, content_digest, fetch_status, extraction_status,
                            raw_object_key
                        ) VALUES (
                            :snapshot_page_id, :snapshot_id, :page_id, :canonical_url, :title,
                            200, :content_digest, 'ok', 'pending', :raw_key
                        )
                        """
                    ),
                    {
                        "snapshot_page_id": snapshot_page_id,
                        "snapshot_id": snapshot_id,
                        "page_id": page_id,
                        "canonical_url": page.canonical_url,
                        "title": page.title,
                        "content_digest": page.digest,
                        "raw_key": raw_key,
                    },
                )
                page_rows.append(
                    {
                        "source_page_id": page_id,
                        "snapshot_page_id": snapshot_page_id,
                        "page": page,
                    }
                )
            previous_pages: dict[str, str] = {}
            if previous is not None:
                previous_pages = {
                    str(row["canonical_url"]): str(row["content_digest"])
                    for row in connection.execute(
                        text(
                            "SELECT canonical_url, content_digest FROM snapshot_page "
                            "WHERE snapshot_id = :snapshot_id"
                        ),
                        {"snapshot_id": previous["snapshot_id"]},
                    )
                    .mappings()
                    .all()
                }
            current_pages = {page.canonical_url: page.digest for page in pages}
            added = sorted(set(current_pages) - set(previous_pages))
            removed = sorted(set(previous_pages) - set(current_pages))
            changed = sorted(
                url
                for url in set(current_pages) & set(previous_pages)
                if current_pages[url] != previous_pages[url]
            )
            if previous is not None:
                detail = {
                    "from_snapshot_id": str(previous["snapshot_id"]),
                    "to_snapshot_id": snapshot_id,
                    "added": added,
                    "changed": changed,
                    "removed": removed,
                }
                detail_key = self._store_raw_object(
                    connection,
                    tenant_id,
                    actor_id,
                    json.dumps(detail, sort_keys=True).encode(),
                    f"{source_id}/diffs/{snapshot_id}.json",
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO snapshot_diff (
                            diff_id, source_id, from_snapshot_id, to_snapshot_id,
                            pages_added, pages_changed, pages_removed,
                            detail_object_key, triggered_by, approval_id
                        ) VALUES (
                            :diff_id, :source_id, :from_snapshot_id, :to_snapshot_id,
                            :added, :changed, :removed, :detail_key, :actor, :approval_id
                        )
                        ON CONFLICT (from_snapshot_id, to_snapshot_id) DO NOTHING
                        """
                    ),
                    {
                        "diff_id": _new_id("sdiff"),
                        "source_id": source_id,
                        "from_snapshot_id": previous["snapshot_id"],
                        "to_snapshot_id": snapshot_id,
                        "added": len(added),
                        "changed": len(changed),
                        "removed": len(removed),
                        "detail_key": detail_key,
                        "actor": actor_id,
                        "approval_id": approval_id,
                    },
                )
                append_audit_event(
                    connection,
                    tenant_id=tenant_id,
                    actor_id=actor_id,
                    action="source.diff.created",
                    object_type="snapshot_diff",
                    object_id=snapshot_id,
                    outcome="computed",
                    version_ids={
                        "from_snapshot_id": previous["snapshot_id"],
                        "to_snapshot_id": snapshot_id,
                        "pages_added": len(added),
                        "pages_changed": len(changed),
                        "pages_removed": len(removed),
                    },
                )
            ingestion_pages = [
                SourcePageInput(
                    filename=row["page"].filename,
                    content_type=row["page"].mime_type,
                    data=row["page"].content,
                    title=f"{version_meta['version_label']} · {row['page'].title}",
                    doc_type=row["page"].doc_type,
                    source_id=source_id,
                    source_version_id=str(version_meta["source_version_id"]),
                    snapshot_id=snapshot_id,
                    snapshot_page_id=row["snapshot_page_id"],
                    source_page_id=row["source_page_id"],
                    canonical_url=row["page"].canonical_url,
                    page_checksum=row["page"].digest,
                    fetched_at=_now(),
                    licence_spdx=str(source_meta["licence_spdx"]),
                    licence_reference=str(source_meta["licence_reference"]),
                    source_version_label=str(version_meta["version_label"]),
                )
                for row in page_rows
            ]
            job = self.ingestion.create_source_job(
                connection,
                tenant_id=tenant_id,
                kb_id=kb_meta,
                actor_id=actor_id,
                source_id=source_id,
                source_version_id=str(version_meta["source_version_id"]),
                snapshot_id=snapshot_id,
                pages=ingestion_pages,
            )
            connection.execute(
                text("UPDATE snapshot SET job_id = :job_id WHERE snapshot_id = :snapshot_id"),
                {"job_id": job["job_id"], "snapshot_id": snapshot_id},
            )
            append_audit_event(
                connection,
                tenant_id=tenant_id,
                actor_id=actor_id,
                action="source.snapshot.created",
                object_type="snapshot",
                object_id=snapshot_id,
                outcome="created",
                version_ids={
                    "source_id": source_id,
                    "source_version_id": str(version_meta["source_version_id"]),
                    "manifest_digest": manifest_digest,
                    "manifest_object_key": manifest_key,
                    "page_count": len(pages),
                    "discovered_page_count": discovered_count,
                    "truncated": truncated,
                    "approval_id": approval_id,
                },
            )
        item_results: list[dict[str, Any]] = []
        for item in job["items"]:
            try:
                result = self.ingestion.process_item(
                    str(item["item_id"]), tenant_id, actor_id=actor_id
                )
            except IngestionError as exc:
                result = {"item_id": item["item_id"], "state": "failed", "error": exc.code}
            item_results.append(result)
        failed_items = [
            result for result in item_results if result.get("state") in ("failed", "quarantined")
        ]
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            for result in item_results:
                item_row = (
                    connection.execute(
                        text("SELECT doc_id, doc_version_id FROM job_item WHERE item_id = :id"),
                        {"id": result["item_id"]},
                    )
                    .mappings()
                    .first()
                )
                if item_row is None or not item_row["doc_id"] or not item_row["doc_version_id"]:
                    continue
                old_versions = (
                    connection.execute(
                        text(
                            "SELECT doc_version_id FROM document_version "
                            "WHERE doc_id = :doc_id AND doc_version_id <> :new_id"
                        ),
                        {
                            "doc_id": item_row["doc_id"],
                            "new_id": item_row["doc_version_id"],
                        },
                    )
                    .scalars()
                    .all()
                )
                for old_version in old_versions:
                    affected = (
                        connection.execute(
                            text(
                                "UPDATE suggestion SET state = 'stale', "
                                "invalidated_at = now(), "
                                "invalidated_reason = 'doc_version_superseded' "
                                "WHERE tenant_id = :tenant_id AND state = 'active' "
                                "AND doc_version_id = :old_id RETURNING suggestion_id"
                            ),
                            {
                                "tenant_id": tenant_id,
                                "old_id": old_version,
                            },
                        )
                        .scalars()
                        .all()
                    )
                    for suggestion_id in affected:
                        append_audit_event(
                            connection,
                            tenant_id=tenant_id,
                            actor_id=actor_id,
                            action="suggestion.stale",
                            object_type="suggestion",
                            object_id=str(suggestion_id),
                            outcome="stale",
                            version_ids={
                                "doc_id": item_row["doc_id"],
                                "old_doc_version_id": old_version,
                                "new_doc_version_id": item_row["doc_version_id"],
                                "reason": "doc_version_superseded",
                            },
                        )
            if failed_items:
                item = failed_items[0]
                error_code = str(
                    connection.execute(
                        text("SELECT error_code FROM job_item WHERE item_id = :id"),
                        {"id": item["item_id"]},
                    ).scalar_one()
                    or "ingestion_failed"
                )
                snapshot_status = (
                    "partial"
                    if any(r.get("state") == "indexed" for r in item_results)
                    else "failed"
                )
                connection.execute(
                    text(
                        "UPDATE snapshot SET status = :status, completed_at = now() "
                        "WHERE snapshot_id = :snapshot_id"
                    ),
                    {"status": snapshot_status, "snapshot_id": snapshot_id},
                )
                tolerance = source_meta["staleness_tolerance_seconds"]
                next_check = _now() + timedelta(seconds=int(tolerance)) if tolerance else None
                connection.execute(
                    text(
                        "UPDATE source SET status = 'failed', last_checked_at = now(), "
                        "next_check_at = :next_check, updated_at = now() "
                        "WHERE source_id = :source_id"
                    ),
                    {"next_check": next_check, "source_id": source_id},
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO source_status_event (
                            event_id, source_id, tenant_id, status, error_code, detail, job_id
                        ) VALUES (
                            :event_id, :source_id, :tenant_id, 'failed',
                            :error_code, :detail, :job_id
                        )
                        """
                    ),
                    {
                        "event_id": _new_id("sse"),
                        "source_id": source_id,
                        "tenant_id": tenant_id,
                        "error_code": error_code,
                        "detail": f"{len(failed_items)} page(s) failed/quarantined",
                        "job_id": job["job_id"],
                    },
                )
                append_audit_event(
                    connection,
                    tenant_id=tenant_id,
                    actor_id=actor_id,
                    action="source.sync.failed",
                    object_type="snapshot",
                    object_id=snapshot_id,
                    outcome="failed",
                    version_ids={"error_code": error_code, "job_id": job["job_id"]},
                )
                status = "failed"
            else:
                connection.execute(
                    text(
                        "UPDATE snapshot SET status = 'complete', completed_at = now() "
                        "WHERE snapshot_id = :snapshot_id"
                    ),
                    {"snapshot_id": snapshot_id},
                )
                tolerance = source_meta["staleness_tolerance_seconds"]
                next_check = _now() + timedelta(seconds=int(tolerance)) if tolerance else None
                connection.execute(
                    text(
                        "UPDATE source SET status = 'indexed', last_checked_at = now(), "
                        "next_check_at = :next_check, updated_at = now() "
                        "WHERE source_id = :source_id"
                    ),
                    {"next_check": next_check, "source_id": source_id},
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO source_status_event (
                            event_id, source_id, tenant_id, status, detail, job_id
                        ) VALUES (
                            :event_id, :source_id, :tenant_id, 'indexed',
                            'snapshot indexed', :job_id
                        )
                        """
                    ),
                    {
                        "event_id": _new_id("sse"),
                        "source_id": source_id,
                        "tenant_id": tenant_id,
                        "job_id": job["job_id"],
                    },
                )
                append_audit_event(
                    connection,
                    tenant_id=tenant_id,
                    actor_id=actor_id,
                    action="source.sync.completed",
                    object_type="snapshot",
                    object_id=snapshot_id,
                    outcome="indexed",
                    version_ids={"job_id": job["job_id"], "page_count": len(pages)},
                )
                status = "indexed"
        return {
            "source_id": source_id,
            "snapshot_id": snapshot_id,
            "source_version_id": str(version_meta["source_version_id"]),
            "unchanged": False,
            "pages_added": len(added),
            "pages_changed": len(changed),
            "pages_removed": len(removed),
            "job_id": job["job_id"],
            "items": item_results,
            "status": status,
            "snapshot_status": snapshot_status if failed_items else "complete",
        }

    def get_snapshot(self, tenant_id: str, snapshot_id: str) -> dict[str, Any] | None:
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            snapshot = (
                connection.execute(
                    text("SELECT * FROM snapshot WHERE snapshot_id = :id"),
                    {"id": snapshot_id},
                )
                .mappings()
                .first()
            )
            if snapshot is None:
                return None
            pages = (
                connection.execute(
                    text(
                        "SELECT snapshot_page_id, page_id, canonical_url, title, http_status, "
                        "content_digest, fetch_status, extraction_status, error_code "
                        "FROM snapshot_page WHERE snapshot_id = :id ORDER BY canonical_url"
                    ),
                    {"id": snapshot_id},
                )
                .mappings()
                .all()
            )
            diff = (
                connection.execute(
                    text(
                        "SELECT * FROM snapshot_diff WHERE to_snapshot_id = :id "
                        "ORDER BY created_at DESC LIMIT 1"
                    ),
                    {"id": snapshot_id},
                )
                .mappings()
                .first()
            )
        return {
            "snapshot_id": str(snapshot["snapshot_id"]),
            "source_id": snapshot["source_id"],
            "source_version_id": snapshot["source_version_id"],
            "job_id": snapshot["job_id"],
            "status": snapshot["status"],
            "page_count": snapshot["page_count"],
            "manifest_digest": snapshot["manifest_digest"],
            "source_version_label_snapshot": snapshot["source_version_label_snapshot"],
            "licence_spdx_snapshot": snapshot["licence_spdx_snapshot"],
            "licence_reference_snapshot": snapshot["licence_reference_snapshot"],
            "verification_state_snapshot": snapshot["verification_state_snapshot"],
            "started_at": _iso(snapshot["started_at"]),
            "completed_at": _iso(snapshot["completed_at"]),
            "previous_snapshot_id": snapshot["previous_snapshot_id"],
            "pages": [
                {
                    "snapshot_page_id": str(page["snapshot_page_id"]),
                    "page_id": page["page_id"],
                    "canonical_url": page["canonical_url"],
                    "title": page["title"],
                    "http_status": page["http_status"],
                    "content_digest": page["content_digest"],
                    "fetch_status": page["fetch_status"],
                    "extraction_status": page["extraction_status"],
                    "error_code": page["error_code"],
                }
                for page in pages
            ],
            "diff": None
            if diff is None
            else {
                "diff_id": diff["diff_id"],
                "from_snapshot_id": diff["from_snapshot_id"],
                "to_snapshot_id": diff["to_snapshot_id"],
                "pages_added": diff["pages_added"],
                "pages_changed": diff["pages_changed"],
                "pages_removed": diff["pages_removed"],
                "detail_object_key": diff["detail_object_key"],
                "created_at": _iso(diff["created_at"]),
            },
        }

    def get_snapshot_diff(self, tenant_id: str, snapshot_id: str) -> dict[str, Any] | None:
        snapshot = self.get_snapshot(tenant_id, snapshot_id)
        if snapshot is None:
            return None
        diff = snapshot.get("diff")
        if diff is None:
            return None
        detail = None
        key = diff.get("detail_object_key")
        if key:
            try:
                detail = json.loads(self.object_store.get_bytes(key).decode())
            except Exception:
                detail = None
        return {**diff, "detail": detail}

    def list_snapshots(self, tenant_id: str, source_id: str) -> list[dict[str, Any]]:
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            rows = (
                connection.execute(
                    text(
                        "SELECT snapshot_id, source_id, source_version_id, status, page_count, "
                        "manifest_digest, source_version_label_snapshot, started_at, completed_at "
                        "FROM snapshot WHERE source_id = :source_id "
                        "ORDER BY started_at DESC"
                    ),
                    {"source_id": source_id},
                )
                .mappings()
                .all()
            )
        return [
            {
                "snapshot_id": str(row["snapshot_id"]),
                "source_id": row["source_id"],
                "source_version_id": row["source_version_id"],
                "status": row["status"],
                "page_count": row["page_count"],
                "manifest_digest": row["manifest_digest"],
                "source_version_label_snapshot": row["source_version_label_snapshot"],
                "started_at": _iso(row["started_at"]),
                "completed_at": _iso(row["completed_at"]),
            }
            for row in rows
        ]
