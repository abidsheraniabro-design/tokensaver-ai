from __future__ import annotations

import pytest

from tokensaver.search import SemanticSearcher, search_keyword
from tokensaver.search.keyword import query_terms


def test_query_terms_expands_identifiers() -> None:
    terms = query_terms("UserService get_user")
    assert "userservice" in terms
    assert "user" in terms
    assert "get" in terms
    assert terms == list(dict.fromkeys(terms))


def test_keyword_search_finds_exact_symbol(engine) -> None:
    hits = search_keyword(engine.db, "clamp", limit=5)
    assert hits
    assert any(hit.name == "clamp" for hit in hits)


def test_semantic_search_ranks_related_symbol(engine) -> None:
    searcher = SemanticSearcher(engine.db, engine.embedder)
    hits = searcher.search("numeric range clamp value", limit=5)
    assert hits
    assert any(hit.name == "clamp" for hit in hits)
    searcher.invalidate()
    assert searcher.search("numeric range clamp value", limit=5)


def test_semantic_search_handles_empty_query(engine) -> None:
    searcher = SemanticSearcher(engine.db, engine.embedder)
    assert searcher.search("   ") == []


def test_hybrid_modes(engine) -> None:
    hybrid = engine.searcher.search("user service lookup", limit=5)
    assert hybrid
    assert all(hit.file and hit.start_line >= 1 for hit in hybrid)

    keyword = engine.searcher.search("clamp", limit=5, mode="keyword")
    assert any(hit.name == "clamp" for hit in keyword)

    semantic = engine.searcher.search("numeric range clamp", limit=5, mode="semantic")
    assert semantic

    with pytest.raises(ValueError):
        engine.searcher.search("clamp", mode="bogus")


def test_search_path_prefix(engine) -> None:
    hits = engine.searcher.search("clamp", limit=10, path_prefix="src/utils")
    assert hits
    assert all(hit.file.startswith("src/utils") for hit in hits)


def test_search_records_measured_metrics(engine) -> None:
    result = engine.search("clamp", limit=3)
    metrics = result["metrics"]
    assert metrics["baseline_tokens"] >= 0
    assert metrics["output_tokens"] > 0
    assert metrics["saved_tokens"] == metrics["baseline_tokens"] - metrics["output_tokens"]
    assert metrics["counter"] == "heuristic:regex-v1"
