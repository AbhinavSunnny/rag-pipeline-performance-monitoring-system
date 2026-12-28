"""Integration tests for ITER-003 Step 6 fixtures, suggestions and evaluation harness."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from testcontainers.community.postgres import PostgresContainer

from backend.api.app import create_app
from backend.api.auth import DevOidcIssuer, JwtValidator
from backend.api.context import scoped_connection
from backend.db.approvals import record_decision
from backend.db.audit import verify_audit_chain
from backend.db.evaluation_store import make_evaluation_engine
from backend.db.evidence import validate_evidence_bundle
from backend.db.reauth import ReauthProofService, approval_purpose
from backend.services.answering import AnsweringService, DeterministicTestProvider
from backend.services.crypto import RawContentCipher
from backend.services.evaluation import EvaluationService
from backend.services.ingestion import (
    IngestionService,
    PipelineConfig,
    QuotaLimits,
    UploadFileInput,
    UploadRequest,
)
from backend.services.object_store import LocalFilesystemObjectStore
from backend.services.retrieval import HybridRetriever, RetrievalConfig
from backend.services.sources import (
    SourceApprovalRequiredError,
    SourceLicenceError,
    SourceService,
    SourceSyncService,
)
from backend.services.suggestions import SuggestionService
from rag.config import Settings

ROOT = Path(__file__).resolve().parents[2]
ISSUER = "http://127.0.0.1:8765/dev-issuer"
AUDIENCE = "rag-platform-api"
pytestmark = pytest.mark.integration

TENANT = "tenant_s6"
TENANT_B = "tenant_s6_b"
ACTOR = "actor_s6"
ACTOR_B = "actor_s6_other"
ACTOR_NOCAP = "actor_s6_nocap"
ACTOR_APPROVER = "actor_s6_approver"
REAUTH = ReauthProofService(b"s6-reauth-secret-0123456789abcdef")
KB = "kb_s6"
KB_EVAL = "kb_s6_eval"
KB_B = "kb_s6_b"
CONFIG_ID = "cfg_retrieval_s6"
RAW_KEY = b"s6-raw-content-key-0123456789abcdef"
LICENCE_SPDX = "LicenseRef-Synthetic-Fixture"
LICENCE_REF = "synthetic fixture only; not a real source licence"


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
def fixture_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("step6_fixtures")
    files = {
        "fastapi/retention.md": (
            "Snapshot Policy: The retention period for snapshots is 60 days. "
            "Snapshots are encrypted at rest using AES-256. Copies are shipped "
            "to cold storage weekly."
        ),
        "postgres/logs.md": (
            "Log Policy: The retention period for logs is 14 days. Logs are "
            "encrypted at rest using TLS. Operational events are shipped every "
            "hour to storage."
        ),
        "opentelemetry/archives.md": (
            "Archive Policy: The retention period for archives is 120 days. "
            "Archives are encrypted at rest using AES-256. Old exports are stored "
            "in quarterly vaults."
        ),
        "docker/empty.md": "   \n",
        "prometheus/metrics.md": (
            "Metrics Policy: The retention period for metrics is 90 days. "
            "Metrics are encrypted at rest using TLS. Dashboard samples are "
            "shipped every minute to storage."
        ),
    }
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    return root


@pytest.fixture(scope="module")
def eval_engine(engine):
    eval_db_engine = make_evaluation_engine(engine.url.render_as_string(hide_password=False))
    yield eval_db_engine
    eval_db_engine.dispose()


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> LocalFilesystemObjectStore:
    return LocalFilesystemObjectStore(tmp_path_factory.mktemp("step6_objects"))


@pytest.fixture(scope="module")
def retrieval_config() -> RetrievalConfig:
    return RetrievalConfig(
        config_version_id=CONFIG_ID,
        top_k=5,
        min_vector_score=0.3,
        min_lexical_score=0.01,
        fusion_alpha=0.5,
        min_coverage_score=0.6,
        sufficiency_threshold=0.25,
        out_of_scope_threshold=0.1,
        min_question_tokens=2,
        claim_support_min_overlap=0.6,
    )


@pytest.fixture(scope="module")
def ingestion(engine, store) -> IngestionService:
    return IngestionService(
        engine,
        store,
        config=PipelineConfig(
            chunk_size_chars=400, chunk_overlap_chars=20, embedding_dimensions=16
        ),
        quotas=QuotaLimits(),
        max_attempts=2,
    )


@pytest.fixture(scope="module")
def answering(engine, retrieval_config) -> AnsweringService:
    return AnsweringService(
        engine,
        retriever=HybridRetriever(),
        provider=DeterministicTestProvider(),
        config=retrieval_config,
        cipher=RawContentCipher(RAW_KEY),
    )


@pytest.fixture(scope="module")
def sources(engine, store, fixture_root) -> SourceService:
    return SourceService(engine, store, fixture_root)


@pytest.fixture(scope="module")
def source_sync(engine, store, fixture_root, ingestion) -> SourceSyncService:
    return SourceSyncService(engine, store, fixture_root, ingestion)


@pytest.fixture(scope="module")
def suggestions(engine, answering) -> SuggestionService:
    return SuggestionService(engine, answering)


@pytest.fixture(scope="module")
def evaluator(engine, eval_engine, store, answering) -> EvaluationService:
    return EvaluationService(engine, eval_engine, store, answering)


@pytest.fixture(scope="module")
def issuer() -> DevOidcIssuer:
    return DevOidcIssuer(issuer=ISSUER, audience=AUDIENCE)


@pytest.fixture(scope="module")
def validator(issuer: DevOidcIssuer) -> JwtValidator:
    return JwtValidator(keys={issuer.kid: issuer.public_key}, issuer=ISSUER, audience=AUDIENCE)


@pytest.fixture(scope="module", autouse=True)
def seeded(engine, ingestion, retrieval_config) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO tenant (tenant_id, name) VALUES "
                "(:t1, 'Step 6 Tenant'), (:t2, 'Other Step 6 Tenant')"
            ),
            {"t1": TENANT, "t2": TENANT_B},
        )
        connection.execute(
            text(
                """
                INSERT INTO actor (actor_id, tenant_id, actor_type, display_name, status)
                VALUES
                    (:a1, :t1, 'person', 'Source User', 'active'),
                    (:a2, :t2, 'person', 'Other Source User', 'active'),
                    (:a3, :t1, 'person', 'No Cap User', 'active'),
                    (:a4, :t1, 'person', 'Registry Approver', 'active')
                """
            ),
            {
                "a1": ACTOR,
                "a2": ACTOR_B,
                "a3": ACTOR_NOCAP,
                "a4": ACTOR_APPROVER,
                "t1": TENANT,
                "t2": TENANT_B,
            },
        )
        connection.execute(
            text(
                "INSERT INTO role (role_code, display_name) VALUES "
                "('kb_admin', 'KB Admin'), ('viewer', 'Viewer')"
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO capability (capability_code, category) VALUES
                    ('sync_source', 'governance'),
                    ('ask_question', 'governance'),
                    ('run_evaluation', 'governance'),
                    ('manage_kb', 'governance'),
                    ('manage_sources', 'governance'),
                    ('approve.source_registry_change', 'governance')
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO actor_role (actor_id, role_code, scope_type, scope_id) VALUES
                    (:a1, 'kb_admin', 'tenant', :t1),
                    (:a2, 'viewer', 'tenant', :t2),
                    (:a3, 'viewer', 'tenant', :t1),
                    (:a4, 'kb_admin', 'tenant', :t1)
                """
            ),
            {
                "a1": ACTOR,
                "a2": ACTOR_B,
                "a3": ACTOR_NOCAP,
                "a4": ACTOR_APPROVER,
                "t1": TENANT,
                "t2": TENANT_B,
            },
        )
        for capability in (
            "sync_source",
            "ask_question",
            "run_evaluation",
            "manage_kb",
            "manage_sources",
        ):
            connection.execute(
                text(
                    "INSERT INTO actor_capability "
                    "(actor_id, capability_code, scope_type, scope_id) "
                    "VALUES (:a1, :cap, 'tenant', :t1)"
                ),
                {"a1": ACTOR, "cap": capability, "t1": TENANT},
            )
        connection.execute(
            text(
                "INSERT INTO actor_capability "
                "(actor_id, capability_code, scope_type, scope_id) "
                "VALUES (:a2, 'ask_question', 'tenant', :t2)"
            ),
            {"a2": ACTOR_B, "t2": TENANT_B},
        )
        connection.execute(
            text(
                "INSERT INTO actor_capability "
                "(actor_id, capability_code, scope_type, scope_id) "
                "VALUES (:a2, 'manage_sources', 'tenant', :t2), "
                "(:a4, 'approve.source_registry_change', 'tenant', :t1)"
            ),
            {"a2": ACTOR_B, "a4": ACTOR_APPROVER, "t1": TENANT, "t2": TENANT_B},
        )
        connection.execute(
            text(
                """
                INSERT INTO knowledge_base (kb_id, tenant_id, name, data_classification) VALUES
                    (:kb, :t1, 'Step 6 KB', 'production'),
                    (:kb_eval, :t1, 'Step 6 Eval KB', 'evaluation'),
                    (:kb_b, :t2, 'Other Step 6 KB', 'production')
                """
            ),
            {"kb": KB, "kb_eval": KB_EVAL, "kb_b": KB_B, "t1": TENANT, "t2": TENANT_B},
        )
        connection.execute(
            text(
                """
                INSERT INTO kb_access_grant (
                    grant_id, kb_id, subject_type, subject_id, permission
                ) VALUES
                    ('g_s6_actor', :kb, 'actor', :a1, 'admin'),
                    ('g_s6_eval', :kb_eval, 'actor', :a1, 'read'),
                    ('g_s6_nocap', :kb, 'actor', :a3, 'read'),
                    ('g_s6_b', :kb_b, 'actor', :a2, 'read')
                """
            ),
            {
                "kb": KB,
                "kb_eval": KB_EVAL,
                "kb_b": KB_B,
                "a1": ACTOR,
                "a2": ACTOR_B,
                "a3": ACTOR_NOCAP,
            },
        )
        connection.execute(
            text(
                """
                INSERT INTO config_version (
                    config_version_id, tenant_id, config_type, version_no,
                    parameters, digest, created_by, approved_by, approved_at, effective_at
                ) VALUES (
                    :cfg_id, :tenant_id, 'retrieval', 1,
                    CAST(:parameters AS jsonb), :digest, :actor, :actor, now(), now()
                )
                """
            ),
            {
                "cfg_id": CONFIG_ID,
                "tenant_id": TENANT,
                "parameters": json.dumps(retrieval_config.thresholds_snapshot(), sort_keys=True),
                "digest": hashlib.sha256(
                    json.dumps(retrieval_config.thresholds_snapshot(), sort_keys=True).encode()
                ).hexdigest(),
                "actor": ACTOR,
            },
        )
    with scoped_connection(engine, TENANT, "rag_app") as connection:
        job = ingestion.create_upload_job(
            connection,
            tenant_id=TENANT,
            kb_id=KB,
            actor_id=ACTOR,
            upload=UploadRequest(
                title="Uploaded Backup Policy",
                doc_type="text",
                metadata={},
                files=(
                    UploadFileInput(
                        "backup-policy.txt",
                        "text/plain",
                        b"Backup Policy: The retention period for backups is 30 days. "
                        b"Backups are encrypted at rest using AES-256. Offsite copies "
                        b"are kept for disaster recovery.",
                    ),
                ),
            ),
        )
    for item in job["items"]:
        result = ingestion.process_item(str(item["item_id"]), TENANT, actor_id=ACTOR)
        assert result["state"] == "indexed"


@pytest.fixture(scope="module")
def registered_sources(sources: SourceService) -> dict[str, dict[str, Any]]:
    specs = {
        "FastAPI": ("fixture://fastapi", "rapid"),
        "PostgreSQL": ("fixture://postgres", "rapid"),
        "OpenTelemetry": ("fixture://opentelemetry", "rapid"),
        "Docker": ("fixture://docker", "rapid"),
        "Prometheus": ("fixture://prometheus", "rapid"),
    }
    result: dict[str, dict[str, Any]] = {}
    for name, (location, cadence) in specs.items():
        result[name] = sources.register_fixture_source(
            tenant_id=TENANT,
            actor_id=ACTOR,
            name=name,
            publisher="Synthetic fixture publisher",
            canonical_location=location,
            update_cadence=cadence,
            licence_spdx=LICENCE_SPDX,
            licence_reference=LICENCE_REF,
            allowed_use_note=(
                "local synthetic fixture only; no real source licence or pinned release"
            ),
            version_label="fixture-v1",
            target_kb_id=KB,
            enabled=True,
            staleness_tolerance_seconds=60,
        )
    return result


def _row(engine, sql: str, **params: Any) -> Any:
    with engine.begin() as connection:
        return connection.execute(text(sql), params).mappings().first()


def _all(engine, sql: str, **params: Any) -> Any:
    with engine.begin() as connection:
        return connection.execute(text(sql), params).mappings().all()


def _scalar(engine, sql: str, **params: Any) -> Any:
    with engine.begin() as connection:
        return connection.execute(text(sql), params).scalar_one()


def _make_client(engine, issuer, validator, tmp_path, **services: Any) -> TestClient:
    settings = Settings(
        database_url=engine.url.render_as_string(hide_password=False),
        oidc_issuer=issuer.issuer,
        oidc_audience=issuer.audience,
        object_store_path=tmp_path / "api_objects",
        max_request_body_bytes=200_000,
    )
    app = create_app(settings, engine=engine, jwt_validator=validator, **services)
    return TestClient(app, raise_server_exceptions=False)


def test_registry_completeness_licence_gate_and_audit(engine, sources, registered_sources) -> None:
    assert set(registered_sources) == {
        "FastAPI",
        "PostgreSQL",
        "OpenTelemetry",
        "Docker",
        "Prometheus",
    }
    listed = sources.list_sources(TENANT)
    relevant = [s for s in listed if s["name"] in registered_sources]
    assert len(relevant) == 5
    for summary in relevant:
        source = sources.get_source(TENANT, summary["source_id"])
        assert source is not None
        assert source["licence_spdx"] == LICENCE_SPDX
        assert source["licence_reference"] == LICENCE_REF
        assert source["canonical_location"].startswith("fixture://")
        assert source["update_cadence"]
        assert source["enabled"] is True
        assert source["status"] == "verified"
        assert source["versions"][0]["verification_state"] == "verified"
        assert source["enablements"][0]["enabled"] is True
    audits = _scalar(
        engine,
        "SELECT count(*) FROM audit_event WHERE tenant_id = :t "
        "AND action = 'source.registry.registered'",
        t=TENANT,
    )
    assert audits >= 5
    with pytest.raises(SourceApprovalRequiredError):
        sources.register_fixture_source(
            tenant_id=TENANT,
            actor_id=ACTOR,
            name="RandomUnapprovedSource",
            publisher="Synthetic",
            canonical_location="fixture://fastapi",
            update_cadence="rapid",
            licence_spdx=LICENCE_SPDX,
            licence_reference=LICENCE_REF,
            allowed_use_note="fixture",
            version_label="fixture-v1",
            target_kb_id=KB,
            enabled=False,
        )
    no_licence = sources.register_fixture_source(
        tenant_id=TENANT_B,
        actor_id=ACTOR_B,
        name="FastAPI",
        publisher="Synthetic",
        canonical_location="fixture://fastapi",
        update_cadence="rapid",
        licence_spdx=None,
        licence_reference=None,
        allowed_use_note="fixture",
        version_label="fixture-nolicence",
        target_kb_id=KB_B,
        enabled=False,
    )
    assert no_licence["status"] == "pending_verification"
    with pytest.raises(SourceLicenceError):
        sources.set_source_enabled(
            tenant_id=TENANT_B,
            actor_id=ACTOR_B,
            source_id=no_licence["source_id"],
            kb_id=KB_B,
            enabled=True,
        )
    assert (
        _scalar(
            engine,
            "SELECT count(*) FROM tenant_source_enablement "
            "WHERE source_id = :id AND enabled = true",
            id=no_licence["source_id"],
        )
        == 0
    )


def test_source_sync_parity_mixed_citations_update_and_staleness(
    engine, sources, source_sync, answering, fixture_root, registered_sources
) -> None:
    pg = registered_sources["PostgreSQL"]
    otel = registered_sources["OpenTelemetry"]
    first = source_sync.sync_source(tenant_id=TENANT, actor_id=ACTOR, source_id=pg["source_id"])
    assert first["status"] == "indexed"
    assert first["unchanged"] is False
    assert first["pages_added"] == 1 and first["pages_changed"] == 0
    snapshot = source_sync.get_snapshot(TENANT, first["snapshot_id"])
    assert snapshot is not None
    assert snapshot["status"] == "complete"
    assert snapshot["page_count"] == 1
    assert snapshot["licence_spdx_snapshot"] == LICENCE_SPDX
    assert snapshot["pages"][0]["fetch_status"] == "ok"
    provenance = _row(
        engine,
        "SELECT dp.*, d.doc_id FROM document_provenance dp "
        "JOIN document_version dv ON dv.doc_version_id = dp.doc_version_id "
        "JOIN document d ON d.doc_id = dv.doc_id WHERE dp.snapshot_id = :id",
        id=first["snapshot_id"],
    )
    assert provenance is not None
    assert provenance["source_id"] == pg["source_id"]
    assert provenance["canonical_url"].startswith("fixture://")
    assert provenance["source_version_label"] == "fixture-v1"
    assert provenance["licence_spdx"] == LICENCE_SPDX
    stages = _scalar(
        engine,
        "SELECT count(*) FROM job_stage WHERE job_id = :job AND status = 'succeeded'",
        job=first["job_id"],
    )
    assert stages == 6
    source_status = sources.get_source(TENANT, pg["source_id"])
    assert source_status is not None and source_status["status"] == "indexed"

    logs_answer = answering.ask(
        tenant_id=TENANT,
        actor_id=ACTOR,
        question="What is the retention period for logs?",
        kb_ids=[KB],
    )
    assert logs_answer["status"] == "answered", logs_answer
    assert "14 days" in logs_answer["answer_text"]
    citation = next(
        item for item in logs_answer["citations"] if item["source"]["kind"] == "preloaded"
    )
    assert citation["source"]["kind"] == "preloaded"
    assert citation["source"]["source_id"] == pg["source_id"]
    assert citation["source"]["source_version_label"] == "fixture-v1"
    assert citation["source"]["licence_spdx"] == LICENCE_SPDX
    assert citation["source"]["canonical_url"].startswith("fixture://")

    backups_answer = answering.ask(
        tenant_id=TENANT,
        actor_id=ACTOR,
        question="What is the retention period for backups?",
        kb_ids=[KB],
    )
    assert any(item["source"]["kind"] == "upload" for item in backups_answer["citations"]), (
        backups_answer
    )

    mixed = answering.ask(
        tenant_id=TENANT,
        actor_id=ACTOR,
        question="What is the retention period for backups and logs?",
        kb_ids=[KB],
    )
    assert mixed["status"] == "answered"
    kinds = {item["source"]["kind"] for item in mixed["citations"]}
    assert {"upload", "preloaded"} <= kinds

    otel_first = source_sync.sync_source(
        tenant_id=TENANT, actor_id=ACTOR, source_id=otel["source_id"]
    )
    assert otel_first["status"] == "indexed"
    archive_first = answering.ask(
        tenant_id=TENANT,
        actor_id=ACTOR,
        question="What is the retention period for archives?",
        kb_ids=[KB],
    )
    assert "120 days" in archive_first["answer_text"]
    old_doc = _row(
        engine,
        "SELECT d.doc_id, d.current_version_id AS doc_version_id FROM document d "
        "JOIN document_provenance dp ON dp.doc_version_id = d.current_version_id "
        "WHERE dp.snapshot_id = :sid",
        sid=otel_first["snapshot_id"],
    )
    assert old_doc is not None
    old_citation_id = next(
        item["citation_id"]
        for item in archive_first["citations"]
        if item["doc_id"] == old_doc["doc_id"]
    )
    doc_id = old_doc["doc_id"]
    old_version_id = old_doc["doc_version_id"]
    old_chunks_before = _scalar(
        engine, "SELECT count(*) FROM chunk WHERE doc_version_id = :id", id=old_version_id
    )
    unchanged = source_sync.sync_source(
        tenant_id=TENANT, actor_id=ACTOR, source_id=otel["source_id"]
    )
    assert unchanged["unchanged"] is True
    assert unchanged["job_id"] is None
    assert (
        _scalar(engine, "SELECT count(*) FROM chunk WHERE doc_version_id = :id", id=old_version_id)
        == old_chunks_before
    )

    archive_file = fixture_root / "opentelemetry" / "archives.md"
    archive_file.write_text(
        "Archive Policy: The retention period for archives is 180 days. "
        "Archives are encrypted at rest using AES-256. Old exports are stored "
        "in quarterly vaults."
    )
    updated = source_sync.sync_source(
        tenant_id=TENANT,
        actor_id=ACTOR,
        source_id=otel["source_id"],
        version_label="fixture-v2",
    )
    assert updated["status"] == "indexed"
    assert updated["pages_changed"] == 1
    updated_snapshot = source_sync.get_snapshot(TENANT, updated["snapshot_id"])
    assert updated_snapshot is not None
    assert updated_snapshot["diff"]["pages_changed"] == 1
    new_version = _row(
        engine,
        "SELECT dv.doc_version_id, dv.version_no, d.doc_id FROM document_version dv "
        "JOIN document d ON d.doc_id = dv.doc_id WHERE dv.doc_id = :doc_id "
        "ORDER BY dv.version_no DESC LIMIT 1",
        doc_id=doc_id,
    )
    assert new_version["version_no"] == 2
    assert new_version["doc_version_id"] != old_version_id
    assert (
        _scalar(
            engine,
            "SELECT count(*) FROM chunk WHERE doc_version_id = :id",
            id=old_version_id,
        )
        == old_chunks_before
    )
    old_index_state = _scalar(
        engine,
        "SELECT state FROM index_version WHERE doc_id = :doc_id AND version_no = 1",
        doc_id=doc_id,
    )
    assert old_index_state == "superseded"
    archive_after = answering.ask(
        tenant_id=TENANT,
        actor_id=ACTOR,
        question="What is the retention period for archives?",
        kb_ids=[KB],
    )
    assert "180 days" in archive_after["answer_text"]
    assert any(
        item["doc_version_id"] == new_version["doc_version_id"]
        and item["source"]["source_version_label"] == "fixture-v2"
        for item in archive_after["citations"]
    )
    old_citation = answering.get_citation(TENANT, old_citation_id)
    assert old_citation is not None
    assert old_citation["citation"]["doc_version_id"] == old_version_id

    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE source SET last_checked_at = now() - interval '2 days' "
                "WHERE source_id = :id"
            ),
            {"id": pg["source_id"]},
        )
    assert sources.refresh_staleness(TENANT) >= 1
    stale = sources.get_source(TENANT, pg["source_id"])
    assert stale is not None and stale["status"] == "stale"
    stale_events = [
        event
        for event in sources.list_status_events(TENANT, pg["source_id"])
        if event["status"] == "stale"
    ]
    assert stale_events


def test_source_failure_quarantine_visibility_and_other_sources_continue(
    engine, sources, source_sync, registered_sources
) -> None:
    docker = registered_sources["Docker"]
    result = source_sync.sync_source(
        tenant_id=TENANT, actor_id=ACTOR, source_id=docker["source_id"]
    )
    assert result["status"] == "failed"
    assert result["snapshot_status"] == "failed"
    assert result["items"][0]["state"] == "quarantined"
    source = sources.get_source(TENANT, docker["source_id"])
    assert source is not None and source["status"] == "failed"
    events = sources.list_status_events(TENANT, docker["source_id"])
    failed = [event for event in events if event["status"] == "failed"]
    assert failed and failed[0]["error_code"] == "empty_extraction"
    quarantine = _scalar(
        engine,
        "SELECT count(*) FROM quarantine_record qr JOIN job_item ji "
        "ON ji.item_id = qr.item_id WHERE ji.job_id = :job_id "
        "AND qr.reason_code = 'empty_extraction' AND qr.state = 'open'",
        job_id=result["job_id"],
    )
    assert quarantine == 1
    assert result["items"][0]["state"] == "quarantined"
    pg = registered_sources["PostgreSQL"]
    other = source_sync.sync_source(tenant_id=TENANT, actor_id=ACTOR, source_id=pg["source_id"])
    assert other["status"] == "indexed"


def test_suggestion_generation_evidence_dedupe_and_ask(
    engine,
    suggestions,
    answering,
    source_sync,
    registered_sources,
    fixture_root,
    issuer,
    validator,
    tmp_path,
) -> None:
    pg = registered_sources["PostgreSQL"]
    # Ensure the PostgreSQL fixture page is indexed (idempotent if already).
    source_sync.sync_source(tenant_id=TENANT, actor_id=ACTOR, source_id=pg["source_id"])
    first = suggestions.generate_suggestions(
        tenant_id=TENANT, actor_id=ACTOR, kb_id=KB, max_suggestions=20
    )
    assert first["generated"]
    active = suggestions.list_suggestions(tenant_id=TENANT, kb_id=KB)
    active_ids = [item["suggestion_id"] for item in active if item["state"] == "active"]
    assert len(active_ids) >= 1
    for item in active:
        if item["state"] != "active":
            continue
        assert item["evidence"]
        for evidence in item["evidence"]:
            assert evidence["validated"] is True
            chunk_exists = _scalar(
                engine,
                "SELECT count(*) FROM chunk WHERE chunk_id = :id",
                id=evidence["chunk_id"],
            )
            assert chunk_exists == 1
    second = suggestions.generate_suggestions(
        tenant_id=TENANT, actor_id=ACTOR, kb_id=KB, max_suggestions=20
    )
    assert second["generated"] == []
    after_ids = [
        item["suggestion_id"]
        for item in suggestions.list_suggestions(tenant_id=TENANT, kb_id=KB)
        if item["state"] == "active"
    ]
    assert set(after_ids) == set(active_ids)

    old_pg_versions = [
        str(row["doc_version_id"])
        for row in _all(
            engine,
            "SELECT dv.doc_version_id FROM document_version dv "
            "JOIN document_provenance dp ON dp.doc_version_id = dv.doc_version_id "
            "WHERE dp.source_id = :sid",
            sid=pg["source_id"],
        )
    ]
    old_logs_suggestions = [
        item
        for item in suggestions.list_suggestions(tenant_id=TENANT, kb_id=KB)
        if item["state"] == "active" and item["doc_version_id"] in old_pg_versions
    ]
    assert old_logs_suggestions
    logs_file = fixture_root / "postgres" / "logs.md"
    logs_file.write_text(
        "Log Policy: The retention period for logs is 21 days. Logs are "
        "encrypted at rest using TLS. Operational events are shipped every "
        "hour to storage."
    )
    updated_logs = source_sync.sync_source(
        tenant_id=TENANT,
        actor_id=ACTOR,
        source_id=pg["source_id"],
        version_label="fixture-v2-logs",
    )
    assert updated_logs["status"] == "indexed"
    refreshed = {
        item["suggestion_id"]: item
        for item in suggestions.list_suggestions(tenant_id=TENANT, kb_id=KB)
    }
    for stale_item in old_logs_suggestions:
        assert refreshed[stale_item["suggestion_id"]]["state"] == "stale"
        assert (
            refreshed[stale_item["suggestion_id"]]["invalidated_reason"] == "doc_version_superseded"
        )

    client = _make_client(
        engine,
        issuer,
        validator,
        tmp_path,
        answering_service=answering,
        suggestion_service=suggestions,
        source_service=registered_sources and None,
    )
    token = issuer.issue_access_token(
        actor_id=ACTOR, tenant_id=TENANT, session_id="s6-session", ttl_seconds=300
    )
    other_token = issuer.issue_access_token(
        actor_id=ACTOR_B, tenant_id=TENANT_B, session_id="s6-session-b", ttl_seconds=300
    )
    headers = {"Authorization": f"Bearer {token}"}
    listed = client.get(f"/api/v1/knowledge-bases/{KB}/suggestions", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["items"]
    assert (
        client.get(
            f"/api/v1/knowledge-bases/{KB}/suggestions",
            headers={"Authorization": f"Bearer {other_token}"},
        ).status_code
        == 403
    )
    active_after_stale = [
        item["suggestion_id"]
        for item in suggestions.list_suggestions(tenant_id=TENANT, kb_id=KB)
        if item["state"] == "active"
    ]
    assert active_after_stale
    asked = client.post(f"/api/v1/suggestions/{active_after_stale[0]}/ask", headers=headers)
    assert asked.status_code == 200, asked.text
    body = asked.json()
    assert body["status"] == "answered"
    assert body["citations"]
    origin = _row(
        engine,
        "SELECT origin, suggestion_id FROM question WHERE request_id = :id",
        id=body["request_id"],
    )
    assert origin["origin"] == "suggestion"
    assert origin["suggestion_id"] == active_after_stale[0]


def test_evaluation_isolation_metrics_report_and_gate(
    engine, eval_engine, evaluator, answering, ingestion, issuer, validator, tmp_path
) -> None:
    backup_doc = _row(
        engine,
        "SELECT d.doc_id, dv.doc_version_id FROM document d "
        "JOIN document_version dv ON dv.doc_id = d.doc_id "
        "WHERE d.title = 'Uploaded Backup Policy' LIMIT 1",
    )
    chunk_id = _scalar(
        engine,
        "SELECT chunk_id FROM chunk WHERE doc_version_id = :id ORDER BY chunk_index LIMIT 1",
        id=backup_doc["doc_version_id"],
    )
    index_version_id = _scalar(
        engine,
        "SELECT index_version_id FROM index_version WHERE doc_id = :id AND state = 'active'",
        id=backup_doc["doc_id"],
    )
    dataset = evaluator.create_dataset(
        tenant_id=TENANT,
        actor_id=ACTOR,
        name="Step 6 Synthetic Fixture",
        version="1.0",
        kind="fixture",
        kb_id=KB,
        cases=[
            {
                "case_id": "supported_backups",
                "question": "What is the retention period for backups?",
                "expected_outcome": "answered",
                "expected_answer": "The retention period for backups is 30 days.",
                "expected_key_passages": [chunk_id],
            },
            {
                "case_id": "out_of_scope_mars",
                "question": "What is the capital of Mars?",
                "expected_outcome": "abstained",
                "expected_reason_code": None,
                "expected_key_passages": [],
            },
        ],
    )
    assert dataset["data_classification"] == "evaluation"
    assert evaluator.get_dataset(TENANT, dataset["dataset_id"]) is not None

    main_db_name = _scalar(engine, "SELECT current_database()")
    eval_db_name = _scalar(eval_engine, "SELECT current_database()")
    assert eval_db_name == "rag_eval"
    assert eval_db_name != main_db_name
    assert _scalar(engine, "SELECT to_regnamespace('evaluation') IS NULL") is True
    assert _scalar(eval_engine, "SELECT to_regnamespace('evaluation') IS NOT NULL") is True
    assert (
        _scalar(
            eval_engine,
            "SELECT has_database_privilege('rag_app', 'rag_eval', 'CONNECT')",
        )
        is False
    )
    assert (
        _scalar(
            eval_engine,
            "SELECT has_database_privilege('rag_approval_writer', 'rag_eval', 'CONNECT')",
        )
        is False
    )
    assert (
        _scalar(
            eval_engine,
            "SELECT has_database_privilege('rag_eval', 'rag_eval', 'CONNECT')",
        )
        is True
    )
    with pytest.raises(SQLAlchemyError):
        with eval_engine.begin() as connection:
            connection.execute(text("SET LOCAL ROLE rag_app"))
            connection.execute(
                text("SELECT count(*) FROM evaluation.evaluation_dataset")
            ).scalar_one()
    assert (
        _scalar(
            eval_engine,
            "SELECT has_schema_privilege('rag_app', 'evaluation', 'USAGE')",
        )
        is False
    )
    assert (
        _scalar(
            eval_engine,
            "SELECT has_schema_privilege('rag_eval', 'evaluation', 'USAGE')",
        )
        is True
    )

    eval_doc_content = (
        b"Benchmark Isolation: The retention period for benchmark secrets is 777 days."
    )
    with scoped_connection(engine, TENANT, "rag_app") as connection:
        eval_job = ingestion.create_upload_job(
            connection,
            tenant_id=TENANT,
            kb_id=KB_EVAL,
            actor_id=ACTOR,
            upload=UploadRequest(
                title="Benchmark Secret",
                doc_type="text",
                metadata={},
                files=(UploadFileInput("benchmark.txt", "text/plain", eval_doc_content),),
            ),
        )
    for item in eval_job["items"]:
        ingestion.process_item(str(item["item_id"]), TENANT, actor_id=ACTOR)
    benchmark_answer = answering.ask(
        tenant_id=TENANT,
        actor_id=ACTOR,
        question="What is the retention period for benchmark secrets?",
        kb_ids=[KB],
    )
    assert benchmark_answer["status"] == "abstained"
    assert benchmark_answer["citations"] == []
    assert all(
        citation["doc_id"] != eval_job["items"][0].get("item_id")
        for citation in benchmark_answer["citations"]
    )
    with pytest.raises(ValueError):
        evaluator.create_dataset(
            tenant_id=TENANT,
            actor_id=ACTOR,
            name="Invalid Eval KB",
            version="1.0",
            kind="fixture",
            kb_id=KB_EVAL,
            cases=[{"case_id": "x", "question": "What?", "expected_outcome": "abstained"}],
        )

    run = evaluator.run_evaluation(
        tenant_id=TENANT,
        actor_id=ACTOR,
        dataset_id=dataset["dataset_id"],
        index_version_id=index_version_id,
        kb_id=KB,
        gate_thresholds={
            "min_outcome_accuracy": 1.0,
            "min_citation_validity": 1.0,
            "min_groundedness": 0.9,
        },
    )
    assert run["status"] == "completed"
    assert run["gate_result"] == "pass", run
    assert run["data_classification"] == "evaluation"
    assert run["scores"]["case_count"] == 2
    assert run["scores"]["context_recall"] == 1.0
    assert run["scores"]["citation_validity"] == 1.0
    assert run["scores"]["outcome_accuracy"] == 1.0
    report = evaluator.get_report(TENANT, run["eval_run_id"])
    assert report is not None
    assert report["content"]["gate_result"] == "pass"
    assert len(report["content"]["cases"]) == 2
    results = evaluator.get_results(TENANT, run["eval_run_id"])
    assert results is not None and len(results) == 2
    gate = _row(
        engine,
        "SELECT * FROM gate_result WHERE evaluation_run_id = :id",
        id=run["eval_run_id"],
    )
    assert gate is not None and gate["result"] == "pass" and gate["gate_type"] == "quality"
    failing = evaluator.run_evaluation(
        tenant_id=TENANT,
        actor_id=ACTOR,
        dataset_id=dataset["dataset_id"],
        index_version_id=index_version_id,
        kb_id=KB,
        gate_thresholds={"min_outcome_accuracy": 1.1},
    )
    assert failing["gate_result"] == "fail"
    assert (
        _row(
            engine,
            "SELECT result FROM gate_result WHERE gate_id = :id",
            id=failing["gate_id"],
        )["result"]
        == "fail"
    )
    assert (
        _row(
            engine,
            "SELECT 1 FROM audit_event WHERE tenant_id = :t "
            "AND action = 'evaluation.run.completed' AND object_id = :id",
            t=TENANT,
            id=run["eval_run_id"],
        )
        is not None
    )

    client = _make_client(
        engine,
        issuer,
        validator,
        tmp_path,
        answering_service=answering,
        evaluation_service=evaluator,
    )
    token = issuer.issue_access_token(
        actor_id=ACTOR, tenant_id=TENANT, session_id="s6-session", ttl_seconds=300
    )
    nocap_token = issuer.issue_access_token(
        actor_id=ACTOR_NOCAP, tenant_id=TENANT, session_id="s6-session-nocap", ttl_seconds=300
    )
    headers = {"Authorization": f"Bearer {token}"}
    datasets = client.get("/api/v1/evaluation-datasets", headers=headers)
    assert datasets.status_code == 200
    assert any(item["dataset_id"] == dataset["dataset_id"] for item in datasets.json()["items"])
    assert (
        client.get(
            "/api/v1/evaluation-datasets",
            headers={"Authorization": f"Bearer {nocap_token}"},
        ).status_code
        == 403
    )
    detail = client.get(f"/api/v1/evaluations/{run['eval_run_id']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["gate_result"] == "pass"
    results_api = client.get(f"/api/v1/evaluations/{run['eval_run_id']}/results", headers=headers)
    assert results_api.status_code == 200 and len(results_api.json()["items"]) == 2
    report_api = client.get(f"/api/v1/evaluations/{run['eval_run_id']}/report", headers=headers)
    assert report_api.status_code == 200
    assert report_api.json()["content"]["scores"]["case_count"] == 2


def test_step6_source_api_views_diff_gates_rerun_and_approval_guard(
    engine,
    evaluator,
    answering,
    sources,
    source_sync,
    suggestions,
    registered_sources,
    issuer,
    validator,
    tmp_path,
) -> None:
    client = _make_client(
        engine,
        issuer,
        validator,
        tmp_path,
        answering_service=answering,
        evaluation_service=evaluator,
        source_service=sources,
        source_sync_service=source_sync,
        suggestion_service=suggestions,
    )
    token = issuer.issue_access_token(
        actor_id=ACTOR, tenant_id=TENANT, session_id="s6-session", ttl_seconds=300
    )
    headers = {"Authorization": f"Bearer {token}"}
    pg = registered_sources["PostgreSQL"]
    assert client.get("/api/v1/sources", headers=headers).status_code == 200
    assert client.get(f"/api/v1/sources/{pg['source_id']}", headers=headers).status_code == 200
    kb_sources = client.get(f"/api/v1/knowledge-bases/{KB}/sources", headers=headers)
    assert kb_sources.status_code == 200
    assert kb_sources.json()["items"]
    status = client.get(f"/api/v1/sources/{pg['source_id']}/status", headers=headers)
    assert status.status_code == 200 and status.json()["events"]
    snapshots = client.get(f"/api/v1/sources/{pg['source_id']}/snapshots", headers=headers)
    assert snapshots.status_code == 200 and snapshots.json()["items"]
    diff_snapshot = _row(
        engine,
        "SELECT to_snapshot_id FROM snapshot_diff ORDER BY created_at DESC LIMIT 1",
    )
    assert diff_snapshot is not None
    snapshot_detail = client.get(
        f"/api/v1/snapshots/{diff_snapshot['to_snapshot_id']}", headers=headers
    )
    assert snapshot_detail.status_code == 200
    diff = client.get(f"/api/v1/snapshots/{diff_snapshot['to_snapshot_id']}/diff", headers=headers)
    assert diff.status_code == 200
    assert diff.json()["detail"] is not None

    guarded = client.patch(
        f"/api/v1/sources/{pg['source_id']}",
        headers=headers,
        json={"approval_id": "appr_missing", "enabled": True},
    )
    assert guarded.status_code == 409
    assert guarded.json()["error"]["code"] == "registry_change_approval_required"
    guarded_kb = client.put(
        f"/api/v1/knowledge-bases/{KB}/sources/{pg['source_id']}",
        headers=headers,
        json={"approval_id": "appr_missing", "enabled": True},
    )
    assert guarded_kb.status_code == 409
    missing_lifecycle = client.post(
        "/api/v1/source-registry-changes",
        headers=headers,
        json={
            "source_id": pg["source_id"],
            "change_type": "enable",
            "payload": {"enabled": True},
        },
    )
    assert missing_lifecycle.status_code == 422

    gates = client.get("/api/v1/gates", headers=headers)
    assert gates.status_code == 200
    assert gates.json()["items"]
    gate_id = gates.json()["items"][0]["gate_id"]
    rerun = client.post(f"/api/v1/gates/{gate_id}/rerun", headers=headers)
    assert rerun.status_code == 202, rerun.text
    body = rerun.json()
    assert body["source_gate_id"] == gate_id
    assert body["evaluation"]["eval_run_id"] != body["evaluation"]["gate_id"]
    assert body["evaluation"]["gate_result"] in ("pass", "fail")


def _approve_registry_change(engine, change: dict[str, Any]) -> None:
    with engine.begin() as connection:
        proof = REAUTH.issue(
            connection,
            tenant_id=TENANT,
            actor_id=ACTOR_APPROVER,
            session_id="s6-approver-session",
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
            approver_id=ACTOR_APPROVER,
            decision="approve",
            rationale="registry change reviewed",
            reauth_service=REAUTH,
            reauth_proof=proof,
            session_id="s6-approver-session",
        )
        state = connection.execute(
            text("SELECT state FROM approval_request WHERE approval_id = :id"),
            {"id": change["approval_id"]},
        ).scalar_one()
        assert state == "approved"


def _change_body(change_type: str, payload: dict[str, Any], source_id: str | None = None):
    return {
        "source_id": source_id,
        "change_type": change_type,
        "payload": payload,
        "approval_policy_version": "s6-test-policy-v1",
        "required_approvals": 1,
        "required_roles": [],
        "gate_ids": ["gate_s6_registry_pass"],
        "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        "note": f"synthetic {change_type} lifecycle test",
    }


def test_source_registry_change_lifecycle_approval_binding_idempotency_and_audit(
    engine,
    sources,
    source_sync,
    suggestions,
    answering,
    issuer,
    validator,
    tmp_path,
) -> None:
    client = _make_client(
        engine,
        issuer,
        validator,
        tmp_path,
        answering_service=answering,
        suggestion_service=suggestions,
        source_service=sources,
        source_sync_service=source_sync,
    )
    token = issuer.issue_access_token(
        actor_id=ACTOR, tenant_id=TENANT, session_id="s6-session", ttl_seconds=300
    )
    other_token = issuer.issue_access_token(
        actor_id=ACTOR_B, tenant_id=TENANT_B, session_id="s6-session-b", ttl_seconds=300
    )
    headers = {"Authorization": f"Bearer {token}"}
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO gate_result (gate_id, environment, gate_type, result, tenant_id) "
                "VALUES ('gate_s6_registry_pass', 'development', 'quality', 'pass', :tenant_id) "
                "ON CONFLICT (gate_id) DO NOTHING"
            ),
            {"tenant_id": TENANT},
        )
    add_body = _change_body(
        "add_source",
        {
            "name": "Lifecycle Fixture Source",
            "publisher": "Synthetic Fixture Publisher",
            "canonical_location": "fixture://fastapi",
            "update_cadence": "rapid",
            "licence_spdx": LICENCE_SPDX,
            "licence_reference": LICENCE_REF,
            "allowed_use_note": "synthetic fixture only",
            "version_label": "lifecycle-v1",
            "target_kb_id": KB,
            "enabled": True,
        },
    )
    idem_headers = {**headers, "Idempotency-Key": "s6-change-add-1"}
    created = client.post("/api/v1/source-registry-changes", headers=idem_headers, json=add_body)
    assert created.status_code == 201, created.text
    change = created.json()
    assert change["state"] == "pending_approval"
    assert change["change_type"] == "add_source"
    assert change["source_id"] is None
    assert change["approval_state"] == "pending"
    assert change["payload"]["name"] == "Lifecycle Fixture Source"
    change_id = change["change_id"]
    approval_id = change["approval_id"]
    replay = client.post("/api/v1/source-registry-changes", headers=idem_headers, json=add_body)
    assert replay.status_code == 201
    assert replay.json()["change_id"] == change_id
    assert replay.json()["approval_id"] == approval_id
    changed_body = {**add_body, "note": "mutated payload"}
    conflict = client.post(
        "/api/v1/source-registry-changes", headers=idem_headers, json=changed_body
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"
    assert (
        _scalar(
            engine,
            "SELECT count(*) FROM source_registry_change WHERE change_id = :id",
            id=change_id,
        )
        == 1
    )
    assert (
        _scalar(
            engine,
            "SELECT count(*) FROM audit_event WHERE tenant_id = :t "
            "AND action = 'source.registry.change.created' AND object_id = :id",
            t=TENANT,
            id=change_id,
        )
        == 1
    )
    assert (
        client.get(
            f"/api/v1/source-registry-changes/{change_id}",
            headers={"Authorization": f"Bearer {other_token}"},
        ).status_code
        == 404
    )
    cross_apply = client.post(
        f"/api/v1/source-registry-changes/{change_id}/apply",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert cross_apply.status_code == 404

    # Unapproved apply is rejected and does not mutate or audit as applied.
    not_approved = client.post(
        f"/api/v1/source-registry-changes/{change_id}/apply", headers=headers
    )
    assert not_approved.status_code == 409, not_approved.text
    assert not_approved.json()["error"]["code"] == "approval_required"
    assert (
        _scalar(
            engine,
            "SELECT state FROM source_registry_change WHERE change_id = :id",
            id=change_id,
        )
        == "pending_approval"
    )
    assert (
        _scalar(
            engine,
            "SELECT count(*) FROM audit_event WHERE tenant_id = :t "
            "AND action = 'source.registry.change.applied' AND object_id = :id",
            t=TENANT,
            id=change_id,
        )
        == 0
    )

    _approve_registry_change(engine, change)
    apply_headers = {**headers, "Idempotency-Key": "s6-apply-add-1"}
    applied = client.post(
        f"/api/v1/source-registry-changes/{change_id}/apply", headers=apply_headers
    )
    assert applied.status_code == 200, applied.text
    result = applied.json()
    assert result["change"]["state"] == "applied"
    assert result["change"]["approval_state"] == "approved"
    assert result["change"]["applied_at"] is not None
    source = result["source"]
    assert source["name"] == "Lifecycle Fixture Source"
    assert source["enabled"] is True
    assert source["licence_spdx"] == LICENCE_SPDX
    assert source["versions"][0]["verification_state"] == "verified"
    assert source["enablements"][0]["enabled"] is True
    source_id = source["source_id"]
    applied_replay = client.post(
        f"/api/v1/source-registry-changes/{change_id}/apply", headers=apply_headers
    )
    assert applied_replay.status_code == 200
    assert applied_replay.json()["source"]["source_id"] == source_id
    assert (
        _scalar(
            engine,
            "SELECT count(*) FROM source WHERE tenant_id = :t "
            "AND name = 'Lifecycle Fixture Source'",
            t=TENANT,
        )
        == 1
    )
    assert (
        _scalar(
            engine,
            "SELECT count(*) FROM audit_event WHERE tenant_id = :t "
            "AND action = 'source.registry.change.applied' AND object_id = :id",
            t=TENANT,
            id=change_id,
        )
        == 1
    )
    assert (
        client.post(
            f"/api/v1/source-registry-changes/{change_id}/apply", headers=headers
        ).status_code
        == 409
    )
    listed = client.get("/api/v1/source-registry-changes", headers=headers)
    assert listed.status_code == 200
    assert any(item["change_id"] == change_id for item in listed.json()["items"])
    detail = client.get(f"/api/v1/source-registry-changes/{change_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["payload"]["version_label"] == "lifecycle-v1"

    # PATCH uses the approved change and rejects a body/payload mismatch.
    disable_body = _change_body("disable", {"enabled": False}, source_id=source_id)
    disable_created = client.post(
        "/api/v1/source-registry-changes",
        headers={**headers, "Idempotency-Key": "s6-change-disable-1"},
        json=disable_body,
    )
    assert disable_created.status_code == 201, disable_created.text
    disable = disable_created.json()
    _approve_registry_change(engine, disable)
    mismatch = client.patch(
        f"/api/v1/sources/{source_id}",
        headers=headers,
        json={"approval_id": disable["approval_id"], "enabled": True},
    )
    assert mismatch.status_code == 409
    assert mismatch.json()["error"]["code"] == "approval_binding_mismatch"
    patch_headers = {**headers, "Idempotency-Key": "s6-patch-disable-1"}
    patched = client.patch(
        f"/api/v1/sources/{source_id}",
        headers=patch_headers,
        json={"approval_id": disable["approval_id"], "enabled": False},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["enabled"] is False
    assert patched.json()["status"] == "disabled"
    assert (
        client.patch(
            f"/api/v1/sources/{source_id}",
            headers=patch_headers,
            json={"approval_id": disable["approval_id"], "enabled": False},
        ).status_code
        == 200
    )
    assert (
        _scalar(
            engine,
            "SELECT count(*) FROM audit_event WHERE tenant_id = :t "
            "AND action = 'source.registry.change.applied' AND object_id = :id",
            t=TENANT,
            id=disable["change_id"],
        )
        == 1
    )

    # Enable through PUT KB source enablement using an approved enable change.
    enable_body = _change_body("enable", {"enabled": True, "kb_id": KB}, source_id=source_id)
    enable_created = client.post(
        "/api/v1/source-registry-changes",
        headers={**headers, "Idempotency-Key": "s6-change-enable-1"},
        json=enable_body,
    )
    assert enable_created.status_code == 201, enable_created.text
    enable_change = enable_created.json()
    _approve_registry_change(engine, enable_change)
    enabled = client.put(
        f"/api/v1/knowledge-bases/{KB}/sources/{source_id}",
        headers={**headers, "Idempotency-Key": "s6-put-enable-1"},
        json={"approval_id": enable_change["approval_id"], "enabled": True},
    )
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["source"]["enabled"] is True
    assert any(
        item["kb_id"] == KB and item["enabled"] is True
        for item in enabled.json()["source"]["enablements"]
    )

    # Version boundary and licence update through PATCH with approved changes.
    version_created = client.post(
        "/api/v1/source-registry-changes",
        headers={**headers, "Idempotency-Key": "s6-change-version-1"},
        json=_change_body(
            "version_boundary_update",
            {"version_label": "lifecycle-v2"},
            source_id=source_id,
        ),
    )
    assert version_created.status_code == 201, version_created.text
    version_change = version_created.json()
    _approve_registry_change(engine, version_change)
    version_patch = client.patch(
        f"/api/v1/sources/{source_id}",
        headers={**headers, "Idempotency-Key": "s6-patch-version-1"},
        json={
            "approval_id": version_change["approval_id"],
            "version_label": "lifecycle-v2",
        },
    )
    assert version_patch.status_code == 200, version_patch.text
    assert any(item["version_label"] == "lifecycle-v2" for item in version_patch.json()["versions"])
    licence_created = client.post(
        "/api/v1/source-registry-changes",
        headers={**headers, "Idempotency-Key": "s6-change-licence-1"},
        json=_change_body(
            "licence_update",
            {
                "licence_spdx": "LicenseRef-Synthetic-Fixture-v2",
                "licence_reference": "synthetic fixture updated reference",
            },
            source_id=source_id,
        ),
    )
    assert licence_created.status_code == 201, licence_created.text
    licence_change = licence_created.json()
    _approve_registry_change(engine, licence_change)
    licence_patch = client.patch(
        f"/api/v1/sources/{source_id}",
        headers={**headers, "Idempotency-Key": "s6-patch-licence-1"},
        json={
            "approval_id": licence_change["approval_id"],
            "licence_spdx": "LicenseRef-Synthetic-Fixture-v2",
            "licence_reference": "synthetic fixture updated reference",
        },
    )
    assert licence_patch.status_code == 200, licence_patch.text
    assert licence_patch.json()["licence_spdx"] == "LicenseRef-Synthetic-Fixture-v2"
    with engine.begin() as connection:
        verified = verify_audit_chain(connection, TENANT)
    assert verified["result"] == "pass"


def _ensure_step7_caps(engine) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO capability (capability_code, category) VALUES
                    ('upload_document', 'governance'),
                    ('manage_quarantine', 'governance'),
                    ('review_claims', 'governance'),
                    ('view_raw_content', 'access'),
                    ('view_audit', 'access'),
                    ('approve.quarantine_release', 'approval'),
                    ('approve.raw_content_access', 'approval')
                ON CONFLICT (capability_code) DO NOTHING
                """
            )
        )
        for capability in (
            "upload_document",
            "manage_quarantine",
            "review_claims",
            "view_raw_content",
            "view_audit",
        ):
            connection.execute(
                text(
                    "INSERT INTO actor_capability "
                    "(actor_id, capability_code, scope_type, scope_id) "
                    "VALUES (:a, :c, 'tenant', :t) ON CONFLICT DO NOTHING"
                ),
                {"a": ACTOR, "c": capability, "t": TENANT},
            )
        for capability in ("approve.quarantine_release", "approve.raw_content_access"):
            connection.execute(
                text(
                    "INSERT INTO actor_capability "
                    "(actor_id, capability_code, scope_type, scope_id) "
                    "VALUES (:a, :c, 'tenant', :t) ON CONFLICT DO NOTHING"
                ),
                {"a": ACTOR_APPROVER, "c": capability, "t": TENANT},
            )


def _approve_direct(
    engine, approval_id: str, action: str, target_type: str, target_id: str
) -> None:
    with engine.begin() as connection:
        proof = REAUTH.issue(
            connection,
            tenant_id=TENANT,
            actor_id=ACTOR_APPROVER,
            session_id="s7-approver-session",
            purpose=approval_purpose(approval_id, action, target_type, target_id),
            ttl_seconds=120,
        )
        record_decision(
            connection,
            approval_id=approval_id,
            approver_id=ACTOR_APPROVER,
            decision="approve",
            rationale="step 7 deferred obligation reviewed",
            reauth_service=REAUTH,
            reauth_proof=proof,
            session_id="s7-approver-session",
        )


def test_step7_document_version_replacement_and_quarantine_release(
    engine,
    ingestion,
    answering,
    issuer,
    validator,
    tmp_path,
) -> None:
    _ensure_step7_caps(engine)
    client = _make_client(
        engine,
        issuer,
        validator,
        tmp_path,
        ingestion_service=ingestion,
        answering_service=answering,
    )
    token = issuer.issue_access_token(
        actor_id=ACTOR, tenant_id=TENANT, session_id="s7-session", ttl_seconds=300
    )
    headers = {"Authorization": f"Bearer {token}"}
    doc = _row(
        engine,
        "SELECT doc_id, current_version_id FROM document WHERE title = 'Uploaded Backup Policy'",
    )
    assert doc is not None
    old_version_id = str(doc["current_version_id"])
    version_response = client.post(
        f"/api/v1/documents/{doc['doc_id']}/versions",
        headers={**headers, "Idempotency-Key": "s7-version-1"},
        data={"title": "Uploaded Backup Policy", "doc_type": "text"},
        files={
            "files": (
                "backup-policy-v2.txt",
                b"Backup Policy: The retention period for backups is 45 days. "
                b"Backups are encrypted at rest using AES-256.",
                "text/plain",
            )
        },
    )
    assert version_response.status_code == 202, version_response.text
    job = version_response.json()
    assert job["kb_id"] == KB
    replay = client.post(
        f"/api/v1/documents/{doc['doc_id']}/versions",
        headers={**headers, "Idempotency-Key": "s7-version-1"},
        data={"title": "Uploaded Backup Policy", "doc_type": "text"},
        files={
            "files": (
                "backup-policy-v2.txt",
                b"Backup Policy: The retention period for backups is 45 days. "
                b"Backups are encrypted at rest using AES-256.",
                "text/plain",
            )
        },
    )
    assert replay.status_code == 202
    assert replay.json()["job_id"] == job["job_id"]
    item_id = str(job["items"][0]["item_id"])
    processed = ingestion.process_item(item_id, TENANT, actor_id=ACTOR)
    assert processed["state"] == "indexed", processed
    versions = _all(
        engine,
        "SELECT doc_version_id, version_no FROM document_version "
        "WHERE doc_id = :doc ORDER BY version_no",
        doc=doc["doc_id"],
    )
    assert [int(v["version_no"]) for v in versions] == [1, 2]
    assert any(str(v["doc_version_id"]) == old_version_id for v in versions)
    current = _scalar(
        engine,
        "SELECT version_no FROM document_version dv JOIN document d "
        "ON d.current_version_id = dv.doc_version_id WHERE d.doc_id = :doc",
        doc=doc["doc_id"],
    )
    assert int(current) == 2

    with scoped_connection(engine, TENANT, "rag_app") as connection:
        quarantine_job = ingestion.create_upload_job(
            connection,
            tenant_id=TENANT,
            kb_id=KB,
            actor_id=ACTOR,
            upload=UploadRequest(
                title="Empty Step 7 Document",
                doc_type="text",
                metadata={},
                version_label=None,
                files=(UploadFileInput("empty.txt", "text/plain", b""),),
            ),
        )
    q_item = str(quarantine_job["items"][0]["item_id"])
    q_result = ingestion.process_item(q_item, TENANT, actor_id=ACTOR)
    assert q_result["state"] == "quarantined"
    quarantine = _row(
        engine,
        "SELECT quarantine_id, state FROM quarantine_record WHERE item_id = :item",
        item=q_item,
    )
    assert quarantine is not None and quarantine["state"] == "open"
    quarantine_id = str(quarantine["quarantine_id"])
    bundle_id = "bundle_s7_quarantine"
    with engine.begin() as connection:
        connection.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": TENANT})
        connection.execute(text("SET LOCAL ROLE rag_approval_writer"))
        connection.execute(
            text(
                "INSERT INTO evidence_bundle (bundle_id, tenant_id, created_by, "
                "manifest_digest, redaction_policy_version, completeness_state) "
                "VALUES (:b, :t, :a, 'manifest-s7', 'redact-v1', 'pending')"
            ),
            {"b": bundle_id, "t": TENANT, "a": ACTOR},
        )
        connection.execute(
            text(
                "INSERT INTO evidence_item (item_id, bundle_id, item_type, ref_type, ref_id) "
                "VALUES ('ei_s7_quarantine', :b, 'audit_event', 'quarantine_record', :q)"
            ),
            {"b": bundle_id, "q": quarantine_id},
        )
        validate_evidence_bundle(connection, bundle_id=bundle_id, validated_by=ACTOR)
    request_approval = client.post(
        "/api/v1/approvals",
        headers=headers,
        json={
            "action_type": "quarantine_release",
            "target_type": "quarantine_record",
            "target_id": quarantine_id,
            "approval_policy_version": "s7-test-policy-v1",
            "required_approvals": 1,
            "required_roles": [],
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            "evidence_bundle_id": bundle_id,
            "reason": "quarantined empty file release reviewed",
        },
    )
    assert request_approval.status_code == 201, request_approval.text
    approval_id = request_approval.json()["approval_id"]
    assert request_approval.json()["state"] == "pending"
    _approve_direct(engine, approval_id, "quarantine_release", "quarantine_record", quarantine_id)
    missing = client.post(
        f"/api/v1/quarantine/{quarantine_id}/release",
        headers=headers,
        json={"approval_id": "apr_missing"},
    )
    assert missing.status_code == 409
    assert missing.json()["error"]["code"] in ("approval_not_found", "approval_invalid")
    released = client.post(
        f"/api/v1/quarantine/{quarantine_id}/release",
        headers={**headers, "Idempotency-Key": "s7-release-1"},
        json={"approval_id": approval_id},
    )
    assert released.status_code == 200, released.text
    assert released.json()["state"] == "released"
    repeated = client.post(
        f"/api/v1/quarantine/{quarantine_id}/release",
        headers=headers,
        json={"approval_id": approval_id},
    )
    assert repeated.status_code == 409
    assert repeated.json()["error"]["code"] == "quarantine_not_open"
    audit = _all(
        engine,
        "SELECT action, outcome FROM audit_event "
        "WHERE object_id = :q AND action = 'quarantine.release'",
        q=quarantine_id,
    )
    assert any(row["outcome"] == "released" for row in audit)
    assert any(row["outcome"] == "denied" for row in audit)


def test_step7_quality_raw_grant_approvals_and_audit_views(
    engine,
    ingestion,
    answering,
    issuer,
    validator,
    tmp_path,
) -> None:
    _ensure_step7_caps(engine)
    settings = Settings(
        database_url=engine.url.render_as_string(hide_password=False),
        oidc_issuer=issuer.issuer,
        oidc_audience=issuer.audience,
        object_store_path=tmp_path / "s7_api_objects",
        max_request_body_bytes=200_000,
        reauth_hmac_secret="s7-reauth-hmac-secret-0123456789",
        reauth_policy_ttl_seconds=300,
        raw_content_encryption_key=RAW_KEY.decode("utf-8"),
    )
    app = create_app(
        settings,
        engine=engine,
        jwt_validator=validator,
        ingestion_service=ingestion,
        answering_service=answering,
    )
    client = TestClient(app, raise_server_exceptions=False)
    token = issuer.issue_access_token(
        actor_id=ACTOR, tenant_id=TENANT, session_id="s7-session", ttl_seconds=300
    )
    approver_token = issuer.issue_access_token(
        actor_id=ACTOR_APPROVER,
        tenant_id=TENANT,
        session_id="s7-approver-session",
        ttl_seconds=300,
    )
    headers = {"Authorization": f"Bearer {token}"}
    approver_headers = {"Authorization": f"Bearer {approver_token}"}
    asked = client.post(
        "/api/v1/questions",
        headers=headers,
        json={"question": "What is the retention period for backups?", "kb_scope": [KB]},
    )
    assert asked.status_code == 200, asked.text
    answer_id = asked.json()["answer_id"]
    flag = client.post(
        f"/api/v1/answers/{answer_id}/flags",
        headers=headers,
        json={"reason": "Needs human quality review"},
    )
    assert flag.status_code == 201, flag.text
    flag_id = flag.json()["flag_id"]
    samples = client.get("/api/v1/quality-review/samples", headers=headers)
    assert samples.status_code == 200
    assert any(item["sample_id"] == flag_id for item in samples.json()["items"])
    verdict = client.post(
        f"/api/v1/quality-review/samples/{flag_id}/verdict",
        headers=headers,
        json={"verdict": "supported", "note": "reviewed"},
    )
    assert verdict.status_code == 200, verdict.text
    claims = client.get(f"/api/v1/answers/{answer_id}/claims", headers=headers)
    assert claims.status_code == 200
    claim_id = claims.json()["claims"][0]["claim_id"]
    review = client.post(
        f"/api/v1/claims/{claim_id}/reviews",
        headers=headers,
        json={"verdict": "supported", "note": "claim checked"},
    )
    assert review.status_code == 201, review.text
    assert review.json()["verdict"] == "supported"

    grant_body = {
        "scope_type": "knowledge_base",
        "scope_id": KB,
        "purpose": "quality review of answer raw content",
        "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        "approval_policy_version": "s7-test-policy-v1",
        "required_approvals": 1,
        "required_roles": [],
    }
    grant = client.post(
        "/api/v1/raw-content-grants",
        headers={**headers, "Idempotency-Key": "s7-raw-grant-1"},
        json=grant_body,
    )
    assert grant.status_code == 201, grant.text
    grant_data = grant.json()
    assert grant_data["state"] == "requested"
    grant_id = grant_data["grant_id"]
    approval_id = grant_data["approval_id"]
    listed = client.get("/api/v1/approvals", headers=headers)
    assert listed.status_code == 200
    assert any(item["approval_id"] == approval_id for item in listed.json()["items"])
    detail = client.get(f"/api/v1/approvals/{approval_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["action_type"] == "raw_content_access"
    assert detail.json()["quorum_met"] is False
    hidden = client.get("/api/v1/approvals", headers=approver_headers)
    assert hidden.status_code == 200
    assert any(item["approval_id"] == approval_id for item in hidden.json()["items"])
    purpose = approval_purpose(approval_id, "raw_content_access", "raw_content_grant", grant_id)
    assertion = issuer.issue_step_up_assertion(
        actor_id=ACTOR_APPROVER,
        tenant_id=TENANT,
        session_id="s7-approver-session",
        purpose=purpose,
        ttl_seconds=120,
    )
    reauth = client.post(
        "/api/v1/session/reauthenticate",
        headers=approver_headers,
        json={"approval_id": approval_id, "step_up_assertion": assertion},
    )
    assert reauth.status_code == 200, reauth.text
    decision = client.post(
        f"/api/v1/approvals/{approval_id}/decisions",
        headers=approver_headers,
        json={
            "decision": "approve",
            "rationale": "time-boxed raw-content grant reviewed",
            "step_up_id": reauth.json()["step_up_id"],
        },
    )
    assert decision.status_code == 200, decision.text
    assert decision.json()["state"] == "approved"
    active = client.get(f"/api/v1/raw-content-grants/{grant_id}", headers=headers)
    assert active.status_code == 200
    assert active.json()["state"] == "active"
    raw = client.get(f"/api/v1/answers/{answer_id}/raw", headers=headers)
    assert raw.status_code == 200, raw.text
    assert raw.json()["grant_id"] == grant_id
    assert raw.json()["raw_prompt"]
    revoked = client.post(f"/api/v1/raw-content-grants/{grant_id}/revoke", headers=headers)
    assert revoked.status_code == 200
    assert revoked.json()["state"] == "revoked"
    denied = client.get(f"/api/v1/answers/{answer_id}/raw", headers=headers)
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "raw_content_grant_required"
    events = client.get("/api/v1/audit/events", headers=headers)
    assert events.status_code == 200
    assert any(item["action"] == "raw_content.access" for item in events.json()["items"])
    verifications = client.get("/api/v1/audit/verifications", headers=headers)
    assert verifications.status_code == 200
    assert verifications.json()["current"]["result"] == "pass"
    anchors = client.get("/api/v1/audit/anchors", headers=headers)
    assert anchors.status_code == 200
    assert "items" in anchors.json()


def test_step2_operations_read_models_withdraw_artifacts_and_audit_export(
    engine,
    ingestion,
    answering,
    issuer,
    validator,
    tmp_path,
) -> None:
    _ensure_step7_caps(engine)
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO capability (capability_code, category) VALUES
                    ('view_operations', 'governance'),
                    ('query_telemetry', 'governance'),
                    ('export.evidence', 'governance')
                ON CONFLICT (capability_code) DO NOTHING
                """
            )
        )
        for capability in ("view_operations", "query_telemetry", "export.evidence"):
            connection.execute(
                text(
                    "INSERT INTO actor_capability "
                    "(actor_id, capability_code, scope_type, scope_id) "
                    "VALUES (:a, :c, 'tenant', :t) ON CONFLICT DO NOTHING"
                ),
                {"a": ACTOR, "c": capability, "t": TENANT},
            )
        connection.execute(
            text(
                "INSERT INTO artifact (artifact_id, tenant_id, artifact_type, name, "
                "version_label, digest, created_by, attributes) VALUES "
                "('art_s2_left', :t, 'prompt', 'qa-prompt', 'v1', 'digest-left', :a, "
                "CAST(:left_attrs AS jsonb)), "
                "('art_s2_right', :t, 'prompt', 'qa-prompt', 'v2', 'digest-right', :a, "
                "CAST(:right_attrs AS jsonb))"
            ),
            {
                "t": TENANT,
                "a": ACTOR,
                "left_attrs": json.dumps({"temperature": 0.1, "max_tokens": 500}),
                "right_attrs": json.dumps({"temperature": 0.2, "max_tokens": 500}),
            },
        )
    client = _make_client(
        engine,
        issuer,
        validator,
        tmp_path,
        ingestion_service=ingestion,
        answering_service=answering,
    )
    token = issuer.issue_access_token(
        actor_id=ACTOR, tenant_id=TENANT, session_id="s2-session", ttl_seconds=300
    )
    other_token = issuer.issue_access_token(
        actor_id=ACTOR_B, tenant_id=TENANT_B, session_id="s2-session-b", ttl_seconds=300
    )
    headers = {"Authorization": f"Bearer {token}"}
    other_headers = {"Authorization": f"Bearer {other_token}"}
    assert client.get("/health").status_code == 200
    health = client.get("/api/v1/health/details", headers=headers)
    assert health.status_code == 200, health.text
    body = health.json()
    assert body["status"] in ("healthy", "degraded", "unhealthy")
    assert "database" in body["dependencies"]
    assert body["telemetry"]["config"]["service_name"] == "rag-platform-api"
    denied = client.get("/api/v1/health/details", headers=other_headers)
    assert denied.status_code == 403
    overview = client.get("/api/v1/operations/overview", headers=headers)
    assert overview.status_code == 200, overview.text
    overview_body = overview.json()
    assert overview_body["partial"] is True
    assert overview_body["slo"]["status"] == "not_configured"
    assert overview_body["sections"]["alerts"]["status"] == "not_implemented"
    assert overview_body["sections"]["incidents"]["status"] == "not_implemented"
    assert overview_body["sections"]["releases"]["status"] == "not_implemented"
    assert overview_body["counts"]["knowledge_bases"] >= 1
    assert (
        client.get("/api/v1/operations/overview?environment=invalid", headers=headers).status_code
        == 422
    )
    metrics = client.get("/api/v1/metrics/query?name=rag.http.server.requests", headers=headers)
    assert metrics.status_code == 200, metrics.text
    assert metrics.json()["data_state"] == "available"
    assert metrics.json()["items"]
    missing_metric = client.get("/api/v1/metrics/query?name=does.not.exist", headers=headers)
    assert missing_metric.status_code == 200
    assert missing_metric.json()["data_state"] == "no_data"
    gaps = client.get("/api/v1/telemetry/gaps", headers=headers)
    assert gaps.status_code == 200
    gap_items = {item["signal"]: item for item in gaps.json()["items"]}
    assert "traces" in gap_items and "metrics.http" in gap_items
    assert gap_items["metrics.http"]["state"] == "healthy"
    assert client.get("/api/v1/telemetry/gaps", headers=other_headers).status_code == 403
    slo = client.get("/api/v1/slo/status", headers=headers)
    assert slo.status_code == 200
    assert slo.json()["status"] == "not_configured"
    assert slo.json()["configured"] is False
    artifacts = client.get("/api/v1/artifacts", headers=headers)
    assert artifacts.status_code == 200
    assert {item["artifact_id"] for item in artifacts.json()["items"]} >= {
        "art_s2_left",
        "art_s2_right",
    }
    artifact = client.get("/api/v1/artifacts/art_s2_left", headers=headers)
    assert artifact.status_code == 200 and artifact.json()["version_label"] == "v1"
    diff = client.get("/api/v1/artifact-diffs?left=art_s2_left&right=art_s2_right", headers=headers)
    assert diff.status_code == 200, diff.text
    assert diff.json()["changed_attribute_keys"] == ["temperature"]
    assert diff.json()["metadata_changed"]["digest"]["left"] == "digest-left"
    assert (
        client.get(
            "/api/v1/artifact-diffs?left=art_s2_left&right=missing", headers=headers
        ).status_code
        == 404
    )

    grant = client.post(
        "/api/v1/raw-content-grants",
        headers=headers,
        json={
            "scope_type": "knowledge_base",
            "scope_id": KB,
            "purpose": "withdrawal lifecycle test",
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            "approval_policy_version": "s2-test-policy-v1",
            "required_approvals": 1,
            "required_roles": [],
        },
    )
    assert grant.status_code == 201, grant.text
    approval_id = grant.json()["approval_id"]
    withdrawn_other = client.post(
        f"/api/v1/approvals/{approval_id}/withdraw",
        headers=other_headers,
        json={"reason": "not owner"},
    )
    assert withdrawn_other.status_code == 404
    withdrawn = client.post(
        f"/api/v1/approvals/{approval_id}/withdraw",
        headers=headers,
        json={"reason": "no longer needed"},
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["state"] == "withdrawn"
    assert (
        _scalar(
            engine,
            "SELECT state FROM approval_request WHERE approval_id = :id",
            id=approval_id,
        )
        == "withdrawn"
    )
    assert (
        client.post(
            f"/api/v1/approvals/{approval_id}/withdraw",
            headers=headers,
            json={"reason": "again"},
        ).status_code
        == 200
    )
    exported = client.get("/api/v1/audit/export?action=approval.withdrawn", headers=headers)
    assert exported.status_code == 200, exported.text
    export_body = exported.json()
    assert export_body["redacted"] is True
    assert export_body["raw_content_included"] is False
    assert export_body["chain"]["result"] == "pass"
    assert any(item["action"] == "approval.withdrawn" for item in export_body["items"])
    export_event = _row(
        engine,
        "SELECT action, outcome FROM audit_event WHERE event_id = :id",
        id=export_body["export_event_id"],
    )
    assert export_event is not None
    assert export_event["action"] == "audit.export"
    other_export = client.get("/api/v1/audit/export", headers=other_headers)
    assert other_export.status_code == 403


def test_step3_detection_alerts_suppressions_dispositions_and_notifications(
    engine,
    ingestion,
    answering,
    issuer,
    validator,
    tmp_path,
) -> None:
    from backend.services.alerts import (
        AlertService,
        LocalTestSink,
        NotificationDispatcher,
    )

    _ensure_step7_caps(engine)
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO capability (capability_code, category) VALUES
                    ('manage_alerts', 'governance'),
                    ('manage_baselines', 'governance'),
                    ('approve.alert_suppression', 'approval'),
                    ('approve.config_change', 'approval')
                ON CONFLICT (capability_code) DO NOTHING
                """
            )
        )
        for capability in ("manage_alerts", "manage_baselines", "approve.alert_suppression"):
            connection.execute(
                text(
                    "INSERT INTO actor_capability "
                    "(actor_id, capability_code, scope_type, scope_id) "
                    "VALUES (:a, :c, 'tenant', :t) ON CONFLICT DO NOTHING"
                ),
                {"a": ACTOR, "c": capability, "t": TENANT},
            )
        for capability in ("approve.alert_suppression", "approve.config_change"):
            connection.execute(
                text(
                    "INSERT INTO actor_capability "
                    "(actor_id, capability_code, scope_type, scope_id) "
                    "VALUES (:a, :c, 'tenant', :t) ON CONFLICT DO NOTHING"
                ),
                {"a": ACTOR_APPROVER, "c": capability, "t": TENANT},
            )
    client = _make_client(
        engine,
        issuer,
        validator,
        tmp_path,
        ingestion_service=ingestion,
        answering_service=answering,
    )
    token = issuer.issue_access_token(
        actor_id=ACTOR, tenant_id=TENANT, session_id="s3-session", ttl_seconds=300
    )
    headers = {"Authorization": f"Bearer {token}"}
    baseline = client.post(
        "/api/v1/baselines",
        headers=headers,
        json={
            "service": "rag-api",
            "environment": "development",
            "version_scope": {"model": "fixture-model-v1"},
            "workload_ref": "fixture-load-v1",
            "metrics": {"rag.http.server.requests": 1.0},
        },
    )
    assert baseline.status_code == 201, baseline.text
    assert baseline.json()["status"] == "approved"
    listed_baselines = client.get("/api/v1/baselines", headers=headers)
    assert listed_baselines.status_code == 200
    assert any(
        item["baseline_id"] == baseline.json()["baseline_id"]
        for item in listed_baselines.json()["items"]
    )
    rule_body = {
        "signal": "rag.http.server.requests",
        "rule_type": "threshold",
        "threshold_policy": {
            "operator": ">=",
            "threshold": 5,
            "service": "rag-api",
            "runbook_link": "https://runbooks.example.test/rag-alerts",
            "version_ids": {"model_version": "fixture-model-v1"},
        },
        "window_seconds": 300,
        "severity": "high",
        "approval_policy_version": "s3-test-policy-v1",
        "required_approvals": 1,
        "required_roles": [],
        "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        "environment": "development",
    }
    created = client.post("/api/v1/alert-rules", headers=headers, json=rule_body)
    assert created.status_code == 201, created.text
    rule_change = created.json()
    assert rule_change["state"] == "pending_approval"
    _approve_direct(
        engine,
        rule_change["approval_id"],
        "config_change",
        "config_change",
        rule_change["change_id"],
    )
    applied = client.post(
        f"/api/v1/config-changes/{rule_change['change_id']}/apply", headers=headers
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["enabled"] is True
    rule_id = rule_change["rule_id"]
    rules = client.get("/api/v1/alert-rules", headers=headers)
    assert rules.status_code == 200
    assert any(item["rule_id"] == rule_id and item["enabled"] for item in rules.json()["items"])

    sink = LocalTestSink()
    service = AlertService(
        engine,
        metric_provider=lambda signal: 10.0 if signal == "rag.http.server.requests" else None,
        notifier=NotificationDispatcher([sink], max_attempts=2, backoff_seconds=0),
    )
    results = service.evaluate_tenant(TENANT)
    assert any(item["rule_id"] == rule_id and item["status"] == "triggered" for item in results), (
        results
    )
    alert_id = next(
        item["alert_id"]
        for item in results
        if item["rule_id"] == rule_id and item["status"] == "triggered"
    )
    assert sink.messages and sink.messages[0]["alert_id"] == alert_id
    detail = client.get(f"/api/v1/alerts/{alert_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["severity"] == "high"
    assert body["service"] == "rag-api"
    assert body["metric"] == "rag.http.server.requests"
    assert body["observed_value"] == 10.0
    assert body["window_start"] and body["window_end"]
    assert body["runbook_link"] == "https://runbooks.example.test/rag-alerts"
    assert body["version_ids"]["model_version"] == "fixture-model-v1"
    assert body["state"] == "open"
    second = service.evaluate_tenant(TENANT)
    assert any(
        item["rule_id"] == rule_id and item["status"] == "deduplicated" for item in second
    ), second
    ack = client.post(
        f"/api/v1/alerts/{alert_id}/transitions",
        headers=headers,
        json={"to_state": "acknowledged", "note": "triaged"},
    )
    assert ack.status_code == 200, ack.text
    assert (
        client.post(
            f"/api/v1/alerts/{alert_id}/transitions",
            headers=headers,
            json={"to_state": "closed"},
        ).status_code
        == 200
    )
    bad = client.post(
        f"/api/v1/alerts/{alert_id}/transitions",
        headers=headers,
        json={"to_state": "investigating"},
    )
    assert bad.status_code == 409
    disposition = client.post(
        f"/api/v1/alerts/{alert_id}/dispositions",
        headers=headers,
        json={"label": "true_positive", "cause_category": "load", "note": "validated"},
    )
    assert disposition.status_code == 201, disposition.text
    assert (
        client.post(
            f"/api/v1/alerts/{alert_id}/dispositions",
            headers=headers,
            json={"label": "false_positive", "cause_category": "dup"},
        ).status_code
        == 409
    )
    detail = client.get(f"/api/v1/alerts/{alert_id}", headers=headers).json()
    assert detail["state"] == "closed"
    assert [item["to_state"] for item in detail["transitions"]] == ["acknowledged", "closed"]
    assert detail["dispositions"][0]["label"] == "true_positive"

    created2 = client.post("/api/v1/alert-rules", headers=headers, json=rule_body)
    assert created2.status_code == 201, created2.text
    rule2 = created2.json()
    _approve_direct(
        engine,
        rule2["approval_id"],
        "config_change",
        "config_change",
        rule2["change_id"],
    )
    assert (
        client.post(
            f"/api/v1/config-changes/{rule2['change_id']}/apply", headers=headers
        ).status_code
        == 200
    )
    suppression_body = {
        "scope_type": "rule",
        "scope_id": rule2["rule_id"],
        "justification": "test window",
        "starts_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
        "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        "approval_policy_version": "s3-test-policy-v1",
        "required_approvals": 1,
        "required_roles": [],
        "environment": "development",
    }
    suppressed_created = client.post(
        "/api/v1/alert-suppressions", headers=headers, json=suppression_body
    )
    assert suppressed_created.status_code == 201, suppressed_created.text
    suppression = suppressed_created.json()
    _approve_direct(
        engine,
        suppression["approval_id"],
        "alert_suppression",
        "alert_suppression",
        suppression["suppression_id"],
    )
    suppressed_eval = service.evaluate_tenant(TENANT)
    assert any(
        item["rule_id"] == rule2["rule_id"] and item["status"] == "suppressed"
        for item in suppressed_eval
    ), suppressed_eval
    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE alert_suppression SET expires_at = now() - interval '1 minute' "
                "WHERE suppression_id = :id"
            ),
            {"id": suppression["suppression_id"]},
        )
    after_expiry = service.evaluate_tenant(TENANT)
    assert any(
        item["rule_id"] == rule2["rule_id"] and item["status"] == "triggered"
        for item in after_expiry
    ), after_expiry
    assert (
        _scalar(
            engine,
            "SELECT state FROM alert_suppression WHERE suppression_id = :id",
            id=suppression["suppression_id"],
        )
        == "expired"
    )
    extend = client.post(
        f"/api/v1/alert-suppressions/{suppression['suppression_id']}/extend",
        headers=headers,
        json={
            "new_expires_at": (datetime.now(UTC) + timedelta(hours=2)).isoformat(),
            "justification": "fresh extension approval",
            "approval_policy_version": "s3-test-policy-v1",
            "required_approvals": 1,
            "required_roles": [],
        },
    )
    assert extend.status_code == 201, extend.text
    assert extend.json()["extended_from_suppression_id"] == suppression["suppression_id"]
    revoked = client.post(
        f"/api/v1/alert-suppressions/{extend.json()['suppression_id']}/revoke",
        headers=headers,
        json={"reason": "no longer needed"},
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["state"] == "revoked"
    patch = client.patch(
        f"/api/v1/alert-rules/{rule_id}",
        headers=headers,
        json={
            "severity": "critical",
            "approval_policy_version": "s3-test-policy-v1",
            "required_approvals": 1,
            "required_roles": [],
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        },
    )
    assert patch.status_code == 200, patch.text
    _approve_direct(
        engine,
        patch.json()["approval_id"],
        "config_change",
        "config_change",
        patch.json()["change_id"],
    )
    assert (
        client.post(
            f"/api/v1/config-changes/{patch.json()['change_id']}/apply", headers=headers
        ).status_code
        == 200
    )
    assert (
        _scalar(engine, "SELECT severity FROM alert_rule WHERE rule_id = :id", id=rule_id)
        == "critical"
    )
    events = client.get("/api/v1/audit/events?action=alert.notification.sent", headers=headers)
    assert events.status_code == 200
    assert events.json()["items"]


def test_step4_incidents_timeline_corrective_actions_and_evidence_workbench(
    engine,
    ingestion,
    answering,
    issuer,
    validator,
    tmp_path,
) -> None:
    _ensure_step7_caps(engine)
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO capability (capability_code, category) VALUES
                    ('manage_incidents', 'governance'),
                    ('manage_evidence', 'governance'),
                    ('export.evidence', 'governance')
                ON CONFLICT (capability_code) DO NOTHING
                """
            )
        )
        for capability in ("manage_incidents", "manage_evidence", "export.evidence"):
            connection.execute(
                text(
                    "INSERT INTO actor_capability "
                    "(actor_id, capability_code, scope_type, scope_id) "
                    "VALUES (:a, :c, 'tenant', :t) ON CONFLICT DO NOTHING"
                ),
                {"a": ACTOR, "c": capability, "t": TENANT},
            )
    client = _make_client(
        engine,
        issuer,
        validator,
        tmp_path,
        ingestion_service=ingestion,
        answering_service=answering,
    )
    token = issuer.issue_access_token(
        actor_id=ACTOR, tenant_id=TENANT, session_id="s4-session", ttl_seconds=300
    )
    headers = {"Authorization": f"Bearer {token}"}
    bad_origin = client.post(
        "/api/v1/incidents",
        headers=headers,
        json={
            "title": "Alert incident without link",
            "severity": "high",
            "origin": "alert_triggered",
            "alert_ids": [],
        },
    )
    assert bad_origin.status_code == 422
    created = client.post(
        "/api/v1/incidents",
        headers=headers,
        json={
            "title": "Synthetic answering latency regression",
            "severity": "high",
            "origin": "manually_reported",
            "services": [
                {"service": "rag-api", "stage": "answering", "impact_note": "fixture impact"}
            ],
            "version_ids": {"model_version": "fixture-model-v1"},
            "impact_summary": "fixture incident for Step 4 workbench",
        },
    )
    assert created.status_code == 201, created.text
    incident_id = created.json()["incident_id"]
    assert created.json()["reported_by_actor_id"] == ACTOR
    assert created.json()["state"] == "open"
    annotation = client.post(
        f"/api/v1/incidents/{incident_id}/annotations",
        headers=headers,
        json={"note_type": "finding", "body": "Latency rose after fixture deploy"},
    )
    assert annotation.status_code == 201, annotation.text
    action = client.post(
        f"/api/v1/incidents/{incident_id}/corrective-actions",
        headers=headers,
        json={
            "description": "Add latency regression gate",
            "owner_actor_id": ACTOR,
        },
    )
    assert action.status_code == 201, action.text
    action_id = action.json()["action_id"]
    updated_action = client.patch(
        f"/api/v1/incidents/{incident_id}/corrective-actions/{action_id}",
        headers=headers,
        json={"state": "in_progress", "verification_note": "started"},
    )
    assert updated_action.status_code == 200, updated_action.text
    assert updated_action.json()["state"] == "in_progress"
    bundle = client.post(
        f"/api/v1/incidents/{incident_id}/evidence-bundles",
        headers=headers,
        json={"redaction_policy_version": "fixture-redaction-v1"},
    )
    assert bundle.status_code == 201, bundle.text
    bundle_id = bundle.json()["bundle_id"]
    audit_event_id = _scalar(
        engine,
        "SELECT event_id FROM audit_event WHERE tenant_id = :t ORDER BY chain_seq DESC LIMIT 1",
        t=TENANT,
    )
    add_item = client.post(
        f"/api/v1/evidence-bundles/{bundle_id}/items",
        headers=headers,
        json={
            "item_type": "audit_event",
            "ref_type": "audit_event",
            "ref_id": audit_event_id,
            "digest": "fixture-digest",
            "notes": "seeded audit event",
        },
    )
    assert add_item.status_code == 201, add_item.text
    duplicate = client.post(
        f"/api/v1/evidence-bundles/{bundle_id}/items",
        headers=headers,
        json={
            "item_type": "audit_event",
            "ref_type": "audit_event",
            "ref_id": audit_event_id,
        },
    )
    assert duplicate.status_code == 409
    early_export = client.post(
        f"/api/v1/evidence-bundles/{bundle_id}/export",
        headers=headers,
        json={"redaction_policy_version": "fixture-redaction-v1"},
    )
    assert early_export.status_code == 409
    assert early_export.json()["error"]["code"] == "evidence_not_ready"
    validated = client.post(f"/api/v1/evidence-bundles/{bundle_id}/validate", headers=headers)
    assert validated.status_code == 200, validated.text
    assert validated.json()["completeness_state"] == "validated"
    validated_bundle = client.get(f"/api/v1/evidence-bundles/{bundle_id}", headers=headers)
    assert validated_bundle.status_code == 200, validated_bundle.text
    assert validated_bundle.json()["manifest_digest"]
    assert validated_bundle.json()["items"][0]["validated"] is True
    assert validated_bundle.json()["validation"]["result"] == "pass"
    add_after = client.post(
        f"/api/v1/evidence-bundles/{bundle_id}/items",
        headers=headers,
        json={
            "item_type": "audit_event",
            "ref_type": "audit_event",
            "ref_id": audit_event_id,
            "notes": "late",
        },
    )
    assert add_after.status_code == 409
    exported = client.post(
        f"/api/v1/evidence-bundles/{bundle_id}/export",
        headers=headers,
        json={"redaction_policy_version": "fixture-redaction-v1"},
    )
    assert exported.status_code == 201, exported.text
    export_body = exported.json()
    assert export_body["redacted"] is True
    assert export_body["raw_content_included"] is False
    assert export_body["item_count"] == 1
    assert export_body["items"][0]["ref_id"] == audit_event_id
    raw_without_approval = client.post(
        f"/api/v1/evidence-bundles/{bundle_id}/export",
        headers=headers,
        json={"include_raw_content": True},
    )
    assert raw_without_approval.status_code == 409
    assert raw_without_approval.json()["error"]["code"] == "approval_required"
    detail = client.get(f"/api/v1/incidents/{incident_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    detail_body = detail.json()
    event_types = [item["event_type"] for item in detail_body["timeline"]]
    assert event_types[:4] == [
        "incident.opened",
        "annotation.added",
        "corrective_action.created",
        "corrective_action.updated",
    ]
    assert detail_body["annotations"][0]["note_type"] == "finding"
    assert detail_body["corrective_actions"][0]["state"] == "in_progress"
    assert detail_body["evidence_bundles"][0]["completeness_state"] == "validated"
    bundle_detail = client.get(f"/api/v1/evidence-bundles/{bundle_id}", headers=headers)
    assert bundle_detail.status_code == 200, bundle_detail.text
    assert bundle_detail.json()["exports"][0]["export_id"] == export_body["export_id"]
    export_row = _row(
        engine,
        "SELECT raw_content_included, manifest_digest FROM evidence_export WHERE export_id = :id",
        id=export_body["export_id"],
    )
    assert export_row is not None and export_row["raw_content_included"] is False
    events = client.get("/api/v1/audit/events?action=evidence.exported", headers=headers)
    assert events.status_code == 200
    assert events.json()["items"]


def test_step5_release_candidate_promotion_verification_waiver_and_rollback_guards(
    engine,
    ingestion,
    answering,
    issuer,
    validator,
    tmp_path,
) -> None:
    _ensure_step7_caps(engine)
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO capability (capability_code, category) VALUES
                    ('manage_releases', 'governance'),
                    ('execute_release', 'governance'),
                    ('verify_deployment', 'governance'),
                    ('request_verification_waiver', 'approval'),
                    ('approve.verification_waiver', 'approval'),
                    ('execute_rollback', 'governance'),
                    ('manage_retention_policy', 'governance'),
                    ('manage_document', 'governance')
                    ON CONFLICT (capability_code) DO NOTHING
                """
            )
        )
        for capability in (
            "manage_releases",
            "execute_release",
            "verify_deployment",
            "request_verification_waiver",
            "execute_rollback",
            "manage_retention_policy",
            "manage_document",
        ):
            connection.execute(
                text(
                    "INSERT INTO actor_capability "
                    "(actor_id, capability_code, scope_type, scope_id) "
                    "VALUES (:a, :c, 'tenant', :t) ON CONFLICT DO NOTHING"
                ),
                {"a": ACTOR, "c": capability, "t": TENANT},
            )
        connection.execute(
            text(
                "INSERT INTO actor_capability "
                "(actor_id, capability_code, scope_type, scope_id) "
                "VALUES (:a, 'approve.verification_waiver', 'tenant', :t) "
                "ON CONFLICT DO NOTHING"
            ),
            {"a": ACTOR_APPROVER, "t": TENANT},
        )
        roles = ["code_image", "model", "prompt", "embedding_model", "index"]
        for role in roles:
            connection.execute(
                text(
                    "INSERT INTO artifact (artifact_id, tenant_id, artifact_type, name, "
                    "version_label, digest, created_by) VALUES "
                    "(:id, :t, :role, :role, 'v1', :digest, :a)"
                ),
                {
                    "id": f"art_s5_{role}",
                    "t": TENANT,
                    "role": role,
                    "digest": f"digest-{role}",
                    "a": ACTOR,
                },
            )
    client = _make_client(
        engine,
        issuer,
        validator,
        tmp_path,
        ingestion_service=ingestion,
        answering_service=answering,
    )
    token = issuer.issue_access_token(
        actor_id=ACTOR, tenant_id=TENANT, session_id="s5-session", ttl_seconds=300
    )
    headers = {"Authorization": f"Bearer {token}"}
    candidate = client.post(
        "/api/v1/release-candidates",
        headers=headers,
        json={
            "name": "fixture release bundle",
            "artifacts": [
                {"artifact_id": f"art_s5_{role}", "role": role}
                for role in ["code_image", "model", "prompt", "embedding_model", "index"]
            ],
        },
    )
    assert candidate.status_code == 201, candidate.text
    candidate_id = candidate.json()["release_candidate_id"]
    release1 = client.post(
        "/api/v1/releases",
        headers=headers,
        json={
            "candidate_id": candidate_id,
            "environment": "development",
            "stage": "local",
        },
    )
    assert release1.status_code == 201, release1.text
    release1_id = release1.json()["release_id"]
    assert release1.json()["status"] == "deployed"
    failed_verify = client.post(
        f"/api/v1/releases/{release1_id}/verify",
        headers=headers,
        json={"checks": [{"name": "health", "passed": False}, {"name": "smoke", "passed": True}]},
    )
    assert failed_verify.status_code == 200, failed_verify.text
    assert failed_verify.json()["status"] == "failed"
    blocked = client.post(
        "/api/v1/releases",
        headers=headers,
        json={"candidate_id": candidate_id, "environment": "development"},
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "waiver_required"
    waiver = client.post(
        "/api/v1/verification-waivers",
        headers=headers,
        json={
            "release_id": release1_id,
            "failed_check_ref": "health",
            "check_type": "tests",
            "rationale": "time-boxed fixture waiver",
            "granted_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            "approval_policy_version": "s5-test-policy-v1",
            "required_approvals": 1,
            "required_roles": [],
            "environment": "development",
        },
    )
    assert waiver.status_code == 201, waiver.text
    waiver_id = waiver.json()["waiver_id"]
    _approve_direct(
        engine,
        waiver.json()["approval_id"],
        "verification_waiver",
        "verification_waiver",
        waiver_id,
    )
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE verification_waiver SET state = 'active' WHERE waiver_id = :id"),
            {"id": waiver_id},
        )
    release2 = client.post(
        "/api/v1/releases",
        headers=headers,
        json={
            "candidate_id": candidate_id,
            "environment": "development",
            "verification_waiver_id": waiver_id,
        },
    )
    assert release2.status_code == 201, release2.text
    release2_id = release2.json()["release_id"]
    passed = client.post(
        f"/api/v1/releases/{release2_id}/verify",
        headers=headers,
        json={
            "checks": [
                {"name": "health", "passed": True},
                {"name": "smoke", "passed": True},
                {"name": "quality_smoke", "passed": True},
            ],
            "include_read_only_probes": True,
        },
    )
    assert passed.status_code == 200, passed.text
    assert passed.json()["status"] == "verified"
    assert passed.json()["is_known_good"] is True
    detail = client.get(f"/api/v1/releases/{release2_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert len(detail.json()["pinned_artifacts"]) == 5
    assert [event["event_type"] for event in detail.json()["deployment_events"]] == [
        "deployed",
        "verification_check",
    ]
    production_without_approval = client.post(
        "/api/v1/releases",
        headers=headers,
        json={"candidate_id": candidate_id, "environment": "production"},
    )
    assert production_without_approval.status_code == 409
    assert production_without_approval.json()["error"]["code"] == "approval_required"
    production_request = client.post(
        "/api/v1/releases",
        headers=headers,
        json={
            "candidate_id": candidate_id,
            "environment": "production",
            "approval_policy_version": "s5-test-policy-v1",
            "required_approvals": 2,
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        },
    )
    assert production_request.status_code == 201, production_request.text
    assert production_request.json()["status"] == "pending"
    assert production_request.json()["approval_id"]
    rollback_request = client.post(
        "/api/v1/rollbacks",
        headers=headers,
        json={
            "release_id": release1_id,
            "target_release_id": release2_id,
            "approval_policy_version": "s5-test-policy-v1",
            "required_approvals": 2,
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        },
    )
    assert rollback_request.status_code == 202, rollback_request.text
    assert rollback_request.json()["state"] == "pending"
    assert rollback_request.json()["approval_id"]
    retention_request = client.put(
        "/api/v1/retention-policies/ret_s5_test",
        headers=headers,
        json={
            "data_class": "audit_event",
            "duration_value": 30,
            "duration_unit": "day",
            "source": "configurable",
            "notes": "test fixture only",
            "approval_policy_version": "s5-test-policy-v1",
            "required_approvals": 2,
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        },
    )
    assert retention_request.status_code == 202, retention_request.text
    assert retention_request.json()["state"] == "pending_approval"
    deletion_missing = client.post(
        "/api/v1/documents/doc_missing_s5/deletion-requests",
        headers=headers,
        json={
            "approval_policy_version": "s5-test-policy-v1",
            "required_approvals": 2,
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        },
    )
    assert deletion_missing.status_code == 404, deletion_missing.text
    rollback_no_approval = client.post(
        "/api/v1/rollbacks",
        headers=headers,
        json={
            "release_id": release2_id,
            "target_release_id": release1_id,
            "approval_id": "apr_missing",
        },
    )
    assert rollback_no_approval.status_code == 409
    rollback_not_known_good = client.post(
        "/api/v1/rollbacks",
        headers=headers,
        json={
            "release_id": release2_id,
            "target_release_id": release1_id,
            "approval_id": "apr_missing",
        },
    )
    assert rollback_not_known_good.status_code == 409
