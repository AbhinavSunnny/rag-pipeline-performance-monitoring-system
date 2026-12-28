"""Token-counting adapter with an optional tiktoken encoding.

TD-14 selects tiktoken for token counting where the configured model tokenizer
matches, with a provider-specific tokenizer override. The local deterministic
test provider has no model tokenizer, so the default counter remains a
deterministic whitespace word count. When an encoding name is configured
(``RAG_TOKENIZER_ENCODING``), tiktoken encodes the text with that encoding and
fails closed with ``TokenizerError`` if the encoding cannot be loaded.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from typing import Any

Encoder = Callable[[str], int]


class TokenizerError(RuntimeError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


@lru_cache(maxsize=16)
def _load_encoding(encoding_name: str) -> Any:
    try:
        import tiktoken
    except Exception as exc:  # pragma: no cover - dependency is locked
        raise TokenizerError("tokenizer_unavailable", "tiktoken is not installed") from exc
    try:
        return tiktoken.get_encoding(encoding_name)
    except Exception as exc:
        raise TokenizerError(
            "tokenizer_unavailable", f"tiktoken encoding {encoding_name!r} is unavailable"
        ) from exc


def count_tokens(
    text: str,
    encoding_name: str | None = None,
    *,
    encoder: Encoder | None = None,
) -> int:
    """Count tokens deterministically; use tiktoken only when configured."""
    if encoder is not None:
        return encoder(text)
    if not encoding_name:
        return len(text.split())
    encoding = _load_encoding(encoding_name)
    try:
        return len(encoding.encode(text))
    except Exception as exc:
        raise TokenizerError(
            "tokenizer_unavailable", f"tiktoken encoding {encoding_name!r} failed to encode"
        ) from exc
