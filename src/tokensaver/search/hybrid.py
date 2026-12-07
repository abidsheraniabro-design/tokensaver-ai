"""Hybrid search combining keyword and vector results with reciprocal rank fusion."""

from __future__ import annotations

from ..db import Database
from ..embedder import HashingEmbedder
from ..models import SearchHit
from .keyword import search_keyword
from .semantic import SemanticSearcher

RRF_K = 60


def search_hybrid(
    db: Database,
    embedder: HashingEmbedder,
    query: str,
    limit: int = 10,
    path_prefix: str | None = None,
    mode: str = "hybrid",
    semantic: SemanticSearcher | None = None,
) -> list[SearchHit]:
    if mode not in {"hybrid", "keyword", "semantic"}:
        raise ValueError(f"unknown search mode: {mode!r}")
    if mode == "keyword":
        return search_keyword(db, query, limit=limit, path_prefix=path_prefix)

    semantic = semantic or SemanticSearcher(db, embedder)
    if mode == "semantic":
        return semantic.search(query, limit=limit, path_prefix=path_prefix)

    pool = max(limit * 3, 20)
    keyword_hits = search_keyword(db, query, limit=pool, path_prefix=path_prefix)
    semantic_hits = semantic.search(query, limit=pool, path_prefix=path_prefix)
    fused: dict[int, list] = {}
    for rank, hit in enumerate(keyword_hits):
        fused.setdefault(hit.symbol_id, [0.0, hit])[0] += 1.0 / (RRF_K + rank + 1)
    for rank, hit in enumerate(semantic_hits):
        fused.setdefault(hit.symbol_id, [0.0, hit])[0] += 1.0 / (RRF_K + rank + 1)
    ordered = sorted(fused.values(), key=lambda item: item[0], reverse=True)
    results: list[SearchHit] = []
    for score, hit in ordered[:limit]:
        hit.score = round(float(score), 6)
        hit.source = "hybrid"
        results.append(hit)
    return results
