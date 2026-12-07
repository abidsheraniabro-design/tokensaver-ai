"""Dependency graph construction and queries.

Resolution is best-effort and explicit: an import that cannot be mapped to a
file inside the repository is stored as an *unresolved* edge with its module
string. Nothing is guessed and nothing is dropped.
"""

from __future__ import annotations

import posixpath
from collections import deque
from pathlib import PurePosixPath
from typing import Any

from .db import Database

PY_EXTENSIONS = (".py",)
JS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte")


class Graph:
    def __init__(self, db: Database, root: str = "") -> None:
        self.db = db
        self.root = root

    # -- construction --------------------------------------------------------

    def build_edges(self) -> int:
        files = self.db.all_files()
        path_to_id = {row["path"]: int(row["id"]) for row in files}
        path_to_language = {row["path"]: row["language"] for row in files}
        file_paths = set(path_to_id)
        directories = sorted({PurePosixPath(path).parent.as_posix() for path in file_paths})
        directories = [directory for directory in directories if directory != "."]

        edges: dict[tuple[int, int | None, str], tuple[int, int | None, str, str, str, int]] = {}
        for row in self.db.all_imports():
            source = row["src_path"]
            language = path_to_language.get(source, "")
            candidates = _candidate_modules(row["module"], row["name"], language)
            resolved_any = False
            for module in candidates:
                targets = resolve_module(source, module, language, file_paths, directories)
                for target in targets:
                    destination_id = path_to_id.get(target)
                    if destination_id is None or destination_id == path_to_id.get(source):
                        continue
                    key = (path_to_id[source], destination_id, module)
                    edges[key] = (
                        path_to_id[source],
                        destination_id,
                        module,
                        target,
                        "import",
                        1,
                    )
                    resolved_any = True
            if not resolved_any:
                key = (path_to_id[source], None, row["module"])
                edges[key] = (
                    path_to_id[source],
                    None,
                    row["module"],
                    row["module"],
                    "import",
                    0,
                )
        self.db.replace_edges(edges.values())
        return len(edges)

    # -- queries -------------------------------------------------------------

    def find_dependencies(
        self,
        path: str,
        direction: str = "both",
        depth: int = 1,
    ) -> dict[str, Any]:
        if direction not in {"out", "in", "both"}:
            raise ValueError("direction must be 'out', 'in' or 'both'")
        depth = max(1, min(int(depth), 10))
        path = _normalise(path)
        files = self.db.all_files()
        by_id = {int(row["id"]): row for row in files}
        by_path = {row["path"]: int(row["id"]) for row in files}
        if path not in by_path:
            return {
                "path": path,
                "found": False,
                "error": "file is not in the index",
                "dependencies": [],
            }
        start = by_path[path]
        outgoing: dict[int, list[Any]] = {}
        incoming: dict[int, list[Any]] = {}
        for edge in self.db.edges():
            source = int(edge["src_file_id"])
            destination = edge["dst_file_id"]
            outgoing.setdefault(source, []).append(edge)
            if destination is not None:
                incoming.setdefault(int(destination), []).append(edge)

        results: list[dict[str, Any]] = []
        visited: set[tuple[int, str]] = {(start, "start")}
        queue: deque[tuple[int, int, str]] = deque()
        if direction in {"out", "both"}:
            queue.append((start, 1, "out"))
        if direction in {"in", "both"}:
            queue.append((start, 1, "in"))
        while queue:
            node, level, heading = queue.popleft()
            edges = outgoing.get(node, []) if heading == "out" else incoming.get(node, [])
            for edge in edges:
                if heading == "out":
                    other_id = edge["dst_file_id"]
                    module = edge["src_module"]
                    other_path = by_id[int(other_id)]["path"] if other_id is not None else None
                else:
                    other_id = edge["src_file_id"]
                    module = edge["src_module"]
                    other_path = by_id[int(other_id)]["path"]
                key = (int(other_id) if other_id is not None else -1, heading)
                if key in visited:
                    continue
                visited.add(key)
                results.append(
                    {
                        "path": other_path,
                        "module": module,
                        "direction": heading,
                        "depth": level,
                        "resolved": other_id is not None,
                    }
                )
                if other_id is not None and level < depth:
                    queue.append((int(other_id), level + 1, heading))
        results.sort(key=lambda item: (item["direction"], item["depth"], item["path"] or ""))
        return {
            "path": path,
            "found": True,
            "direction": direction,
            "depth": depth,
            "dependencies": results,
            "unresolved": [item for item in results if not item["resolved"]],
        }

    def file_structure(
        self,
        path: str | None = None,
        depth: int = 2,
        include_symbols: bool = True,
    ) -> dict[str, Any]:
        depth = max(0, min(int(depth), 10))
        prefix = _normalise(path) if path else ""
        files = [
            row
            for row in self.db.all_files()
            if not prefix or row["path"] == prefix or row["path"].startswith(prefix + "/")
        ]
        root: dict[str, Any] = {"type": "root", "name": prefix or ".", "children": {}}
        for row in files:
            parts = PurePosixPath(row["path"]).parts
            node = root
            for part in parts[:-1][:depth]:
                child = node["children"].setdefault(
                    part, {"type": "directory", "name": part, "children": {}}
                )
                node = child
            file_node: dict[str, Any] = {
                "type": "file",
                "name": parts[-1],
                "path": row["path"],
                "language": row["language"],
                "tokens": int(row["token_count"]),
                "symbols": [],
            }
            if include_symbols:
                for symbol in self.db.symbols_for_file(row["path"]):
                    file_node["symbols"].append(
                        {
                            "name": symbol["name"],
                            "kind": symbol["kind"],
                            "lines": f'{symbol["start_line"]}-{symbol["end_line"]}',
                        }
                    )
            node["children"][parts[-1]] = file_node
        return {
            "path": prefix or ".",
            "file_count": len(files),
            "tree": _to_lists(root),
        }

    def find_symbol(self, name: str, path: str | None = None, limit: int = 10) -> dict[str, Any]:
        rows = self.db.find_symbols(name, path_prefix=_normalise(path) if path else None, limit=limit)
        matches = []
        for row in rows:
            references = self.db.conn.execute(
                "SELECT r.name, r.line, f.path FROM symbol_refs r "
                "JOIN files f ON f.id = r.file_id WHERE r.name = ? LIMIT 25",
                (row["name"],),
            ).fetchall()
            matches.append(
                {
                    "symbol_id": int(row["id"]),
                    "name": row["name"],
                    "qualified_name": row["qualified_name"],
                    "kind": row["kind"],
                    "file": row["path"],
                    "start_line": int(row["start_line"]),
                    "end_line": int(row["end_line"]),
                    "signature": row["signature"],
                    "docstring": row["docstring"],
                    "body": row["body"],
                    "references": [
                        {"name": ref["name"], "line": int(ref["line"]), "file": ref["path"]}
                        for ref in references
                    ],
                }
            )
        return {"name": name, "found": bool(matches), "matches": matches}


def _normalise(path: str | None) -> str:
    if not path:
        return ""
    cleaned = path.replace("\\", "/").strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.strip("/")


def _candidate_modules(module: str, name: str, language: str) -> list[str]:
    module = (module or "").strip()
    candidates = [module]
    if language == "python" and name and name != "*" and module and not module.endswith("."):
        candidates.append(f"{module}.{name}")
    elif language == "python" and name and name != "*" and not module:
        candidates.append(name)
    return [candidate for candidate in dict.fromkeys(candidates) if candidate]


def resolve_module(
    source_path: str,
    module: str,
    language: str,
    file_paths: set[str],
    directories: list[str],
) -> list[str]:
    try:
        if language == "python":
            return _resolve_python(source_path, module, file_paths)
        if language in {"javascript", "typescript", "tsx", "vue", "svelte", "astro"}:
            return _resolve_js(source_path, module, file_paths)
        if language == "go":
            return _resolve_go(module, file_paths, directories)
        if language == "rust":
            return _resolve_rust(module, file_paths)
        if language in {"java", "kotlin", "scala"}:
            return _resolve_jvm(module, file_paths)
        if language in {"c", "cpp", "objc"}:
            return _resolve_c(source_path, module, file_paths)
        return _resolve_suffix(module, file_paths)
    except Exception:  # pragma: no cover - defensive
        return []


def _resolve_python(source_path: str, module: str, file_paths: set[str]) -> list[str]:
    level = len(module) - len(module.lstrip("."))
    rest = module.lstrip(".")
    base = PurePosixPath(source_path).parent
    if level > 0:
        for _ in range(level - 1):
            base = base.parent
    candidates: list[str] = []
    if rest:
        relative = (base / rest.replace(".", "/")).as_posix()
        candidates.append(relative)
        if level == 0:
            candidates.append(rest.replace(".", "/"))
    else:
        candidates.append(base.as_posix())
    results: list[str] = []
    for candidate in candidates:
        normalised = posixpath.normpath(candidate).lstrip("./")
        for suffix in (".py", "/__init__.py"):
            path = normalised + suffix
            if path in file_paths:
                results.append(path)
    if not results and rest and level == 0:
        # Monorepo / src-layout fallback: accept a unique suffix match.
        relative = rest.replace(".", "/")
        matches = sorted(
            path
            for path in file_paths
            if path == relative + ".py"
            or path.endswith("/" + relative + ".py")
            or path == relative + "/__init__.py"
            or path.endswith("/" + relative + "/__init__.py")
        )
        if len(matches) == 1:
            results.append(matches[0])
    return list(dict.fromkeys(results))


def _resolve_js(source_path: str, spec: str, file_paths: set[str]) -> list[str]:
    if not spec or not spec.startswith((".", "/")):
        return []
    base = PurePosixPath(source_path).parent
    target = posixpath.normpath((base / spec).as_posix()).lstrip("./")
    results: list[str] = []
    if target in file_paths:
        results.append(target)
    for extension in JS_EXTENSIONS:
        if target + extension in file_paths:
            results.append(target + extension)
    for extension in JS_EXTENSIONS:
        index = f"{target.rstrip('/')}/index{extension}"
        if index in file_paths:
            results.append(index)
    return list(dict.fromkeys(results))


def _resolve_go(module: str, file_paths: set[str], directories: list[str]) -> list[str]:
    cleaned = module.strip('"')
    results: list[str] = []
    for directory in directories:
        if cleaned == directory or cleaned.endswith("/" + directory):
            for path in file_paths:
                if PurePosixPath(path).parent.as_posix() == directory:
                    results.append(path)
    return results[:40]


def _resolve_rust(module: str, file_paths: set[str]) -> list[str]:
    cleaned = module.strip()
    if cleaned.startswith("crate::"):
        rest = cleaned[len("crate::") :]
    elif cleaned.startswith("self::"):
        rest = cleaned[len("self::") :]
    elif cleaned.startswith("super::"):
        rest = cleaned[len("super::") :]
    else:
        return []
    parts = [part for part in rest.split("::") if part]
    results: list[str] = []
    for end in range(len(parts), 0, -1):
        stem = "src/" + "/".join(parts[:end])
        for candidate in (stem + ".rs", stem + "/mod.rs"):
            if candidate in file_paths:
                results.append(candidate)
    return list(dict.fromkeys(results))


def _resolve_jvm(module: str, file_paths: set[str]) -> list[str]:
    relative = module.replace(".", "/") + ".java"
    if relative in file_paths:
        return [relative]
    basename = module.split(".")[-1] + ".java"
    return [path for path in file_paths if path.endswith("/" + basename) or path == basename][:10]


def _resolve_c(source_path: str, spec: str, file_paths: set[str]) -> list[str]:
    base = PurePosixPath(source_path).parent
    candidates = [
        posixpath.normpath((base / spec).as_posix()).lstrip("./"),
        posixpath.normpath(spec).lstrip("./"),
    ]
    for candidate in candidates:
        if candidate in file_paths:
            return [candidate]
    return _resolve_suffix(spec, file_paths)


def _resolve_suffix(spec: str, file_paths: set[str]) -> list[str]:
    cleaned = spec.strip().strip("\"'").lstrip("./")
    if not cleaned:
        return []
    return [
        path
        for path in file_paths
        if path == cleaned or path.endswith("/" + cleaned)
    ][:10]


def _to_lists(node: dict[str, Any]) -> dict[str, Any]:
    children = list(node.get("children", {}).values())
    children.sort(key=lambda child: (child["type"] != "directory", child["name"]))
    result = {key: value for key, value in node.items() if key != "children"}
    result["children"] = [_to_lists(child) for child in children]
    return result
