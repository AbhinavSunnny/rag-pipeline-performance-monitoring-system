"""Integration tests for ITER-003 Step 4 local ingestion pipeline and APIs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from testcontainers.community.postgres import PostgresContainer

from backend.api.app import create_app
from backend.api.auth import DevOidcIssuer, JwtValidator
from backend.api.context import scoped_connection
from backend.services.ingestion import (
    IngestionService,
    PipelineConfig,
    QuotaLimits,
    UploadFileInput,
    UploadRequest,
)
from backend.services.object_store import LocalFilesystemObjectStore
from rag.config import Settings

ROOT = Path(__file__).resolve().parents[2]
ISSUER = "http://127.0.0.1:8765/dev-issuer"
AUDIENCE = "rag-platform-api"
pytestmark = pytest.mark.integration

TENANT = "tenant_s4"
TENANT_B = "tenant_s4_b"
KB = "kb_s4"
KB_B = "kb_s4_b"
ACTOR = "actor_s4"
ACTOR_B = "actor_s4_other"
ACTOR_NOCAP = "actor_s4_nocap"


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
    return LocalFilesystemObjectStore(tmp_path_factory.mktemp("step4_objects"))


@pytest.fixture(scope="module")
def service(engine, store) -> IngestionService:
    return IngestionService(
        engine,
        store,
        config=PipelineConfig(
            chunk_size_chars=140,
            chunk_overlap_chars=20,
            embedding_dimensions=16,
            embedding_model_name="deterministic-test-embedding-model",
            embedding_model_version="test-v1",
        ),
        quotas=QuotaLimits(
            max_file_bytes=100_000,
            max_documents=100,
            max_total_bytes=5_000_000,
        ),
        max_attempts=2,
    )


@pytest.fixture(scope="module")
def issuer() -> DevOidcIssuer:
    return DevOidcIssuer(issuer=ISSUER, audience=AUDIENCE)


@pytest.fixture(scope="module")
def validator(issuer: DevOidcIssuer) -> JwtValidator:
    return JwtValidator(keys={issuer.kid: issuer.public_key}, issuer=ISSUER, audience=AUDIENCE)


@pytest.fixture(scope="module", autouse=True)
def seeded(engine) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO tenant (tenant_id, name) VALUES "
                "(:t1, 'Step 4 Tenant'), (:t2, 'Other Step 4 Tenant')"
            ),
            {"t1": TENANT, "t2": TENANT_B},
        )
        connection.execute(
            text(
                """
                INSERT INTO actor (actor_id, tenant_id, actor_type, display_name, status)
                VALUES
                    (:a1, :t1, 'person', 'Ingestion User', 'active'),
                    (:a2, :t2, 'person', 'Other Ingestion User', 'active'),
                    (:a3, :t1, 'person', 'Read Only User', 'active')
                """
            ),
            {"a1": ACTOR, "a2": ACTOR_B, "a3": ACTOR_NOCAP, "t1": TENANT, "t2": TENANT_B},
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
                    ('manage_kb', 'governance'),
                    ('upload_document', 'governance'),
                    ('manage_document', 'governance'),
                    ('manage_quarantine', 'governance'),
                    ('request_quarantine_release', 'governance')
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO actor_role (actor_id, role_code, scope_type, scope_id) VALUES
                    (:a1, 'kb_admin', 'tenant', :t1),
                    (:a2, 'kb_admin', 'tenant', :t2),
                    (:a3, 'viewer', 'tenant', :t1)
                """
            ),
            {"a1": ACTOR, "a2": ACTOR_B, "a3": ACTOR_NOCAP, "t1": TENANT, "t2": TENANT_B},
        )
        for actor_id, tenant_id in ((ACTOR, TENANT), (ACTOR_B, TENANT_B)):
            for capability in (
                "manage_kb",
                "upload_document",
                "manage_document",
                "manage_quarantine",
                "request_quarantine_release",
            ):
                connection.execute(
                    text(
                        "INSERT INTO actor_capability "
                        "(actor_id, capability_code, scope_type, scope_id) "
                        "VALUES (:actor_id, :capability, 'tenant', :tenant_id)"
                    ),
                    {
                        "actor_id": actor_id,
                        "capability": capability,
                        "tenant_id": tenant_id,
                    },
                )
        connection.execute(
            text(
                "INSERT INTO knowledge_base (kb_id, tenant_id, name, data_classification) "
                "VALUES (:kb, :tenant, 'Step 4 KB', 'production'), "
                "(:kb_b, :tenant_b, 'Other Step 4 KB', 'production')"
            ),
            {"kb": KB, "tenant": TENANT, "kb_b": KB_B, "tenant_b": TENANT_B},
        )
        connection.execute(
            text(
                """
                INSERT INTO kb_access_grant (
                    grant_id, kb_id, subject_type, subject_id, permission
                ) VALUES
                    ('grant_s4_actor', :kb, 'actor', :actor, 'admin'),
                    ('grant_s4_other', :kb_b, 'actor', :actor_b, 'admin'),
                    ('grant_s4_nocap', :kb, 'actor', :actor_nocap, 'read')
                """
            ),
            {
                "kb": KB,
                "actor": ACTOR,
                "kb_b": KB_B,
                "actor_b": ACTOR_B,
                "actor_nocap": ACTOR_NOCAP,
            },
        )


def _create_and_process(
    engine,
    service: IngestionService,
    *,
    upload: UploadRequest,
    tenant_id: str = TENANT,
    kb_id: str = KB,
    actor_id: str = ACTOR,
    fail_stage: str | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    with scoped_connection(engine, tenant_id, "rag_app") as connection:
        job = service.create_upload_job(
            connection,
            tenant_id=tenant_id,
            kb_id=kb_id,
            actor_id=actor_id,
            upload=upload,
        )
    results = []
    for item in job["items"]:
        results.append(
            service.process_item(
                str(item["item_id"]),
                tenant_id,
                actor_id=actor_id,
                fail_stage=fail_stage,
            )
        )
    return job, results


def _row(engine, sql: str, **params: Any) -> Any:
    with engine.begin() as connection:
        return connection.execute(text(sql), params).mappings().first()


def _scalar(engine, sql: str, **params: Any) -> Any:
    with engine.begin() as connection:
        return connection.execute(text(sql), params).scalar_one()


def _all(engine, sql: str, **params: Any) -> Any:
    with engine.begin() as connection:
        return connection.execute(text(sql), params).mappings().all()


def _scalars(engine, sql: str, **params: Any) -> Any:
    with engine.begin() as connection:
        return connection.execute(text(sql), params).scalars().all()


def _doc_content() -> bytes:
    paragraphs = []
    for i in range(6):
        paragraphs.append(f"# Section {i}\n" + ("Reliability evidence paragraph. " * 8))
    return "\n\n".join(paragraphs).encode()


def test_upload_pipeline_happy_path_creates_index_and_lifecycle(engine, service, store) -> None:
    content = _doc_content()
    job, results = _create_and_process(
        engine,
        service,
        upload=UploadRequest(
            title="Reliability Handbook",
            doc_type="markdown",
            metadata={"source_owner": "ops", "retention_class": "test"},
            version_label="v1",
            files=(UploadFileInput("handbook.md", "text/markdown", content),),
        ),
    )
    assert results[0]["state"] == "indexed"
    item_id = job["items"][0]["item_id"]
    item = _row(engine, "SELECT * FROM job_item WHERE item_id = :id", id=item_id)
    assert item["state"] == "indexed"
    assert item["error_code"] is None
    doc_id = item["doc_id"]
    version_id = item["doc_version_id"]
    assert doc_id and version_id
    stages = _row(
        engine,
        "SELECT count(*) AS c FROM job_stage WHERE item_id = :id AND status = 'succeeded'",
        id=item_id,
    )["c"]
    assert stages == 6
    doc = _row(engine, "SELECT * FROM document WHERE doc_id = :id", id=doc_id)
    assert doc["lifecycle_state"] == "indexed"
    assert doc["current_version_id"] == version_id
    version = _row(
        engine, "SELECT * FROM document_version WHERE doc_version_id = :id", id=version_id
    )
    assert version["extraction_status"] == "extracted"
    assert version["parser_name"] == "markdown_it"
    extracted = store.get_bytes(version["extracted_text_object_key"]).decode()
    assert version["char_count"] == len(extracted)
    chunks = _all(
        engine,
        "SELECT * FROM chunk WHERE doc_version_id = :id ORDER BY chunk_index",
        **{"id": version_id},
    )
    assert len(chunks) > 1
    for chunk in chunks:
        assert (
            extracted[chunk["char_start"] : chunk["char_end"]]
            == store.get_bytes(chunk["text_object_key"]).decode()
        )
    embeddings = _scalar(
        engine,
        "SELECT count(*) FROM embedding e JOIN chunk c ON c.chunk_id = e.chunk_id "
        "WHERE c.doc_version_id = :id",
        id=version_id,
    )
    assert embeddings == len(chunks)
    index = _row(
        engine, "SELECT * FROM index_version WHERE doc_id = :id AND state = 'active'", id=doc_id
    )
    assert index is not None
    assert index["validation_result"] == "pass"
    assert index["version_no"] == 1
    member_count = _scalar(
        engine,
        "SELECT count(*) FROM index_version_chunk WHERE index_version_id = :id",
        id=index["index_version_id"],
    )
    assert member_count == len(chunks)
    report = json.loads(store.get_bytes(index["validation_report_object_key"]).decode())
    assert report["valid"] is True and report["chunk_count"] == len(chunks)
    lifecycle = _scalars(
        engine,
        "SELECT to_state FROM document_lifecycle_event WHERE doc_id = :id "
        "ORDER BY occurred_at, event_id",
        **{"id": doc_id},
    )
    assert ["received", "validated", "extracted", "chunked", "embedded", "indexed"] == lifecycle
    job_row = _row(engine, "SELECT * FROM job_run WHERE job_id = :id", id=job["job_id"])
    workflow = _row(
        engine,
        "SELECT * FROM workflow_run WHERE workflow_id = :id",
        id=job["workflow_id"],
    )
    assert job_row["completed_at"] is not None
    assert workflow["state"] == "completed"
    assert (
        _scalar(
            engine,
            "SELECT count(*) FROM document_metadata WHERE doc_version_id = :id",
            id=version_id,
        )
        == 2
    )


def test_invalid_and_corrupt_documents_are_quarantined_without_index(engine, service) -> None:
    job, results = _create_and_process(
        engine,
        service,
        upload=UploadRequest(
            title="Bad Batch",
            doc_type="mixed",
            metadata={},
            files=(
                UploadFileInput("empty.txt", "text/plain", b""),
                UploadFileInput("bad.exe", "application/octet-stream", b"MZ"),
                UploadFileInput("corrupt.pdf", "application/pdf", b"not a pdf"),
                UploadFileInput("spaces.txt", "text/plain", b"   \n"),
            ),
        ),
    )
    assert all(result["state"] == "quarantined" for result in results)
    item_ids = [item["item_id"] for item in job["items"]]
    rows = _all(
        engine,
        "SELECT item_id, state, error_code, doc_id FROM job_item WHERE item_id = ANY(:ids)",
        **{"ids": item_ids},
    )
    codes = {row["error_code"] for row in rows}
    assert codes == {"empty_file", "unsupported_format", "corrupt_document", "empty_extraction"}
    for row in rows:
        assert row["state"] == "quarantined"
        if row["doc_id"]:
            doc = _row(
                engine, "SELECT lifecycle_state FROM document WHERE doc_id = :id", id=row["doc_id"]
            )
            assert doc["lifecycle_state"] == "quarantined"
    quarantine_reasons = _scalars(
        engine,
        "SELECT reason_code FROM quarantine_record WHERE item_id = ANY(:ids) AND state = 'open'",
        **{"ids": item_ids},
    )
    assert set(quarantine_reasons) == codes
    doc_ids = [row["doc_id"] for row in rows if row["doc_id"]]
    assert (
        _scalar(
            engine,
            "SELECT count(*) FROM chunk c JOIN document_version dv "
            "ON dv.doc_version_id = c.doc_version_id WHERE dv.doc_id = ANY(:ids)",
            ids=doc_ids,
        )
        == 0
    )
    assert (
        _scalar(
            engine,
            "SELECT count(*) FROM index_version WHERE doc_id = ANY(:ids) AND state = 'active'",
            ids=doc_ids,
        )
        == 0
    )
    job_row = _row(engine, "SELECT * FROM job_run WHERE job_id = :id", id=job["job_id"])
    workflow = _row(
        engine, "SELECT * FROM workflow_run WHERE workflow_id = :id", id=job["workflow_id"]
    )
    assert job_row["completed_at"] is not None
    assert workflow["state"] == "completed"


def test_duplicate_content_is_noop_and_idempotent_dispatch(engine, service) -> None:
    content = ("Duplicate content check. " * 20).encode()
    first_job, first_results = _create_and_process(
        engine,
        service,
        upload=UploadRequest(
            title="Duplicate One",
            doc_type="text",
            metadata={},
            files=(UploadFileInput("first.txt", "text/plain", content),),
        ),
    )
    assert first_results[0]["state"] == "indexed"
    first_item = _row(
        engine,
        "SELECT doc_id, doc_version_id FROM job_item WHERE item_id = :id",
        id=first_job["items"][0]["item_id"],
    )
    doc_count_before = _scalar(engine, "SELECT count(*) FROM document")
    chunk_count_before = _scalar(engine, "SELECT count(*) FROM chunk")
    index_count_before = _scalar(engine, "SELECT count(*) FROM index_version")

    second_job, second_results = _create_and_process(
        engine,
        service,
        upload=UploadRequest(
            title="Duplicate Two",
            doc_type="text",
            metadata={},
            files=(UploadFileInput("second.txt", "text/plain", content),),
        ),
    )
    assert second_results[0]["state"] == "duplicate"
    dup = _row(
        engine,
        "SELECT state, error_code, doc_id, doc_version_id FROM job_item WHERE item_id = :id",
        id=second_job["items"][0]["item_id"],
    )
    assert dup["state"] == "duplicate"
    assert dup["error_code"] == "duplicate_document"
    assert dup["doc_id"] == first_item["doc_id"]
    assert dup["doc_version_id"] == first_item["doc_version_id"]
    assert _scalar(engine, "SELECT count(*) FROM document") == doc_count_before
    assert _scalar(engine, "SELECT count(*) FROM chunk") == chunk_count_before
    assert _scalar(engine, "SELECT count(*) FROM index_version") == index_count_before
    workflow = _row(
        engine,
        "SELECT state FROM workflow_run WHERE workflow_id = :id",
        id=second_job["workflow_id"],
    )
    assert workflow["state"] == "completed"


def test_interrupted_stage_resume_reconciles_and_dead_letters(engine, service) -> None:
    content = ("Resume check content. " * 30).encode()
    job, results = _create_and_process(
        engine,
        service,
        upload=UploadRequest(
            title="Resume Doc",
            doc_type="text",
            metadata={},
            files=(UploadFileInput("resume.txt", "text/plain", content),),
        ),
        fail_stage="index_validation_activation",
    )
    item_id = job["items"][0]["item_id"]
    assert results[0]["state"] == "failed"
    item = _row(engine, "SELECT * FROM job_item WHERE item_id = :id", id=item_id)
    doc_id = item["doc_id"]
    assert item["state"] == "failed" and item["error_code"] == "injected_failure"
    assert item["attempt_count"] == 1
    stages = _all(
        engine,
        "SELECT stage, status, attempt FROM job_stage WHERE item_id = :id ORDER BY stage, attempt",
        **{"id": item_id},
    )
    succeeded = [row["stage"] for row in stages if row["status"] == "succeeded"]
    assert set(succeeded) == {
        "validation",
        "extraction",
        "chunking",
        "embedding",
        "index_construction",
    }
    failed = [row for row in stages if row["status"] == "failed"]
    assert failed[0]["stage"] == "index_validation_activation"
    assert (
        _scalar(
            engine,
            "SELECT count(*) FROM index_version WHERE doc_id = :id AND state = 'active'",
            id=doc_id,
        )
        == 0
    )
    chunk_count = _scalar(
        engine,
        "SELECT count(*) FROM chunk c JOIN document_version dv "
        "ON dv.doc_version_id = c.doc_version_id WHERE dv.doc_id = :id",
        id=doc_id,
    )
    embedding_count = _scalar(
        engine,
        "SELECT count(*) FROM embedding e JOIN chunk c ON c.chunk_id = e.chunk_id "
        "JOIN document_version dv ON dv.doc_version_id = c.doc_version_id WHERE dv.doc_id = :id",
        id=doc_id,
    )
    workflow = _row(
        engine, "SELECT * FROM workflow_run WHERE workflow_id = :id", id=job["workflow_id"]
    )
    assert workflow["state"] == "failed"

    second = service.resume_item(
        item_id,
        TENANT,
        actor_id=ACTOR,
        fail_stage="index_validation_activation",
    )
    assert second["state"] == "failed"
    dlq = _row(
        engine,
        "SELECT * FROM dead_letter_record WHERE source_ref = :item_id AND resolved_at IS NULL",
        item_id=item_id,
    )
    assert dlq is not None and dlq["attempts"] == 2

    final = service.resume_item(item_id, TENANT, actor_id=ACTOR)
    assert final["state"] == "indexed"
    assert (
        _row(
            engine,
            "SELECT resolved_at FROM dead_letter_record WHERE dlq_id = :id",
            id=dlq["dlq_id"],
        )["resolved_at"]
        is not None
    )
    assert (
        _scalar(
            engine,
            "SELECT count(*) FROM job_stage WHERE item_id = :id AND status = 'succeeded'",
            id=item_id,
        )
        == 6
    )
    succeeded_per_stage = _all(
        engine,
        "SELECT stage, count(*) AS c FROM job_stage WHERE item_id = :id "
        "AND status = 'succeeded' GROUP BY stage",
        **{"id": item_id},
    )
    assert all(row["c"] == 1 for row in succeeded_per_stage)
    assert (
        _scalar(
            engine,
            "SELECT count(*) FROM chunk c JOIN document_version dv "
            "ON dv.doc_version_id = c.doc_version_id WHERE dv.doc_id = :id",
            id=doc_id,
        )
        == chunk_count
    )
    assert (
        _scalar(
            engine,
            "SELECT count(*) FROM embedding e JOIN chunk c ON c.chunk_id = e.chunk_id "
            "JOIN document_version dv ON dv.doc_version_id = c.doc_version_id "
            "WHERE dv.doc_id = :id",
            id=doc_id,
        )
        == embedding_count
    )
    active = _scalar(
        engine,
        "SELECT count(*) FROM index_version WHERE doc_id = :id AND state = 'active'",
        id=doc_id,
    )
    assert active == 1
    recon = _row(
        engine,
        "SELECT * FROM reconciliation_record WHERE job_id = :id AND trigger = 'recovery'",
        id=job["job_id"],
    )
    assert recon is not None
    assert recon["status"] == "pass"
    assert recon["duplicates_found"] == 0
    assert recon["missing_found"] == 0
    assert recon["inconsistencies_found"] == 0
    workflow = _row(
        engine, "SELECT * FROM workflow_run WHERE workflow_id = :id", id=job["workflow_id"]
    )
    assert workflow["state"] == "completed"
    assert workflow["resume_count"] == 2


def test_reindex_keeps_old_chunks_resolvable(engine, service, store) -> None:
    content = ("Reindex evidence content. " * 25).encode()
    job, results = _create_and_process(
        engine,
        service,
        upload=UploadRequest(
            title="Reindex Doc",
            doc_type="text",
            metadata={},
            files=(UploadFileInput("reindex.txt", "text/plain", content),),
        ),
    )
    assert results[0]["state"] == "indexed"
    item = _row(
        engine,
        "SELECT doc_id, doc_version_id FROM job_item WHERE item_id = :id",
        id=job["items"][0]["item_id"],
    )
    doc_id = item["doc_id"]
    old_index = _row(
        engine, "SELECT * FROM index_version WHERE doc_id = :id AND state = 'active'", id=doc_id
    )
    chunk_count = _scalar(
        engine,
        "SELECT count(*) FROM chunk WHERE doc_version_id = :id",
        id=item["doc_version_id"],
    )
    old_member_chunks = _scalars(
        engine,
        "SELECT chunk_id FROM index_version_chunk WHERE index_version_id = :id ORDER BY chunk_id",
        **{"id": old_index["index_version_id"]},
    )
    result = service.reindex_document(doc_id, TENANT, ACTOR)
    assert result["version_no"] == 2
    new_index = _row(
        engine,
        "SELECT * FROM index_version WHERE index_version_id = :id",
        id=result["index_version_id"],
    )
    old_after = _row(
        engine,
        "SELECT * FROM index_version WHERE index_version_id = :id",
        id=old_index["index_version_id"],
    )
    assert new_index["state"] == "active"
    assert old_after["state"] == "superseded"
    assert old_after["superseded_at"] is not None
    assert (
        _scalar(
            engine,
            "SELECT count(*) FROM chunk WHERE doc_version_id = :id",
            id=item["doc_version_id"],
        )
        == chunk_count
    )
    old_members_after = _scalars(
        engine,
        "SELECT chunk_id FROM index_version_chunk WHERE index_version_id = :id ORDER BY chunk_id",
        **{"id": old_index["index_version_id"]},
    )
    assert old_members_after == old_member_chunks
    old_chunk = _row(engine, "SELECT * FROM chunk WHERE chunk_id = :id", id=old_member_chunks[0])
    assert store.exists(old_chunk["text_object_key"])
    audit = _row(
        engine,
        "SELECT * FROM audit_event WHERE tenant_id = :t AND action = 'document.reindexed' "
        "AND object_id = :doc ORDER BY chain_seq DESC LIMIT 1",
        t=TENANT,
        doc=doc_id,
    )
    assert audit is not None


def test_api_upload_polling_idempotency_quarantine_and_permissions(
    engine, service, issuer, validator, tmp_path
) -> None:
    settings = Settings(
        database_url=engine.url.render_as_string(hide_password=False),
        oidc_issuer=issuer.issuer,
        oidc_audience=issuer.audience,
        object_store_path=tmp_path / "api_objects",
        max_request_body_bytes=100_000,
        ingestion_eager=False,
    )
    app = create_app(
        settings,
        engine=engine,
        jwt_validator=validator,
        ingestion_service=service,
        ingestion_dispatcher=lambda item_id, tenant_id, actor_id: service.process_item(
            item_id, tenant_id, actor_id=actor_id
        ),
    )
    client = TestClient(app, raise_server_exceptions=False)
    token = issuer.issue_access_token(
        actor_id=ACTOR, tenant_id=TENANT, session_id="s4-session", ttl_seconds=300
    )
    headers = {"Authorization": f"Bearer {token}"}
    other_token = issuer.issue_access_token(
        actor_id=ACTOR_B, tenant_id=TENANT_B, session_id="s4-session-b", ttl_seconds=300
    )
    nocap_token = issuer.issue_access_token(
        actor_id=ACTOR_NOCAP, tenant_id=TENANT, session_id="s4-session-nocap", ttl_seconds=300
    )

    assert client.get("/api/v1/knowledge-bases").status_code == 401
    kb_list = client.get("/api/v1/knowledge-bases", headers=headers)
    assert kb_list.status_code == 200
    assert any(item["kb_id"] == KB for item in kb_list.json()["items"])
    kb_detail = client.get(f"/api/v1/knowledge-bases/{KB}", headers=headers)
    assert kb_detail.status_code == 200
    assert (
        client.get(
            f"/api/v1/knowledge-bases/{KB}", headers={"Authorization": f"Bearer {other_token}"}
        ).status_code
        == 403
    )

    content = ("API upload ingestion content. " * 30).encode()
    upload_data = {
        "title": "API Upload",
        "doc_type": "text",
        "metadata": json.dumps({"source_owner": "api"}),
        "version_label": "v1",
    }
    upload_files = [("files", ("api.txt", content, "text/plain"))]
    first = client.post(
        f"/api/v1/knowledge-bases/{KB}/documents",
        headers={**headers, "Idempotency-Key": "s4-upload-key-1"},
        data=upload_data,
        files=upload_files,
    )
    assert first.status_code == 202, first.text
    first_body = first.json()
    job_id = first_body["job_id"]
    replay = client.post(
        f"/api/v1/knowledge-bases/{KB}/documents",
        headers={**headers, "Idempotency-Key": "s4-upload-key-1"},
        data=upload_data,
        files=upload_files,
    )
    assert replay.status_code == 202
    assert replay.json()["job_id"] == job_id
    conflict = client.post(
        f"/api/v1/knowledge-bases/{KB}/documents",
        headers={**headers, "Idempotency-Key": "s4-upload-key-1"},
        data={**upload_data, "title": "Changed"},
        files=upload_files,
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"

    job_response = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
    assert job_response.status_code == 200
    job_body = job_response.json()
    assert job_body["workflow"]["state"] == "completed"
    assert job_body["items"][0]["state"] == "indexed"
    doc_id = job_body["items"][0]["doc_id"]
    stages = client.get(f"/api/v1/jobs/{job_id}/stages", headers=headers)
    assert stages.status_code == 200
    assert len([s for s in stages.json()["items"] if s["status"] == "succeeded"]) == 6
    doc_response = client.get(f"/api/v1/documents/{doc_id}", headers=headers)
    assert doc_response.status_code == 200
    doc_body = doc_response.json()
    assert doc_body["lifecycle_state"] == "indexed"
    assert doc_body["versions"][0]["doc_version_id"]
    chunks = client.get(f"/api/v1/documents/{doc_id}/chunks", headers=headers)
    assert chunks.status_code == 200 and len(chunks.json()["items"]) > 0
    jobs = client.get("/api/v1/jobs", headers=headers)
    assert jobs.status_code == 200
    assert any(item["job_id"] == job_id for item in jobs.json()["items"])
    kb_docs = client.get(f"/api/v1/knowledge-bases/{KB}/documents", headers=headers)
    assert kb_docs.status_code == 200
    assert any(item["doc_id"] == doc_id for item in kb_docs.json()["items"])
    quota = client.get(f"/api/v1/knowledge-bases/{KB}/quota", headers=headers)
    assert quota.status_code == 200 and quota.json()["documents"] >= 1
    assert client.post(f"/api/v1/jobs/{job_id}/resume", headers=headers).status_code == 202
    recon = client.post(f"/api/v1/jobs/{job_id}/reconcile", headers=headers)
    assert recon.status_code == 200 and recon.json()["status"] == "pass"
    reindex = client.post(f"/api/v1/documents/{doc_id}/reindex", headers=headers)
    assert reindex.status_code == 202 and reindex.json()["version_no"] == 2

    invalid = client.post(
        f"/api/v1/knowledge-bases/{KB}/documents",
        headers=headers,
        data={"title": "Bad API File", "doc_type": "binary", "metadata": "{}"},
        files=[("files", ("bad.exe", b"MZ", "application/octet-stream"))],
    )
    assert invalid.status_code == 202
    invalid_job = client.get(f"/api/v1/jobs/{invalid.json()['job_id']}", headers=headers).json()
    assert invalid_job["items"][0]["state"] == "quarantined"
    quarantine = client.get("/api/v1/quarantine", headers=headers)
    assert quarantine.status_code == 200
    assert any(item["reason_code"] == "unsupported_format" for item in quarantine.json()["items"])
    assert (
        client.post(
            f"/api/v1/knowledge-bases/{KB}/documents",
            headers={"Authorization": f"Bearer {nocap_token}"},
            data={"title": "No Cap", "doc_type": "text"},
            files=[("files", ("no.txt", b"no cap", "text/plain"))],
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/knowledge-bases/{KB}/documents",
            headers={
                **{"Authorization": f"Bearer {other_token}"},
                "Idempotency-Key": "cross-tenant",
            },
            data={"title": "Cross", "doc_type": "text"},
            files=[("files", ("cross.txt", b"cross tenant", "text/plain"))],
        ).status_code
        == 403
    )
