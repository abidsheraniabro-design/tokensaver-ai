"""Keyword search over the SQLite FTS5 index (LIKE fallback when unavailable)."""

from __future__ import annotations

import re
import sqlite3

from ..db import Database
from ..models import SearchHit

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
_CAMEL_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|\d+")
_STOP = {
    "the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "is", "are",
    "how", "what", "where", "with", "this", "that", "it", "be", "do", "does",
}


def query_terms(query: str) -> list[str]:
    terms: list[str] = []
    seen: set[str] = set()
    for raw in _TOKEN_RE.findall(query or ""):
        candidates = [raw]
        for part in re.split(r"[_\-]+", raw):
            candidates.append(part)
            candidates.extend(_CAMEL_RE.findall(part))
        candidates.extend(_CAMEL_RE.findall(raw))
        for candidate in candidates:
            lowered = candidate.lower()
            if len(lowered) < 2 or lowered in _STOP or lowered in seen:
                continue
            seen.add(lowered)
            terms.append(lowered)
    return terms[:16]


def _match_expression(terms: list[str]) -> str:
    pieces = []
    for term in terms:
        escaped = term.replace('"', '""')
        if len(term) >= 3:
            pieces.append(f'"{escaped}"*')
        else:
            pieces.append(f'"{escaped}"')
    return " OR ".join(pieces)


def _hit(row: sqlite3.Row, score: float, source: str) -> SearchHit:
    return SearchHit(
        symbol_id=int(row["id"]),
        file=row["path"],
        name=row["name"],
        qualified_name=row["qualified_name"],
        kind=row["kind"],
        start_line=int(row["start_line"]),
        end_line=int(row["end_line"]),
        signature=row["signature"] or "",
        docstring=row["docstring"] or "",
        score=score,
        source=source,
    )


def search_keyword(
    db: Database,
    query: str,
    limit: int = 10,
    path_prefix: str | None = None,
) -> list[SearchHit]:
    terms = query_terms(query)
    if not terms:
        return []
    rows: list[sqlite3.Row] = []
    used_fts = False
    if db.fts_enabled:
        try:
            rows = db.keyword_rows(_match_expression(terms), max(limit * 4, 20), path_prefix)
            used_fts = bool(rows)
        except sqlite3.OperationalError:
            rows = []
    if not rows:
        rows = db.like_rows(terms[:8], max(limit * 4, 20), path_prefix)
    hits: list[SearchHit] = []
    for row in rows:
        rank = float(row["rank"] or 0.0)
        score = -rank if used_fts else 0.0
        hits.append(_hit(row, score, "keyword" if used_fts else "keyword-like"))
    hits.sort(key=lambda hit: hit.score, reverse=True)
    return hits[:limit]
