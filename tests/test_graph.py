from __future__ import annotations

from tokensaver.graph import resolve_module


def _walk(node):
    yield node
    for child in node.get("children", []):
        yield from _walk(child)


def test_edges_are_built(engine) -> None:
    edges = engine.db.edges()
    assert edges
    assert any(edge["resolved"] == 1 for edge in edges)
    assert any(edge["resolved"] == 0 for edge in edges)


def test_dependencies_out(engine) -> None:
    result = engine.dependencies("src/app.py", direction="out", depth=2)
    assert result["found"] is True
    resolved = {item["path"] for item in result["dependencies"] if item["resolved"]}
    assert "src/services/users.py" in resolved
    assert "src/utils/math.py" in resolved
    assert any(item["module"] == "services.users" for item in result["dependencies"])


def test_dependencies_in(engine) -> None:
    result = engine.dependencies("src/utils/math.py", direction="in")
    assert result["found"] is True
    paths = {item["path"] for item in result["dependencies"]}
    assert "src/app.py" in paths
    assert "src/services/users.py" in paths


def test_unresolved_import_is_explicit(engine) -> None:
    result = engine.dependencies("src/ghost.py", direction="out")
    unresolved = [item for item in result["dependencies"] if not item["resolved"]]
    assert unresolved
    assert unresolved[0]["module"] == "does.not.exist"


def test_javascript_relative_resolution(engine) -> None:
    result = engine.dependencies("src/web.ts", direction="out")
    resolved = {item["path"] for item in result["dependencies"] if item["resolved"]}
    assert {"src/api.ts", "src/types.ts"} <= resolved


def test_missing_file(engine) -> None:
    result = engine.dependencies("does/not/exist.py")
    assert result["found"] is False
    assert result["dependencies"] == []
    assert result["error"]


def test_file_structure(engine) -> None:
    result = engine.structure("src", depth=2, include_symbols=True)
    assert result["file_count"] >= 6
    nodes = list(_walk(result["tree"]))
    files = {node["path"]: node for node in nodes if node["type"] == "file"}
    assert "src/app.py" in files
    symbols = {symbol["name"] for symbol in files["src/app.py"]["symbols"]}
    assert "create_app" in symbols


def test_find_symbol_and_references(engine) -> None:
    result = engine.symbol("clamp")
    assert result["found"] is True
    match = result["matches"][0]
    assert match["file"] == "src/utils/math.py"
    assert match["start_line"] >= 1
    assert match["body"].startswith("def clamp")
    referenced_from = {reference["file"] for reference in match["references"]}
    assert "src/app.py" in referenced_from
    assert "src/services/users.py" in referenced_from


def test_find_symbol_missing(engine) -> None:
    result = engine.symbol("definitely_not_here")
    assert result["found"] is False
    assert result["matches"] == []


def test_python_relative_import_resolution() -> None:
    files = {"pkg/__init__.py", "pkg/mod.py", "pkg/sub/helper.py"}
    assert resolve_module("pkg/mod.py", ".sub.helper", "python", files, []) == [
        "pkg/sub/helper.py"
    ]
    assert resolve_module("pkg/mod.py", ".", "python", files, []) == ["pkg/__init__.py"]


def test_javascript_extension_resolution() -> None:
    files = {"src/api.ts", "src/lib/index.js"}
    assert resolve_module("src/web.ts", "./api", "typescript", files, []) == ["src/api.ts"]
    assert resolve_module("src/web.ts", "./lib", "typescript", files, []) == [
        "src/lib/index.js"
    ]
