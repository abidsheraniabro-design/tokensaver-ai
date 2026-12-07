"""Index orchestration: scan, hash, parse (parallel), store, rebuild graph."""

from __future__ import annotations

import time
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

from .config import Config
from .db import Database
from .embedder import HashingEmbedder, serialize
from .graph import Graph
from .models import IndexStats, ParsedFile
from .parsers import parse_file
from .parsers.base import ParseContext
from .scanner import hash_file, read_source, scan_repository
from .tokens import TokenCounter


@lru_cache(maxsize=4)
def _counter(preference: str) -> TokenCounter:
    return TokenCounter(preference)


def _parse_one(payload: tuple[str, str, str, int, str]) -> ParsedFile:
    """Parse a single file in a worker process. Never raises."""
    path, rel, language, max_bytes, counter_preference = payload
    counter = _counter(counter_preference)
    try:
        text, error = read_source(path, max_bytes)
        if error and not text:
            return ParsedFile(
                path=rel, language=language, parser="skipped", errors=[error]
            )
        result = parse_file(
            ParseContext(path=Path(path), rel=rel, language=language, text=text)
        )
        parsed = result.parsed
        if error:
            parsed.errors.append(error)
        parsed.token_count = counter.count(text)
        for symbol in parsed.symbols:
            symbol.token_count = counter.count(symbol.body)
        return parsed
    except Exception as exc:  # pragma: no cover - defensive
        return ParsedFile(
            path=rel,
            language=language,
            parser="error",
            errors=[f"{exc.__class__.__name__}: {exc}"],
        )


class Indexer:
    def __init__(
        self,
        db: Database,
        config: Config,
        counter: TokenCounter,
        embedder: HashingEmbedder,
    ) -> None:
        self.db = db
        self.config = config
        self.counter = counter
        self.embedder = embedder

    def index(self, force: bool = False, workers: int | None = None) -> IndexStats:
        started = time.perf_counter()
        entries = scan_repository(self.config.root, self.config)
        state = self.db.file_state()
        stats = IndexStats(root=str(self.config.root), files_scanned=len(entries))
        changed: list = []
        for entry in entries:
            try:
                digest = hash_file(entry.path)
            except OSError as exc:
                stats.errors.append(
                    {"path": entry.rel, "error": f"hash failed: {exc.__class__.__name__}"}
                )
                continue
            entry.content_hash = digest
            previous = state.get(entry.rel)
            if not force and previous and previous["content_hash"] == digest:
                stats.files_skipped += 1
                continue
            changed.append(entry)

        payloads = [
            (str(entry.path), entry.rel, entry.language, self.config.max_file_bytes, self.config.counter)
            for entry in changed
        ]
        selected_workers = workers if workers is not None else self.config.effective_workers(len(payloads))
        parsed_files = self._parse_all(payloads, selected_workers, stats)

        metadata = {entry.rel: entry for entry in entries}
        for parsed in parsed_files:
            entry = metadata.get(parsed.path)
            if entry is not None:
                parsed.content_hash = entry.content_hash
                parsed.size = entry.size
                parsed.mtime_ns = entry.mtime_ns
            vectors = [serialize(self.embedder.embed_symbol(symbol)) for symbol in parsed.symbols]
            try:
                self.db.store_parsed_file(parsed, vectors)
            except Exception as exc:  # pragma: no cover - defensive
                stats.errors.append(
                    {"path": parsed.path, "error": f"store failed: {exc.__class__.__name__}"}
                )
                continue
            stats.files_indexed += 1
            stats.symbols += len(parsed.symbols)
            stats.imports += len(parsed.imports)
            stats.parser_usage[parsed.parser] = stats.parser_usage.get(parsed.parser, 0) + 1
            stats.languages[parsed.language] = stats.languages.get(parsed.language, 0) + 1
            if parsed.errors:
                stats.errors.append({"path": parsed.path, "error": "; ".join(parsed.errors)})

        stats.files_removed = self.db.remove_missing([entry.rel for entry in entries])
        if stats.files_indexed or stats.files_removed:
            Graph(self.db, str(self.config.root)).build_edges()

        self.db.set_meta("root", str(self.config.root))
        self.db.set_meta("embed_dim", str(self.config.embed_dim))
        self.db.set_meta("counter", self.counter.name)
        if stats.files_indexed or stats.files_removed or stats.files_scanned == 0:
            self.db.bump_generation()
        stats.duration_ms = int((time.perf_counter() - started) * 1000)
        return stats

    def _parse_all(
        self, payloads: list[tuple[str, str, str, int, str]], workers: int, stats: IndexStats
    ) -> list[ParsedFile]:
        if not payloads:
            return []
        if workers > 1 and len(payloads) > 1:
            chunksize = max(1, len(payloads) // (workers * 4))
            try:
                with ProcessPoolExecutor(max_workers=workers) as pool:
                    return list(pool.map(_parse_one, payloads, chunksize=chunksize))
            except Exception as exc:  # pragma: no cover - platform dependent
                stats.errors.append(
                    {
                        "path": "*",
                        "error": (
                            f"parallel parsing unavailable ({exc.__class__.__name__}); "
                            "retried sequentially"
                        ),
                    }
                )
        return [_parse_one(payload) for payload in payloads]
