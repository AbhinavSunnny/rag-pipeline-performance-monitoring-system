"""ITER-006 Step 2 live verification against the local stack (127.0.0.1:8010/8510).

Registers the three approved active real sources (PostgreSQL, Prometheus,
OpenTelemetry) and the two formally deferred candidates (FastAPI, Docker)
through the owner-authorised approval-bound source_registry_change lifecycle,
runs manual real HTTPS snapshot ingestion, verifies manifests/provenance/
citations/unchanged re-sync/security/isolation and writes consolidated
evidence under docs/operations/evidence/ITER-006/step2/.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.api.auth import DevOidcIssuer  # noqa: E402
from backend.db.reauth import approval_purpose  # noqa: E402
from backend.services.object_store import LocalFilesystemObjectStore  # noqa: E402
from backend.services.source_fetch import (  # noqa: E402
    ALLOWED_CONTENT_TYPES,
    APPROVED_REAL_SOURCES,
    DEFERRED_SOURCES,
    SNAPSHOT_MAX_PAGE_BYTES,
    SNAPSHOT_MAX_PAGES,
    SNAPSHOT_MAX_TOTAL_BYTES,
)
from rag.config import Settings  # noqa: E402

API = "http://127.0.0.1:8010"
TENANT = "tenant_iter006_dev"
KB = "kb_external_docs_test"
OWNER = "actor_iter006_owner"
INGEST = "actor_iter006_ingest"
VIEWER = "actor_iter006_viewer"
GATE_ID = "gate_iter006_step2_pass"
POLICY_VERSION = "iter006-local-policy-v1"
EVIDENCE_DIR = ROOT / "docs" / "operations" / "evidence" / "ITER-006" / "step2"
ACTIVE_ORDER = ("PostgreSQL", "Prometheus", "OpenTelemetry")


def _issuer(settings: Settings) -> DevOidcIssuer:
    assert settings.oidc_public_key_file is not None
    private_path = Path(settings.oidc_public_key_file).with_name("oidc_private.pem")
    key = serialization.load_pem_private_key(private_path.read_bytes(), password=None)
    assert isinstance(key, Ed25519PrivateKey)
    return DevOidcIssuer(
        issuer=settings.oidc_issuer,
        audience=settings.oidc_audience,
        private_key=key,
        kid=settings.oidc_key_id,
    )


def _token(issuer: DevOidcIssuer, actor_id: str, session_id: str) -> str:
    return issuer.issue_access_token(
        actor_id=actor_id,
        tenant_id=TENANT,
        session_id=session_id,
        ttl_seconds=3600,
    )


def _headers(token: str, idempotency_key: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token}"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return headers


def _check(response: httpx.Response, expected: int | tuple[int, ...] = 200) -> Any:
    allowed = (expected,) if isinstance(expected, int) else expected
    if response.status_code not in allowed:
        raise AssertionError(f"{response.status_code} {response.text[:500]}")
    return response.json()


def _payload_for(name: str) -> dict[str, Any]:
    if name in APPROVED_REAL_SOURCES:
        spec: Any = APPROVED_REAL_SOURCES[name]
        return {
            "name": spec.name,
            "publisher": spec.publisher,
            "canonical_location": spec.canonical_location,
            "update_cadence": spec.update_cadence,
            "licence_spdx": spec.licence_spdx,
            "licence_reference": spec.licence_reference,
            "allowed_use_note": spec.allowed_use_note,
            "version_label": spec.version_label,
            "commit_sha": spec.commit_sha,
            "snapshot_date": datetime.now(UTC).date().isoformat(),
            "target_kb_id": KB,
            "enabled": True,
        }
    spec = DEFERRED_SOURCES[name]
    return {
        "name": spec.name,
        "publisher": spec.publisher,
        "canonical_location": spec.canonical_location,
        "update_cadence": spec.update_cadence,
        "allowed_use_note": spec.allowed_use_note,
        "version_label": spec.version_label,
        "commit_sha": spec.commit_sha,
        "snapshot_date": datetime.now(UTC).date().isoformat(),
        "target_kb_id": KB,
        "enabled": False,
    }


def _register(
    client: httpx.Client,
    issuer: DevOidcIssuer,
    ingest_token: str,
    owner_token: str,
    name: str,
) -> dict[str, Any]:
    existing = _check(client.get("/api/v1/sources", headers=_headers(ingest_token)))
    for item in existing["items"]:
        if item["name"] == name:
            detail = _check(
                client.get(f"/api/v1/sources/{item['source_id']}", headers=_headers(ingest_token))
            )
            return {"source": detail, "change": None, "approval_decision": "existing"}
    flow = (
        f"iter006-step2-register-{name.lower()}-v1",
        f"iter006-step2-apply-{name.lower()}-v1",
    )
    body = {
        "change_type": "add_source",
        "payload": _payload_for(name),
        "approval_policy_version": POLICY_VERSION,
        "required_approvals": 1,
        "required_roles": [],
        "gate_ids": [GATE_ID],
        "expires_at": (datetime.now(UTC) + timedelta(hours=2)).isoformat(),
        "note": f"ITER-006 Step 2 owner-authorised registration for {name}",
    }
    change = _check(
        client.post(
            "/api/v1/source-registry-changes",
            headers=_headers(ingest_token, flow[0]),
            json=body,
        ),
        (200, 201),
    )
    purpose = approval_purpose(
        change["approval_id"],
        "source_registry_change",
        "source_registry_change",
        change["change_id"],
    )
    assertion = issuer.issue_step_up_assertion(
        actor_id=OWNER,
        tenant_id=TENANT,
        session_id="iter006-verify-owner",
        purpose=purpose,
        ttl_seconds=120,
    )
    reauth = _check(
        client.post(
            "/api/v1/session/reauthenticate",
            headers=_headers(owner_token),
            json={"approval_id": change["approval_id"], "step_up_assertion": assertion},
        )
    )
    decision = _check(
        client.post(
            f"/api/v1/approvals/{change['approval_id']}/decisions",
            headers=_headers(owner_token),
            json={
                "decision": "approve",
                "rationale": (
                    f"Owner authorises ITER-006 Step 2 registration for {name} "
                    "under approved D-093/D-094/D-095/D-097 decisions"
                ),
                "step_up_id": reauth["step_up_id"],
            },
        )
    )
    if decision["state"] != "approved":
        raise AssertionError(f"approval state was {decision['state']}")
    applied = _check(
        client.post(
            f"/api/v1/source-registry-changes/{change['change_id']}/apply",
            headers=_headers(ingest_token, flow[1]),
        )
    )
    return {
        "source": applied["source"],
        "change": applied["change"],
        "approval_decision": decision["state"],
    }


def _sync(client: httpx.Client, token: str, source_id: str) -> dict[str, Any]:
    return _check(
        client.post(
            f"/api/v1/sources/{source_id}/sync",
            headers=_headers(token),
            json={},
            timeout=1200.0,
        ),
        (200, 202),
    )


def _summarise_items(items: list[dict[str, Any]]) -> dict[str, int]:
    summary: dict[str, int] = {}
    for item in items:
        state = str(item.get("state", "unknown"))
        summary[state] = summary.get(state, 0) + 1
    return summary


def _manifest_digest(manifest: dict[str, Any]) -> str:
    entries = [
        {"url": page["canonical_url"], "digest": page["digest"]}
        for page in sorted(manifest["pages"], key=lambda p: p["canonical_url"])
    ]
    for artefact in manifest["artefacts"]:
        entries.append(
            {
                "artefact": artefact["name"],
                "url": artefact["canonical_url"],
                "digest": artefact["digest"],
            }
        )
    return hashlib.sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest()


def _db_counts(engine, source_id: str, snapshot_id: str) -> dict[str, int]:
    with engine.begin() as connection:
        return {
            "snapshot_pages": int(
                connection.execute(
                    text("SELECT count(*) FROM snapshot_page WHERE snapshot_id = :s"),
                    {"s": snapshot_id},
                ).scalar_one()
            ),
            "provenance_rows": int(
                connection.execute(
                    text("SELECT count(*) FROM document_provenance WHERE snapshot_id = :s"),
                    {"s": snapshot_id},
                ).scalar_one()
            ),
            "documents": int(
                connection.execute(
                    text(
                        "SELECT count(DISTINCT d.doc_id) FROM document d "
                        "JOIN document_provenance dp ON dp.doc_version_id = d.current_version_id "
                        "WHERE dp.source_id = :src"
                    ),
                    {"src": source_id},
                ).scalar_one()
            ),
            "chunks": int(
                connection.execute(
                    text(
                        "SELECT count(*) FROM chunk c JOIN document_version dv "
                        "ON dv.doc_version_id = c.doc_version_id JOIN document_provenance dp "
                        "ON dp.doc_version_id = dv.doc_version_id WHERE dp.source_id = :src"
                    ),
                    {"src": source_id},
                ).scalar_one()
            ),
            "job_stages_succeeded": int(
                connection.execute(
                    text(
                        "SELECT count(*) FROM job_stage js JOIN job_item ji "
                        "ON ji.item_id = js.item_id JOIN snapshot s ON s.job_id = ji.job_id "
                        "WHERE s.source_id = :src AND js.status = 'succeeded'"
                    ),
                    {"src": source_id},
                ).scalar_one()
            ),
        }


def _ask_and_verify_citation(
    client: httpx.Client,
    engine,
    store: LocalFilesystemObjectStore,
    token: str,
    source_id: str,
    source_name: str,
) -> dict[str, Any]:
    with engine.begin() as connection:
        rows = (
            connection.execute(
                text(
                    """
                SELECT c.chunk_id, c.doc_version_id, c.content_hash, d.doc_id,
                       d.title, dp.canonical_url
                FROM chunk c
                JOIN document_version dv ON dv.doc_version_id = c.doc_version_id
                JOIN document d ON d.doc_id = dv.doc_id
                JOIN document_provenance dp ON dp.doc_version_id = dv.doc_version_id
                WHERE dp.source_id = :src
                ORDER BY c.char_start, c.chunk_id
                LIMIT 40
                """
                ),
                {"src": source_id},
            )
            .mappings()
            .all()
        )
    attempted = 0
    for row in rows:
        with engine.begin() as connection:
            text_object_key = connection.execute(
                text("SELECT text_object_key FROM chunk WHERE chunk_id = :c"),
                {"c": row["chunk_id"]},
            ).scalar_one()
        try:
            chunk_text = store.get_bytes(str(text_object_key)).decode("utf-8")
        except Exception:
            continue
        candidate_text = " ".join(chunk_text.split())
        if len(candidate_text) < 40:
            continue
        question = candidate_text[:220].strip()
        if not question.endswith("?"):
            question = question.rstrip(".") + "?"
        attempted += 1
        response = client.post(
            "/api/v1/questions",
            headers=_headers(token),
            json={"question": question, "kb_scope": [KB]},
            timeout=120.0,
        )
        if response.status_code != 200:
            continue
        answer = response.json()
        if answer.get("status") != "answered" or not answer.get("citations"):
            continue
        matching = [
            citation
            for citation in answer["citations"]
            if citation["source"]["kind"] == "preloaded"
            and citation["source"]["source_id"] == source_id
        ]
        if not matching:
            continue
        citation = matching[0]
        resolved = _check(
            client.get(
                f"/api/v1/citations/{citation['citation_id']}",
                headers=_headers(token),
            )
        )
        resolved_citation = resolved["citation"]
        if resolved_citation["doc_version_id"] != citation["doc_version_id"]:
            raise AssertionError("citation did not resolve to the cited document version")
        if resolved_citation["chunk_id"] != citation["chunk_id"]:
            raise AssertionError("citation did not resolve to the cited chunk")
        if resolved_citation["source"]["kind"] != "preloaded":
            raise AssertionError("resolved citation source is not preloaded")
        return {
            "source": source_name,
            "attempted_questions": attempted,
            "question": question,
            "answer_id": answer["answer_id"],
            "status": answer["status"],
            "citation": {
                "citation_id": citation["citation_id"],
                "doc_id": citation["doc_id"],
                "doc_version_id": citation["doc_version_id"],
                "chunk_id": citation["chunk_id"],
                "source": citation["source"],
                "resolved": True,
            },
            "answer_text_excerpt": str(answer.get("answer_text", ""))[:240],
        }
    raise AssertionError(f"no answered citation found for {source_name} after {attempted} tries")


def main() -> None:
    settings = Settings()
    issuer = _issuer(settings)
    engine = create_engine(settings.database_url)
    store = LocalFilesystemObjectStore(settings.object_store_path)
    ingest_token = _token(issuer, INGEST, "iter006-verify-ingest")
    owner_token = _token(issuer, OWNER, "iter006-verify-owner")
    viewer_token = _token(issuer, VIEWER, "iter006-verify-viewer")
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    (EVIDENCE_DIR / "manifests").mkdir(exist_ok=True)

    client = httpx.Client(base_url=API, timeout=60.0)
    evidence: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "tenant": TENANT,
        "kb": KB,
        "api_base_url": API,
        "frontend_url": "http://127.0.0.1:8510",
        "sources": {},
    }
    health = _check(client.get("/health"))
    ready = _check(client.get("/ready"))
    evidence["backend_health"] = {"health": health, "ready": ready}

    registration: dict[str, Any] = {}
    for name in (*ACTIVE_ORDER, "FastAPI", "Docker"):
        print(f"registering {name} via approval-bound lifecycle...", flush=True)
        registration[name] = _register(client, issuer, ingest_token, owner_token, name)
    evidence["registration"] = {
        name: {
            "change": result["change"],
            "approval_decision": result["approval_decision"],
            "source": {
                "source_id": result["source"]["source_id"],
                "name": result["source"]["name"],
                "publisher": result["source"]["publisher"],
                "canonical_location": result["source"]["canonical_location"],
                "licence_spdx": result["source"]["licence_spdx"],
                "licence_reference": result["source"]["licence_reference"],
                "enabled": result["source"]["enabled"],
                "status": result["source"]["status"],
                "versions": result["source"]["versions"],
            },
        }
        for name, result in registration.items()
    }
    for name in ACTIVE_ORDER:
        source = registration[name]["source"]
        assert source["enabled"] is True and source["status"] in ("verified", "indexed"), source
        assert source["licence_spdx"] == APPROVED_REAL_SOURCES[name].licence_spdx
        assert source["licence_reference"] == APPROVED_REAL_SOURCES[name].licence_reference
    for name in ("FastAPI", "Docker"):
        source = registration[name]["source"]
        assert source["enabled"] is False, source
        assert source["status"] == "pending_verification", source
        assert source["licence_spdx"] is None, source
        assert source["versions"][0]["verification_state"] == "pending"

    for name in ACTIVE_ORDER:
        source = registration[name]["source"]
        source_id = source["source_id"]
        existing_snapshots = _check(
            client.get(
                f"/api/v1/sources/{source_id}/snapshots",
                headers=_headers(ingest_token),
            )
        )["items"]
        if existing_snapshots:
            print(f"verifying existing snapshot for {name} ({source_id})...", flush=True)
            snapshot_id = str(existing_snapshots[0]["snapshot_id"])
            duration = 0.0
            with engine.begin() as connection:
                rows = (
                    connection.execute(
                        text(
                            "SELECT ji.state, count(*) AS count FROM job_item ji "
                            "JOIN snapshot s ON s.job_id = ji.job_id "
                            "WHERE s.snapshot_id = :snap GROUP BY ji.state"
                        ),
                        {"snap": snapshot_id},
                    )
                    .mappings()
                    .all()
                )
            item_summary = {str(row["state"]): int(row["count"]) for row in rows}
            sync_result = {
                "snapshot_id": snapshot_id,
                "status": "indexed",
                "unchanged": False,
                "items": [],
            }
        else:
            print(f"syncing {name} ({source_id})...", flush=True)
            started = datetime.now(UTC)
            sync_result = _sync(client, ingest_token, source_id)
            duration = (datetime.now(UTC) - started).total_seconds()
            item_summary = _summarise_items(sync_result.get("items", []))
        if sync_result.get("status") != "indexed":
            raise AssertionError(f"{name} sync status {sync_result.get('status')}: {sync_result}")
        snapshot = _check(
            client.get(
                f"/api/v1/snapshots/{sync_result['snapshot_id']}",
                headers=_headers(ingest_token),
            )
        )
        with engine.begin() as connection:
            audit = (
                connection.execute(
                    text(
                        "SELECT version_ids FROM audit_event WHERE tenant_id = :t "
                        "AND action = 'source.snapshot.created' AND object_id = :snap"
                    ),
                    {"t": TENANT, "snap": sync_result["snapshot_id"]},
                )
                .mappings()
                .first()
            )
            approval_row = (
                connection.execute(
                    text("SELECT state FROM approval_request WHERE approval_id = :id"),
                    {"id": str((audit or {}).get("version_ids", {}).get("approval_id"))},
                )
                .mappings()
                .first()
            )
            staging = (
                connection.execute(
                    text(
                        "SELECT content_digest, fetch_status FROM snapshot_page "
                        "WHERE snapshot_id = :s ORDER BY canonical_url"
                    ),
                    {"s": sync_result["snapshot_id"]},
                )
                .mappings()
                .all()
            )
        assert audit is not None
        manifest_key = str(audit["version_ids"]["manifest_object_key"])
        manifest_bytes = store.get_bytes(manifest_key)
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        (EVIDENCE_DIR / "manifests" / f"{name.lower()}.json").write_bytes(manifest_bytes)
        recomputed = _manifest_digest(manifest)
        if recomputed != snapshot["manifest_digest"]:
            raise AssertionError(
                f"{name} manifest digest mismatch: {recomputed} != {snapshot['manifest_digest']}"
            )
        if len(manifest["pages"]) != snapshot["page_count"]:
            raise AssertionError(f"{name} manifest page count mismatch")
        if len(manifest["pages"]) > SNAPSHOT_MAX_PAGES:
            raise AssertionError(f"{name} exceeded page limit")
        if len(manifest["pages"]) != len(staging):
            raise AssertionError(f"{name} snapshot_page count mismatch")
        manifest_digests = {page["canonical_url"]: page["digest"] for page in manifest["pages"]}
        if not manifest_digests:
            raise AssertionError(f"{name} manifest has no page digests")
        for page in manifest["pages"]:
            if page["mime_type"] not in ALLOWED_CONTENT_TYPES:
                raise AssertionError(f"{name} disallowed content type {page['mime_type']}")
            if page["size_bytes"] > SNAPSHOT_MAX_PAGE_BYTES:
                raise AssertionError(f"{name} page exceeds per-page limit")
            if not page["canonical_url"].startswith("https://"):
                raise AssertionError(f"{name} page URL not HTTPS")
        total_bytes = sum(int(page["size_bytes"]) for page in manifest["pages"])
        if total_bytes > SNAPSHOT_MAX_TOTAL_BYTES:
            raise AssertionError(f"{name} exceeded total byte limit")
        digest_set = {page["digest"] for page in manifest["pages"]}
        if any(str(row["content_digest"]) not in digest_set for row in staging):
            raise AssertionError(f"{name} snapshot_page digest missing from manifest")
        if any(str(row["fetch_status"]) != "ok" for row in staging):
            raise AssertionError(f"{name} has non-ok fetch status")
        if manifest["licence"]["spdx"] != APPROVED_REAL_SOURCES[name].licence_spdx:
            raise AssertionError(f"{name} manifest licence mismatch")
        if manifest["licence"]["reference"] != APPROVED_REAL_SOURCES[name].licence_reference:
            raise AssertionError(f"{name} manifest licence reference mismatch")
        if not manifest["artefacts"]:
            raise AssertionError(f"{name} manifest has no licence artefacts")
        approval_id_in_audit = str(audit["version_ids"]["approval_id"])
        if registration[name]["change"] is not None:
            if approval_id_in_audit != str(registration[name]["change"]["approval_id"]):
                raise AssertionError(f"{name} snapshot audit not bound to approval")
        elif approval_row is None or approval_row["state"] != "approved":
            raise AssertionError(f"{name} snapshot audit approval is not approved")
        counts = _db_counts(engine, source_id, sync_result["snapshot_id"])
        if counts["provenance_rows"] != snapshot["page_count"]:
            raise AssertionError(f"{name} provenance count mismatch: {counts}")
        if counts["chunks"] <= 0:
            raise AssertionError(f"{name} produced no chunks")
        source_after = _check(
            client.get(f"/api/v1/sources/{source_id}", headers=_headers(ingest_token))
        )
        if source_after["status"] != "indexed":
            raise AssertionError(f"{name} source status is {source_after['status']}")
        evidence["sources"][name] = {
            "source_id": source_id,
            "version_label": APPROVED_REAL_SOURCES[name].version_label,
            "commit_sha": APPROVED_REAL_SOURCES[name].commit_sha,
            "licence_spdx": source_after["licence_spdx"],
            "licence_reference": source_after["licence_reference"],
            "licence_verified_at": source_after["licence_verified_at"],
            "version_snapshot_date": source_after["versions"][0]["snapshot_date"],
            "sync_duration_seconds": round(duration, 2),
            "sync_status": sync_result["status"],
            "snapshot_id": sync_result["snapshot_id"],
            "snapshot_status": snapshot["status"],
            "page_count": snapshot["page_count"],
            "discovered_page_count": manifest["discovered_page_count"],
            "truncated": manifest["truncated"],
            "total_bytes": total_bytes,
            "manifest_digest": snapshot["manifest_digest"],
            "manifest_object_key": manifest_key,
            "manifest_digest_verified": True,
            "item_summary": item_summary,
            "db_counts": counts,
            "artefacts": [
                {
                    "name": artefact["name"],
                    "canonical_url": artefact["canonical_url"],
                    "digest": artefact["digest"],
                }
                for artefact in manifest["artefacts"]
            ],
            "status_after_sync": source_after["status"],
        }
        print(
            f"  {name}: pages={snapshot['page_count']} items={item_summary} "
            f"chunks={counts['chunks']} duration={duration:.1f}s",
            flush=True,
        )

    # Unchanged manual re-synchronisation (duplicate handling, zero new chunks).
    print("verifying unchanged re-sync for all three active sources...", flush=True)
    for name in ACTIVE_ORDER:
        source_id = registration[name]["source"]["source_id"]
        before = evidence["sources"][name]["db_counts"]
        started = datetime.now(UTC)
        resync = _sync(client, ingest_token, source_id)
        duration = (datetime.now(UTC) - started).total_seconds()
        after = _db_counts(engine, source_id, evidence["sources"][name]["snapshot_id"])
        if not resync.get("unchanged"):
            raise AssertionError(f"{name} re-sync was not unchanged: {resync.get('status')}")
        if resync.get("job_id") is not None:
            raise AssertionError(f"{name} unchanged re-sync created a job")
        if after["chunks"] != before["chunks"] or after["documents"] != before["documents"]:
            raise AssertionError(f"{name} unchanged re-sync changed chunk/document counts")
        with engine.begin() as connection:
            snapshot_count = int(
                connection.execute(
                    text("SELECT count(*) FROM snapshot WHERE source_id = :src"),
                    {"src": source_id},
                ).scalar_one()
            )
        evidence["sources"][name]["unchanged_resync"] = {
            "unchanged": True,
            "duration_seconds": round(duration, 2),
            "job_id": None,
            "chunks_before": before["chunks"],
            "chunks_after": after["chunks"],
            "documents_before": before["documents"],
            "documents_after": after["documents"],
            "snapshot_count": snapshot_count,
        }
        print(
            f"  {name}: unchanged=True chunks={after['chunks']} "
            f"snapshots={snapshot_count} duration={duration:.1f}s",
            flush=True,
        )

    print("verifying unified answering citations for each active source...", flush=True)
    evidence["citations"] = {}
    for name in ACTIVE_ORDER:
        source_id = registration[name]["source"]["source_id"]
        evidence["citations"][name] = _ask_and_verify_citation(
            client, engine, store, owner_token, source_id, name
        )
        print(
            f"  {name}: citation verified {evidence['citations'][name]['citation']['citation_id']}",
            flush=True,
        )

    # Deferred sources remain disabled and cannot be synced.
    print("verifying deferred candidates and security/isolation controls...", flush=True)
    deferred_checks: dict[str, Any] = {}
    for name in ("FastAPI", "Docker"):
        source = registration[name]["source"]
        sync_response = client.post(
            f"/api/v1/sources/{source['source_id']}/sync",
            headers=_headers(ingest_token),
            json={},
        )
        assert sync_response.status_code == 409, sync_response.text
        assert sync_response.json()["error"]["code"] == "source_disabled"
        deferred_checks[name] = {
            "source_id": source["source_id"],
            "enabled": source["enabled"],
            "status": source["status"],
            "licence_spdx": source["licence_spdx"],
            "sync_attempt_status": sync_response.status_code,
            "sync_attempt_code": sync_response.json()["error"]["code"],
        }
    evidence["deferred_sources"] = deferred_checks

    me_ingest = _check(client.get("/api/v1/me", headers=_headers(ingest_token)))
    me_viewer = _check(client.get("/api/v1/me", headers=_headers(viewer_token)))
    me_owner = _check(client.get("/api/v1/me", headers=_headers(owner_token)))
    viewer_sync = client.post(
        f"/api/v1/sources/{registration['PostgreSQL']['source']['source_id']}/sync",
        headers=_headers(viewer_token),
        json={},
    )
    assert viewer_sync.status_code == 403
    viewer_change = client.post(
        "/api/v1/source-registry-changes",
        headers=_headers(viewer_token),
        json={
            "change_type": "disable",
            "source_id": registration["PostgreSQL"]["source"]["source_id"],
            "payload": {"enabled": False},
            "approval_policy_version": POLICY_VERSION,
            "required_approvals": 1,
            "required_roles": [],
            "gate_ids": [GATE_ID],
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        },
    )
    assert viewer_change.status_code == 403
    assert "approve.source_registry_change" not in me_ingest["capabilities"]
    assert "manage_sources" not in me_viewer["capabilities"]
    assert "ask_question" in me_viewer["capabilities"]
    assert "approve.source_registry_change" in me_owner["capabilities"]
    evidence["authorization"] = {
        "owner": {
            "roles": me_owner["roles"],
            "capabilities": me_owner["capabilities"],
            "authorized_kb_ids": me_owner["authorized_kb_ids"],
        },
        "ingestion_service": {
            "capabilities": me_ingest["capabilities"],
            "authorized_kb_ids": me_ingest["authorized_kb_ids"],
            "has_approval_capability": "approve.source_registry_change"
            in me_ingest["capabilities"],
        },
        "viewer": {
            "roles": me_viewer["roles"],
            "capabilities": me_viewer["capabilities"],
            "authorized_kb_ids": me_viewer["authorized_kb_ids"],
            "sync_attempt_status": viewer_sync.status_code,
            "sync_attempt_code": viewer_sync.json()["error"]["code"],
            "registry_change_attempt_status": viewer_change.status_code,
        },
    }

    isolation: dict[str, int] = {}
    for table in ("source", "knowledge_base", "snapshot", "document_provenance"):
        with engine.begin() as connection:
            connection.execute(
                text("SELECT set_config('app.tenant_id', 'tenant_iter006_unrelated', true)")
            )
            connection.execute(text("SET LOCAL ROLE rag_app"))
            isolation[table] = int(
                connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()
            )
    with engine.begin() as connection:
        rag_eval_checks = {
            "rag_eval_database_exists": bool(
                connection.execute(
                    text("SELECT 1 FROM pg_database WHERE datname = 'rag_eval'")
                ).first()
            ),
            "evaluation_schema_absent_from_main": bool(
                connection.execute(
                    text("SELECT to_regnamespace('evaluation') IS NULL")
                ).scalar_one()
            ),
            "rag_app_can_connect_rag_eval": bool(
                connection.execute(
                    text("SELECT has_database_privilege('rag_app', 'rag_eval', 'CONNECT')")
                ).scalar_one()
            ),
            "rag_approval_writer_can_connect_rag_eval": bool(
                connection.execute(
                    text(
                        "SELECT has_database_privilege('rag_approval_writer', "
                        "'rag_eval', 'CONNECT')"
                    )
                ).scalar_one()
            ),
            "rag_eval_can_connect_rag_eval": bool(
                connection.execute(
                    text("SELECT has_database_privilege('rag_eval', 'rag_eval', 'CONNECT')")
                ).scalar_one()
            ),
            "evaluation_kb_count": int(
                connection.execute(
                    text(
                        "SELECT count(*) FROM knowledge_base "
                        "WHERE data_classification = 'evaluation'"
                    )
                ).scalar_one()
            ),
        }
    assert all(value == 0 for value in isolation.values()), isolation
    assert rag_eval_checks["rag_eval_database_exists"] is True
    assert rag_eval_checks["evaluation_schema_absent_from_main"] is True
    assert rag_eval_checks["rag_app_can_connect_rag_eval"] is False
    assert rag_eval_checks["rag_approval_writer_can_connect_rag_eval"] is False
    assert rag_eval_checks["rag_eval_can_connect_rag_eval"] is True
    assert rag_eval_checks["evaluation_kb_count"] == 0
    evidence["tenant_isolation"] = {
        "unrelated_tenant_visible_rows": isolation,
        "rag_eval_separation": rag_eval_checks,
    }

    registry_export = _check(client.get("/api/v1/sources", headers=_headers(ingest_token)))
    evidence["registry_export"] = registry_export
    (EVIDENCE_DIR / "registry-export.json").write_text(
        json.dumps(registry_export, indent=2, sort_keys=True), encoding="utf-8"
    )
    (EVIDENCE_DIR / "step2-live-verification.json").write_text(
        json.dumps(evidence, indent=2, sort_keys=True), encoding="utf-8"
    )
    engine.dispose()
    client.close()
    print(json.dumps({"evidence": str(EVIDENCE_DIR / "step2-live-verification.json")}, indent=2))


if __name__ == "__main__":
    main()
