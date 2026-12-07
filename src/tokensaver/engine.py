"""High-level engine used by both the CLI and the MCP tools.

One :class:`Engine` owns the SQLite index for a single repository root and
exposes every operation as a plain method returning JSON-serialisable data.
This keeps the MCP layer and the CLI thin and makes the whole tool testable
without the MCP SDK installed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import Config
from .context import ContextCompiler
from .db import Database
from .embedder import HashingEmbedder
from .graph import Graph
from .indexer import Indexer
from .models import SearchHit
from .parsers import parser_backends
from .search import Searcher
from .tokens import TokenCounter

VALID_MODES = {"hybrid", "keyword", "semantic"}


class Engine:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.counter = TokenCounter(config.counter)
        self.embedder = HashingEmbedder(config.embed_dim)
        self.db = Database(config.db_path)
        self.searcher = Searcher(self.db, self.embedder)
        self.graph = Graph(self.db, str(config.root))
        self.indexer = Indexer(self.db, config, self.counter, self.embedder)
        self.compiler = ContextCompiler(self.db, self.searcher, self.counter, config)

    # -- lifecycle -----------------------------------------------------------

    @classmethod
    def open(
        cls,
        root: str | Path | None = None,
        config_path: str | Path | None = None,
        **overrides: Any,
    ) -> "Engine":
        config = Config.load(root=root, config_path=config_path)
        if overrides:
            config = config.with_overrides(**overrides)
        return cls(config)

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> "Engine":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- indexing ------------------------------------------------------------

    def index(self, force: bool = False, workers: int | None = None) -> dict[str, Any]:
        stats = self.indexer.index(force=force, workers=workers)
        self.searcher.invalidate()
        counts = self.db.counts()
        return {
            "root": stats.root,
            "index_path": str(self.config.db_path),
            "files_scanned": stats.files_scanned,
            "files_indexed": stats.files_indexed,
            "files_skipped": stats.files_skipped,
            "files_removed": stats.files_removed,
            "symbols_indexed": stats.symbols,
            "imports_indexed": stats.imports,
            "duration_ms": stats.duration_ms,
            "parser_usage": stats.parser_usage,
            "languages": stats.languages,
            "errors": stats.errors,
            "index": counts,
        }

    def update(self, workers: int | None = None) -> dict[str, Any]:
        return self.index(force=False, workers=workers)

    # -- search --------------------------------------------------------------

    def search(
        self,
        query: str,
        limit: int | None = None,
        mode: str = "hybrid",
        path: str | None = None,
    ) -> dict[str, Any]:
        if not query or not query.strip():
            raise ValueError("query must be a non-empty string")
        if mode not in VALID_MODES:
            raise ValueError(
                f"unknown search mode {mode!r}; expected one of {sorted(VALID_MODES)}"
            )
        limit = max(1, min(int(limit or self.config.search_limit), 100))
        hits = self.searcher.search(query, limit=limit, mode=mode, path_prefix=path)
        results = [hit.to_dict() for hit in hits]
        content = {"query": query, "mode": mode, "path": path, "results": results}
        baseline = self.db.tokens_for_paths({hit.file for hit in hits})
        metrics = self._measure("search_codebase", query, content, baseline, {"hits": len(hits)})
        return {
            "query": query,
            "mode": mode,
            "count": len(results),
            "results": results,
            "metrics": metrics,
        }

    # -- context -------------------------------------------------------------

    def context(
        self,
        task: str,
        token_budget: int | None = None,
        files: list[str] | str | None = None,
        max_items: int | None = None,
    ) -> dict[str, Any]:
        if not (task and task.strip()) and not files:
            raise ValueError("task must be a non-empty string unless files are provided")
        result = self.compiler.build(
            task=task,
            token_budget=token_budget,
            files=files,
            max_items=max_items,
        )
        return result.to_dict()

    # -- structure / graph / symbols ----------------------------------------

    def structure(
        self,
        path: str | None = None,
        depth: int = 2,
        include_symbols: bool = True,
    ) -> dict[str, Any]:
        result = self.graph.file_structure(
            path=path, depth=depth, include_symbols=include_symbols
        )
        baseline = self.db.tokens_for_prefix(path or "")
        content = {
            "path": result["path"],
            "file_count": result["file_count"],
            "tree": result["tree"],
        }
        metrics = self._measure(
            "get_file_structure", path or ".", content, baseline, {"files": result["file_count"]}
        )
        return {
            "path": result["path"],
            "file_count": result["file_count"],
            "tree": result["tree"],
            "metrics": metrics,
        }

    def dependencies(
        self,
        path: str,
        direction: str = "both",
        depth: int = 1,
    ) -> dict[str, Any]:
        if not path or not path.strip():
            raise ValueError("path must be a non-empty string")
        result = self.graph.find_dependencies(path=path, direction=direction, depth=depth)
        if result.get("found"):
            baseline_paths = [result["path"]]
            baseline_paths.extend(
                item["path"] for item in result["dependencies"] if item.get("path")
            )
            baseline = self.db.tokens_for_paths(baseline_paths)
        else:
            baseline = 0
        content = {
            "path": result["path"],
            "found": result.get("found", False),
            "error": result.get("error"),
            "direction": result.get("direction", direction),
            "depth": result.get("depth", depth),
            "dependencies": result.get("dependencies", []),
            "unresolved": result.get("unresolved", []),
        }
        metrics = self._measure(
            "find_dependencies",
            path,
            content,
            baseline,
            {"dependencies": len(content["dependencies"])},
        )
        return {**content, "metrics": metrics}

    def symbol(
        self,
        name: str,
        path: str | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        if not name or not name.strip():
            raise ValueError("name must be a non-empty string")
        result = self.graph.find_symbol(name=name, path=path, limit=limit)
        baseline = self.db.tokens_for_paths(
            {match["file"] for match in result.get("matches", [])}
        )
        metrics = self._measure(
            "get_symbol_definition",
            name,
            result,
            baseline,
            {"matches": len(result.get("matches", []))},
        )
        return {**result, "metrics": metrics}

    # -- reporting -----------------------------------------------------------

    def stats(self) -> dict[str, Any]:
        counts = self.db.counts()
        return {
            "root": str(self.config.root),
            "index_path": str(self.config.db_path),
            "indexed": counts["files"] > 0,
            "files": counts["files"],
            "symbols": counts["symbols"],
            "imports": counts["imports"],
            "vectors": counts["vectors"],
            "total_file_tokens": counts["total_file_tokens"],
            "languages": self.db.languages(),
            "parsers": parser_backends(),
            "token_counter": self.counter.describe(),
            "embedder": {"name": self.embedder.name, "dim": self.embedder.dim},
            "settings": {
                "token_budget": self.config.token_budget,
                "search_limit": self.config.search_limit,
                "max_context_items": self.config.max_context_items,
                "workers": self.config.workers,
                "max_file_bytes": self.config.max_file_bytes,
            },
            "index_generation": self.db.generation(),
        }

    def savings(self, since: str | None = None) -> dict[str, Any]:
        summary = self.db.savings_summary(since=since)
        summary["counter"] = self.counter.describe()
        summary["note"] = (
            "Savings are measured from the actual token counts of full files versus "
            "the exact text returned by each tool. No value is estimated."
        )
        return summary

    # -- helpers -------------------------------------------------------------

    def _measure(
        self,
        tool: str,
        query: str,
        content: dict[str, Any],
        baseline: int,
        meta: dict[str, Any],
    ) -> dict[str, Any]:
        """Measure the payload, record the event and return the metrics block."""
        output = self.counter.count(
            json.dumps(content, ensure_ascii=False, sort_keys=True, default=str)
        )
        saved = int(baseline) - output
        self.db.record_event(
            tool,
            query,
            baseline,
            output,
            self.counter.name,
            {**meta, "counter_exact": self.counter.exact},
        )
        return {
            "baseline_tokens": int(baseline),
            "output_tokens": output,
            "saved_tokens": saved,
            "savings_pct": round((saved / baseline * 100.0) if baseline else 0.0, 2),
            "counter": self.counter.name,
            "counter_exact": self.counter.exact,
        }


def hit_brief(hit: SearchHit) -> dict[str, Any]:
    """Compact, stable representation of a search hit for logs."""
    return {
        "file": hit.file,
        "location": hit.location,
        "qualified_name": hit.qualified_name,
        "score": hit.score,
    }
