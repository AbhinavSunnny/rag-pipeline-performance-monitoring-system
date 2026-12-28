"""Raw-content encryption hook for answer prompt/response content (AES-256-GCM)."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr

from rag.config import Settings

_AAD = b"rag-answer-raw-content-v1"


class RawContentConfigError(RuntimeError):
    """Secret/config failure without exposing key material."""


@dataclass(frozen=True)
class EncryptedValue:
    ciphertext: bytes
    nonce: bytes
    key_id: str


class RawContentCipher:
    def __init__(self, key: bytes) -> None:
        if len(key) < 32:
            raise RawContentConfigError("raw content key must be at least 32 bytes")
        self._key = hashlib.sha256(key).digest()
        self._key_id = hashlib.sha256(self._key).hexdigest()[:16]

    @property
    def key_id(self) -> str:
        return self._key_id

    def encrypt(self, plaintext: str) -> EncryptedValue:
        nonce = os.urandom(12)
        ciphertext = AESGCM(self._key).encrypt(nonce, plaintext.encode("utf-8"), _AAD)
        return EncryptedValue(ciphertext=ciphertext, nonce=nonce, key_id=self._key_id)

    def decrypt(self, ciphertext: bytes, nonce: bytes) -> str:
        try:
            return AESGCM(self._key).decrypt(nonce, ciphertext, _AAD).decode("utf-8")
        except Exception as exc:
            raise RawContentConfigError("encrypted raw content could not be decrypted") from exc


def load_raw_content_cipher(settings: Settings) -> RawContentCipher:
    secret: SecretStr | None = settings.raw_content_encryption_key
    key_file: Path | None = settings.raw_content_encryption_key_file
    if (secret is None) == (key_file is None):
        raise RawContentConfigError(
            "exactly one of RAG_RAW_CONTENT_ENCRYPTION_KEY or "
            "RAG_RAW_CONTENT_ENCRYPTION_KEY_FILE is required"
        )
    if key_file is not None:
        try:
            mode = key_file.stat().st_mode
        except OSError as exc:
            raise RawContentConfigError("raw content key file is unavailable") from exc
        if mode & 0o077:
            raise RawContentConfigError("raw content key file must not be group/other accessible")
        try:
            key_bytes = key_file.read_bytes().strip()
        except OSError as exc:
            raise RawContentConfigError("raw content key file could not be read") from exc
    else:
        assert secret is not None
        key_bytes = secret.get_secret_value().encode("utf-8")
    if len(key_bytes) < 32:
        raise RawContentConfigError("raw content key must be at least 32 bytes")
    return RawContentCipher(key_bytes)
