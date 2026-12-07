from __future__ import annotations

import math

import pytest

from tokensaver.embedder import (
    HashingEmbedder,
    cosine,
    deserialize,
    serialize,
    symbol_text,
)
from tokensaver.models import ParsedSymbol


def test_embedding_is_deterministic() -> None:
    embedder = HashingEmbedder(64)
    first = embedder.embed("UserService get_user lookup")
    second = HashingEmbedder(64).embed("UserService get_user lookup")
    assert first.tobytes() == second.tobytes()
    assert len(first) == 64


def test_embedding_is_normalised() -> None:
    vector = HashingEmbedder(128).embed("clamp numeric value range")
    norm = math.sqrt(sum(value * value for value in vector))
    assert norm == pytest.approx(1.0, abs=1e-5)


def test_similar_text_scores_higher_than_unrelated() -> None:
    embedder = HashingEmbedder(256)
    query = embedder.embed("user lookup service")
    related = embedder.embed("UserService get_user user lookup")
    unrelated = embedder.embed("rust borrow checker lifetime")
    assert cosine(query, related) > cosine(query, unrelated)


def test_cosine_self_is_one() -> None:
    vector = HashingEmbedder(64).embed("hello world")
    assert cosine(vector, vector) == pytest.approx(1.0, abs=1e-5)
    assert cosine(vector, HashingEmbedder(32).embed("hello world")) == 0.0


def test_serialize_round_trip() -> None:
    vector = HashingEmbedder(32).embed("round trip")
    assert deserialize(serialize(vector)).tobytes() == vector.tobytes()


def test_embed_symbol_includes_metadata() -> None:
    symbol = ParsedSymbol(
        kind="function",
        name="clamp",
        qualified_name="math.clamp",
        start_line=1,
        end_line=3,
        signature="def clamp(value, low, high)",
        docstring="Clamp a value.",
        body="def clamp(value, low, high): return value",
    )
    text = symbol_text(symbol)
    assert "clamp" in text and "Clamp a value." in text
    vector = HashingEmbedder(64).embed_symbol(symbol)
    assert len(vector) == 64


def test_dimension_validation() -> None:
    with pytest.raises(ValueError):
        HashingEmbedder(4)
