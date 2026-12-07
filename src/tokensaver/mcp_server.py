"""MCP server exposing the eight TokenSaver tools over stdio or HTTP.

The SDK is imported lazily so the rest of the package (and the CLI) works when
``mcp`` is not installed. Install it with ``pip install 'tokensaver-ai[mcp]'``
or ``pip install 'mcp>=1.2'``. Both SDK generations are supported: v1 exposes
``mcp.server.fastmcp.FastMCP`` and v2 renames it to
``mcp.server.mcpserver.MCPServer``.
"""

from __future__ import annotations

import argparse
import sys
from typing import Any

from .tools import TokenSaverTools

INSTRUCTIONS = """\
TokenSaver AI is a local codebase context compiler. It indexes the repository on
this machine into a private SQLite database and never sends code anywhere.

Recommended workflow:
1. Call `index_repository` once (or `update_index` after edits).
2. Use `search_codebase` to locate symbols, then `get_relevant_context` to get a
   token-budgeted, line-referenced context package for your task.
3. Use `get_symbol_definition`, `find_dependencies` and `get_file_structure` for
   targeted follow-ups.
4. Call `get_token_savings` to see measured token savings.

Every result includes real file paths and line ranges. Omitted candidates are
reported explicitly; nothing is silently dropped. Token savings are computed
only from measured token counts, never estimated.
"""


_MCP_V2 = False


def build_server(
    root: str | None = None,
    config_path: str | None = None,
    host: str = "127.0.0.1",
    port: int = 8000,
):
    """Create a FastMCP/MCPServer instance bound to the given repository root."""
    global _MCP_V2
    try:
        # MCP SDK 2.x renamed FastMCP to MCPServer.
        from mcp.server.mcpserver import MCPServer as FastMCP  # type: ignore

        _MCP_V2 = True
    except Exception:
        try:
            from mcp.server.fastmcp import FastMCP  # type: ignore import-not-found

            _MCP_V2 = False
        except Exception as exc:  # pragma: no cover - optional dependency
            raise RuntimeError(
                "The MCP SDK is not installed. Install it with "
                "`pip install 'mcp>=1.2'` (or `pip install 'tokensaver-ai[mcp]'`)."
            ) from exc

    tools = TokenSaverTools(root=root, config_path=config_path)
    options: dict[str, Any] = {
        "name": "tokensaver-ai",
        "instructions": INSTRUCTIONS,
    }
    if not _MCP_V2:
        # v1 keeps HTTP binding on the constructor; v2 moves it to run().
        options.update(host=host, port=port)
    server = FastMCP(**options)

    @server.tool()
    def index_repository(
        root: str | None = None,
        force: bool = False,
        workers: int | None = None,
    ) -> dict[str, Any]:
        """Build or refresh the full index for a repository.

        Args:
            root: Repository path. Defaults to the configured/active repository.
            force: Re-parse every file instead of only changed ones.
            workers: Worker process count; omit for automatic selection.
        """
        return tools.index_repository(root=root, force=force, workers=workers)

    @server.tool()
    def search_codebase(
        query: str,
        limit: int | None = None,
        mode: str = "hybrid",
        path: str | None = None,
        root: str | None = None,
    ) -> dict[str, Any]:
        """Search indexed symbols by meaning and keywords.

        Args:
            query: Natural-language or identifier query.
            limit: Maximum results (default from config, usually 10).
            mode: One of "hybrid" (default), "keyword" or "semantic".
            path: Only search files under this repository-relative path.
            root: Repository path; defaults to the active repository.
        """
        return tools.search_codebase(
            query=query, limit=limit, mode=mode, path=path, root=root
        )

    @server.tool()
    def get_relevant_context(
        task: str,
        token_budget: int | None = None,
        files: list[str] | None = None,
        max_items: int | None = None,
        root: str | None = None,
    ) -> dict[str, Any]:
        """Compile a token-budgeted context package for a coding task.

        Returns a ready-to-use markdown context string with exact file paths and
        line ranges, plus structured metrics and an explicit list of omitted
        candidates. The `context` field never exceeds `token_budget`.

        Args:
            task: What you are trying to implement or debug.
            token_budget: Maximum tokens for the context text.
            files: Restrict to these repository-relative files or directories.
            max_items: Maximum number of symbols to expand.
            root: Repository path; defaults to the active repository.
        """
        return tools.get_relevant_context(
            task=task,
            token_budget=token_budget,
            files=files,
            max_items=max_items,
            root=root,
        )

    @server.tool()
    def get_file_structure(
        path: str | None = None,
        depth: int = 2,
        include_symbols: bool = True,
        root: str | None = None,
    ) -> dict[str, Any]:
        """Return the indexed directory tree, optionally with symbols per file.

        Args:
            path: Repository-relative file or directory to root the tree at.
            depth: Maximum directory depth (0-10).
            include_symbols: Attach symbol names and line ranges to each file.
            root: Repository path; defaults to the active repository.
        """
        return tools.get_file_structure(
            path=path,
            depth=depth,
            include_symbols=include_symbols,
            root=root,
        )

    @server.tool()
    def find_dependencies(
        path: str,
        direction: str = "both",
        depth: int = 1,
        root: str | None = None,
    ) -> dict[str, Any]:
        """List files imported by, or importing, a given file.

        Unresolved imports are returned explicitly rather than guessed.

        Args:
            path: Repository-relative file path.
            direction: "out" (imports), "in" (importers) or "both".
            depth: Traversal depth (1-10).
            root: Repository path; defaults to the active repository.
        """
        return tools.find_dependencies(
            path=path, direction=direction, depth=depth, root=root
        )

    @server.tool()
    def get_symbol_definition(
        name: str,
        path: str | None = None,
        limit: int = 10,
        root: str | None = None,
    ) -> dict[str, Any]:
        """Return exact definitions and known call sites for a symbol name.

        Args:
            name: Symbol name, qualified name, or partial name.
            path: Restrict matches to this repository-relative path prefix.
            limit: Maximum number of definitions to return.
            root: Repository path; defaults to the active repository.
        """
        return tools.get_symbol_definition(
            name=name, path=path, limit=limit, root=root
        )

    @server.tool()
    def update_index(
        workers: int | None = None,
        root: str | None = None,
    ) -> dict[str, Any]:
        """Incrementally re-index only files whose content changed.

        Args:
            workers: Worker process count; omit for automatic selection.
            root: Repository path; defaults to the active repository.
        """
        return tools.update_index(workers=workers, root=root)

    @server.tool()
    def get_token_savings(
        since: str | None = None,
        root: str | None = None,
    ) -> dict[str, Any]:
        """Report measured token savings from recorded tool calls.

        Args:
            since: ISO-8601 timestamp; only include events at or after it.
            root: Repository path; defaults to the active repository.
        """
        return tools.get_token_savings(since=since, root=root)

    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tokensaver-mcp",
        description="Run the TokenSaver AI MCP server.",
    )
    parser.add_argument(
        "--root",
        default=None,
        help="Repository to index (default: current directory or TOKENSAVER_ROOT).",
    )
    parser.add_argument("--config", default=None, help="Path to tokensaver.toml.")
    parser.add_argument(
        "--transport",
        choices=("stdio", "sse", "streamable-http"),
        default="stdio",
        help="MCP transport (default: stdio).",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host for HTTP transports.")
    parser.add_argument("--port", type=int, default=8000, help="Bind port for HTTP transports.")
    args = parser.parse_args(argv)

    try:
        server = build_server(
            root=args.root,
            config_path=args.config,
            host=args.host,
            port=args.port,
        )
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    print(
        f"TokenSaver AI MCP server ready ({args.transport}); "
        "code stays local, no network calls.",
        file=sys.stderr,
    )
    if _MCP_V2:
        if args.transport == "stdio":
            server.run(transport="stdio")
        else:
            server.run(
                transport=args.transport,
                host=args.host,
                port=args.port,
            )
    else:
        try:
            server.run(transport=args.transport)
        except TypeError:  # older SDK without the transport argument
            server.run()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
