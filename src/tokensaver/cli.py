"""Command-line interface for TokenSaver AI."""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any

from . import __version__
from .engine import Engine

MODE_CHOICES = ("hybrid", "keyword", "semantic")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tokensaver",
        description=(
            "Local codebase indexer and context compiler for AI coding agents. "
            "All data stays on this machine."
        ),
    )
    parser.add_argument("--version", action="version", version=f"tokensaver {__version__}")
    parser.add_argument(
        "--root",
        default=None,
        help="Repository root (default: current directory or TOKENSAVER_ROOT).",
    )
    parser.add_argument("--config", default=None, help="Path to tokensaver.toml.")
    parser.add_argument("--db", default=None, help="Override the SQLite index path.")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")

    # The same options are repeated on every subcommand so they may be written
    # either before or after the command. SUPPRESS keeps the global value when
    # the subcommand does not set them.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    common.add_argument("--config", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    common.add_argument("--db", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help=argparse.SUPPRESS)

    sub = parser.add_subparsers(dest="command", required=True)

    index = sub.add_parser("index", parents=[common], help="Build or refresh the index.")
    index.add_argument("--force", action="store_true", help="Re-parse every file.")
    index.add_argument("--workers", type=int, default=None, help="Worker process count.")

    update = sub.add_parser(
        "update", parents=[common], help="Incrementally re-index changed files."
    )
    update.add_argument("--workers", type=int, default=None, help="Worker process count.")

    search = sub.add_parser("search", parents=[common], help="Search indexed symbols.")
    search.add_argument("query", help="Natural-language or identifier query.")
    search.add_argument("--limit", type=int, default=None, help="Maximum results.")
    search.add_argument("--mode", choices=MODE_CHOICES, default="hybrid")
    search.add_argument("--path", default=None, help="Restrict to this path prefix.")

    context = sub.add_parser(
        "context", parents=[common], help="Compile a token-budgeted context package."
    )
    context.add_argument("task", help="Task description.")
    context.add_argument("--budget", type=int, default=None, help="Token budget.")
    context.add_argument(
        "--files",
        nargs="+",
        default=None,
        help="Restrict to these files/directories (space separated).",
    )
    context.add_argument("--max-items", type=int, default=None, help="Maximum symbols.")

    structure = sub.add_parser(
        "structure", parents=[common], help="Show the indexed file tree."
    )
    structure.add_argument("path", nargs="?", default=None, help="Subtree path.")
    structure.add_argument("--depth", type=int, default=2, help="Directory depth.")
    structure.add_argument(
        "--no-symbols", action="store_true", help="Do not list symbols per file."
    )

    deps = sub.add_parser(
        "deps", parents=[common], help="Show imports and importers for a file."
    )
    deps.add_argument("path", help="Repository-relative file path.")
    deps.add_argument("--direction", choices=("out", "in", "both"), default="both")
    deps.add_argument("--depth", type=int, default=1)

    symbol = sub.add_parser(
        "symbol", parents=[common], help="Show a symbol definition and references."
    )
    symbol.add_argument("name", help="Symbol name or qualified name.")
    symbol.add_argument("--path", default=None, help="Restrict to this path prefix.")
    symbol.add_argument("--limit", type=int, default=10)

    stats = sub.add_parser("stats", parents=[common], help="Show index statistics.")

    savings = sub.add_parser(
        "savings", parents=[common], help="Show measured token savings."
    )
    savings.add_argument("--since", default=None, help="ISO-8601 lower bound.")

    serve = sub.add_parser(
        "serve", parents=[common], help="Run the MCP server (stdio by default)."
    )
    serve.add_argument(
        "--transport",
        choices=("stdio", "sse", "streamable-http"),
        default="stdio",
    )
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)

    watch_cmd = sub.add_parser(
        "watch", parents=[common], help="Poll for changes and re-index continuously."
    )
    watch_cmd.add_argument("--interval", type=float, default=2.0)
    watch_cmd.add_argument(
        "--cycles", type=int, default=None, help="Stop after N cycles (for scripting)."
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "serve":
        return _serve(args)
    try:
        return _dispatch(args)
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _engine(args: argparse.Namespace) -> Engine:
    overrides: dict[str, Any] = {}
    if getattr(args, "db", None):
        overrides["db_path"] = args.db
    return Engine.open(root=args.root, config_path=args.config, **overrides)


def _dispatch(args: argparse.Namespace) -> int:
    command = args.command
    if command == "index":
        with _engine(args) as engine:
            payload = engine.index(force=args.force, workers=args.workers)
        return _emit(payload, args, _print_index)
    if command == "update":
        with _engine(args) as engine:
            payload = engine.update(workers=args.workers)
        return _emit(payload, args, _print_index)
    if command == "search":
        with _engine(args) as engine:
            payload = engine.search(
                args.query, limit=args.limit, mode=args.mode, path=args.path
            )
        return _emit(payload, args, _print_search)
    if command == "context":
        with _engine(args) as engine:
            payload = engine.context(
                args.task,
                token_budget=args.budget,
                files=args.files,
                max_items=args.max_items,
            )
        return _emit(payload, args, _print_context)
    if command == "structure":
        with _engine(args) as engine:
            payload = engine.structure(
                path=args.path, depth=args.depth, include_symbols=not args.no_symbols
            )
        return _emit(payload, args, _print_structure)
    if command == "deps":
        with _engine(args) as engine:
            payload = engine.dependencies(
                args.path, direction=args.direction, depth=args.depth
            )
        return _emit(payload, args, _print_dependencies)
    if command == "symbol":
        with _engine(args) as engine:
            payload = engine.symbol(args.name, path=args.path, limit=args.limit)
        return _emit(payload, args, _print_symbol)
    if command == "stats":
        with _engine(args) as engine:
            payload = engine.stats()
        return _emit(payload, args, _print_stats)
    if command == "savings":
        with _engine(args) as engine:
            payload = engine.savings(since=args.since)
        return _emit(payload, args, _print_savings)
    if command == "watch":
        return _watch(args)
    raise ValueError(f"unknown command: {command}")


def _serve(args: argparse.Namespace) -> int:
    import os

    from .mcp_server import main as server_main

    if args.db:
        os.environ["TOKENSAVER_DB_PATH"] = args.db
    forwarded: list[str] = ["--transport", args.transport, "--host", args.host,
                            "--port", str(args.port)]
    if args.root:
        forwarded.extend(["--root", args.root])
    if args.config:
        forwarded.extend(["--config", args.config])
    return server_main(forwarded)


def _watch(args: argparse.Namespace) -> int:
    from .watch import watch

    with _engine(args) as engine:
        def report(stats: dict[str, Any]) -> None:
            if args.json:
                print(json.dumps(stats, ensure_ascii=False))
            elif stats["files_indexed"] or stats["files_removed"]:
                print(
                    f"reindexed {stats['files_indexed']} file(s), "
                    f"removed {stats['files_removed']}, "
                    f"{stats['duration_ms']} ms",
                    flush=True,
                )
            elif stats["errors"]:
                print(f"{len(stats['errors'])} index error(s)", file=sys.stderr, flush=True)

        print(
            f"Watching {engine.config.root} every {args.interval:g}s "
            "(Ctrl-C to stop).",
            file=sys.stderr,
            flush=True,
        )
        cycles = watch(
            engine,
            interval=args.interval,
            on_cycle=report,
            max_cycles=args.cycles,
        )
    if args.cycles is not None:
        print(f"completed {cycles} cycle(s)", file=sys.stderr)
    return 0


def _emit(payload: dict[str, Any], args: argparse.Namespace, printer) -> int:
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
    else:
        printer(payload)
    return 0


# -- human-readable printers -------------------------------------------------


def _print_index(payload: dict[str, Any]) -> None:
    print(f"Repository: {payload['root']}")
    print(f"Index:      {payload['index_path']}")
    print(
        f"Files:      {payload['files_scanned']} scanned, "
        f"{payload['files_indexed']} indexed, "
        f"{payload['files_skipped']} unchanged, "
        f"{payload['files_removed']} removed"
    )
    print(f"Symbols:    {payload['symbols_indexed']}")
    print(f"Imports:    {payload['imports_indexed']}")
    print(f"Duration:   {payload['duration_ms']} ms")
    if payload.get("parser_usage"):
        usage = ", ".join(
            f"{name}={count}" for name, count in sorted(payload["parser_usage"].items())
        )
        print(f"Parsers:    {usage}")
    if payload.get("languages"):
        langs = ", ".join(
            f"{name}={count}" for name, count in sorted(payload["languages"].items())
        )
        print(f"Languages:  {langs}")
    index = payload.get("index") or {}
    if index:
        print(
            f"Indexed:    {index.get('files', 0)} files, "
            f"{index.get('symbols', 0)} symbols, "
            f"{index.get('vectors', 0)} vectors, "
            f"~{index.get('total_file_tokens', 0)} tokens"
        )
    errors = payload.get("errors") or []
    if errors:
        print(f"Errors:     {len(errors)}")
        for entry in errors[:10]:
            print(f"  - {entry.get('path')}: {entry.get('error')}")
        if len(errors) > 10:
            print(f"  … and {len(errors) - 10} more (see --json)")


def _print_search(payload: dict[str, Any]) -> None:
    results = payload["results"]
    print(f'{payload["count"]} result(s) for "{payload["query"]}" ({payload["mode"]})')
    if not results:
        print("No matches. Run `tokensaver index` or try a broader query.")
        return
    for position, hit in enumerate(results, 1):
        print(
            f"{position}. {hit['file']}:{hit['location']}  "
            f"{hit['qualified_name']} ({hit['kind']})  score={hit['score']}"
        )
        if hit.get("signature"):
            print(f"   {hit['signature']}")
    metrics = payload.get("metrics") or {}
    if metrics:
        print(
            f"measured: {metrics['output_tokens']} output vs "
            f"{metrics['baseline_tokens']} baseline tokens "
            f"({metrics['savings_pct']}% saved, counter={metrics['counter']})"
        )


def _print_context(payload: dict[str, Any]) -> None:
    print(payload["context"])
    metrics = payload.get("metrics") or {}
    if metrics:
        print(
            f"\n[measured: {metrics['output_tokens']} output / "
            f"{metrics['baseline_tokens']} baseline tokens, "
            f"{metrics['savings_pct']}% saved, counter={metrics['counter']}]"
        )


def _print_structure(payload: dict[str, Any]) -> None:
    print(f"{payload['path']} ({payload['file_count']} files)")
    _print_tree(payload["tree"], 1)
    metrics = payload.get("metrics") or {}
    if metrics:
        print(
            f"[measured: {metrics['output_tokens']} output / "
            f"{metrics['baseline_tokens']} baseline tokens]"
        )


def _print_tree(node: dict[str, Any], level: int) -> None:
    indent = "  " * level
    if node["type"] == "directory":
        print(f"{indent}{node['name']}/")
        for child in node.get("children", []):
            _print_tree(child, level + 1)
        return
    if node["type"] == "file":
        print(
            f"{indent}{node['name']}  "
            f"[{node.get('language', '?')}, ~{node.get('tokens', 0)} tokens]"
        )
        for symbol in node.get("symbols", []):
            print(
                f"{indent}  - {symbol['kind']} {symbol['name']} "
                f"({symbol['lines']})"
            )
        return
    print(f"{indent}{node['name']}")
    for child in node.get("children", []):
        _print_tree(child, level + 1)


def _print_dependencies(payload: dict[str, Any]) -> None:
    if not payload.get("found"):
        print(f"{payload['path']}: {payload.get('error', 'not indexed')}")
        return
    print(
        f"Dependencies for {payload['path']} "
        f"(direction={payload['direction']}, depth={payload['depth']})"
    )
    items = payload.get("dependencies") or []
    if not items:
        print("No resolved or unresolved imports recorded.")
        return
    for item in items:
        target = item.get("path") or item.get("module")
        state = "" if item.get("resolved") else "  (unresolved)"
        label = "depends on" if item["direction"] == "out" else "imported by"
        print(
            f"  {label:<11} {target}  (via {item['module']}, depth {item['depth']}){state}"
        )
    metrics = payload.get("metrics") or {}
    if metrics:
        print(
            f"[measured: {metrics['output_tokens']} output / "
            f"{metrics['baseline_tokens']} baseline tokens]"
        )


def _print_symbol(payload: dict[str, Any]) -> None:
    matches = payload.get("matches") or []
    print(f'{payload["name"]}: {len(matches)} match(es)')
    for match in matches:
        print(
            f"\n### {match['file']}:{match['start_line']}-{match['end_line']}  "
            f"{match['qualified_name']} ({match['kind']})"
        )
        if match.get("signature"):
            print(match["signature"])
        body = match.get("body") or ""
        if body:
            fence = _fence_for(body)
            print(fence)
            print(body)
            print(fence)
        references = match.get("references") or []
        if references:
            print("references:")
            for reference in references[:10]:
                print(f"  - {reference['file']}:{reference['line']}")
    metrics = payload.get("metrics") or {}
    if metrics:
        print(
            f"\n[measured: {metrics['output_tokens']} output / "
            f"{metrics['baseline_tokens']} baseline tokens]"
        )


def _print_stats(payload: dict[str, Any]) -> None:
    print(f"Repository:   {payload['root']}")
    print(f"Index:        {payload['index_path']}")
    print(f"Indexed:      {'yes' if payload['indexed'] else 'no (run `tokensaver index`)'}")
    print(f"Files:        {payload['files']}")
    print(f"Symbols:      {payload['symbols']}")
    print(f"Imports:      {payload['imports']}")
    print(f"Vectors:      {payload['vectors']}")
    print(f"File tokens:  {payload['total_file_tokens']}")
    print(f"Generation:   {payload['index_generation']}")
    if payload.get("languages"):
        langs = ", ".join(
            f"{name}={count}" for name, count in payload["languages"].items()
        )
        print(f"Languages:    {langs}")
    parsers = ", ".join(
        f"{name}={'yes' if enabled else 'no'}"
        for name, enabled in payload["parsers"].items()
    )
    print(f"Parsers:      {parsers}")
    counter = payload["token_counter"]
    print(f"Token counter:{counter['name']} (exact={counter['exact']})")
    print(f"Embedder:     {payload['embedder']['name']} dim={payload['embedder']['dim']}")


def _print_savings(payload: dict[str, Any]) -> None:
    if not payload.get("events"):
        print("No measured tool calls recorded yet.")
        print("Run `tokensaver context ...` or `tokensaver search ...` first.")
        return
    print(f"Events:      {payload['events']}")
    print(f"Baseline:    {payload['baseline_tokens']} tokens (full files)")
    print(f"Output:      {payload['output_tokens']} tokens (tool responses)")
    print(f"Net saved:   {payload['saved_tokens']} tokens ({payload['savings_pct']}%)")
    if payload["saved_tokens"] < 0:
        print(
            "             negative = responses were larger than the full files they replaced"
        )
    by_tool = payload.get("by_tool") or {}
    if by_tool:
        print("By tool:")
        for name, stats in by_tool.items():
            print(
                f"  {name:<24} {stats['saved_tokens']:>8} saved  "
                f"({stats['events']} calls)"
            )
    counters = payload.get("counters") or {}
    if counters:
        print(f"Counters:    {', '.join(f'{k}={v}' for k, v in counters.items())}")
    if payload.get("last_event_at"):
        print(f"Last event:  {payload['last_event_at']}")
    print(f"Note:        {payload['note']}")


def _fence_for(text: str) -> str:
    longest = max((len(match) for match in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)
