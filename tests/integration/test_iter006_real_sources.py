"""ITER-006 Step 2 integration contracts for approved real HTTPS sources.

Uses a local MockTransport HTTP client (no external network in the test suite)
to exercise the real registry approval lifecycle, pin/licence guards, snapshot
manifest/artefacts, provenance, unchanged re-sync and failure visibility.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from testcontainers.community.postgres import PostgresContainer

from backend.db.approvals import record_decision
from backend.db.reauth import ReauthProofService, approval_purpose
from backend.services import source_fetch
from backend.services.ingestion import IngestionService, PipelineConfig
from backend.services.object_store import LocalFilesystemObjectStore
from backend.services.source_fetch import APPROVED_REAL_SOURCES, HttpsFetcher
from backend.services.sources import (
    DEFERRED_SOURCES,
    SourceApprovalRequiredError,
    SourceError,
    SourceLicenceError,
    SourceService,
    SourceSyncService,
)

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.integration

TENANT = "tenant_iter006_it"
TENANT_B = "tenant_iter006_it_b"
OWNER = "actor_iter006_it_owner"
INGEST = "actor_iter006_it_ingest"
VIEWER = "actor_iter006_it_viewer"
KB = "kb_iter006_it"
GATE_ID = "gate_iter006_it_pass"
REAUTH = ReauthProofService(b"iter006-it-reauth-secret-0123456789abcdef")


def _resolver(_host: str) -> list[str]:
    return ["93.184.216.34"]


@pytest.fixture(scope="module")
def engine():
    with PostgresContainer("pgvector/pgvector:pg17", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        config = Config(str(ROOT / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", url)
        config.set_main_option("script_location", str(ROOT / "backend" / "db" / "migrations"))
        command.upgrade(config, "head")
        db_engine = create_engine(url)
        yield db_engine
        db_engine.dispose()


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> LocalFilesystemObjectStore:
    return LocalFilesystemObjectStore(tmp_path_factory.mktemp("iter006_objects"))


@pytest.fixture(scope="module")
def ingestion(engine, store) -> IngestionService:
    return IngestionService(
        engine,
        store,
        config=PipelineConfig(
            chunk_size_chars=200, chunk_overlap_chars=20, embedding_dimensions=16
        ),
        max_attempts=2,
    )


@pytest.fixture(scope="module", autouse=True)
def seeded(engine) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO tenant (tenant_id, name) VALUES "
                "(:t1, 'ITER-006 Test Tenant'), (:t2, 'ITER-006 Other Tenant')"
            ),
            {"t1": TENANT, "t2": TENANT_B},
        )
        connection.execute(
            text(
                """
                INSERT INTO actor (actor_id, tenant_id, actor_type, display_name, status)
                VALUES
                    (:owner, :t1, 'person', 'ITER-006 Owner', 'active'),
                    (:ingest, :t1, 'service', 'ITER-006 Ingestor', 'active'),
                    (:viewer, :t1, 'person', 'ITER-006 Viewer', 'active')
                """
            ),
            {"owner": OWNER, "ingest": INGEST, "viewer": VIEWER, "t1": TENANT},
        )
        connection.execute(
            text(
                "INSERT INTO role (role_code, display_name) VALUES ('tenant_admin', 'Tenant Admin')"
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO capability (capability_code, category) VALUES
                    ('manage_sources', 'governance'),
                    ('manage_kb', 'governance'),
                    ('sync_source', 'governance'),
                    ('ask_question', 'governance'),
                    ('approve.source_registry_change', 'governance')
                """
            )
        )
        connection.execute(
            text(
                "INSERT INTO actor_role (actor_id, role_code, scope_type, scope_id) "
                "VALUES (:owner, 'tenant_admin', 'tenant', :t1)"
            ),
            {"owner": OWNER, "t1": TENANT},
        )
        for capability in ("manage_sources", "manage_kb", "sync_source"):
            connection.execute(
                text(
                    "INSERT INTO actor_capability "
                    "(actor_id, capability_code, scope_type, scope_id) "
                    "VALUES (:actor, :cap, 'tenant', :t1)"
                ),
                {"actor": INGEST, "cap": capability, "t1": TENANT},
            )
        connection.execute(
            text(
                "INSERT INTO actor_capability "
                "(actor_id, capability_code, scope_type, scope_id) "
                "VALUES (:actor, 'ask_question', 'tenant', :t1), "
                "(:owner, 'approve.source_registry_change', 'tenant', :t1)"
            ),
            {"actor": VIEWER, "owner": OWNER, "t1": TENANT},
        )
        connection.execute(
            text(
                "INSERT INTO knowledge_base (kb_id, tenant_id, name, data_classification) "
                "VALUES (:kb, :t1, 'External Documentation Test KB', 'production')"
            ),
            {"kb": KB, "t1": TENANT},
        )
        connection.execute(
            text(
                "INSERT INTO kb_access_grant "
                "(grant_id, kb_id, subject_type, subject_id, permission) "
                "VALUES ('grant_iter006_it_view', :kb, 'actor', :viewer, 'read')"
            ),
            {"kb": KB, "viewer": VIEWER},
        )
        connection.execute(
            text(
                "INSERT INTO gate_result (gate_id, environment, gate_type, result, tenant_id) "
                "VALUES (:gate, 'development', 'quality', 'pass', :t1)"
            ),
            {"gate": GATE_ID, "t1": TENANT},
        )


def _approve(engine, change: dict[str, Any]) -> None:
    with engine.begin() as connection:
        proof = REAUTH.issue(
            connection,
            tenant_id=TENANT,
            actor_id=OWNER,
            session_id="iter006-it-approver",
            purpose=approval_purpose(
                change["approval_id"],
                "source_registry_change",
                "source_registry_change",
                change["change_id"],
            ),
            ttl_seconds=120,
        )
        record_decision(
            connection,
            approval_id=change["approval_id"],
            approver_id=OWNER,
            decision="approve",
            rationale="owner-authorised ITER-006 Step 2 source change",
            reauth_service=REAUTH,
            reauth_proof=proof,
            session_id="iter006-it-approver",
        )
        assert (
            connection.execute(
                text("SELECT state FROM approval_request WHERE approval_id = :id"),
                {"id": change["approval_id"]},
            ).scalar_one()
            == "approved"
        )


def _payload_for(spec: Any, *, include_licence: bool = True) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": spec.name,
        "publisher": spec.publisher,
        "canonical_location": spec.canonical_location,
        "update_cadence": spec.update_cadence,
        "allowed_use_note": spec.allowed_use_note,
        "version_label": spec.version_label,
        "commit_sha": spec.commit_sha,
        "snapshot_date": "2026-12-28",
        "target_kb_id": KB,
        "enabled": False,
    }
    if include_licence:
        payload["licence_spdx"] = spec.licence_spdx
        payload["licence_reference"] = spec.licence_reference
    return payload


def _create_change(
    sources: SourceService,
    change_type: str,
    payload: dict[str, Any],
    *,
    source_id: str | None = None,
) -> dict[str, Any]:
    return sources.create_registry_change(
        tenant_id=TENANT,
        actor_id=INGEST,
        change_type=change_type,
        payload=payload,
        approval_policy_version="iter006-it-policy-v1",
        required_approvals=1,
        gate_ids=[GATE_ID],
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        source_id=source_id,
        note="ITER-006 Step 2 integration evidence",
    )


def _pg_handler(commit: str, page_text: str, *, fail: bool = False):
    def handler(request: httpx.Request) -> httpx.Response:
        if fail:
            return httpx.Response(503, headers={"content-type": "text/plain"}, content=b"down")
        url = str(request.url)
        if url.endswith("/docs/19/index.html"):
            body = (
                '<html><body><a href="policy.html">Policy</a>'
                '<a href="legalnotice.html">Legal</a></body></html>'
            )
            return httpx.Response(
                200,
                headers={"content-type": "text/html; charset=utf-8"},
                content=body.encode(),
            )
        if url.endswith("/docs/19/policy.html"):
            body = (
                "<html><head><title>PostgreSQL: Documentation: 19: Log Policy</title>"
                f"</head><body><h1>Log Policy</h1><p>{page_text}</p></body></html>"
            )
            return httpx.Response(
                200,
                headers={"content-type": "text/html; charset=utf-8"},
                content=body.encode(),
            )
        if url.endswith("/docs/19/legalnotice.html"):
            body = (
                "<html><head><title>PostgreSQL: Documentation: 19: Legal Notice</title>"
                "</head><body><h1>Legal Notice</h1><p>Portions Copyright 1996-2026 "
                "PostgreSQL Global Development Group.</p></body></html>"
            )
            return httpx.Response(
                200,
                headers={"content-type": "text/html; charset=utf-8"},
                content=body.encode(),
            )
        if url.endswith("/COPYRIGHT"):
            return httpx.Response(
                200,
                headers={"content-type": "text/plain"},
                content=b"PostgreSQL COPYRIGHT fixture",
            )
        return httpx.Response(404, headers={"content-type": "text/plain"}, content=b"missing")

    return handler


def _fetcher(handler) -> HttpsFetcher:
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    return HttpsFetcher(client=client, dns_resolver=_resolver)


def test_real_source_registration_guards_and_deferred_candidates(engine, store, tmp_path) -> None:
    sources = SourceService(engine, store, tmp_path, dns_resolver=_resolver)
    spec = APPROVED_REAL_SOURCES["PostgreSQL"]
    bad_pin = _payload_for(spec)
    bad_pin["commit_sha"] = "0" * 40
    with pytest.raises(SourceError) as pin_error:
        _create_change(sources, "add_source", bad_pin)
    assert pin_error.value.code == "pin_mismatch"

    bad_licence = _payload_for(spec)
    bad_licence["licence_reference"] = "https://www.postgresql.org/docs/current/legalnotice.html"
    with pytest.raises(SourceLicenceError) as licence_error:
        _create_change(sources, "add_source", bad_licence)
    assert licence_error.value.code == "licence_mismatch"

    deferred_spec = DEFERRED_SOURCES["FastAPI"]
    change = _create_change(
        sources, "add_source", _payload_for(deferred_spec, include_licence=False)
    )
    _approve(engine, change)
    applied = sources.apply_registry_change(
        tenant_id=TENANT,
        actor_id=INGEST,
        change_id=change["change_id"],
        approval_id=change["approval_id"],
    )
    source = applied["source"]
    assert source is not None
    assert source["enabled"] is False
    assert source["status"] == "pending_verification"
    assert source["licence_spdx"] is None
    assert source["versions"][0]["verification_state"] == "pending"
    assert sources.get_source(TENANT_B, source["source_id"]) is None
    with pytest.raises(SourceApprovalRequiredError) as enable_error:
        _create_change(
            sources,
            "enable",
            {"enabled": True},
            source_id=source["source_id"],
        )
    assert enable_error.value.code == "source_deferred"


def test_approved_real_source_lifecycle_manifest_provenance_and_failure(
    engine, store, ingestion, tmp_path, monkeypatch
) -> None:
    copyright_bytes = b"PostgreSQL COPYRIGHT fixture"
    monkeypatch.setitem(
        source_fetch.KNOWN_LICENCE_DIGESTS,
        "PostgreSQL/COPYRIGHT",
        hashlib.sha256(copyright_bytes).hexdigest(),
    )
    sources = SourceService(engine, store, tmp_path, dns_resolver=_resolver)
    spec = APPROVED_REAL_SOURCES["PostgreSQL"]
    payload = _payload_for(spec)
    payload["enabled"] = True
    change = _create_change(sources, "add_source", payload)
    _approve(engine, change)
    applied = sources.apply_registry_change(
        tenant_id=TENANT,
        actor_id=INGEST,
        change_id=change["change_id"],
        approval_id=change["approval_id"],
    )
    source = applied["source"]
    assert source is not None
    assert source["enabled"] is True
    assert source["status"] == "verified"
    assert source["licence_spdx"] == "PostgreSQL"
    assert source["versions"][0]["commit_sha"] == spec.commit_sha
    assert source["versions"][0]["verification_state"] == "verified"
    source_id = source["source_id"]

    state = {"fail": False, "text": "The retention period for logs is 14 days."}
    fetcher = _fetcher(
        lambda request: _pg_handler(spec.commit_sha, state["text"], fail=state["fail"])(request)
    )
    sync = SourceSyncService(engine, store, tmp_path, ingestion, fetcher=fetcher)
    result = sync.sync_source(tenant_id=TENANT, actor_id=INGEST, source_id=source_id)
    assert result["status"] == "indexed", result
    assert result["unchanged"] is False
    assert result["pages_added"] == 2
    snapshot = sync.get_snapshot(TENANT, result["snapshot_id"])
    assert snapshot is not None
    assert snapshot["status"] == "complete"
    assert snapshot["page_count"] == 2
    assert snapshot["licence_spdx_snapshot"] == "PostgreSQL"
    assert snapshot["licence_reference_snapshot"] == spec.licence_reference
    assert all(
        page["canonical_url"].startswith("https://www.postgresql.org/docs/19/")
        for page in snapshot["pages"]
    )

    with engine.begin() as connection:
        audit = (
            connection.execute(
                text(
                    "SELECT version_ids FROM audit_event WHERE tenant_id = :t "
                    "AND action = 'source.snapshot.created' AND object_id = :snap"
                ),
                {"t": TENANT, "snap": result["snapshot_id"]},
            )
            .mappings()
            .one()
        )
        manifest_key = str(audit["version_ids"]["manifest_object_key"])
        assert audit["version_ids"]["approval_id"] == change["approval_id"]
        provenance = (
            connection.execute(
                text("SELECT * FROM document_provenance WHERE snapshot_id = :snap"),
                {"snap": result["snapshot_id"]},
            )
            .mappings()
            .all()
        )
        assert len(provenance) == 2
        for row in provenance:
            assert row["source_id"] == source_id
            assert row["canonical_url"].startswith("https://www.postgresql.org/docs/19/")
            assert row["licence_spdx"] == "PostgreSQL"
            assert row["licence_reference"] == spec.licence_reference
            assert row["source_version_label"] == "19.0"
            assert row["page_checksum"]
        chunks_before = connection.execute(
            text(
                "SELECT count(*) FROM chunk c JOIN document_version dv "
                "ON dv.doc_version_id = c.doc_version_id WHERE dv.doc_id IN "
                "(SELECT doc_id FROM document_provenance WHERE snapshot_id = :snap)"
            ),
            {"snap": result["snapshot_id"]},
        ).scalar_one()
        assert chunks_before >= 2
        stages = connection.execute(
            text("SELECT count(*) FROM job_stage WHERE job_id = :job AND status = 'succeeded'"),
            {"job": result["job_id"]},
        ).scalar_one()
        assert stages == 12  # 2 pages x 6 stages
    manifest = json.loads(store.get_bytes(manifest_key).decode())
    assert manifest["licence"]["spdx"] == "PostgreSQL"
    assert "Portions Copyright" in manifest["licence"]["attribution"]
    assert manifest["selected_page_count"] == 2
    assert manifest["snapshot_limits"]["max_pages"] == 200
    assert manifest["artefacts"][0]["name"] == "COPYRIGHT"
    assert manifest["artefacts"][0]["digest"] == hashlib.sha256(copyright_bytes).hexdigest()
    assert all(len(page["digest"]) == 64 for page in manifest["pages"])

    unchanged = sync.sync_source(tenant_id=TENANT, actor_id=INGEST, source_id=source_id)
    assert unchanged["unchanged"] is True
    assert unchanged["job_id"] is None
    with engine.begin() as connection:
        chunks_after = connection.execute(
            text(
                "SELECT count(*) FROM chunk c JOIN document_version dv "
                "ON dv.doc_version_id = c.doc_version_id WHERE dv.doc_id IN "
                "(SELECT doc_id FROM document_provenance WHERE snapshot_id = :snap)"
            ),
            {"snap": result["snapshot_id"]},
        ).scalar_one()
        assert chunks_after == chunks_before

    state["fail"] = True
    with pytest.raises(SourceError) as failure:
        sync.sync_source(tenant_id=TENANT, actor_id=INGEST, source_id=source_id)
    assert failure.value.code == "upstream_http_error"
    failed_source = sources.get_source(TENANT, source_id)
    assert failed_source is not None and failed_source["status"] == "failed"
    events = sources.list_status_events(TENANT, source_id)
    assert any(
        event["status"] == "failed" and event["error_code"] == "upstream_http_error"
        for event in events
    )


def test_real_source_sync_requires_applied_approved_change(
    engine, store, ingestion, tmp_path
) -> None:
    spec = APPROVED_REAL_SOURCES["PostgreSQL"]
    source_id = "src_iter006_unapproved"
    version_id = "srcv_iter006_unapproved"
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO knowledge_base (kb_id, tenant_id, name, data_classification) "
                "VALUES ('kb_iter006_it_b', :t, 'Other Tenant KB', 'production')"
            ),
            {"t": TENANT_B},
        )
        connection.execute(
            text(
                """
                INSERT INTO source (
                    source_id, scope, tenant_id, name, publisher, canonical_location,
                    update_cadence, licence_spdx, licence_reference, allowed_use_note,
                    enabled, status
                ) VALUES (
                    :sid, 'tenant', :t, 'PostgreSQL', :publisher, :location,
                    'manual', :spdx, :ref, :note, true, 'verified'
                )
                """
            ),
            {
                "sid": source_id,
                "t": TENANT_B,
                "publisher": spec.publisher,
                "location": spec.canonical_location,
                "spdx": spec.licence_spdx,
                "ref": spec.licence_reference,
                "note": spec.allowed_use_note,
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
                    :vid, :sid, :label, :commit, '2026-12-28', 'verified',
                    :actor, now(), :licence
                )
                """
            ),
            {
                "vid": version_id,
                "sid": source_id,
                "label": spec.version_label,
                "commit": spec.commit_sha,
                "actor": INGEST,
                "licence": f"{spec.licence_spdx} | {spec.licence_reference}",
            },
        )
        connection.execute(
            text(
                "INSERT INTO tenant_source_enablement "
                "(tenant_id, source_id, kb_id, enabled, enabled_by) "
                "VALUES (:t, :sid, :kb, true, :actor)"
            ),
            {"t": TENANT_B, "sid": source_id, "kb": "kb_iter006_it_b", "actor": INGEST},
        )
    fetcher = _fetcher(_pg_handler(spec.commit_sha, "Log retention is 14 days."))
    sync = SourceSyncService(engine, store, tmp_path, ingestion, fetcher=fetcher)
    with pytest.raises(SourceApprovalRequiredError) as exc:
        sync.sync_source(tenant_id=TENANT_B, actor_id=INGEST, source_id=source_id)
    assert exc.value.code == "approval_required"
