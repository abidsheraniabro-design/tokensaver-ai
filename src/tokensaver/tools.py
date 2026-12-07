"""The eight TokenSaver tools, as plain Python methods.

Keeping this layer free of any MCP import means the exact code the server
exposes can be unit- and integration-tested on any platform. The FastMCP
wrappers in :mod:`tokensaver.mcp_server` only translate signatures.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .config import Config
from .engine import Engine

TOOL_NAMES = (
    "index_repository",
    "search_codebase",
    "get_relevant_context",
    "get_file_structure",
    "find_dependencies",
    "get_symbol_definition",
    "update_index",
    "get_token_savings",
)


class TokenSaverTools:
    """Stateful facade over one or more repository indexes.

    ``root`` selects the repository. When omitted, the last explicitly used
    repository stays active; with no prior call the current working directory
    is used. Every tool also accepts ``root`` so a single server can serve
    several checkouts without restarting.
    """

    def __init__(
        self,
        root: str | Path | None = None,
        config_path: str | Path | None = None,
        config: Config | None = None,
    ) -> None:
        self._config_path = config_path
        self._engines: dict[str, Engine] = {}
        self._active_root: str | None = None
        if config is not None:
            engine = Engine(config)
            self._engines[str(config.root)] = engine
            self._active_root = str(config.root)
        elif root is not None:
            self._install(Engine.open(root=root, config_path=config_path))

    # -- lifecycle -----------------------------------------------------------

    def _install(self, engine: Engine) -> Engine:
        key = str(engine.config.root)
        previous = self._engines.get(key)
        if previous is not None and previous is not engine:
            previous.close()
        self._engines[key] = engine
        self._active_root = key
        return engine

    def engine(self, root: str | Path | None = None) -> Engine:
        if root is not None:
            key = str(Path(root).expanduser().resolve())
            existing = self._engines.get(key)
            if existing is not None:
                self._active_root = key
                return existing
            return self._install(Engine.open(root=key, config_path=self._config_path))
        if self._active_root is None:
            return self._install(Engine.open(root=None, config_path=self._config_path))
        return self._engines[self._active_root]

    def close(self) -> None:
        for engine in self._engines.values():
            engine.close()
        self._engines.clear()
        self._active_root = None

    def __enter__(self) -> "TokenSaverTools":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- 1. index_repository -------------------------------------------------

    def index_repository(
        self,
        root: str | None = None,
        force: bool = False,
        workers: int | None = None,
    ) -> dict[str, Any]:
        """Build or refresh the full index for a repository."""
        return self.engine(root).index(force=bool(force), workers=workers)

    # -- 2. search_codebase --------------------------------------------------

    def search_codebase(
        self,
        query: str,
        limit: int | None = None,
        mode: str = "hybrid",
        path: str | None = None,
        root: str | None = None,
    ) -> dict[str, Any]:
        """Find symbols relevant to a query, with file paths and line ranges."""
        if not query or not query.strip():
            raise ValueError("query must be a non-empty string")
        return self.engine(root).search(
            query.strip(), limit=limit, mode=mode, path=path
        )

    # -- 3. get_relevant_context ---------------------------------------------

    def get_relevant_context(
        self,
        task: str,
        token_budget: int | None = None,
        files: list[str] | None = None,
        max_items: int | None = None,
        root: str | None = None,
    ) -> dict[str, Any]:
        """Compile a token-budgeted context package for a task."""
        if not (task and task.strip()) and not files:
            raise ValueError("task must be a non-empty string unless files are provided")
        return self.engine(root).context(
            (task or "").strip(),
            token_budget=token_budget,
            files=files,
            max_items=max_items,
        )

    # -- 4. get_file_structure -----------------------------------------------

    def get_file_structure(
        self,
        path: str | None = None,
        depth: int = 2,
        include_symbols: bool = True,
        root: str | None = None,
    ) -> dict[str, Any]:
        """Return the indexed directory tree, optionally with symbols per file."""
        return self.engine(root).structure(
            path=path, depth=depth, include_symbols=bool(include_symbols)
        )

    # -- 5. find_dependencies ------------------------------------------------

    def find_dependencies(
        self,
        path: str,
        direction: str = "both",
        depth: int = 1,
        root: str | None = None,
    ) -> dict[str, Any]:
        """Return files that ``path`` imports and/or files that import it."""
        if not path or not path.strip():
            raise ValueError("path must be a non-empty string")
        return self.engine(root).dependencies(
            path.strip(), direction=direction, depth=depth
        )

    # -- 6. get_symbol_definition -------------------------------------------

    def get_symbol_definition(
        self,
        name: str,
        path: str | None = None,
        limit: int = 10,
        root: str | None = None,
    ) -> dict[str, Any]:
        """Return exact definitions (body included) and known references."""
        if not name or not name.strip():
            raise ValueError("name must be a non-empty string")
        return self.engine(root).symbol(name.strip(), path=path, limit=limit)

    # -- 7. update_index -----------------------------------------------------

    def update_index(
        self,
        workers: int | None = None,
        root: str | None = None,
    ) -> dict[str, Any]:
        """Incrementally re-index only files whose content changed."""
        return self.engine(root).update(workers=workers)

    # -- 8. get_token_savings ------------------------------------------------

    def get_token_savings(
        self,
        since: str | None = None,
        root: str | None = None,
    ) -> dict[str, Any]:
        """Report measured token savings from recorded tool calls."""
        return self.engine(root).savings(since=since)
