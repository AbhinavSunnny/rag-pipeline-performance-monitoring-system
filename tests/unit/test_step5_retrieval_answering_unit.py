"""Unit tests for Step 5 crypto, embeddings, retrieval config and heuristics."""

from __future__ import annotations

import os

import pytest
from pydantic import SecretStr

from backend.services.answering import assess_premise
from backend.services.crypto import RawContentCipher, RawContentConfigError, load_raw_content_cipher
from backend.services.embedding import deterministic_embedding, vector_literal
from backend.services.retrieval import (
    RetrievalCandidate,
    RetrievalConfig,
    detect_conflict,
)
from rag.config import Settings


def _config() -> RetrievalConfig:
    return RetrievalConfig(
        config_version_id="cfg_test_retrieval",
        top_k=5,
        min_vector_score=0.5,
        min_lexical_score=0.01,
        fusion_alpha=0.5,
        min_coverage_score=0.7,
        sufficiency_threshold=0.25,
        out_of_scope_threshold=0.1,
        min_question_tokens=2,
        claim_support_min_overlap=0.6,
    )


def _candidate(chunk_id: str, content: str) -> RetrievalCandidate:
    return RetrievalCandidate(
        chunk_id=chunk_id,
        doc_id="doc",
        doc_version_id="docv",
        kb_id="kb",
        index_version_id="idx",
        chunk_index=0,
        char_start=0,
        char_end=len(content),
        content=content,
        title="Title",
        version_no=1,
        vector_score=0.8,
        lexical_score=0.5,
        fused_score=0.65,
        rank=1,
    )


def test_deterministic_embedding_reflects_token_overlap() -> None:
    doc = deterministic_embedding("backup retention period is 30 days")
    relevant = deterministic_embedding("what is the backup retention period")
    unrelated = deterministic_embedding("capital of mars orbital mechanics")
    assert len(doc) == 16

    def cosine(a: list[float], b: list[float]) -> float:
        return sum(x * y for x, y in zip(a, b, strict=True))

    assert cosine(doc, relevant) > cosine(doc, unrelated)
    assert vector_literal(doc).startswith("[") and vector_literal(doc).endswith("]")


def test_retrieval_config_requires_valid_thresholds_and_snapshots() -> None:
    cfg = _config()
    snapshot = cfg.thresholds_snapshot()
    assert snapshot["top_k"] == 5
    assert snapshot["sufficiency_threshold"] == 0.25
    with pytest.raises(ValueError):
        RetrievalConfig(
            config_version_id="x",
            top_k=0,
            min_vector_score=0.5,
            min_lexical_score=0.01,
            fusion_alpha=0.5,
            min_coverage_score=0.7,
            sufficiency_threshold=0.25,
            out_of_scope_threshold=0.1,
            min_question_tokens=2,
            claim_support_min_overlap=0.6,
        )
    with pytest.raises(ValueError):
        RetrievalConfig(
            config_version_id="x",
            top_k=5,
            min_vector_score=0.5,
            min_lexical_score=0.01,
            fusion_alpha=1.5,
            min_coverage_score=0.7,
            sufficiency_threshold=0.25,
            out_of_scope_threshold=0.1,
            min_question_tokens=2,
            claim_support_min_overlap=0.6,
        )


def test_conflict_and_premise_heuristics() -> None:
    a = _candidate("c1", "The retention period for backups is 30 days.")
    b = _candidate("c2", "The retention period for backups is 90 days.")
    assert detect_conflict([a, b]) is True
    assert detect_conflict([a, _candidate("c3", "Backups are encrypted at rest.")]) is False
    assert assess_premise("The retention period for backups is 90 days.", [a]) == "corrected"
    assert assess_premise("What is the retention period for backups?", [a]) == "none"
    assert assess_premise("The retention period for backups is 30 days.", [a]) == "none"


def test_raw_content_cipher_and_provisioning(tmp_path) -> None:
    key = b"k" * 40
    cipher = RawContentCipher(key)
    encrypted = cipher.encrypt("sensitive prompt content")
    assert encrypted.ciphertext != b"sensitive prompt content"
    assert cipher.decrypt(encrypted.ciphertext, encrypted.nonce) == "sensitive prompt content"
    second = cipher.encrypt("sensitive prompt content")
    assert second.nonce != encrypted.nonce
    with pytest.raises(RawContentConfigError):
        cipher.decrypt(encrypted.ciphertext[:-1], encrypted.nonce)

    settings_env = Settings(_env_file=None, raw_content_encryption_key=SecretStr("e" * 40))
    loaded = load_raw_content_cipher(settings_env)
    assert loaded.key_id == cipher.key_id or len(loaded.key_id) == 16

    key_file = tmp_path / "raw.key"
    key_file.write_bytes(key)
    os.chmod(key_file, 0o600)
    from_file = load_raw_content_cipher(
        Settings(_env_file=None, raw_content_encryption_key_file=key_file)
    )
    assert from_file.decrypt(*_enc_for(from_file, "hello")) == "hello"

    os.chmod(key_file, 0o644)
    with pytest.raises(RawContentConfigError):
        load_raw_content_cipher(Settings(_env_file=None, raw_content_encryption_key_file=key_file))
    with pytest.raises(RawContentConfigError):
        load_raw_content_cipher(Settings(_env_file=None))
    with pytest.raises(RawContentConfigError):
        load_raw_content_cipher(
            Settings(
                _env_file=None,
                raw_content_encryption_key=SecretStr("x" * 40),
                raw_content_encryption_key_file=key_file,
            )
        )
    with pytest.raises(RawContentConfigError):
        load_raw_content_cipher(
            Settings(_env_file=None, raw_content_encryption_key=SecretStr("short"))
        )


def _enc_for(cipher: RawContentCipher, value: str) -> tuple[bytes, bytes]:
    encrypted = cipher.encrypt(value)
    return encrypted.ciphertext, encrypted.nonce
