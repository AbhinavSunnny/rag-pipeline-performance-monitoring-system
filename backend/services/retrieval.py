"""Tenant/KB/active-index-scoped hybrid retrieval (PostgreSQL FTS + pgvector)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, bindparam, text

from backend.services.embedding import EMBEDDING_DIMENSIONS, deterministic_embedding, vector_literal

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_NEGATION_TOKENS = {"not", "no", "never", "without", "prohibited", "forbidden", "cannot"}
_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "are",
    "was",
    "were",
    "from",
    "what",
    "when",
    "where",
    "which",
    "who",
    "how",
    "why",
    "does",
    "did",
    "into",
    "about",
    "is",
    "of",
    "to",
    "in",
    "on",
    "or",
    "an",
    "a",
    "be",
    "by",
    "it",
    "as",
    "at",
    "if",
}


@dataclass(frozen=True)
class RetrievalConfig:
    """Explicitly versioned retrieval/sufficiency configuration (Q-010 test fixture)."""

    config_version_id: str
    top_k: int
    min_vector_score: float
    min_lexical_score: float
    fusion_alpha: float
    min_coverage_score: float
    sufficiency_threshold: float
    out_of_scope_threshold: float
    min_question_tokens: int
    claim_support_min_overlap: float

    def __post_init__(self) -> None:
        if self.top_k < 1 or self.top_k > 100:
            raise ValueError("top_k must be in [1, 100]")
        if not 0.0 <= self.fusion_alpha <= 1.0:
            raise ValueError("fusion_alpha must be in [0, 1]")
        for name in (
            "min_vector_score",
            "min_lexical_score",
            "min_coverage_score",
            "sufficiency_threshold",
            "out_of_scope_threshold",
            "claim_support_min_overlap",
        ):
            value = getattr(self, name)
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be in [0, 1]")
        if self.min_question_tokens < 1:
            raise ValueError("min_question_tokens must be >= 1")

    def thresholds_snapshot(self) -> dict[str, object]:
        return {
            "top_k": self.top_k,
            "min_vector_score": self.min_vector_score,
            "min_lexical_score": self.min_lexical_score,
            "fusion_alpha": self.fusion_alpha,
            "min_coverage_score": self.min_coverage_score,
            "sufficiency_threshold": self.sufficiency_threshold,
            "out_of_scope_threshold": self.out_of_scope_threshold,
            "min_question_tokens": self.min_question_tokens,
            "claim_support_min_overlap": self.claim_support_min_overlap,
        }


@dataclass
class RetrievalCandidate:
    chunk_id: str
    doc_id: str
    doc_version_id: str
    kb_id: str
    index_version_id: str
    chunk_index: int
    char_start: int
    char_end: int
    content: str
    title: str
    version_no: int
    vector_score: float
    lexical_score: float
    fused_score: float
    rank: int = 0
    source_id: str | None = None
    source_version_label: str | None = None
    canonical_url: str | None = None
    licence_spdx: str | None = None

    @property
    def source_block(self) -> dict[str, object]:
        return {
            "kind": "preloaded" if self.source_id else "upload",
            "source_id": self.source_id,
            "source_version_label": self.source_version_label or f"v{self.version_no}",
            "canonical_url": self.canonical_url,
            "licence_spdx": self.licence_spdx,
        }


@dataclass
class RetrievalOutcome:
    candidates: list[RetrievalCandidate]
    index_version_id: str | None
    top_score: float
    coverage_score: float
    question_tokens: list[str]


def tokens(text_value: str) -> list[str]:
    return _TOKEN_RE.findall(text_value.lower())


def content_tokens(text_value: str) -> set[str]:
    return {token for token in tokens(text_value) if len(token) >= 2 and token not in _STOPWORDS}


def _tsquery(question: str) -> str:
    terms = []
    seen = set()
    for token in tokens(question):
        if len(token) < 2 or token in _STOPWORDS or token in seen:
            continue
        seen.add(token)
        terms.append(token)
    return " | ".join(terms)


def _coverage(question: str, candidates: list[RetrievalCandidate]) -> float:
    q_terms = content_tokens(question)
    if not q_terms:
        return 0.0
    evidence_tokens: set[str] = set()
    for candidate in candidates:
        evidence_tokens.update(content_tokens(candidate.content))
    return round(len(q_terms & evidence_tokens) / len(q_terms), 6)


def detect_conflict(candidates: list[RetrievalCandidate]) -> bool:
    """Deterministic local conflict heuristic for test-provider fixtures.

    Flags pairs of retrieved passages that share most content terms but differ
    in numeric values or negation polarity. This is a test-provider heuristic,
    not a production conflict model (Q-010 / provider decisions remain open).
    """

    top = candidates[:5]
    for i, left in enumerate(top):
        left_tokens = content_tokens(left.content)
        left_nums = set(_NUMBER_RE.findall(left.content.lower()))
        left_neg = bool(left_tokens & _NEGATION_TOKENS)
        for right in top[i + 1 :]:
            right_tokens = content_tokens(right.content)
            right_nums = set(_NUMBER_RE.findall(right.content.lower()))
            right_neg = bool(right_tokens & _NEGATION_TOKENS)
            non_num_left = left_tokens - _NEGATION_TOKENS - set(tokens(" ".join(left_nums)))
            non_num_right = right_tokens - _NEGATION_TOKENS - set(tokens(" ".join(right_nums)))
            union = non_num_left | non_num_right
            if not union:
                continue
            overlap = len(non_num_left & non_num_right)
            if overlap < 3:
                continue
            jaccard = overlap / len(union)
            if jaccard < 0.5:
                continue
            if left_nums and right_nums and left_nums != right_nums:
                return True
            if left_neg != right_neg:
                return True
    return False


class HybridRetriever:
    def retrieve(
        self,
        connection: Connection,
        *,
        tenant_id: str,
        kb_ids: list[str],
        question: str,
        config: RetrievalConfig,
    ) -> RetrievalOutcome:
        if not kb_ids:
            return RetrievalOutcome([], None, 0.0, 0.0, tokens(question))
        q_tokens = tokens(question)
        q_vector = deterministic_embedding(question, EMBEDDING_DIMENSIONS)
        tsquery = _tsquery(question)
        query_sql = text(
            """
            SELECT c.chunk_id, c.doc_version_id, c.chunk_index, c.char_start, c.char_end,
                   cs.content, d.doc_id, d.title, d.current_version_id,
                   dv.version_no, iv.kb_id, iv.index_version_id,
                   dp.source_id, dp.source_version_label, dp.canonical_url,
                   dp.licence_spdx,
                   ts_rank_cd(cs.tsv, to_tsquery('simple', :tsquery)) AS lexical_score,
                   CASE WHEN e.embedding_vector IS NOT NULL
                        THEN 1 - (e.embedding_vector <=> CAST(:qvec AS vector))
                        ELSE 0 END AS vector_score
            FROM index_version iv
            JOIN index_version_chunk ivc
              ON ivc.index_version_id = iv.index_version_id AND ivc.status = 'indexed'
            JOIN chunk c ON c.chunk_id = ivc.chunk_id
            JOIN document_version dv ON dv.doc_version_id = c.doc_version_id
            JOIN document d ON d.doc_id = dv.doc_id
            JOIN document_kb dk ON dk.doc_id = d.doc_id AND dk.kb_id = iv.kb_id
            JOIN chunk_search cs ON cs.chunk_id = c.chunk_id
            JOIN embedding e ON e.embedding_id = ivc.embedding_id
            LEFT JOIN document_provenance dp ON dp.doc_version_id = dv.doc_version_id
            WHERE iv.tenant_id = :tenant_id
              AND iv.kb_id IN :kb_ids
              AND iv.state = 'active'
              AND iv.validation_result = 'pass'
              AND iv.data_classification = 'production'
              AND d.tenant_id = :tenant_id
              AND d.data_classification = 'production'
              AND d.deleted_at IS NULL
              AND d.lifecycle_state = 'indexed'
              AND c.doc_version_id = d.current_version_id
              AND NOT EXISTS (
                  SELECT 1 FROM quarantine_record qr
                  WHERE qr.state = 'open'
                    AND (qr.doc_id = d.doc_id OR qr.doc_version_id = dv.doc_version_id)
              )
            """
        ).bindparams(bindparam("kb_ids", expanding=True))
        rows = (
            connection.execute(
                query_sql,
                {
                    "tenant_id": tenant_id,
                    "kb_ids": kb_ids,
                    "tsquery": tsquery if tsquery else "zzzzzzzz",
                    "qvec": vector_literal(q_vector),
                },
            )
            .mappings()
            .all()
        )
        scored: list[dict[str, Any]] = []
        max_lexical = max(
            (float(row["lexical_score"]) for row in rows if row["lexical_score"] > 0),
            default=0.0,
        )
        for row in rows:
            lexical_raw = float(row["lexical_score"] or 0.0)
            vector_raw = float(row["vector_score"] or 0.0)
            if vector_raw != vector_raw:
                vector_raw = 0.0
            lexical_norm = lexical_raw / max_lexical if max_lexical > 0 else 0.0
            eligible = (
                lexical_raw >= config.min_lexical_score or vector_raw >= config.min_vector_score
            )
            if not eligible:
                continue
            fused = config.fusion_alpha * vector_raw + (1.0 - config.fusion_alpha) * lexical_norm
            scored.append(
                {
                    "row": row,
                    "lexical": lexical_raw,
                    "vector": vector_raw,
                    "fused": round(fused, 6),
                }
            )
        scored.sort(key=lambda item: (-float(item["fused"]), str(item["row"]["chunk_id"])))
        candidates: list[RetrievalCandidate] = []
        for index, item in enumerate(scored[: config.top_k], start=1):
            row = item["row"]
            candidates.append(
                RetrievalCandidate(
                    chunk_id=str(row["chunk_id"]),
                    doc_id=str(row["doc_id"]),
                    doc_version_id=str(row["doc_version_id"]),
                    kb_id=str(row["kb_id"]),
                    index_version_id=str(row["index_version_id"]),
                    chunk_index=int(row["chunk_index"]),
                    char_start=int(row["char_start"]),
                    char_end=int(row["char_end"]),
                    content=str(row["content"]),
                    title=str(row["title"] or ""),
                    version_no=int(row["version_no"]),
                    vector_score=round(float(item["vector"]), 6),
                    lexical_score=round(float(item["lexical"]), 6),
                    fused_score=round(float(item["fused"]), 6),
                    rank=index,
                    source_id=str(row["source_id"]) if row.get("source_id") else None,
                    source_version_label=row.get("source_version_label"),
                    canonical_url=row.get("canonical_url"),
                    licence_spdx=row.get("licence_spdx"),
                )
            )
        index_version_id = candidates[0].index_version_id if candidates else None
        if index_version_id is None:
            index_version_id = (
                connection.execute(
                    text(
                        """
                        SELECT index_version_id FROM index_version
                        WHERE tenant_id = :tenant_id AND kb_id IN :kb_ids
                          AND state = 'active' AND data_classification = 'production'
                        ORDER BY activated_at DESC NULLS LAST, index_version_id DESC
                        LIMIT 1
                        """
                    ).bindparams(bindparam("kb_ids", expanding=True)),
                    {"tenant_id": tenant_id, "kb_ids": kb_ids},
                )
                .scalars()
                .first()
            )
        top_score = candidates[0].fused_score if candidates else 0.0
        return RetrievalOutcome(
            candidates=candidates,
            index_version_id=str(index_version_id) if index_version_id else None,
            top_score=top_score,
            coverage_score=_coverage(question, candidates),
            question_tokens=q_tokens,
        )
