"""Deterministic local test embedding provider (no real provider)."""

from __future__ import annotations

import hashlib
import math
import re

EMBEDDING_DIMENSIONS = 16
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def deterministic_embedding(text: str, dimensions: int = EMBEDDING_DIMENSIONS) -> list[float]:
    """Bag-of-token hashed embedding so lexical overlap yields vector similarity.

    This is a local deterministic test provider only; it is not a semantic
    model and must not be represented as a production embedding model.
    """

    vector = [0.0] * dimensions
    tokens = [token for token in _TOKEN_RE.findall(text.lower()) if len(token) >= 2]
    if not tokens:
        return vector
    for token in tokens:
        digest = hashlib.sha256(token.encode()).digest()
        bucket = int.from_bytes(digest[:4], "big") % dimensions
        sign = 1.0 if digest[4] & 1 else -1.0
        vector[bucket] += sign
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return vector
    return [round(value / norm, 6) for value in vector]


def vector_literal(values: list[float]) -> str:
    return "[" + ",".join(f"{value:.6f}" for value in values) + "]"
