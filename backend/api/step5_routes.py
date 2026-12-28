"""ITER-004 Step 5 release candidates, promotion, verification and rollbacks."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from backend.api.context import (
    Principal,
    get_principal,
    require_tenant_capability,
    scoped_connection,
)
from backend.api.errors import ApiError
from backend.api.limits import enforce_rate_limit
from backend.api.pagination import PageRequest, encode_cursor, page_request
from backend.db.approvals import ApprovalError, assert_approval_valid, create_approval_request
from backend.db.audit import append_audit_event

ROLES = {
    "code_image",
    "model",
    "prompt",
    "embedding_model",
    "reranker",
    "index",
    "config",
    "evaluation_set",
    "monitoring_config",
}
REQUIRED_ROLES = {"code_image", "model", "prompt", "embedding_model", "index"}
CHECK_TYPES = {"tests", "quality", "load", "failure", "security"}
CONTROLLED_STAGES = {"canary", "blue_green", "shadow"}


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return str(value)


class CandidateArtifact(BaseModel):
    artifact_id: str = Field(min_length=1, max_length=100)
    role: str = Field(min_length=1, max_length=50)


class CandidateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    artifacts: list[CandidateArtifact] = Field(min_length=1)


class ReleaseCreate(BaseModel):
    candidate_id: str = Field(min_length=1, max_length=100)
    environment: Literal["development", "staging", "production"]
    stage: str | None = Field(default=None, max_length=100)
    approval_id: str | None = None
    approval_policy_version: str | None = Field(default=None, max_length=100)
    required_approvals: int | None = Field(default=None, ge=1, le=5)
    required_roles: list[str] = Field(default_factory=list)
    expires_at: datetime | None = None
    evidence_bundle_id: str | None = None
    verification_waiver_id: str | None = None


class VerificationCheck(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    passed: bool
    details: dict[str, Any] = Field(default_factory=dict)


class ReleaseVerifyBody(BaseModel):
    checks: list[VerificationCheck] = Field(min_length=1)
    include_read_only_probes: bool = False


class WaiverCreate(BaseModel):
    release_id: str = Field(min_length=1, max_length=100)
    failed_check_ref: str = Field(min_length=1, max_length=300)
    check_type: Literal["tests", "quality", "load", "failure", "security"]
    rationale: str = Field(min_length=1, max_length=2000)
    granted_at: datetime
    expires_at: datetime
    approval_policy_version: str = Field(min_length=1, max_length=100)
    required_approvals: int = Field(ge=1, le=5)
    required_roles: list[str] = Field(default_factory=list)
    environment: Literal["development", "staging", "production"] | None = None


class RollbackCreate(BaseModel):
    release_id: str = Field(min_length=1, max_length=100)
    target_release_id: str = Field(min_length=1, max_length=100)
    approval_id: str | None = None
    approval_policy_version: str | None = Field(default=None, max_length=100)
    required_approvals: int | None = Field(default=None, ge=1, le=5)
    required_roles: list[str] = Field(default_factory=list)
    expires_at: datetime | None = None


class RollbackVerifyBody(BaseModel):
    verification_result: Literal["pass", "fail"]
    verified_against_baseline_id: str | None = None
    verification_evidence_bundle_id: str | None = None
    failure_incident_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


def _release_dict(row: Any) -> dict[str, Any]:
    return {
        "release_id": str(row["release_id"]),
        "candidate_id": str(row["candidate_id"]),
        "environment": str(row["environment"]),
        "stage": row["stage"],
        "status": str(row["status"]),
        "approval_id": row["approval_id"],
        "deployed_at": _iso(row["deployed_at"]),
        "deployed_by": row["deployed_by"],
        "evidence_bundle_id": row["evidence_bundle_id"],
        "verification_waiver_id": row["verification_waiver_id"],
        "is_known_good": bool(row["is_known_good"]),
        "known_good_marked_at": _iso(row["known_good_marked_at"]),
        "created_at": _iso(row["created_at"]),
    }


def _release_detail(connection: Any, release_id: str) -> dict[str, Any] | None:
    row = (
        connection.execute(text("SELECT * FROM release WHERE release_id = :id"), {"id": release_id})
        .mappings()
        .first()
    )
    if row is None:
        return None
    artifacts = (
        connection.execute(
            text(
                "SELECT rca.role, a.artifact_id, a.artifact_type, a.name, a.version_label, "
                "a.digest FROM release_candidate_artifact rca "
                "JOIN artifact a ON a.artifact_id = rca.artifact_id "
                "WHERE rca.release_candidate_id = :candidate_id ORDER BY rca.role, a.name"
            ),
            {"candidate_id": row["candidate_id"]},
        )
        .mappings()
        .all()
    )
    gates = (
        connection.execute(
            text(
                "SELECT gate_id, candidate_id, environment, gate_type, result, run_at "
                "FROM gate_result WHERE candidate_id = :candidate_id ORDER BY run_at"
            ),
            {"candidate_id": row["candidate_id"]},
        )
        .mappings()
        .all()
    )
    events = (
        connection.execute(
            text(
                "SELECT event_id, environment, event_type, outcome, details, occurred_at, "
                "recorded_by "
                "FROM deployment_event WHERE release_id = :id ORDER BY occurred_at, event_id"
            ),
            {"id": release_id},
        )
        .mappings()
        .all()
    )
    return {
        **_release_dict(row),
        "pinned_artifacts": [
            {
                "role": str(item["role"]),
                "artifact_id": str(item["artifact_id"]),
                "artifact_type": str(item["artifact_type"]),
                "name": str(item["name"]),
                "version_label": str(item["version_label"]),
                "digest": str(item["digest"]),
            }
            for item in artifacts
        ],
        "gates": [
            {
                "gate_id": str(item["gate_id"]),
                "environment": str(item["environment"]),
                "gate_type": str(item["gate_type"]),
                "result": str(item["result"]),
                "run_at": _iso(item["run_at"]),
            }
            for item in gates
        ],
        "deployment_events": [
            {
                "event_id": str(item["event_id"]),
                "environment": str(item["environment"]),
                "event_type": str(item["event_type"]),
                "outcome": str(item["outcome"]),
                "details": item["details"] or {},
                "occurred_at": _iso(item["occurred_at"]),
                "recorded_by": item["recorded_by"],
            }
            for item in events
        ],
    }


def register_step5_routes(app: FastAPI) -> None:
    @app.get("/api/v1/release-candidates")
    def list_release_candidates(
        request: Request, principal: Annotated[Principal, Depends(get_principal)]
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_releases")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            rows = (
                connection.execute(text("SELECT * FROM release_candidate ORDER BY created_at DESC"))
                .mappings()
                .all()
            )
            artifacts = (
                connection.execute(
                    text(
                        "SELECT release_candidate_id, artifact_id, role "
                        "FROM release_candidate_artifact "
                        "ORDER BY release_candidate_id, role"
                    )
                )
                .mappings()
                .all()
            )
        grouped: dict[str, list[dict[str, str]]] = {}
        for item in artifacts:
            grouped.setdefault(str(item["release_candidate_id"]), []).append(
                {"artifact_id": str(item["artifact_id"]), "role": str(item["role"])}
            )
        return {
            "items": [
                {
                    "release_candidate_id": str(row["release_candidate_id"]),
                    "name": str(row["name"]),
                    "created_at": _iso(row["created_at"]),
                    "created_by": row["created_by"],
                    "artifacts": grouped.get(str(row["release_candidate_id"]), []),
                }
                for row in rows
            ]
        }

    @app.post("/api/v1/release-candidates", status_code=201)
    def create_release_candidate(
        body: CandidateCreate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "manage_releases")
        roles = [item.role for item in body.artifacts]
        if any(role not in ROLES for role in roles):
            raise ApiError(422, "validation_error", "Unsupported artifact role")
        if len(set(roles)) != len(roles):
            raise ApiError(422, "validation_error", "Duplicate artifact role in candidate")
        required = REQUIRED_ROLES - set(roles)
        if required:
            raise ApiError(
                422,
                "validation_error",
                f"Candidate missing required roles: {sorted(required)}",
            )
        candidate_id = _new_id("rc")
        try:
            with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
                artifact_ids = [item.artifact_id for item in body.artifacts]
                found = (
                    connection.execute(
                        text("SELECT artifact_id FROM artifact WHERE artifact_id = ANY(:ids)"),
                        {"ids": artifact_ids},
                    )
                    .scalars()
                    .all()
                )
                missing = sorted(set(artifact_ids) - set(found))
                if missing:
                    raise ApiError(404, "not_found", f"Artifact not found: {missing[0]}")
                connection.execute(
                    text(
                        "INSERT INTO release_candidate "
                        "(release_candidate_id, tenant_id, name, created_by) "
                        "VALUES (:id, :tenant_id, :name, :created_by)"
                    ),
                    {
                        "id": candidate_id,
                        "tenant_id": principal.tenant_id,
                        "name": body.name,
                        "created_by": principal.actor_id,
                    },
                )
                for item in body.artifacts:
                    connection.execute(
                        text(
                            "INSERT INTO release_candidate_artifact "
                            "(release_candidate_id, artifact_id, role) VALUES (:cid, :aid, :role)"
                        ),
                        {"cid": candidate_id, "aid": item.artifact_id, "role": item.role},
                    )
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="release_candidate.created",
                    object_type="release_candidate",
                    object_id=candidate_id,
                    outcome="created",
                    correlation_id=getattr(request.state, "request_id", None),
                )
        except IntegrityError as exc:
            raise ApiError(
                409, "candidate_conflict", "Release candidate artifact conflict"
            ) from exc
        return {
            "release_candidate_id": candidate_id,
            "name": body.name,
            "artifacts": [item.model_dump() for item in body.artifacts],
        }

    @app.get("/api/v1/releases")
    def list_releases(
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
        page: Annotated[PageRequest, Depends(page_request)],
        environment: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        clauses = ["1 = 1"]
        params: dict[str, Any] = {"limit": page.limit + 1, "offset": page.offset}
        for column, value in (("environment", environment), ("status", status)):
            if value:
                clauses.append(f"{column} = :{column}")
                params[column] = value
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            rows = (
                connection.execute(
                    text(
                        "SELECT * FROM release WHERE "
                        + " AND ".join(clauses)
                        + " ORDER BY created_at DESC, release_id LIMIT :limit OFFSET :offset"
                    ),
                    params,
                )
                .mappings()
                .all()
            )
        more = len(rows) > page.limit
        return {
            "items": [_release_dict(row) for row in rows[: page.limit]],
            "next_cursor": encode_cursor(page.offset + page.limit) if more else None,
        }

    @app.get("/api/v1/releases/{release_id}")
    def get_release(
        release_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            detail = _release_detail(connection, release_id)
        if detail is None:
            raise ApiError(404, "not_found", "Release not found")
        return detail

    @app.post("/api/v1/releases", status_code=201)
    def create_release(
        body: ReleaseCreate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "execute_release")
        controlled = body.environment == "production" or body.stage in CONTROLLED_STAGES
        if (
            controlled
            and not body.approval_id
            and (
                not body.approval_policy_version
                or body.required_approvals is None
                or body.expires_at is None
            )
        ):
            raise ApiError(
                409,
                "approval_required",
                "Production/controlled promotion requires approved production_release approval "
                "or policy_version/required_approvals/expires_at to request one",
            )
        release_id = _new_id("rel")
        if controlled and not body.approval_id:
            approval_id = _new_id("apr")
            expires = body.expires_at
            assert expires is not None
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=UTC)
            snapshot = {
                "release_id": release_id,
                "tenant_id": principal.tenant_id,
                "candidate_id": body.candidate_id,
                "environment": body.environment,
                "stage": body.stage,
            }
            try:
                with scoped_connection(
                    app.state.engine, principal.tenant_id, "rag_approval_writer"
                ) as connection:
                    candidate = connection.execute(
                        text("SELECT 1 FROM release_candidate WHERE release_candidate_id = :id"),
                        {"id": body.candidate_id},
                    ).scalar_one_or_none()
                    if candidate is None:
                        raise ApiError(404, "not_found", "Release candidate not found")
                    failed_gate = connection.execute(
                        text(
                            "SELECT gate_id FROM gate_result WHERE candidate_id = :candidate_id "
                            "AND environment = :environment AND result = 'fail' LIMIT 1"
                        ),
                        {"candidate_id": body.candidate_id, "environment": body.environment},
                    ).scalar_one_or_none()
                    if failed_gate is not None:
                        raise ApiError(
                            409,
                            "gate_not_passed",
                            "A bound gate failed for this candidate/environment",
                        )
                    create_approval_request(
                        connection,
                        approval_id=approval_id,
                        tenant_id=principal.tenant_id,
                        action_type="production_release",
                        target_type="release",
                        target_id=release_id,
                        requested_by=principal.actor_id,
                        expires_at=expires,
                        required_approvals=int(body.required_approvals or 1),
                        approval_policy_version=str(body.approval_policy_version),
                        environment=body.environment,
                        proposed_action=snapshot,
                        target_snapshot=snapshot,
                        required_roles=body.required_roles,
                        correlation_id=getattr(request.state, "request_id", None),
                    )
                    connection.execute(
                        text(
                            "INSERT INTO release (release_id, tenant_id, candidate_id, "
                            "environment, "
                            "stage, "
                            "status, approval_id, deployed_by, evidence_bundle_id, "
                            "verification_waiver_id, "
                            "is_known_good) VALUES (:rel, :tid, :cid, :env, :stage, "
                            "'pending', :aid, "
                            ":actor, :bundle, :waiver, false)"
                        ),
                        {
                            "rel": release_id,
                            "tid": principal.tenant_id,
                            "cid": body.candidate_id,
                            "env": body.environment,
                            "stage": body.stage,
                            "aid": approval_id,
                            "actor": principal.actor_id,
                            "bundle": body.evidence_bundle_id,
                            "waiver": body.verification_waiver_id,
                        },
                    )
                    append_audit_event(
                        connection,
                        tenant_id=principal.tenant_id,
                        actor_id=principal.actor_id,
                        action="release.requested",
                        object_type="release",
                        object_id=release_id,
                        outcome="pending",
                        approval_id=approval_id,
                        correlation_id=getattr(request.state, "request_id", None),
                    )
            except ApprovalError as exc:
                raise ApiError(409, "approval_invalid", str(exc)) from exc
            except IntegrityError as exc:
                raise ApiError(409, "release_conflict", "Release request conflict") from exc
            detail = None
            with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
                detail = _release_detail(connection, release_id)
            assert detail is not None
            return detail
        try:
            with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
                candidate = connection.execute(
                    text("SELECT 1 FROM release_candidate WHERE release_candidate_id = :id"),
                    {"id": body.candidate_id},
                ).scalar_one_or_none()
                if candidate is None:
                    raise ApiError(404, "not_found", "Release candidate not found")
                role_rows = (
                    connection.execute(
                        text(
                            "SELECT role FROM release_candidate_artifact "
                            "WHERE release_candidate_id = :id"
                        ),
                        {"id": body.candidate_id},
                    )
                    .scalars()
                    .all()
                )
                missing_roles = REQUIRED_ROLES - set(role_rows)
                if missing_roles:
                    raise ApiError(
                        409,
                        "candidate_incomplete",
                        f"Candidate missing pinned roles: {sorted(missing_roles)}",
                    )
                failed_gate = connection.execute(
                    text(
                        "SELECT gate_id FROM gate_result WHERE candidate_id = :candidate_id "
                        "AND environment = :environment AND result = 'fail' LIMIT 1"
                    ),
                    {"candidate_id": body.candidate_id, "environment": body.environment},
                ).scalar_one_or_none()
                if failed_gate is not None:
                    raise ApiError(
                        409, "gate_not_passed", "A bound gate failed for this candidate/environment"
                    )
                latest_failed = connection.execute(
                    text(
                        "SELECT release_id FROM release WHERE environment = :environment "
                        "AND status = 'failed' ORDER BY created_at DESC LIMIT 1"
                    ),
                    {"environment": body.environment},
                ).scalar_one_or_none()
                if latest_failed is not None:
                    active_waiver = connection.execute(
                        text(
                            "SELECT waiver_id FROM verification_waiver "
                            "WHERE release_id = :release_id AND state = 'active' "
                            "AND expires_at > now() LIMIT 1"
                        ),
                        {"release_id": latest_failed},
                    ).scalar_one_or_none()
                    if active_waiver is None and not body.verification_waiver_id:
                        raise ApiError(
                            409,
                            "waiver_required",
                            "Failed verification requires active waiver or approved rollback",
                        )
                waiver = None
                if body.verification_waiver_id:
                    waiver = (
                        connection.execute(
                            text(
                                "SELECT waiver_id, release_id, expires_at FROM verification_waiver "
                                "WHERE waiver_id = :id AND state = 'active' AND expires_at > now()"
                            ),
                            {"id": body.verification_waiver_id},
                        )
                        .mappings()
                        .first()
                    )
                    if waiver is None:
                        raise ApiError(409, "waiver_required", "Active unexpired waiver required")
                if body.evidence_bundle_id:
                    bundle = connection.execute(
                        text(
                            "SELECT 1 FROM evidence_bundle WHERE bundle_id = :id "
                            "AND completeness_state = 'validated'"
                        ),
                        {"id": body.evidence_bundle_id},
                    ).scalar_one_or_none()
                    if bundle is None:
                        raise ApiError(
                            409, "evidence_not_ready", "Validated evidence bundle required"
                        )
                connection.execute(
                    text(
                        """
                        INSERT INTO release (
                            release_id, tenant_id, candidate_id, environment, stage,
                            status, approval_id, deployed_at, deployed_by,
                            evidence_bundle_id, verification_waiver_id, is_known_good
                        ) VALUES (
                            :release_id, :tenant_id, :candidate_id, :environment, :stage,
                            'deployed', :approval_id, now(), :deployed_by,
                            :evidence_bundle_id, :verification_waiver_id, false
                        )
                        """
                    ),
                    {
                        "release_id": release_id,
                        "tenant_id": principal.tenant_id,
                        "candidate_id": body.candidate_id,
                        "environment": body.environment,
                        "stage": body.stage,
                        "approval_id": body.approval_id,
                        "deployed_by": principal.actor_id,
                        "evidence_bundle_id": body.evidence_bundle_id,
                        "verification_waiver_id": body.verification_waiver_id,
                    },
                )
                if body.approval_id:
                    assert_approval_valid(
                        connection,
                        approval_id=body.approval_id,
                        action_type="production_release",
                        target_type="release",
                        target_id=release_id,
                        environment=body.environment,
                    )
                connection.execute(
                    text(
                        "INSERT INTO deployment_event "
                        "(event_id, tenant_id, release_id, environment, "
                        "event_type, outcome, details, recorded_by) VALUES "
                        "(:id, :tenant_id, :release_id, :environment, 'deployed', 'info', "
                        "CAST(:details AS jsonb), :recorded_by)"
                    ),
                    {
                        "id": _new_id("dep"),
                        "tenant_id": principal.tenant_id,
                        "release_id": release_id,
                        "environment": body.environment,
                        "details": json.dumps({"candidate_id": body.candidate_id}),
                        "recorded_by": principal.actor_id,
                    },
                )
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="release.created",
                    object_type="release",
                    object_id=release_id,
                    outcome="deployed",
                    approval_id=body.approval_id,
                    correlation_id=getattr(request.state, "request_id", None),
                )
                detail = _release_detail(connection, release_id)
        except ApprovalError as exc:
            raise ApiError(409, "approval_invalid", str(exc)) from exc
        except IntegrityError as exc:
            raise ApiError(409, "release_conflict", "Release could not be recorded") from exc
        assert detail is not None
        return detail

    @app.post("/api/v1/releases/{release_id}/verify")
    def verify_release(
        release_id: str,
        body: ReleaseVerifyBody,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "verify_deployment")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text("SELECT * FROM release WHERE release_id = :id FOR UPDATE"),
                    {"id": release_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                raise ApiError(404, "not_found", "Release not found")
            if row["status"] not in ("deployed", "approved"):
                raise ApiError(409, "invalid_state", "Release is not awaiting verification")
            checks = [check.model_dump() for check in body.checks]
            if body.include_read_only_probes:
                artifact_roles = set(
                    connection.execute(
                        text(
                            "SELECT role FROM release_candidate_artifact "
                            "WHERE release_candidate_id = :cid"
                        ),
                        {"cid": row["candidate_id"]},
                    )
                    .scalars()
                    .all()
                )
                passed_roles = REQUIRED_ROLES <= artifact_roles
                failed_gates = int(
                    connection.execute(
                        text(
                            "SELECT count(*) FROM gate_result WHERE candidate_id = :cid "
                            "AND environment = :env AND result = 'fail'"
                        ),
                        {"cid": row["candidate_id"], "env": row["environment"]},
                    ).scalar_one()
                )
                evidence_ok = True
                if row["evidence_bundle_id"]:
                    evidence_ok = bool(
                        connection.execute(
                            text(
                                "SELECT 1 FROM evidence_bundle WHERE bundle_id = :id "
                                "AND completeness_state = 'validated'"
                            ),
                            {"id": row["evidence_bundle_id"]},
                        ).scalar_one_or_none()
                    )
                checks.extend(
                    [
                        {
                            "name": "pinned_required_artifacts",
                            "passed": passed_roles,
                            "details": {"read_only": True},
                        },
                        {
                            "name": "no_failed_gates",
                            "passed": failed_gates == 0,
                            "details": {"read_only": True},
                        },
                        {
                            "name": "evidence_validated_if_linked",
                            "passed": evidence_ok,
                            "details": {"read_only": True},
                        },
                    ]
                )
            all_passed = all(bool(check.get("passed")) for check in checks)
            status = "verified" if all_passed else "failed"
            connection.execute(
                text(
                    "UPDATE release SET status = :status, is_known_good = :known_good, "
                    "known_good_marked_at = CASE WHEN :known_good THEN now() ELSE NULL END "
                    "WHERE release_id = :id"
                ),
                {"status": status, "known_good": all_passed, "id": release_id},
            )
            connection.execute(
                text(
                    "INSERT INTO deployment_event "
                    "(event_id, tenant_id, release_id, environment, "
                    "event_type, outcome, details, recorded_by) VALUES "
                    "(:id, :tenant_id, :release_id, :environment, 'verification_check', :outcome, "
                    "CAST(:details AS jsonb), :recorded_by)"
                ),
                {
                    "id": _new_id("dep"),
                    "tenant_id": principal.tenant_id,
                    "release_id": release_id,
                    "environment": row["environment"],
                    "outcome": "pass" if all_passed else "fail",
                    "details": json.dumps(
                        {"checks": [check.model_dump() for check in body.checks]}
                    ),
                    "recorded_by": principal.actor_id,
                },
            )
            append_audit_event(
                connection,
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                action="release.verified" if all_passed else "release.verification_failed",
                object_type="release",
                object_id=release_id,
                outcome=status,
                correlation_id=getattr(request.state, "request_id", None),
            )
            detail = _release_detail(connection, release_id)
        assert detail is not None
        return detail

    @app.post("/api/v1/verification-waivers", status_code=201)
    def create_verification_waiver(
        body: WaiverCreate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "request_verification_waiver")
        granted = body.granted_at if body.granted_at.tzinfo else body.granted_at.replace(tzinfo=UTC)
        expires = body.expires_at if body.expires_at.tzinfo else body.expires_at.replace(tzinfo=UTC)
        if expires <= granted:
            raise ApiError(422, "validation_error", "expires_at must be after granted_at")
        waiver_id = _new_id("wav")
        approval_id = _new_id("apr")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            release = (
                connection.execute(
                    text("SELECT environment FROM release WHERE release_id = :id"),
                    {"id": body.release_id},
                )
                .mappings()
                .first()
            )
            if release is None:
                raise ApiError(404, "not_found", "Release not found")
        snapshot = {
            "waiver_id": waiver_id,
            "tenant_id": principal.tenant_id,
            "release_id": body.release_id,
            "failed_check_ref": body.failed_check_ref,
            "check_type": body.check_type,
            "rationale": body.rationale,
            "granted_at": _iso(granted),
            "expires_at": _iso(expires),
        }
        try:
            with scoped_connection(
                app.state.engine, principal.tenant_id, "rag_approval_writer"
            ) as connection:
                create_approval_request(
                    connection,
                    approval_id=approval_id,
                    tenant_id=principal.tenant_id,
                    action_type="verification_waiver",
                    target_type="verification_waiver",
                    target_id=waiver_id,
                    requested_by=principal.actor_id,
                    expires_at=expires,
                    required_approvals=body.required_approvals,
                    approval_policy_version=body.approval_policy_version,
                    environment=body.environment or str(release["environment"]),
                    proposed_action=snapshot,
                    target_snapshot=snapshot,
                    required_roles=body.required_roles,
                    correlation_id=getattr(request.state, "request_id", None),
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO verification_waiver (
                            waiver_id, tenant_id, release_id, approval_id, failed_check_ref,
                            check_type, rationale, granted_at, expires_at, state
                        ) VALUES (
                            :waiver_id, :tenant_id, :release_id, :approval_id,
                            :failed_check_ref, :check_type, :rationale, :granted_at,
                            :expires_at, 'requested'
                        )
                        """
                    ),
                    {
                        "waiver_id": waiver_id,
                        "tenant_id": principal.tenant_id,
                        "release_id": body.release_id,
                        "approval_id": approval_id,
                        "failed_check_ref": body.failed_check_ref,
                        "check_type": body.check_type,
                        "rationale": body.rationale,
                        "granted_at": granted,
                        "expires_at": expires,
                    },
                )
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="verification_waiver.requested",
                    object_type="verification_waiver",
                    object_id=waiver_id,
                    outcome="requested",
                    approval_id=approval_id,
                    correlation_id=getattr(request.state, "request_id", None),
                )
        except ApprovalError as exc:
            raise ApiError(409, "approval_invalid", str(exc)) from exc
        except IntegrityError as exc:
            raise ApiError(409, "waiver_conflict", "Verification waiver conflict") from exc
        return {
            "waiver_id": waiver_id,
            "release_id": body.release_id,
            "approval_id": approval_id,
            "state": "requested",
            "check_type": body.check_type,
            "expires_at": _iso(expires),
        }

    @app.get("/api/v1/verification-waivers/{waiver_id}")
    def get_verification_waiver(
        waiver_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text("SELECT * FROM verification_waiver WHERE waiver_id = :id"),
                    {"id": waiver_id},
                )
                .mappings()
                .first()
            )
        if row is None:
            raise ApiError(404, "not_found", "Verification waiver not found")
        return {
            "waiver_id": str(row["waiver_id"]),
            "release_id": str(row["release_id"]),
            "approval_id": str(row["approval_id"]),
            "failed_check_ref": str(row["failed_check_ref"]),
            "check_type": str(row["check_type"]),
            "rationale": str(row["rationale"]),
            "granted_at": _iso(row["granted_at"]),
            "expires_at": _iso(row["expires_at"]),
            "state": str(row["state"]),
            "used_at": _iso(row["used_at"]),
        }

    @app.post("/api/v1/rollbacks", status_code=202)
    def create_rollback(
        body: RollbackCreate,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "execute_rollback")
        rollback_id = _new_id("rbk")
        if body.approval_id is None:
            if (
                not body.approval_policy_version
                or body.required_approvals is None
                or body.expires_at is None
            ):
                raise ApiError(
                    422,
                    "validation_error",
                    "approval policy fields required when approval_id is omitted",
                )
            approval_id = _new_id("apr")
            expires = body.expires_at
            assert expires is not None
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=UTC)
            snapshot = {
                "rollback_id": rollback_id,
                "tenant_id": principal.tenant_id,
                "release_id": body.release_id,
                "target_release_id": body.target_release_id,
            }
            try:
                with scoped_connection(
                    app.state.engine, principal.tenant_id, "rag_approval_writer"
                ) as connection:
                    source = (
                        connection.execute(
                            text("SELECT environment FROM release WHERE release_id = :id"),
                            {"id": body.release_id},
                        )
                        .mappings()
                        .first()
                    )
                    target = (
                        connection.execute(
                            text(
                                "SELECT is_known_good, environment FROM release "
                                "WHERE release_id = :id"
                            ),
                            {"id": body.target_release_id},
                        )
                        .mappings()
                        .first()
                    )
                    if source is None or target is None:
                        raise ApiError(404, "not_found", "Release not found")
                    if not target["is_known_good"]:
                        raise ApiError(
                            409, "target_not_known_good", "Rollback target must be known-good"
                        )
                    if target["environment"] != source["environment"]:
                        raise ApiError(
                            409, "environment_mismatch", "Rollback target environment must match"
                        )
                    create_approval_request(
                        connection,
                        approval_id=approval_id,
                        tenant_id=principal.tenant_id,
                        action_type="rollback",
                        target_type="rollback_record",
                        target_id=rollback_id,
                        requested_by=principal.actor_id,
                        expires_at=expires,
                        required_approvals=int(body.required_approvals or 1),
                        approval_policy_version=str(body.approval_policy_version),
                        environment=str(source["environment"]),
                        proposed_action=snapshot,
                        target_snapshot=snapshot,
                        required_roles=body.required_roles,
                        correlation_id=getattr(request.state, "request_id", None),
                    )
                    connection.execute(
                        text(
                            "INSERT INTO rollback_record (rollback_id, tenant_id, release_id, "
                            "target_release_id, approval_id, state) VALUES "
                            "(:r, :t, :rel, :trel, :a, 'pending')"
                        ),
                        {
                            "r": rollback_id,
                            "t": principal.tenant_id,
                            "rel": body.release_id,
                            "trel": body.target_release_id,
                            "a": approval_id,
                        },
                    )
                    append_audit_event(
                        connection,
                        tenant_id=principal.tenant_id,
                        actor_id=principal.actor_id,
                        action="rollback.requested",
                        object_type="rollback_record",
                        object_id=rollback_id,
                        outcome="pending",
                        approval_id=approval_id,
                        correlation_id=getattr(request.state, "request_id", None),
                    )
            except ApprovalError as exc:
                raise ApiError(409, "approval_invalid", str(exc)) from exc
            except SQLAlchemyError as exc:
                raise ApiError(409, "rollback_conflict", str(getattr(exc, "orig", exc))) from exc
            return {
                "rollback_id": rollback_id,
                "release_id": body.release_id,
                "target_release_id": body.target_release_id,
                "approval_id": approval_id,
                "state": "pending",
            }
        try:
            with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
                source = (
                    connection.execute(
                        text("SELECT * FROM release WHERE release_id = :id"),
                        {"id": body.release_id},
                    )
                    .mappings()
                    .first()
                )
                target = (
                    connection.execute(
                        text("SELECT * FROM release WHERE release_id = :id"),
                        {"id": body.target_release_id},
                    )
                    .mappings()
                    .first()
                )
                if source is None or target is None:
                    raise ApiError(404, "not_found", "Release not found")
                if not target["is_known_good"]:
                    raise ApiError(
                        409, "target_not_known_good", "Rollback target must be known-good"
                    )
                if target["environment"] != source["environment"]:
                    raise ApiError(
                        409, "environment_mismatch", "Rollback target environment must match"
                    )
                assert_approval_valid(
                    connection,
                    approval_id=body.approval_id,
                    action_type="rollback",
                    target_type="rollback_record",
                    target_id=rollback_id,
                    environment=str(source["environment"]),
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO rollback_record (
                            rollback_id, tenant_id, release_id, target_release_id,
                            approval_id, state, started_at
                        ) VALUES (
                            :rollback_id, :tenant_id, :release_id, :target_release_id,
                            :approval_id, 'executing', now()
                        )
                        """
                    ),
                    {
                        "rollback_id": rollback_id,
                        "tenant_id": principal.tenant_id,
                        "release_id": body.release_id,
                        "target_release_id": body.target_release_id,
                        "approval_id": body.approval_id,
                    },
                )
                connection.execute(
                    text(
                        "INSERT INTO deployment_event "
                        "(event_id, tenant_id, release_id, environment, "
                        "event_type, outcome, details, recorded_by) VALUES "
                        "(:id, :tenant_id, :release_id, :environment, 'rollback_started', 'info', "
                        "CAST(:details AS jsonb), :recorded_by)"
                    ),
                    {
                        "id": _new_id("dep"),
                        "tenant_id": principal.tenant_id,
                        "release_id": body.release_id,
                        "environment": source["environment"],
                        "details": json.dumps(
                            {"rollback_id": rollback_id, "target": body.target_release_id}
                        ),
                        "recorded_by": principal.actor_id,
                    },
                )
                append_audit_event(
                    connection,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.actor_id,
                    action="rollback.started",
                    object_type="rollback_record",
                    object_id=rollback_id,
                    outcome="executing",
                    approval_id=body.approval_id,
                    correlation_id=getattr(request.state, "request_id", None),
                )
        except ApprovalError as exc:
            raise ApiError(409, "approval_invalid", str(exc)) from exc
        except SQLAlchemyError as exc:
            raise ApiError(409, "rollback_conflict", str(getattr(exc, "orig", exc))) from exc
        return {
            "rollback_id": rollback_id,
            "release_id": body.release_id,
            "target_release_id": body.target_release_id,
            "state": "executing",
        }

    @app.get("/api/v1/rollbacks/{rollback_id}")
    def get_rollback(
        rollback_id: str,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text(
                        "SELECT r.*, extract(epoch FROM r.measured_duration) AS measured_seconds "
                        "FROM rollback_record r WHERE r.rollback_id = :id"
                    ),
                    {"id": rollback_id},
                )
                .mappings()
                .first()
            )
        if row is None:
            raise ApiError(404, "not_found", "Rollback not found")
        return {
            "rollback_id": str(row["rollback_id"]),
            "release_id": str(row["release_id"]),
            "target_release_id": str(row["target_release_id"]),
            "approval_id": str(row["approval_id"]),
            "state": str(row["state"]),
            "started_at": _iso(row["started_at"]),
            "verification_started_at": _iso(row["verification_started_at"]),
            "completed_at": _iso(row["completed_at"]),
            "measured_duration_seconds": (
                float(row["measured_seconds"]) if row["measured_seconds"] is not None else None
            ),
            "verification_result": row["verification_result"],
            "verified_against_baseline_id": row["verified_against_baseline_id"],
            "verification_evidence_bundle_id": row["verification_evidence_bundle_id"],
            "failure_incident_id": row["failure_incident_id"],
        }

    @app.post("/api/v1/rollbacks/{rollback_id}/verify")
    def verify_rollback(
        rollback_id: str,
        body: RollbackVerifyBody,
        request: Request,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> dict[str, Any]:
        enforce_rate_limit(request, principal)
        require_tenant_capability(principal, "verify_deployment")
        with scoped_connection(app.state.engine, principal.tenant_id, "rag_app") as connection:
            row = (
                connection.execute(
                    text("SELECT * FROM rollback_record WHERE rollback_id = :id FOR UPDATE"),
                    {"id": rollback_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                raise ApiError(404, "not_found", "Rollback not found")
            if row["state"] not in ("pending", "executing", "verifying"):
                raise ApiError(409, "invalid_state", "Rollback is already complete")
            if body.verification_result == "fail" and not body.failure_incident_id:
                raise ApiError(
                    409, "failure_incident_required", "Failed rollback requires failure incident"
                )
            state = "verified" if body.verification_result == "pass" else "failed"
            connection.execute(
                text(
                    """
                    UPDATE rollback_record SET
                        state = :state,
                        verification_started_at = coalesce(verification_started_at, now()),
                        completed_at = now(),
                        measured_duration = now() - coalesce(started_at, now()),
                        verification_result = :result,
                        verified_against_baseline_id = :baseline_id,
                        verification_evidence_bundle_id = :evidence_id,
                        failure_incident_id = :incident_id
                    WHERE rollback_id = :id
                    """
                ),
                {
                    "state": state,
                    "result": body.verification_result,
                    "baseline_id": body.verified_against_baseline_id,
                    "evidence_id": body.verification_evidence_bundle_id,
                    "incident_id": body.failure_incident_id,
                    "id": rollback_id,
                },
            )
            if body.verification_result == "pass":
                connection.execute(
                    text("UPDATE release SET status = 'rolled_back' WHERE release_id = :id"),
                    {"id": row["release_id"]},
                )
            connection.execute(
                text(
                    "INSERT INTO deployment_event "
                    "(event_id, tenant_id, release_id, environment, "
                    "event_type, outcome, details, recorded_by) SELECT :id, :tenant_id, "
                    "r.release_id, r.environment, 'rollback_verified', :outcome, "
                    "CAST(:details AS jsonb), :recorded_by FROM release r "
                    "WHERE r.release_id = :release_id"
                ),
                {
                    "id": _new_id("dep"),
                    "tenant_id": principal.tenant_id,
                    "outcome": body.verification_result,
                    "details": json.dumps({"rollback_id": rollback_id, **body.details}),
                    "recorded_by": principal.actor_id,
                    "release_id": row["release_id"],
                },
            )
            append_audit_event(
                connection,
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                action="rollback.verified" if state == "verified" else "rollback.failed",
                object_type="rollback_record",
                object_id=rollback_id,
                outcome=state,
                correlation_id=getattr(request.state, "request_id", None),
            )
        return {
            "rollback_id": rollback_id,
            "state": state,
            "verification_result": body.verification_result,
        }
