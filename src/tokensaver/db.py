"""SQLite storage: files, symbols, imports, graph edges, vectors, FTS, savings."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .models import ParsedFile

SCHEMA_VERSION = 1
FTS_BODY_LIMIT = 50_000

_BASE_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    language TEXT NOT NULL,
    parser TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0,
    mtime_ns INTEGER NOT NULL DEFAULT 0,
    content_hash TEXT NOT NULL DEFAULT '',
    token_count INTEGER NOT NULL DEFAULT 0,
    symbol_count INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    indexed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS symbols (
    id INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    qualified_name TEXT NOT NULL,
    parent_qualified TEXT NOT NULL DEFAULT '',
    start_line INTEGER NOT NULL,
    end_line INTEGER NOT NULL,
    signature TEXT NOT NULL DEFAULT '',
    docstring TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    token_count INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_symbols_file ON symbols(file_id);
CREATE INDEX IF NOT EXISTS idx_symbols_name ON symbols(name);
CREATE INDEX IF NOT EXISTS idx_symbols_qualified ON symbols(qualified_name);
CREATE TABLE IF NOT EXISTS imports (
    id INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    raw TEXT NOT NULL DEFAULT '',
    module TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    alias TEXT NOT NULL DEFAULT '',
    line INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_imports_file ON imports(file_id);
CREATE INDEX IF NOT EXISTS idx_imports_module ON imports(module);
CREATE TABLE IF NOT EXISTS symbol_refs (
    id INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    symbol_id INTEGER REFERENCES symbols(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    line INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_refs_name ON symbol_refs(name);
CREATE TABLE IF NOT EXISTS file_edges (
    id INTEGER PRIMARY KEY,
    src_file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    dst_file_id INTEGER REFERENCES files(id) ON DELETE CASCADE,
    src_module TEXT NOT NULL DEFAULT '',
    dst_module TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'import',
    resolved INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_edges_src ON file_edges(src_file_id);
CREATE INDEX IF NOT EXISTS idx_edges_dst ON file_edges(dst_file_id);
CREATE TABLE IF NOT EXISTS embeddings (
    symbol_id INTEGER PRIMARY KEY REFERENCES symbols(id) ON DELETE CASCADE,
    dim INTEGER NOT NULL,
    vector BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS token_events (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL,
    tool TEXT NOT NULL,
    query TEXT NOT NULL DEFAULT '',
    baseline_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    saved_tokens INTEGER NOT NULL,
    counter TEXT NOT NULL,
    meta_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_events_created ON token_events(created_at);
"""

_FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS fts_symbols USING fts5(
    name,
    qualified_name,
    signature,
    docstring,
    body,
    path,
    tokenize = 'unicode61'
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    """A single SQLite database holding one repository index."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), timeout=30, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.fts_enabled = False
        self.initialize()

    # -- setup ---------------------------------------------------------------

    def initialize(self) -> None:
        with self._lock:
            if str(self.path) != ":memory:":
                try:
                    self.conn.execute("PRAGMA journal_mode=WAL")
                except sqlite3.OperationalError:
                    pass
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.executescript(_BASE_SCHEMA)
            try:
                self.conn.executescript(_FTS_SCHEMA)
                self.fts_enabled = True
            except sqlite3.OperationalError:
                self.fts_enabled = False
            self.conn.commit()
            self.set_meta("schema_version", str(SCHEMA_VERSION))

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- meta ----------------------------------------------------------------

    def set_meta(self, key: str, value: str) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    def get_meta(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            row = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def generation(self) -> int:
        return int(self.get_meta("generation", "0") or 0)

    def bump_generation(self) -> int:
        value = self.generation() + 1
        self.set_meta("generation", str(value))
        return value

    # -- files ---------------------------------------------------------------

    def file_state(self) -> dict[str, sqlite3.Row]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT id, path, content_hash, mtime_ns, token_count FROM files"
            ).fetchall()
        return {row["path"]: row for row in rows}

    def get_file(self, path: str) -> sqlite3.Row | None:
        with self._lock:
            return self.conn.execute("SELECT * FROM files WHERE path = ?", (path,)).fetchone()

    def all_files(self) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(
                "SELECT id, path, language, parser, token_count, symbol_count, error "
                "FROM files ORDER BY path"
            ).fetchall()

    def delete_file(self, path: str) -> bool:
        with self._lock, self.conn:
            row = self.conn.execute("SELECT id FROM files WHERE path = ?", (path,)).fetchone()
            if not row:
                return False
            file_id = row["id"]
            if self.fts_enabled:
                self.conn.execute(
                    "DELETE FROM fts_symbols WHERE rowid IN "
                    "(SELECT id FROM symbols WHERE file_id = ?)",
                    (file_id,),
                )
            self.conn.execute("DELETE FROM files WHERE id = ?", (file_id,))
        return True

    def remove_missing(self, seen_paths: Iterable[str]) -> int:
        seen = set(seen_paths)
        removed = 0
        with self._lock:
            rows = self.conn.execute("SELECT path FROM files").fetchall()
        for row in rows:
            if row["path"] not in seen:
                if self.delete_file(row["path"]):
                    removed += 1
        return removed

    # -- writing a parsed file ----------------------------------------------

    def store_parsed_file(self, parsed: ParsedFile, vectors: list[bytes | None] | None = None) -> int:
        """Replace the stored state for one file and return its row id."""
        if vectors is not None and len(vectors) != len(parsed.symbols):
            raise ValueError("vectors must align with parsed.symbols")
        error = "; ".join(parsed.errors) if parsed.errors else None
        with self._lock, self.conn:
            existing = self.conn.execute(
                "SELECT id FROM files WHERE path = ?", (parsed.path,)
            ).fetchone()
            if existing:
                if self.fts_enabled:
                    self.conn.execute(
                        "DELETE FROM fts_symbols WHERE rowid IN "
                        "(SELECT id FROM symbols WHERE file_id = ?)",
                        (existing["id"],),
                    )
                self.conn.execute("DELETE FROM files WHERE id = ?", (existing["id"],))
            cursor = self.conn.execute(
                "INSERT INTO files(path, language, parser, size, mtime_ns, content_hash, "
                "token_count, symbol_count, error, indexed_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    parsed.path,
                    parsed.language,
                    parsed.parser,
                    parsed.size,
                    parsed.mtime_ns,
                    parsed.content_hash,
                    parsed.token_count,
                    len(parsed.symbols),
                    error,
                    _now(),
                ),
            )
            file_id = int(cursor.lastrowid)
            for index, symbol in enumerate(parsed.symbols):
                symbol_cursor = self.conn.execute(
                    "INSERT INTO symbols(file_id, kind, name, qualified_name, parent_qualified, "
                    "start_line, end_line, signature, docstring, body, token_count) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        file_id,
                        symbol.kind,
                        symbol.name,
                        symbol.qualified_name,
                        symbol.parent_qualified,
                        symbol.start_line,
                        symbol.end_line,
                        symbol.signature,
                        symbol.docstring,
                        symbol.body,
                        symbol.token_count,
                    ),
                )
                symbol_id = int(symbol_cursor.lastrowid)
                if self.fts_enabled:
                    self.conn.execute(
                        "INSERT INTO fts_symbols(rowid, name, qualified_name, signature, "
                        "docstring, body, path) VALUES(?,?,?,?,?,?,?)",
                        (
                            symbol_id,
                            symbol.name,
                            symbol.qualified_name,
                            symbol.signature,
                            symbol.docstring,
                            symbol.body[:FTS_BODY_LIMIT],
                            parsed.path,
                        ),
                    )
                if vectors is not None and vectors[index] is not None:
                    self.conn.execute(
                        "INSERT INTO embeddings(symbol_id, dim, vector) VALUES(?,?,?)",
                        (symbol_id, _vector_dim(vectors[index]), vectors[index]),
                    )
                for reference in symbol.references:
                    self.conn.execute(
                        "INSERT INTO symbol_refs(file_id, symbol_id, name, line) VALUES(?,?,?,?)",
                        (file_id, symbol_id, reference, symbol.start_line),
                    )
            for item in parsed.imports:
                self.conn.execute(
                    "INSERT INTO imports(file_id, raw, module, name, alias, line) "
                    "VALUES(?,?,?,?,?,?)",
                    (file_id, item.raw, item.module, item.name, item.alias, item.line),
                )
        return file_id

    # -- reading -------------------------------------------------------------

    def get_symbol(self, symbol_id: int) -> sqlite3.Row | None:
        with self._lock:
            return self.conn.execute(
                "SELECT s.*, f.path, f.language FROM symbols s JOIN files f ON f.id = s.file_id "
                "WHERE s.id = ?",
                (symbol_id,),
            ).fetchone()

    def symbols_under(self, prefix: str, limit: int = 50) -> list[sqlite3.Row]:
        query = (
            "SELECT s.*, f.path, f.language FROM symbols s JOIN files f ON f.id = s.file_id"
        )
        params: list[Any] = []
        if prefix:
            query += " WHERE f.path = ? OR f.path LIKE ?"
            params.extend([prefix, prefix.rstrip("/") + "/%"])
        query += (
            " ORDER BY CASE s.kind WHEN 'class' THEN 0 WHEN 'function' THEN 1 "
            "WHEN 'method' THEN 2 ELSE 3 END, s.start_line LIMIT ?"
        )
        params.append(limit)
        with self._lock:
            return self.conn.execute(query, params).fetchall()

    def find_symbols(self, name: str, path_prefix: str | None = None, limit: int = 20) -> list[sqlite3.Row]:
        query = (
            "SELECT s.*, f.path FROM symbols s JOIN files f ON f.id = s.file_id "
            "WHERE (s.name = ? OR s.qualified_name = ? OR s.name LIKE ?)"
        )
        params: list[Any] = [name, name, f"%{name}%"]
        if path_prefix:
            query += " AND f.path LIKE ?"
            params.append(f"{path_prefix}%")
        query += " ORDER BY CASE WHEN s.name = ? THEN 0 WHEN s.qualified_name = ? THEN 1 ELSE 2 END, s.id LIMIT ?"
        params.extend([name, name, limit])
        with self._lock:
            return self.conn.execute(query, params).fetchall()

    def symbols_for_file(self, path: str) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(
                "SELECT s.*, f.path, f.language FROM symbols s "
                "JOIN files f ON f.id = s.file_id "
                "WHERE f.path = ? ORDER BY s.start_line",
                (path,),
            ).fetchall()

    def all_imports(self) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(
                "SELECT i.*, f.path AS src_path FROM imports i JOIN files f ON f.id = i.file_id"
            ).fetchall()

    def edges(self) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute("SELECT * FROM file_edges").fetchall()

    def replace_edges(self, edges: Iterable[tuple[int, int | None, str, str, str, int]]) -> None:
        with self._lock, self.conn:
            self.conn.execute("DELETE FROM file_edges")
            self.conn.executemany(
                "INSERT INTO file_edges(src_file_id, dst_file_id, src_module, dst_module, "
                "kind, resolved) VALUES(?,?,?,?,?,?)",
                list(edges),
            )

    def iter_vectors(self) -> list[tuple[int, bytes]]:
        with self._lock:
            rows = self.conn.execute("SELECT symbol_id, vector FROM embeddings").fetchall()
        return [(row["symbol_id"], row["vector"]) for row in rows]

    def vectors_with_metadata(self, path_prefix: str | None = None) -> list[sqlite3.Row]:
        query = (
            "SELECT e.symbol_id, e.vector, s.name, s.qualified_name, s.kind, "
            "s.start_line, s.end_line, s.signature, s.docstring, f.path "
            "FROM embeddings e JOIN symbols s ON s.id = e.symbol_id "
            "JOIN files f ON f.id = s.file_id"
        )
        params: list[Any] = []
        if path_prefix:
            query += " WHERE f.path LIKE ?"
            params.append(f"{path_prefix}%")
        with self._lock:
            return self.conn.execute(query, params).fetchall()

    def symbol_metadata(self, ids: Iterable[int]) -> dict[int, sqlite3.Row]:
        values = list(ids)
        if not values:
            return {}
        placeholders = ",".join("?" for _ in values)
        with self._lock:
            rows = self.conn.execute(
                f"SELECT s.id, s.name, s.qualified_name, s.kind, s.start_line, s.end_line, "
                f"s.signature, s.docstring, f.path FROM symbols s "
                f"JOIN files f ON f.id = s.file_id WHERE s.id IN ({placeholders})",
                values,
            ).fetchall()
        return {row["id"]: row for row in rows}

    def keyword_rows(self, match: str, limit: int, path_prefix: str | None = None) -> list[sqlite3.Row]:
        if not self.fts_enabled:
            return []
        query = (
            "SELECT s.id, s.name, s.qualified_name, s.kind, s.start_line, s.end_line, "
            "s.signature, s.docstring, f.path, bm25(fts_symbols) AS rank "
            "FROM fts_symbols JOIN symbols s ON s.id = fts_symbols.rowid "
            "JOIN files f ON f.id = s.file_id WHERE fts_symbols MATCH ?"
        )
        params: list[Any] = [match]
        if path_prefix:
            query += " AND f.path LIKE ?"
            params.append(f"{path_prefix}%")
        query += " ORDER BY rank LIMIT ?"
        params.append(limit)
        with self._lock:
            return self.conn.execute(query, params).fetchall()

    def like_rows(self, tokens: list[str], limit: int, path_prefix: str | None = None) -> list[sqlite3.Row]:
        if not tokens:
            return []
        clauses = []
        params: list[Any] = []
        for token in tokens:
            clauses.append("(s.name LIKE ? OR s.qualified_name LIKE ? OR s.signature LIKE ? OR s.docstring LIKE ?)")
            params.extend([f"%{token}%"] * 4)
        query = (
            "SELECT s.id, s.name, s.qualified_name, s.kind, s.start_line, s.end_line, "
            "s.signature, s.docstring, f.path, 0.0 AS rank FROM symbols s "
            "JOIN files f ON f.id = s.file_id WHERE " + " OR ".join(clauses)
        )
        if path_prefix:
            query += " AND f.path LIKE ?"
            params.append(f"{path_prefix}%")
        query += " LIMIT ?"
        params.append(limit)
        with self._lock:
            return self.conn.execute(query, params).fetchall()

    # -- stats ---------------------------------------------------------------

    def counts(self) -> dict[str, int]:
        with self._lock:
            files = self.conn.execute("SELECT COUNT(*) AS n FROM files").fetchone()["n"]
            symbols = self.conn.execute("SELECT COUNT(*) AS n FROM symbols").fetchone()["n"]
            imports = self.conn.execute("SELECT COUNT(*) AS n FROM imports").fetchone()["n"]
            vectors = self.conn.execute("SELECT COUNT(*) AS n FROM embeddings").fetchone()["n"]
            tokens = self.conn.execute(
                "SELECT COALESCE(SUM(token_count), 0) AS n FROM files"
            ).fetchone()["n"]
        return {
            "files": int(files),
            "symbols": int(symbols),
            "imports": int(imports),
            "vectors": int(vectors),
            "total_file_tokens": int(tokens),
        }

    def languages(self) -> dict[str, int]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT language, COUNT(*) AS n FROM files GROUP BY language ORDER BY n DESC"
            ).fetchall()
        return {row["language"]: int(row["n"]) for row in rows}

    def tokens_for_paths(self, paths: Iterable[str]) -> int:
        """Measured token total of the given indexed files (0 when absent)."""
        values = list(dict.fromkeys(paths))
        if not values:
            return 0
        placeholders = ",".join("?" for _ in values)
        with self._lock:
            row = self.conn.execute(
                f"SELECT COALESCE(SUM(token_count), 0) AS n FROM files "
                f"WHERE path IN ({placeholders})",
                values,
            ).fetchone()
        return int(row["n"])

    def tokens_for_prefix(self, prefix: str) -> int:
        """Measured token total of every indexed file under ``prefix``."""
        prefix = (prefix or "").strip("/")
        with self._lock:
            if not prefix:
                row = self.conn.execute(
                    "SELECT COALESCE(SUM(token_count), 0) AS n FROM files"
                ).fetchone()
            else:
                row = self.conn.execute(
                    "SELECT COALESCE(SUM(token_count), 0) AS n FROM files "
                    "WHERE path = ? OR path LIKE ?",
                    (prefix, prefix + "/%"),
                ).fetchone()
        return int(row["n"])

    # -- token savings -------------------------------------------------------

    def record_event(
        self,
        tool: str,
        query: str,
        baseline_tokens: int,
        output_tokens: int,
        counter: str,
        meta: dict[str, Any] | None = None,
    ) -> None:
        saved = int(baseline_tokens) - int(output_tokens)
        with self._lock, self.conn:
            self.conn.execute(
                "INSERT INTO token_events(created_at, tool, query, baseline_tokens, "
                "output_tokens, saved_tokens, counter, meta_json) VALUES(?,?,?,?,?,?,?,?)",
                (
                    _now(),
                    tool,
                    (query or "")[:500],
                    int(baseline_tokens),
                    int(output_tokens),
                    saved,
                    counter,
                    json.dumps(meta or {}),
                ),
            )

    def savings_summary(self, since: str | None = None) -> dict[str, Any]:
        query = (
            "SELECT COUNT(*) AS events, COALESCE(SUM(baseline_tokens),0) AS baseline, "
            "COALESCE(SUM(output_tokens),0) AS output, COALESCE(SUM(saved_tokens),0) AS saved "
            "FROM token_events"
        )
        params: list[Any] = []
        if since:
            query += " WHERE created_at >= ?"
            params.append(since)
        with self._lock:
            totals = self.conn.execute(query, params).fetchone()
            by_tool = self.conn.execute(
                "SELECT tool, COUNT(*) AS events, COALESCE(SUM(baseline_tokens),0) AS baseline, "
                "COALESCE(SUM(output_tokens),0) AS output, COALESCE(SUM(saved_tokens),0) AS saved "
                "FROM token_events" + (" WHERE created_at >= ?" if since else "") +
                " GROUP BY tool ORDER BY saved DESC",
                params,
            ).fetchall()
            counters = self.conn.execute(
                "SELECT counter, COUNT(*) AS n FROM token_events" +
                (" WHERE created_at >= ?" if since else "") +
                " GROUP BY counter",
                params,
            ).fetchall()
            last = self.conn.execute(
                "SELECT created_at FROM token_events ORDER BY id DESC LIMIT 1"
            ).fetchone()
        baseline = int(totals["baseline"])
        saved = int(totals["saved"])
        return {
            "events": int(totals["events"]),
            "baseline_tokens": baseline,
            "output_tokens": int(totals["output"]),
            "saved_tokens": saved,
            "savings_pct": round((saved / baseline * 100.0) if baseline else 0.0, 2),
            "by_tool": {
                row["tool"]: {
                    "events": int(row["events"]),
                    "baseline_tokens": int(row["baseline"]),
                    "output_tokens": int(row["output"]),
                    "saved_tokens": int(row["saved"]),
                }
                for row in by_tool
            },
            "counters": {row["counter"]: int(row["n"]) for row in counters},
            "last_event_at": last["created_at"] if last else None,
            "since": since,
        }


def _vector_dim(vector: bytes) -> int:
    # float32 => 4 bytes per dimension
    return len(vector) // 4
