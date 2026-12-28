"""Step 6 isolated evaluation harness: datasets, runs, metrics, reports, gate_result."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, text

from backend.api.context import scoped_connection
from backend.db.audit import append_audit_event
from backend.services.answering import AnsweringService
from backend.services.object_store import ObjectStore, sha256_hex
from backend.services.retrieval import content_tokens


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return str(value.isoformat()).replace("+00:00", "Z")
    return str(value)


def _token_overlap(answer: str, expected: str | None) -> float:
    if not expected:
        return 1.0 if answer.strip() else 0.0
    expected_tokens = content_tokens(expected)
    if not expected_tokens:
        return 1.0
    answer_tokens = content_tokens(answer)
    return round(len(expected_tokens & answer_tokens) / len(expected_tokens), 6)


class EvaluationService:
    def __init__(
        self,
        engine: Engine,
        eval_engine: Engine,
        object_store: ObjectStore,
        answering: AnsweringService,
    ) -> None:
        self.engine = engine
        self.eval_engine = eval_engine
        self.object_store = object_store
        self.answering = answering

    def _store_eval_object(
        self,
        tenant_id: str,
        actor_id: str,
        data: bytes,
        suffix: str,
    ) -> tuple[str, str]:
        key = f"tenant/{tenant_id}/evaluation/{suffix}"
        digest = sha256_hex(data)
        self.object_store.put_bytes(key, data)
        with scoped_connection(self.engine, tenant_id, "rag_eval") as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO stored_object (
                        object_key, scope, tenant_id, digest_alg, digest, size_bytes,
                        content_type, encryption_policy, encryption_key_id,
                        encryption_key_version, created_by
                    ) VALUES (
                        :object_key, 'tenant', :tenant_id, 'sha256', :digest, :size_bytes,
                        'application/json', 'local_dev_only', 'local-dev', 'v1', :created_by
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
        return key, digest

    def create_dataset(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        name: str,
        version: str,
        kind: str,
        kb_id: str | None,
        cases: list[dict[str, Any]],
    ) -> dict[str, Any]:
        if kind not in ("fixture", "golden", "benchmark"):
            raise ValueError("kind must be fixture, golden or benchmark")
        if not cases:
            raise ValueError("dataset must contain at least one case")
        if kb_id:
            with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
                kb = connection.execute(
                    text(
                        "SELECT kb_id FROM knowledge_base WHERE kb_id = :kb_id "
                        "AND tenant_id = :tenant_id AND data_classification = 'production'"
                    ),
                    {"kb_id": kb_id, "tenant_id": tenant_id},
                ).scalar_one_or_none()
                if kb is None:
                    raise ValueError("unknown_production_kb")
        dataset_id = _new_id("ds")
        normalized_cases = []
        for index, case in enumerate(cases):
            case_id = str(case.get("case_id") or f"case_{index + 1:03d}")
            normalized_cases.append(
                {
                    "case_id": case_id,
                    "question": str(case["question"]),
                    "expected_outcome": str(case.get("expected_outcome", "answered")),
                    "expected_answer": case.get("expected_answer"),
                    "expected_reason_code": case.get("expected_reason_code"),
                    "expected_key_passages": list(case.get("expected_key_passages") or []),
                    "tags": list(case.get("tags") or []),
                }
            )
        payload = {
            "dataset_id": dataset_id,
            "kb_id": kb_id,
            "kind": kind,
            "name": name,
            "version": version,
            "data_classification": "evaluation",
            "cases": normalized_cases,
        }
        payload_bytes = json.dumps(payload, sort_keys=True).encode("utf-8")
        digest = sha256_hex(payload_bytes)
        payload_key, _ = self._store_eval_object(
            tenant_id, actor_id, payload_bytes, f"datasets/{dataset_id}.json"
        )
        with scoped_connection(self.eval_engine, tenant_id, "rag_eval") as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO evaluation.evaluation_dataset (
                        dataset_id, tenant_id, kind, name, version, digest,
                        data_classification, payload_object_key, created_by
                    ) VALUES (
                        :dataset_id, :tenant_id, :kind, :name, :version, :digest,
                        'evaluation', :payload_key, :created_by
                    )
                    """
                ),
                {
                    "dataset_id": dataset_id,
                    "tenant_id": tenant_id,
                    "kind": kind,
                    "name": name,
                    "version": version,
                    "digest": digest,
                    "payload_key": payload_key,
                    "created_by": actor_id,
                },
            )
            for case in normalized_cases:
                connection.execute(
                    text(
                        """
                        INSERT INTO evaluation.eval_case (
                            case_id, dataset_id, question, expected_outcome,
                            expected_answer, expected_reason_code,
                            expected_key_passages, tags
                        ) VALUES (
                            :case_id, :dataset_id, :question, :expected_outcome,
                            :expected_answer, :expected_reason_code,
                            CAST(:expected_key_passages AS jsonb), CAST(:tags AS jsonb)
                        )
                        """
                    ),
                    {
                        "case_id": case["case_id"],
                        "dataset_id": dataset_id,
                        "question": case["question"],
                        "expected_outcome": case["expected_outcome"],
                        "expected_answer": case["expected_answer"],
                        "expected_reason_code": case["expected_reason_code"],
                        "expected_key_passages": json.dumps(case["expected_key_passages"]),
                        "tags": json.dumps(case["tags"]),
                    },
                )
        with scoped_connection(self.engine, tenant_id, "rag_eval") as connection:
            append_audit_event(
                connection,
                tenant_id=tenant_id,
                actor_id=actor_id,
                action="evaluation.dataset.created",
                object_type="evaluation_dataset",
                object_id=dataset_id,
                outcome="created",
                version_ids={
                    "kind": kind,
                    "version": version,
                    "case_count": len(normalized_cases),
                    "digest": digest,
                    "kb_id": kb_id,
                },
            )
        return {
            "dataset_id": dataset_id,
            "tenant_id": tenant_id,
            "kind": kind,
            "name": name,
            "version": version,
            "digest": digest,
            "data_classification": "evaluation",
            "payload_object_key": payload_key,
            "cases": normalized_cases,
            "created_by": actor_id,
        }

    def list_datasets(self, tenant_id: str) -> list[dict[str, Any]]:
        with scoped_connection(self.eval_engine, tenant_id, "rag_eval") as connection:
            rows = (
                connection.execute(
                    text(
                        "SELECT dataset_id, tenant_id, kind, name, version, digest, "
                        "data_classification, payload_object_key, created_by, created_at "
                        "FROM evaluation.evaluation_dataset ORDER BY created_at DESC"
                    )
                )
                .mappings()
                .all()
            )
        return [
            {
                "dataset_id": str(row["dataset_id"]),
                "tenant_id": row["tenant_id"],
                "kind": row["kind"],
                "name": row["name"],
                "version": row["version"],
                "digest": row["digest"],
                "data_classification": row["data_classification"],
                "payload_object_key": row["payload_object_key"],
                "created_by": row["created_by"],
                "created_at": _iso(row["created_at"]),
            }
            for row in rows
        ]

    def get_dataset(self, tenant_id: str, dataset_id: str) -> dict[str, Any] | None:
        with scoped_connection(self.eval_engine, tenant_id, "rag_eval") as connection:
            row = (
                connection.execute(
                    text(
                        "SELECT dataset_id, tenant_id, kind, name, version, digest, "
                        "data_classification, payload_object_key, created_by, created_at "
                        "FROM evaluation.evaluation_dataset WHERE dataset_id = :dataset_id"
                    ),
                    {"dataset_id": dataset_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            cases = (
                connection.execute(
                    text(
                        "SELECT case_id, question, expected_outcome, expected_answer, "
                        "expected_reason_code, expected_key_passages, tags "
                        "FROM evaluation.eval_case WHERE dataset_id = :dataset_id "
                        "ORDER BY case_id"
                    ),
                    {"dataset_id": dataset_id},
                )
                .mappings()
                .all()
            )
        return {
            "dataset_id": str(row["dataset_id"]),
            "tenant_id": row["tenant_id"],
            "kind": row["kind"],
            "name": row["name"],
            "version": row["version"],
            "digest": row["digest"],
            "data_classification": row["data_classification"],
            "payload_object_key": row["payload_object_key"],
            "created_by": row["created_by"],
            "created_at": _iso(row["created_at"]),
            "cases": [
                {
                    "case_id": case["case_id"],
                    "question": case["question"],
                    "expected_outcome": case["expected_outcome"],
                    "expected_answer": case["expected_answer"],
                    "expected_reason_code": case["expected_reason_code"],
                    "expected_key_passages": case["expected_key_passages"],
                    "tags": case["tags"],
                }
                for case in cases
            ],
        }

    def run_evaluation(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        dataset_id: str,
        index_version_id: str,
        kb_id: str,
        gate_thresholds: dict[str, float],
        environment: str = "development",
        mode: str = "answer",
    ) -> dict[str, Any]:
        if not gate_thresholds:
            raise ValueError(
                "gate_thresholds must be explicitly configured (no default thresholds)"
            )
        if environment not in ("development", "staging", "production"):
            raise ValueError("invalid environment")
        if mode not in ("retrieval-only", "answer", "end-to-end"):
            raise ValueError("invalid mode")
        dataset = self.get_dataset(tenant_id, dataset_id)
        if dataset is None:
            raise ValueError("unknown_dataset")
        with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
            index_row = (
                connection.execute(
                    text("SELECT * FROM index_version WHERE index_version_id = :id"),
                    {"id": index_version_id},
                )
                .mappings()
                .first()
            )
            if index_row is None:
                raise ValueError("unknown_index_version")
            if index_row["data_classification"] != "production":
                raise ValueError("read_only_production_index requires production index")
            if index_row["state"] not in ("active", "superseded"):
                raise ValueError("index_version_not_readable")
            manifest_digest = str(index_row["manifest_digest"] or "")
        ensure_artifacts = getattr(self.answering.provider, "ensure_artifacts", None)
        model_version_id = None
        prompt_version_id = None
        if ensure_artifacts is not None:
            with scoped_connection(self.engine, tenant_id, "rag_app") as connection:
                model_version_id, prompt_version_id = ensure_artifacts(
                    connection, tenant_id=tenant_id, actor_id=actor_id
                )
        eval_run_id = _new_id("eval")
        started_at = datetime.now(UTC)
        case_results: list[dict[str, Any]] = []
        metric_values: dict[str, list[float]] = {
            "context_recall": [],
            "context_precision": [],
            "hit_at_k": [],
            "mrr": [],
            "faithfulness_groundedness": [],
            "answer_relevance": [],
            "citation_validity": [],
            "abstention_reason_accuracy": [],
        }
        outcome_scores: list[float] = []
        for case in dataset["cases"]:
            response = self.answering.ask(
                tenant_id=tenant_id,
                actor_id=actor_id,
                question=case["question"],
                kb_ids=[kb_id],
                origin="user",
            )
            evidence_set = response.get("evidence_set") or {}
            retrieved = [str(cid) for cid in evidence_set.get("chunk_ids") or []]
            expected_passages = [str(cid) for cid in case["expected_key_passages"]]
            if expected_passages:
                expected_set = set(expected_passages)
                retrieved_set = set(retrieved)
                intersection = expected_set & retrieved_set
                recall = len(intersection) / len(expected_set)
                precision = len(intersection) / len(retrieved_set) if retrieved_set else 0.0
                hit = 1.0 if intersection else 0.0
                reciprocal_rank = 0.0
                for rank, chunk_id in enumerate(retrieved, start=1):
                    if chunk_id in expected_set:
                        reciprocal_rank = 1.0 / rank
                        break
                metric_values["context_recall"].append(round(recall, 6))
                metric_values["context_precision"].append(round(precision, 6))
                metric_values["hit_at_k"].append(hit)
                metric_values["mrr"].append(round(reciprocal_rank, 6))
            answered = response["status"] == "answered"
            expected_outcome = case["expected_outcome"]
            expected_reason = case["expected_reason_code"]
            outcome_match = response["status"] == expected_outcome and (
                expected_outcome != "abstained"
                or expected_reason is None
                or response.get("reason_code") == expected_reason
            )
            outcome_scores.append(1.0 if outcome_match else 0.0)
            if expected_outcome == "abstained":
                metric_values["abstention_reason_accuracy"].append(
                    1.0
                    if expected_reason is None or response.get("reason_code") == expected_reason
                    else 0.0
                )
            citations = response.get("citations") or []
            citation_valid = bool(
                (
                    answered
                    and citations
                    and all(citation.get("validation_status") == "valid" for citation in citations)
                )
                or (not answered and not citations)
            )
            if answered:
                metric_values["faithfulness_groundedness"].append(
                    float((response.get("grounding") or {}).get("groundedness_score", 0.0))
                )
                metric_values["answer_relevance"].append(
                    _token_overlap(response.get("answer_text", ""), case.get("expected_answer"))
                )
                metric_values["citation_validity"].append(1.0 if citation_valid else 0.0)
            result = {
                "case_id": case["case_id"],
                "question": case["question"],
                "expected_outcome": expected_outcome,
                "expected_reason_code": expected_reason,
                "outcome": response["status"],
                "reason_code": response.get("reason_code"),
                "outcome_match": outcome_match,
                "answered": answered,
                "citation_valid": citation_valid,
                "groundedness": float(
                    (response.get("grounding") or {}).get("groundedness_score", 0.0)
                ),
                "retrieved_chunk_ids": retrieved,
                "expected_key_passages": expected_passages,
                "answer_text": response.get("answer_text"),
                "request_id": response["request_id"],
                "answer_id": response["answer_id"],
                "notes": None,
            }
            case_results.append(result)

        def mean(values: list[float]) -> float:
            return round(sum(values) / len(values), 6) if values else 0.0

        scores = {
            "context_recall": mean(metric_values["context_recall"]),
            "context_precision": mean(metric_values["context_precision"]),
            "hit_at_k": mean(metric_values["hit_at_k"]),
            "mrr": mean(metric_values["mrr"]),
            "faithfulness_groundedness": mean(metric_values["faithfulness_groundedness"]),
            "answer_relevance": mean(metric_values["answer_relevance"]),
            "citation_validity": mean(metric_values["citation_validity"]),
            "abstention_reason_accuracy": mean(metric_values["abstention_reason_accuracy"]),
            "outcome_accuracy": mean(outcome_scores),
            "case_count": len(case_results),
            "retrieval_case_count": len(metric_values["context_recall"]),
        }
        threshold_map = {
            "min_outcome_accuracy": "outcome_accuracy",
            "min_citation_validity": "citation_validity",
            "min_groundedness": "faithfulness_groundedness",
            "min_context_recall": "context_recall",
        }
        gate_pass = True
        gate_checks: dict[str, dict[str, Any]] = {}
        for threshold_key, threshold_value in gate_thresholds.items():
            metric_key = threshold_map.get(threshold_key)
            if metric_key is None:
                raise ValueError(f"unknown gate threshold: {threshold_key}")
            actual = float(scores[metric_key])
            passed = actual >= float(threshold_value)
            gate_checks[threshold_key] = {
                "metric": metric_key,
                "actual": actual,
                "threshold": float(threshold_value),
                "pass": passed,
            }
            gate_pass = gate_pass and passed
        gate_result = "pass" if gate_pass else "fail"
        report = {
            "eval_run_id": eval_run_id,
            "dataset_id": dataset_id,
            "dataset_version": dataset["version"],
            "data_classification": "evaluation",
            "index_version_id": index_version_id,
            "index_manifest_digest_snapshot": manifest_digest,
            "index_access_mode": "read_only_production_index",
            "kb_id": kb_id,
            "mode": mode,
            "scores": scores,
            "gate_checks": gate_checks,
            "gate_result": gate_result,
            "cases": case_results,
            "generated_at": _iso(started_at),
        }
        report_bytes = json.dumps(report, sort_keys=True, default=str).encode("utf-8")
        report_digest = hashlib.sha256(report_bytes).hexdigest()
        report_id = _new_id("erpt")
        report_key, _ = self._store_eval_object(
            tenant_id,
            actor_id,
            report_bytes,
            f"reports/{eval_run_id}.json",
        )
        gate_id = _new_id("gate")
        with scoped_connection(self.eval_engine, tenant_id, "rag_eval") as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO evaluation.evaluation_run (
                        eval_run_id, tenant_id, dataset_id, data_classification,
                        index_version_id, index_access_mode,
                        index_manifest_digest_snapshot, config_version_ids,
                        model_version_id, prompt_version_id, mode, status,
                        started_at, completed_at, scores, gate_result
                    ) VALUES (
                        :eval_run_id, :tenant_id, :dataset_id, 'evaluation',
                        :index_version_id, 'read_only_production_index',
                        :manifest_digest, CAST(:configs AS jsonb),
                        :model_id, :prompt_id, :mode, 'running',
                        :started_at, NULL, CAST(:scores AS jsonb), 'none'
                    )
                    """
                ),
                {
                    "eval_run_id": eval_run_id,
                    "tenant_id": tenant_id,
                    "dataset_id": dataset_id,
                    "index_version_id": index_version_id,
                    "manifest_digest": manifest_digest,
                    "configs": json.dumps(
                        {
                            "retrieval_config_version_id": self.answering.config.config_version_id,
                            "model_version_id": model_version_id,
                            "prompt_version_id": prompt_version_id,
                        },
                        sort_keys=True,
                    ),
                    "model_id": model_version_id,
                    "prompt_id": prompt_version_id,
                    "mode": mode,
                    "started_at": started_at,
                    "scores": json.dumps(scores, sort_keys=True),
                },
            )
            for result in case_results:
                connection.execute(
                    text(
                        """
                        INSERT INTO evaluation.eval_case_result (
                            result_id, eval_run_id, dataset_id, case_id, outcome,
                            answered, citation_valid, groundedness, reviewer_verdict, notes
                        ) VALUES (
                            :result_id, :eval_run_id, :dataset_id, :case_id, :outcome,
                            :answered, :citation_valid, :groundedness, NULL, :notes
                        )
                        """
                    ),
                    {
                        "result_id": _new_id("ecr"),
                        "eval_run_id": eval_run_id,
                        "dataset_id": dataset_id,
                        "case_id": result["case_id"],
                        "outcome": result["outcome"],
                        "answered": result["answered"],
                        "citation_valid": result["citation_valid"],
                        "groundedness": result["groundedness"],
                        "notes": json.dumps(
                            {
                                "reason_code": result["reason_code"],
                                "outcome_match": result["outcome_match"],
                                "retrieved_chunk_ids": result["retrieved_chunk_ids"],
                                "expected_key_passages": result["expected_key_passages"],
                            },
                            sort_keys=True,
                        ),
                    },
                )
            connection.execute(
                text(
                    """
                    INSERT INTO evaluation.evaluation_report (
                        report_id, evaluation_run_id, report_object_key, report_digest
                    ) VALUES (
                        :report_id, :eval_run_id, :report_key, :report_digest
                    )
                    """
                ),
                {
                    "report_id": report_id,
                    "eval_run_id": eval_run_id,
                    "report_key": report_key,
                    "report_digest": report_digest,
                },
            )
            connection.execute(
                text(
                    """
                    UPDATE evaluation.evaluation_run
                    SET status = 'completed', completed_at = now(),
                        scores = CAST(:scores AS jsonb), gate_result = :gate_result
                    WHERE eval_run_id = :eval_run_id
                    """
                ),
                {
                    "scores": json.dumps(scores, sort_keys=True),
                    "gate_result": gate_result,
                    "eval_run_id": eval_run_id,
                },
            )
        with scoped_connection(self.engine, tenant_id, "rag_eval") as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO public.gate_result (
                        gate_id, candidate_id, evaluation_run_id, tenant_id, environment,
                        gate_type, result, report_object_key
                    ) VALUES (
                        :gate_id, NULL, :eval_run_id, :tenant_id, :environment,
                        'quality', :result, :report_key
                    )
                    """
                ),
                {
                    "gate_id": gate_id,
                    "eval_run_id": eval_run_id,
                    "tenant_id": tenant_id,
                    "environment": environment,
                    "result": gate_result,
                    "report_key": report_key,
                },
            )
            append_audit_event(
                connection,
                tenant_id=tenant_id,
                actor_id=actor_id,
                action="evaluation.run.completed",
                object_type="evaluation_run",
                object_id=eval_run_id,
                outcome=gate_result,
                version_ids={
                    "dataset_id": dataset_id,
                    "index_version_id": index_version_id,
                    "gate_result": gate_result,
                    "model_version_id": model_version_id,
                    "prompt_version_id": prompt_version_id,
                    "scores": scores,
                },
            )
        return {
            "eval_run_id": eval_run_id,
            "dataset_id": dataset_id,
            "status": "completed",
            "gate_result": gate_result,
            "gate_id": gate_id,
            "report_id": report_id,
            "report_object_key": report_key,
            "report_digest": report_digest,
            "scores": scores,
            "gate_checks": gate_checks,
            "results": case_results,
            "index_version_id": index_version_id,
            "index_manifest_digest_snapshot": manifest_digest,
            "data_classification": "evaluation",
            "started_at": _iso(started_at),
        }

    def get_evaluation(self, tenant_id: str, eval_run_id: str) -> dict[str, Any] | None:
        with scoped_connection(self.eval_engine, tenant_id, "rag_eval") as connection:
            row = (
                connection.execute(
                    text(
                        "SELECT eval_run_id, tenant_id, dataset_id, data_classification, "
                        "index_version_id, index_access_mode, index_manifest_digest_snapshot, "
                        "config_version_ids, model_version_id, prompt_version_id, mode, "
                        "status, started_at, completed_at, scores, gate_result "
                        "FROM evaluation.evaluation_run WHERE eval_run_id = :id"
                    ),
                    {"id": eval_run_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            report = (
                connection.execute(
                    text(
                        "SELECT report_id, report_object_key, report_digest, created_at "
                        "FROM evaluation.evaluation_report WHERE evaluation_run_id = :id "
                        "ORDER BY created_at DESC LIMIT 1"
                    ),
                    {"id": eval_run_id},
                )
                .mappings()
                .first()
            )
        with scoped_connection(self.engine, tenant_id, "rag_eval") as connection:
            gate = (
                connection.execute(
                    text(
                        "SELECT gate_id, environment, gate_type, result, report_object_key, "
                        "run_at FROM public.gate_result WHERE evaluation_run_id = :id "
                        "ORDER BY run_at DESC LIMIT 1"
                    ),
                    {"id": eval_run_id},
                )
                .mappings()
                .first()
            )
        return {
            "eval_run_id": str(row["eval_run_id"]),
            "tenant_id": row["tenant_id"],
            "dataset_id": row["dataset_id"],
            "data_classification": row["data_classification"],
            "index_version_id": row["index_version_id"],
            "index_access_mode": row["index_access_mode"],
            "index_manifest_digest_snapshot": row["index_manifest_digest_snapshot"],
            "config_version_ids": row["config_version_ids"],
            "model_version_id": row["model_version_id"],
            "prompt_version_id": row["prompt_version_id"],
            "mode": row["mode"],
            "status": row["status"],
            "started_at": _iso(row["started_at"]),
            "completed_at": _iso(row["completed_at"]),
            "scores": row["scores"],
            "gate_result": row["gate_result"],
            "report": None
            if report is None
            else {
                "report_id": str(report["report_id"]),
                "report_object_key": report["report_object_key"],
                "report_digest": report["report_digest"],
                "created_at": _iso(report["created_at"]),
            },
            "gate": None
            if gate is None
            else {
                "gate_id": str(gate["gate_id"]),
                "environment": gate["environment"],
                "gate_type": gate["gate_type"],
                "result": gate["result"],
                "report_object_key": gate["report_object_key"],
                "run_at": _iso(gate["run_at"]),
            },
        }

    def get_results(self, tenant_id: str, eval_run_id: str) -> list[dict[str, Any]] | None:
        if self.get_evaluation(tenant_id, eval_run_id) is None:
            return None
        with scoped_connection(self.eval_engine, tenant_id, "rag_eval") as connection:
            rows = (
                connection.execute(
                    text(
                        "SELECT result_id, eval_run_id, dataset_id, case_id, outcome, "
                        "answered, citation_valid, groundedness, reviewer_verdict, notes "
                        "FROM evaluation.eval_case_result WHERE eval_run_id = :id "
                        "ORDER BY case_id"
                    ),
                    {"id": eval_run_id},
                )
                .mappings()
                .all()
            )
        return [
            {
                "result_id": str(row["result_id"]),
                "eval_run_id": row["eval_run_id"],
                "dataset_id": row["dataset_id"],
                "case_id": row["case_id"],
                "outcome": row["outcome"],
                "answered": bool(row["answered"]),
                "citation_valid": bool(row["citation_valid"]),
                "groundedness": row["groundedness"],
                "reviewer_verdict": row["reviewer_verdict"],
                "notes": row["notes"],
            }
            for row in rows
        ]

    def get_report(self, tenant_id: str, eval_run_id: str) -> dict[str, Any] | None:
        evaluation = self.get_evaluation(tenant_id, eval_run_id)
        if evaluation is None or evaluation.get("report") is None:
            return None
        report = evaluation["report"]
        try:
            data = json.loads(self.object_store.get_bytes(report["report_object_key"]).decode())
        except Exception:
            return None
        return {
            "report": report,
            "content": data,
        }

    def list_gates(self, tenant_id: str) -> list[dict[str, Any]]:
        with scoped_connection(self.engine, tenant_id, "rag_eval") as connection:
            rows = (
                connection.execute(
                    text(
                        "SELECT gate_id, candidate_id, evaluation_run_id, environment, "
                        "gate_type, result, report_object_key, run_at "
                        "FROM public.gate_result ORDER BY run_at DESC, gate_id"
                    )
                )
                .mappings()
                .all()
            )
        return [
            {
                "gate_id": str(row["gate_id"]),
                "candidate_id": row["candidate_id"],
                "evaluation_run_id": row["evaluation_run_id"],
                "environment": row["environment"],
                "gate_type": row["gate_type"],
                "result": row["result"],
                "report_object_key": row["report_object_key"],
                "run_at": _iso(row["run_at"]),
            }
            for row in rows
        ]

    def rerun_gate(self, *, tenant_id: str, actor_id: str, gate_id: str) -> dict[str, Any] | None:
        with scoped_connection(self.engine, tenant_id, "rag_eval") as connection:
            gate = (
                connection.execute(
                    text(
                        "SELECT gate_id, evaluation_run_id, environment, gate_type "
                        "FROM public.gate_result WHERE gate_id = :id"
                    ),
                    {"id": gate_id},
                )
                .mappings()
                .first()
            )
        if gate is None:
            return None
        if gate["evaluation_run_id"] is None:
            raise ValueError("gate is not bound to an evaluation run")
        evaluation = self.get_evaluation(tenant_id, str(gate["evaluation_run_id"]))
        if evaluation is None or evaluation.get("report") is None:
            raise ValueError("evaluation run or report not found")
        report = self.get_report(tenant_id, str(gate["evaluation_run_id"]))
        if report is None:
            raise ValueError("evaluation report could not be loaded")
        content = report["content"]
        thresholds = {
            key: float(value["threshold"])
            for key, value in (content.get("gate_checks") or {}).items()
        }
        if not thresholds:
            raise ValueError("evaluation report has no gate thresholds to rerun")
        run = self.run_evaluation(
            tenant_id=tenant_id,
            actor_id=actor_id,
            dataset_id=str(content["dataset_id"]),
            index_version_id=str(content["index_version_id"]),
            kb_id=str(content["kb_id"]),
            gate_thresholds=thresholds,
            environment=str(gate["environment"]),
            mode=str(content.get("mode", "answer")),
        )
        return {
            "source_gate_id": gate_id,
            "evaluation": run,
        }
