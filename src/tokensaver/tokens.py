"""Token counting.

Two backends are supported:

* ``tiktoken`` (``cl100k_base``) when installed - exact counts for the common
  GPT/Claude-adjacent tokenizers and the one used in this project's docs.
* A deterministic regex tokenizer used as a fallback. It is applied identically
  to both the baseline (full files) and the produced context, so the savings
  ratio stays meaningful. Its name is always reported so callers never mistake
  it for an exact count.

Savings are only ever computed from these measured counts - never guessed.
"""

from __future__ import annotations

import re
from functools import lru_cache

_TOKEN_RE = re.compile(r"\w+|[^\w\s]")


class TokenCounter:
    """Counts tokens and records which backend produced the number."""

    def __init__(self, preference: str = "auto") -> None:
        self._encoder = None
        self.name = "heuristic:regex-v1"
        self.exact = False
        if preference in {"auto", "tiktoken"}:
            try:  # optional dependency
                import tiktoken  # type: ignore import-not-found

                self._encoder = tiktoken.get_encoding("cl100k_base")
                self.name = "tiktoken:cl100k_base"
                self.exact = True
            except Exception:  # pragma: no cover - depends on optional install
                self._encoder = None
        elif preference not in {"heuristic", "regex"}:
            raise ValueError(f"unknown token counter preference: {preference!r}")

    def count(self, text: str | None) -> int:
        if not text:
            return 0
        if self._encoder is not None:
            return len(self._encoder.encode(text, disallowed_special=()))
        return len(_TOKEN_RE.findall(text))

    def count_many(self, texts) -> int:
        return sum(self.count(text) for text in texts)

    def describe(self) -> dict[str, object]:
        return {"name": self.name, "exact": self.exact}


@lru_cache(maxsize=1)
def default_counter() -> TokenCounter:
    return TokenCounter()


def count_tokens(text: str, counter: TokenCounter | None = None) -> int:
    return (counter or default_counter()).count(text)
