"""Search facade."""

from __future__ import annotations

from ..db import Database
from ..embedder import HashingEmbedder
from ..models import SearchHit
from .hybrid import search_hybrid
from .keyword import search_keyword
from .semantic import SemanticSearcher

__all__ = ["Searcher", "search_hybrid", "search_keyword", "SemanticSearcher"]


class Searcher:
    def __init__(self, db: Database, embedder: HashingEmbedder) -> None:
        self.db = db
        self.embedder = embedder
        self.semantic = SemanticSearcher(db, embedder)

    def search(
        self,
        query: str,
        limit: int = 10,
        mode: str = "hybrid",
        path_prefix: str | None = None,
    ) -> list[SearchHit]:
        return search_hybrid(
            self.db,
            self.embedder,
            query,
            limit=limit,
            path_prefix=path_prefix,
            mode=mode,
            semantic=self.semantic,
        )

    def invalidate(self) -> None:
        self.semantic.invalidate()
