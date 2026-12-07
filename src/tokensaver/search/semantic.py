"""Vector search over locally computed embeddings."""

from __future__ import annotations

from typing import Any

from ..db import Database
from ..embedder import HashingEmbedder, cosine, deserialize
from ..models import SearchHit

try:  # optional acceleration
    import numpy as _np
except Exception:  # pragma: no cover - depends on optional install
    _np = None


class SemanticSearcher:
    def __init__(self, db: Database, embedder: HashingEmbedder) -> None:
        self.db = db
        self.embedder = embedder
        self._generation = -1
        self._entries: list[tuple[Any, ...]] = []
        self._matrix = None

    def _ensure_cache(self) -> None:
        generation = self.db.generation()
        if generation == self._generation and self._entries is not None:
            return
        rows = self.db.vectors_with_metadata()
        entries: list[tuple[Any, ...]] = []
        for row in rows:
            entries.append(
                (
                    int(row["symbol_id"]),
                    row["path"],
                    row["name"],
                    row["qualified_name"],
                    row["kind"],
                    int(row["start_line"]),
                    int(row["end_line"]),
                    row["signature"] or "",
                    row["docstring"] or "",
                    deserialize(row["vector"]),
                )
            )
        self._entries = entries
        self._matrix = None
        if _np is not None and entries:
            dimensions = {len(entry[9]) for entry in entries}
            if len(dimensions) == 1:
                self._matrix = _np.vstack(
                    [_np.frombuffer(entry[9].tobytes(), dtype=_np.float32) for entry in entries]
                )
        self._generation = generation

    def invalidate(self) -> None:
        self._generation = -1
        self._entries = []
        self._matrix = None

    def search(
        self,
        query: str,
        limit: int = 10,
        path_prefix: str | None = None,
    ) -> list[SearchHit]:
        if not query or not query.strip():
            return []
        self._ensure_cache()
        if not self._entries:
            return []
        query_vector = self.embedder.embed(query)
        ranked: list[tuple[float, tuple[Any, ...]]] = []
        if _np is not None and self._matrix is not None:
            scores = self._matrix @ _np.frombuffer(query_vector.tobytes(), dtype=_np.float32)
            for index in _np.argsort(-scores):
                entry = self._entries[int(index)]
                if path_prefix and not entry[1].startswith(path_prefix):
                    continue
                ranked.append((float(scores[int(index)]), entry))
                if len(ranked) >= limit:
                    break
        else:
            scored = []
            for entry in self._entries:
                if path_prefix and not entry[1].startswith(path_prefix):
                    continue
                scored.append((cosine(entry[9], query_vector), entry))
            scored.sort(key=lambda item: item[0], reverse=True)
            ranked = scored[:limit]
        return [
            SearchHit(
                symbol_id=entry[0],
                file=entry[1],
                name=entry[2],
                qualified_name=entry[3],
                kind=entry[4],
                start_line=entry[5],
                end_line=entry[6],
                signature=entry[7],
                docstring=entry[8],
                score=float(score),
                source="semantic",
            )
            for score, entry in ranked
        ]
