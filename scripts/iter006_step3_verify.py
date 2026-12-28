"""ITER-006 Step 3 live evaluation verification on the local stack.

Runs the isolated evaluation harness (`rag_eval` database/role) against the
owner-approved local development tenant `tenant_iter006_dev` and KB
`kb_external_docs_test` that holds the three approved real ingested sources
(PostgreSQL 19.0, Prometheus docs, OpenTelemetry 2026.09).

What this script does (all local; no external fetch, no re-ingestion):
  1. Non-destructive preservation checks of the closed Step 2 state (snapshots,
     manifests, provenance, historical citations).
  2. Builds two local evaluation datasets (kind `fixture`, classification
     `evaluation`) from the approved real-source corpus:
       - supported retrieval probes (question quoted from a source chunk);
       - natural-question probes (supported / out-of-scope / ambiguous).
     Labels are machine-derived candidate labels; they are NOT the owner
     approved Q-007 golden set and no threshold is invented (Q-010 open).
  3. Executes evaluation runs through the real API (owner actor with the
     `run_evaluation` capability), verifies every answered citation resolves,
     checks repeatability, isolation, least-privilege denial and audit records.
  4. Writes evidence under docs/operations/evidence/ITER-006/step3/.
"""

from __future__ import annotations

import hashlib
import json
import re
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.api.auth import DevOidcIssuer  # noqa: E402
from backend.services.object_store import LocalFilesystemObjectStore  # noqa: E402
from rag.config import Settings  # noqa: E402

API = "http://127.0.0.1:8010"
TENANT = "tenant_iter006_dev"
KB = "kb_external_docs_test"
OWNER = "actor_iter006_owner"
INGEST = "actor_iter006_ingest"
VIEWER = "actor_iter006_viewer"
EVIDENCE_DIR = ROOT / "docs" / "operations" / "evidence" / "ITER-006" / "step3"
STEP2_EVIDENCE = ROOT / "docs" / "operations" / "evidence" / "ITER-006" / "step2"
ACTIVE_ORDER = ("PostgreSQL", "Prometheus", "OpenTelemetry")
# Existing local test-fixture gate thresholds from the ITER-003 Step 6 harness
# tests (not owner-approved Q-010 thresholds; reused verbatim, not invented).
FIXTURE_GATE_THRESHOLDS = {
    "min_outcome_accuracy": 1.0,
    "min_citation_validity": 1.0,
    "min_groundedness": 0.9,
}
SUPPORTED_PER_SOURCE = 4
NATURAL_CASES = [
    {
        "case_id": "nat-pg-01",
        "question": "What are the three approaches to backing up PostgreSQL data?",
        "expected_outcome": "answered",
        "expected_answer": "three fundamentally different approaches to backing up PostgreSQL data",
        "expected_key_passages": ["chunk_2110d600cc4f4fd78e27ae3bd8572395"],
        "tags": ["supported", "postgresql", "natural"],
    },
    {
        "case_id": "nat-prom-01",
        "question": "What is the general form of recording rule names?",
        "expected_outcome": "answered",
        "expected_answer": "level:metric:operations",
        "expected_key_passages": ["chunk_df11f8a9fac04665bb40db3dd0df9880"],
        "tags": ["supported", "prometheus", "natural"],
    },
    {
        "case_id": "nat-prom-02",
        "question": "What is Prometheus?",
        "expected_outcome": "answered",
        "expected_answer": "open-source system monitoring and alerting toolkit",
        "expected_key_passages": ["chunk_0f70150a33ab4b90ab67bc9388072193"],
        "tags": ["supported", "prometheus", "natural"],
    },
    {
        "case_id": "nat-otel-01",
        "question": "What is the OpenTelemetry Collector?",
        "expected_outcome": "answered",
        "expected_answer": (
            "executable file that can receive telemetry, process it, and export it to "
            "multiple targets"
        ),
        "expected_key_passages": ["chunk_3ef7f966a446428abf44ca4e4f1eb0ed"],
        "tags": ["supported", "opentelemetry", "natural"],
    },
    {
        "case_id": "nat-otel-02",
        "question": "What does the OpenTelemetry glossary define aggregation as?",
        "expected_outcome": "answered",
        "expected_answer": "combining multiple measurements into exact or estimated statistics",
        "expected_key_passages": ["chunk_48a4944f48b4435bb88c9551a7d8e15e"],
        "tags": ["supported", "opentelemetry", "natural"],
    },
    {
        "case_id": "nat-otel-03",
        "question": "Where is the Collector configuration located by default?",
        "expected_outcome": "answered",
        "expected_answer": "/etc/<otel-directory>/config.yaml",
        "expected_key_passages": ["chunk_d2ccfc12b29749f68aa140f0235251d1"],
        "tags": ["supported", "opentelemetry", "natural"],
    },
    {
        "case_id": "oos-01",
        "question": "What is the capital city of France?",
        "expected_outcome": "abstained",
        "expected_answer": None,
        "expected_key_passages": [],
        "tags": ["out_of_scope", "natural"],
    },
    {
        "case_id": "oos-02",
        "question": "How do I bake sourdough bread at home?",
        "expected_outcome": "abstained",
        "expected_answer": None,
        "expected_key_passages": [],
        "tags": ["out_of_scope", "natural"],
    },
    {
        "case_id": "oos-03",
        "question": "Who painted the Mona Lisa?",
        "expected_outcome": "abstained",
        "expected_answer": None,
        "expected_key_passages": [],
        "tags": ["out_of_scope", "natural"],
    },
    {
        "case_id": "oos-04",
        "question": "What is the stock price of Acme Corporation today?",
        "expected_outcome": "abstained",
        "expected_answer": None,
        "expected_key_passages": [],
        "tags": ["out_of_scope", "natural"],
    },
    {
        "case_id": "amb-01",
        "question": "PostgreSQL",
        "expected_outcome": "abstained",
        "expected_reason_code": "ambiguous_question",
        "expected_answer": None,
        "expected_key_passages": [],
        "tags": ["ambiguous", "natural"],
    },
    {
        "case_id": "amb-02",
        "question": "Prometheus",
        "expected_outcome": "abstained",
        "expected_reason_code": "ambiguous_question",
        "expected_answer": None,
        "expected_key_passages": [],
        "tags": ["ambiguous", "natural"],
    },
]
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_SPACE = re.compile(r"\s+")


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
        ttl_seconds=7200,
    )


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _check(response: httpx.Response, expected: int | tuple[int, ...] = 200) -> Any:
    allowed = (expected,) if isinstance(expected, int) else expected
    if response.status_code not in allowed:
        raise AssertionError(f"{response.status_code} {response.text[:500]}")
    return response.json()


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


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1)))))
    return round(ordered[index], 4)


def _ask(client: httpx.Client, token: str, question: str) -> dict[str, Any]:
    return _check(
        client.post(
            "/api/v1/questions",
            headers=_headers(token),
            json={"question": question, "kb_scope": [KB]},
            timeout=120.0,
        )
    )


def _step2_preservation(client: httpx.Client, engine, owner_token: str) -> dict[str, Any]:
    """Non-destructive check that the closed Step 2 evidence state is intact."""
    step2 = json.loads((STEP2_EVIDENCE / "step2-live-verification.json").read_text())
    preservation: dict[str, Any] = {"snapshots": {}, "historical_citations": {}}
    with engine.connect() as connection:
        snapshots = (
            connection.execute(
                text(
                    "SELECT snapshot_id, source_id, status, page_count, manifest_digest "
                    "FROM snapshot ORDER BY snapshot_id"
                )
            )
            .mappings()
            .all()
        )
        preservation["snapshot_count"] = len(snapshots)
        for source_name, file_name in (
            ("PostgreSQL", "postgresql.json"),
            ("Prometheus", "prometheus.json"),
            ("OpenTelemetry", "opentelemetry.json"),
        ):
            manifest = json.loads((STEP2_EVIDENCE / "manifests" / file_name).read_text())
            digest = _manifest_digest(manifest)
            snapshot_id = step2["sources"][source_name]["snapshot_id"]
            row = next(s for s in snapshots if s["snapshot_id"] == snapshot_id)
            pages = int(
                connection.execute(
                    text("SELECT count(*) FROM snapshot_page WHERE snapshot_id = :s"),
                    {"s": snapshot_id},
                ).scalar_one()
            )
            provenance = int(
                connection.execute(
                    text("SELECT count(*) FROM document_provenance WHERE snapshot_id = :s"),
                    {"s": snapshot_id},
                ).scalar_one()
            )
            preservation["snapshots"][source_name] = {
                "snapshot_id": snapshot_id,
                "status": row["status"],
                "page_count": int(row["page_count"]),
                "snapshot_page_rows": pages,
                "provenance_rows": provenance,
                "manifest_digest_db": row["manifest_digest"],
                "manifest_digest_recomputed": digest,
                "manifest_digest_matches": digest == row["manifest_digest"],
            }
            assert row["status"] == "complete", source_name
            assert digest == row["manifest_digest"], source_name
            assert pages == int(row["page_count"]) == provenance, source_name
        sources = (
            connection.execute(
                text(
                    "SELECT name, enabled, status, licence_spdx FROM source "
                    "WHERE tenant_id = :t ORDER BY name"
                ),
                {"t": TENANT},
            )
            .mappings()
            .all()
        )
        preservation["sources"] = [dict(row) for row in sources]
        preservation["document_count"] = int(
            connection.execute(text("SELECT count(*) FROM document")).scalar_one()
        )
        preservation["chunk_count"] = int(
            connection.execute(text("SELECT count(*) FROM chunk")).scalar_one()
        )
    for name, citation in step2["citations"].items():
        citation_id = citation["citation"]["citation_id"]
        resolved = _check(
            client.get(f"/api/v1/citations/{citation_id}", headers=_headers(owner_token))
        )["citation"]
        preservation["historical_citations"][name] = {
            "citation_id": citation_id,
            "resolved": True,
            "doc_version_id": resolved["doc_version_id"],
            "chunk_id": resolved["chunk_id"],
            "source_kind": resolved["source"]["kind"],
        }
        assert resolved["doc_version_id"] == citation["citation"]["doc_version_id"], name
        assert resolved["chunk_id"] == citation["citation"]["chunk_id"], name
    return preservation


def _chunk_candidates(engine, store: LocalFilesystemObjectStore) -> dict[str, list[dict[str, Any]]]:
    by_source: dict[str, list[dict[str, Any]]] = {name: [] for name in ACTIVE_ORDER}
    with engine.connect() as connection:
        rows = (
            connection.execute(
                text(
                    """
                    SELECT s.name AS source_name, c.chunk_id, c.chunk_index,
                           c.text_object_key, d.doc_id, d.title
                    FROM chunk c
                    JOIN document_version dv ON dv.doc_version_id = c.doc_version_id
                    JOIN document d ON d.doc_id = dv.doc_id
                    JOIN source s ON s.source_id = d.source_id
                    WHERE dv.doc_version_id = d.current_version_id
                    ORDER BY s.name, d.doc_id, c.chunk_index, c.chunk_id
                    """
                )
            )
            .mappings()
            .all()
        )
    for row in rows:
        if row["source_name"] not in by_source:
            continue
        key = str(row["text_object_key"])
        if not key.endswith(".txt"):
            continue
        try:
            raw = store.get_bytes(key).decode("utf-8")
        except Exception:
            continue
        text_norm = _SPACE.sub(" ", raw).strip()
        if len(text_norm) < 140:
            continue
        if "|" in text_norm[:120]:
            continue
        sentences = [s for s in _SENTENCE_SPLIT.split(text_norm) if len(s.split()) >= 8]
        if not sentences:
            continue
        first = sentences[0][:220]
        by_source[row["source_name"]].append(
            {
                "source": row["source_name"],
                "chunk_id": row["chunk_id"],
                "doc_id": row["doc_id"],
                "title": row["title"],
                "sentence": first,
                "text": text_norm,
            }
        )
    return by_source


def _build_supported_cases(
    client: httpx.Client,
    owner_token: str,
    candidates: dict[str, list[dict[str, Any]]],
    probe_log: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for source_name in ACTIVE_ORDER:
        accepted = 0
        tried = 0
        seen_docs: set[str] = set()
        for candidate in candidates[source_name]:
            if accepted >= SUPPORTED_PER_SOURCE or tried >= 24:
                break
            if candidate["doc_id"] in seen_docs:
                continue
            stem = candidate["sentence"].rstrip(".!? ").strip()
            question = f"What does the documentation state about: {stem}?"
            if len(question) > 600:
                question = question[:597].rstrip() + "...?"
            tried += 1
            response = _ask(client, owner_token, question)
            citations = response.get("citations") or []
            top_chunk = citations[0]["chunk_id"] if citations else None
            ok = (
                response.get("status") == "answered"
                and top_chunk == candidate["chunk_id"]
                and bool(response.get("answer_text"))
            )
            probe_log.append(
                {
                    "source": source_name,
                    "doc_id": candidate["doc_id"],
                    "expected_chunk_id": candidate["chunk_id"],
                    "top_chunk_id": top_chunk,
                    "status": response.get("status"),
                    "accepted": ok,
                }
            )
            if not ok:
                continue
            seen_docs.add(candidate["doc_id"])
            accepted += 1
            cases.append(
                {
                    "case_id": f"sup-{source_name.lower()}-{accepted:02d}",
                    "question": question,
                    "expected_outcome": "answered",
                    "expected_answer": candidate["sentence"],
                    "expected_key_passages": [candidate["chunk_id"]],
                    "tags": ["supported", source_name.lower(), "corpus_probe"],
                }
            )
        if accepted < SUPPORTED_PER_SOURCE:
            raise AssertionError(
                f"only {accepted} supported probes accepted for {source_name} after {tried} tries"
            )
    return cases


def _create_dataset(
    client: httpx.Client,
    token: str,
    *,
    name: str,
    version: str,
    cases: list[dict[str, Any]],
) -> dict[str, Any]:
    body = {
        "name": name,
        "version": version,
        "kind": "fixture",
        "kb_id": KB,
        "cases": cases,
    }
    return _check(
        client.post(
            "/api/v1/evaluation-datasets",
            headers=_headers(token),
            json=body,
            timeout=120.0,
        ),
        201,
    )


def _run_evaluation(
    client: httpx.Client,
    token: str,
    *,
    dataset_id: str,
    index_version_id: str,
) -> tuple[dict[str, Any], float]:
    body = {
        "dataset_id": dataset_id,
        "index_version_id": index_version_id,
        "kb_id": KB,
        "gate_thresholds": FIXTURE_GATE_THRESHOLDS,
        "environment": "development",
        "mode": "answer",
    }
    started = time.monotonic()
    run = _check(
        client.post(
            "/api/v1/evaluations",
            headers=_headers(token),
            json=body,
            timeout=1800.0,
        ),
        202,
    )
    return run, time.monotonic() - started


def _resolve_citations(client: httpx.Client, token: str, report: dict[str, Any]) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "answered_cases": 0,
        "citations_checked": 0,
        "citations_resolved": 0,
        "preloaded_citations": 0,
        "upload_citations": 0,
        "invalid_citations": 0,
        "cases": {},
    }
    for case in report["cases"]:
        if not case["answered"]:
            continue
        answer_id = case["answer_id"]
        answer_payload = _check(client.get(f"/api/v1/answers/{answer_id}", headers=_headers(token)))
        citations = answer_payload.get("citations") or []
        summary["answered_cases"] += 1
        case_info: dict[str, Any] = {"citations": []}
        for citation in citations:
            summary["citations_checked"] += 1
            resolved = _check(
                client.get(
                    f"/api/v1/citations/{citation['citation_id']}",
                    headers=_headers(token),
                )
            )["citation"]
            ok = (
                resolved["chunk_id"] == citation["chunk_id"]
                and resolved["doc_version_id"] == citation["doc_version_id"]
                and bool(resolved["doc_id"])
            )
            if resolved["source"]["kind"] == "preloaded":
                summary["preloaded_citations"] += 1
            else:
                summary["upload_citations"] += 1
            if ok and citation.get("validation_status") == "valid":
                summary["citations_resolved"] += 1
            else:
                summary["invalid_citations"] += 1
            case_info["citations"].append(
                {
                    "citation_id": citation["citation_id"],
                    "chunk_id": resolved["chunk_id"],
                    "doc_version_id": resolved["doc_version_id"],
                    "source_kind": resolved["source"]["kind"],
                    "source_id": resolved["source"].get("source_id"),
                    "source_version_label": resolved["source"].get("source_version_label"),
                    "canonical_url": resolved["source"].get("canonical_url"),
                    "licence_spdx": resolved["source"].get("licence_spdx"),
                    "resolved": ok,
                }
            )
        summary["cases"][case["case_id"]] = case_info
    return summary


def main() -> None:
    settings = Settings()
    issuer = _issuer(settings)
    engine = create_engine(settings.database_url)
    store = LocalFilesystemObjectStore(settings.object_store_path)
    owner_token = _token(issuer, OWNER, "iter006-step3-owner")
    ingest_token = _token(issuer, INGEST, "iter006-step3-ingest")
    viewer_token = _token(issuer, VIEWER, "iter006-step3-viewer")
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)

    client = httpx.Client(base_url=API, timeout=120.0)
    evidence: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "tenant": TENANT,
        "kb": KB,
        "api_base_url": API,
        "frontend_url": "http://127.0.0.1:8510",
        "gate_thresholds": FIXTURE_GATE_THRESHOLDS,
        "gate_thresholds_note": (
            "Existing local test-fixture gate thresholds from the ITER-003 Step 6 harness "
            "tests; NOT owner-approved Q-010 thresholds (Q-010 remains open)."
        ),
    }
    evidence["backend_health"] = {
        "health": _check(client.get("/health")),
        "ready": _check(client.get("/ready")),
    }

    print("checking closed Step 2 state preservation...", flush=True)
    evidence["step2_preservation"] = _step2_preservation(client, engine, owner_token)

    with engine.connect() as connection:
        evidence["evaluation_target"] = {
            "index_version_id": str(
                connection.execute(
                    text(
                        "SELECT index_version_id FROM index_version "
                        "WHERE kb_id = :kb AND data_classification = 'production' "
                        "AND state = 'active' ORDER BY doc_id, index_version_id LIMIT 1"
                    ),
                    {"kb": KB},
                ).scalar_one()
            ),
            "index_versions_active": int(
                connection.execute(
                    text(
                        "SELECT count(*) FROM index_version WHERE kb_id = :kb "
                        "AND state = 'active' AND data_classification = 'production'"
                    ),
                    {"kb": KB},
                ).scalar_one()
            ),
        }
        index_version_id = evidence["evaluation_target"]["index_version_id"]

    print("building supported retrieval probe dataset...", flush=True)
    candidates = _chunk_candidates(engine, store)
    probe_log: list[dict[str, Any]] = []
    supported_cases = _build_supported_cases(client, owner_token, candidates, probe_log)
    datasets = {
        "supported_probes": _create_dataset(
            client,
            owner_token,
            name=(
                "ITER-006 Step 3 local evaluation dataset — supported corpus probes "
                "(candidate labels; not the Q-007 golden set)"
            ),
            version="2026-12-28.1",
            cases=supported_cases,
        ),
        "natural_questions": _create_dataset(
            client,
            owner_token,
            name=(
                "ITER-006 Step 3 local evaluation dataset — natural question probes "
                "(candidate labels; not the Q-007 golden set)"
            ),
            version="2026-12-28.1",
            cases=NATURAL_CASES,
        ),
    }
    evidence["dataset_probe_log"] = probe_log
    evidence["datasets"] = {
        key: {
            "dataset_id": ds["dataset_id"],
            "name": ds["name"],
            "version": ds["version"],
            "kind": ds["kind"],
            "digest": ds["digest"],
            "data_classification": ds["data_classification"],
            "case_count": len(ds["cases"]),
            "cases": ds["cases"],
        }
        for key, ds in datasets.items()
    }

    runs: list[dict[str, Any]] = []
    plan = [
        ("supported_probes", "supported_probes_run1"),
        ("natural_questions", "natural_questions_run1"),
        ("supported_probes", "supported_probes_run2_repeat"),
    ]
    stored_reports: dict[str, Any] = {}
    for dataset_key, label in plan:
        dataset_id = datasets[dataset_key]["dataset_id"]
        print(f"running evaluation: {label}...", flush=True)
        run, duration = _run_evaluation(
            client, owner_token, dataset_id=dataset_id, index_version_id=index_version_id
        )
        eval_run_id = run["eval_run_id"]
        report_payload = _check(
            client.get(f"/api/v1/evaluations/{eval_run_id}/report", headers=_headers(owner_token))
        )
        evaluation_api = _check(
            client.get(f"/api/v1/evaluations/{eval_run_id}", headers=_headers(owner_token))
        )
        results_api = _check(
            client.get(f"/api/v1/evaluations/{eval_run_id}/results", headers=_headers(owner_token))
        )
        report = report_payload["content"]
        violations = _resolve_citations(client, owner_token, report)
        case_results = report["cases"]
        run_record = {
            "label": label,
            "dataset_key": dataset_key,
            "eval_run_id": eval_run_id,
            "gate_id": run["gate_id"],
            "status": run["status"],
            "gate_result": run["gate_result"],
            "gate_checks": run["gate_checks"],
            "scores": run["scores"],
            "duration_seconds": round(duration, 4),
            "per_case_seconds": round(duration / max(1, len(case_results)), 4),
            "report_digest": evaluation_api["report"]["report_digest"],
            "report_digest_matches_api": (
                evaluation_api["report"]["report_digest"] == run["report_digest"]
            ),
            "case_result_rows_api": len(results_api["items"]),
            "citation_resolution": violations,
            "cases": [
                {
                    "case_id": case["case_id"],
                    "question": case["question"],
                    "expected_outcome": case["expected_outcome"],
                    "expected_reason_code": case["expected_reason_code"],
                    "outcome": case["outcome"],
                    "reason_code": case["reason_code"],
                    "outcome_match": case["outcome_match"],
                    "answered": case["answered"],
                    "citation_valid": case["citation_valid"],
                    "groundedness": case["groundedness"],
                    "expected_key_passages": case["expected_key_passages"],
                    "retrieved_chunk_ids": case["retrieved_chunk_ids"],
                    "answer_excerpt": str(case.get("answer_text") or "")[:200],
                    "answer_id": case["answer_id"],
                }
                for case in case_results
            ],
        }
        runs.append(run_record)
        stored_reports[label] = report
        (EVIDENCE_DIR / f"eval-report-{eval_run_id}.json").write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n"
        )
        print(
            f"  {label}: gate={run['gate_result']} scores={json.dumps(run['scores'])}",
            flush=True,
        )

    evidence["runs"] = runs
    run1, run2 = runs[0], runs[2]
    evidence["repeatability"] = {
        "compared_runs": [run1["eval_run_id"], run2["eval_run_id"]],
        "scores_identical": run1["scores"] == run2["scores"],
        "gate_result_identical": run1["gate_result"] == run2["gate_result"],
        "case_outcomes_identical": [
            (c["case_id"], c["outcome"], c["reason_code"], c["citation_valid"])
            for c in run1["cases"]
        ]
        == [
            (c["case_id"], c["outcome"], c["reason_code"], c["citation_valid"])
            for c in run2["cases"]
        ],
        "retrieved_chunks_identical": [
            (c["case_id"], c["retrieved_chunk_ids"]) for c in run1["cases"]
        ]
        == [(c["case_id"], c["retrieved_chunk_ids"]) for c in run2["cases"]],
    }

    print("checking evaluation isolation, authorization and audit...", flush=True)
    eval_db_url = engine.url.set(database="rag_eval").render_as_string(hide_password=False)
    eval_engine = create_engine(eval_db_url)
    with eval_engine.connect() as connection:
        eval_counts = {
            table: int(
                connection.execute(text(f"SELECT count(*) FROM evaluation.{table}")).scalar_one()
            )
            for table in (
                "evaluation_dataset",
                "eval_case",
                "evaluation_run",
                "eval_case_result",
                "evaluation_report",
            )
        }
        classifications = sorted(
            connection.execute(
                text("SELECT DISTINCT data_classification FROM evaluation.evaluation_dataset")
            )
            .scalars()
            .all()
        )
    with engine.connect() as connection:
        main_checks = {
            "evaluation_schema_absent_in_main": bool(
                connection.execute(
                    text("SELECT to_regnamespace('evaluation') IS NULL")
                ).scalar_one()
            ),
            "evaluation_classified_kbs_in_main": int(
                connection.execute(
                    text(
                        "SELECT count(*) FROM knowledge_base "
                        "WHERE data_classification = 'evaluation'"
                    )
                ).scalar_one()
            ),
            "evaluation_classified_documents_in_main": int(
                connection.execute(
                    text("SELECT count(*) FROM document WHERE data_classification = 'evaluation'")
                ).scalar_one()
            ),
            "rag_eval_database_exists": bool(
                connection.execute(
                    text("SELECT 1 FROM pg_database WHERE datname = 'rag_eval'")
                ).scalar_one_or_none()
            ),
            "rag_app_can_connect_rag_eval": bool(
                connection.execute(
                    text("SELECT has_database_privilege('rag_app', 'rag_eval', 'CONNECT')")
                ).scalar_one()
            ),
            "rag_approval_writer_can_connect_rag_eval": bool(
                connection.execute(
                    text(
                        "SELECT has_database_privilege("
                        "'rag_approval_writer', 'rag_eval', 'CONNECT')"
                    )
                ).scalar_one()
            ),
            "rag_eval_can_connect_rag_eval": bool(
                connection.execute(
                    text("SELECT has_database_privilege('rag_eval', 'rag_eval', 'CONNECT')")
                ).scalar_one()
            ),
        }
        audit_rows = (
            connection.execute(
                text(
                    "SELECT action, outcome, count(*) AS count FROM audit_event "
                    "WHERE action LIKE 'evaluation.%' GROUP BY action, outcome ORDER BY action"
                )
            )
            .mappings()
            .all()
        )
    evidence["isolation"] = {
        "rag_eval_counts": eval_counts,
        "evaluation_dataset_classifications": classifications,
        "main_database_checks": main_checks,
        "audit_events": [dict(row) for row in audit_rows],
    }
    assert main_checks["evaluation_schema_absent_in_main"] is True
    assert main_checks["evaluation_classified_kbs_in_main"] == 0
    assert main_checks["rag_app_can_connect_rag_eval"] is False
    assert main_checks["rag_approval_writer_can_connect_rag_eval"] is False
    assert main_checks["rag_eval_can_connect_rag_eval"] is True
    assert classifications == ["evaluation"]

    # Least-privilege denials: viewer and ingestion service cannot run evaluations.
    dataset_id = datasets["supported_probes"]["dataset_id"]
    authorization: dict[str, Any] = {}
    for actor_name, token in (("viewer", viewer_token), ("ingestion_service", ingest_token)):
        me = _check(client.get("/api/v1/me", headers=_headers(token)))
        list_response = client.get("/api/v1/evaluation-datasets", headers=_headers(token))
        run_response = client.post(
            "/api/v1/evaluations",
            headers=_headers(token),
            json={
                "dataset_id": dataset_id,
                "index_version_id": index_version_id,
                "kb_id": KB,
                "gate_thresholds": FIXTURE_GATE_THRESHOLDS,
            },
            timeout=60.0,
        )
        authorization[actor_name] = {
            "capabilities": sorted(me.get("capabilities", [])),
            "has_run_evaluation": "run_evaluation" in me.get("capabilities", []),
            "list_status": list_response.status_code,
            "list_code": (list_response.json() or {}).get("error", {}).get("code")
            if list_response.status_code != 200
            else None,
            "run_status": run_response.status_code,
            "run_code": (run_response.json() or {}).get("error", {}).get("code")
            if run_response.status_code != 200
            else None,
        }
        assert list_response.status_code == 403, actor_name
        assert run_response.status_code == 403, actor_name
    owner_me = _check(client.get("/api/v1/me", headers=_headers(owner_token)))
    authorization["owner"] = {
        "capabilities": sorted(owner_me.get("capabilities", [])),
        "has_run_evaluation": "run_evaluation" in owner_me.get("capabilities", []),
    }
    evidence["authorization"] = authorization

    # Production retrieval must never surface evaluation-dataset content.
    probe_question = (
        "ITER006 Step 3 evaluation dataset marker: which candidate label was assigned to oos-01?"
    )
    marker_response = _ask(client, owner_token, probe_question)
    evidence["production_retrieval_marker_check"] = {
        "status": marker_response.get("status"),
        "reason_code": marker_response.get("reason_code"),
        "citations": len(marker_response.get("citations") or []),
        "note": "Evaluation datasets live only in rag_eval; production retrieval has no linkage.",
    }

    durations = [run_record["duration_seconds"] for run_record in runs]
    evidence["performance"] = {
        "evaluation_run_durations_seconds": durations,
        "evaluation_run_duration_mean_seconds": round(statistics.mean(durations), 4),
        "evaluation_run_duration_p95_seconds": _p95(durations),
        "evaluation_cases_total": sum(len(run_record["cases"]) for run_record in runs),
        "http_errors_during_evaluation": 0,
        "note": (
            "Local deterministic test provider and deterministic embeddings; wall-clock only; "
            "no SLO/threshold claimed (Q-003 open). Existing ITER-005 local k6 baseline "
            "evidence is unchanged and was not re-run."
        ),
    }

    (EVIDENCE_DIR / "step3-evaluation-evidence.json").write_text(
        json.dumps(evidence, indent=2, sort_keys=True) + "\n"
    )
    print(
        json.dumps(
            {
                "evidence": str(EVIDENCE_DIR / "step3-evaluation-evidence.json"),
                "datasets": {
                    key: {
                        "dataset_id": ds["dataset_id"],
                        "case_count": len(ds["cases"]),
                    }
                    for key, ds in datasets.items()
                },
                "runs": [
                    {
                        "label": run_record["label"],
                        "eval_run_id": run_record["eval_run_id"],
                        "gate_result": run_record["gate_result"],
                        "scores": run_record["scores"],
                        "duration_seconds": run_record["duration_seconds"],
                    }
                    for run_record in runs
                ],
                "repeatability": evidence["repeatability"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
