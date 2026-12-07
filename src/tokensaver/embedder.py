"""A lightweight, fully local embedding model.

No model download and no network access. Text is mapped to a fixed-size vector
with signed feature hashing over identifiers, camel/snake sub-tokens and
character trigrams, then L2-normalised. It is deterministic across processes
(blake2b, not Python's salted ``hash``) and good enough to rank code symbols by
semantic overlap. An optional NumPy path speeds up large indexes.
"""

from __future__ import annotations

import array
import hashlib
import math
import re

from .models import ParsedSymbol

_WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+")
_CAMEL_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|\d+")
_SPLIT_RE = re.compile(r"[_\-]+")


class HashingEmbedder:
    name = "hashing"

    def __init__(self, dim: int = 512) -> None:
        if dim < 16:
            raise ValueError("embedding dimension must be at least 16")
        self.dim = dim

    def embed(self, text: str) -> array.array:
        vector = [0.0] * self.dim
        if not text:
            return array.array("f", vector)
        counts: dict[str, int] = {}
        for feature in self._features(text):
            counts[feature] = counts.get(feature, 0) + 1
        for feature, count in counts.items():
            digest = hashlib.blake2b(feature.encode("utf-8", "replace"), digest_size=8).digest()
            bucket = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if digest[4] & 1 else -1.0
            weight = 1.0 + math.log(count)
            vector[bucket] += sign * weight
        norm = math.sqrt(sum(value * value for value in vector))
        if norm > 0:
            vector = [value / norm for value in vector]
        return array.array("f", vector)

    def embed_symbol(self, symbol: ParsedSymbol) -> array.array:
        return self.embed(symbol_text(symbol))

    def _features(self, text: str):
        for raw in _WORD_RE.findall(text):
            lower = raw.lower()
            yield lower
            for part in _SPLIT_RE.split(raw):
                if not part or part == raw:
                    continue
                for sub in _CAMEL_RE.findall(part):
                    sub_lower = sub.lower()
                    if sub_lower != lower:
                        yield sub_lower
            for sub in _CAMEL_RE.findall(raw):
                sub_lower = sub.lower()
                if sub_lower != lower:
                    yield sub_lower
            if len(lower) >= 4:
                for index in range(len(lower) - 2):
                    yield "3:" + lower[index : index + 3]


def symbol_text(symbol: ParsedSymbol) -> str:
    parts = [symbol.name, symbol.qualified_name, symbol.signature, symbol.docstring]
    if symbol.body and symbol.body != symbol.docstring:
        parts.append(symbol.body[:4000])
    return "\n".join(part for part in parts if part)


def serialize(vector: array.array) -> bytes:
    return vector.tobytes()


def deserialize(blob: bytes) -> array.array:
    vector = array.array("f")
    vector.frombytes(blob)
    return vector


def cosine(left: array.array, right: array.array) -> float:
    if len(left) != len(right):
        return 0.0
    total = 0.0
    for a, b in zip(left, right):
        total += a * b
    return total
