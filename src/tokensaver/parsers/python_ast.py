"""Python parser built on the standard-library :mod:`ast`."""

from __future__ import annotations

import ast
from pathlib import PurePosixPath

from ..models import ParsedFile, ParsedImport, ParsedSymbol
from .base import ParseContext, ParseResult


def module_name(rel: str) -> str:
    path = PurePosixPath(rel)
    parts = list(path.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) or path.stem


def parse_python(context: ParseContext) -> ParseResult:
    lines = context.text.splitlines()
    parsed = ParsedFile(path=context.rel, language="python", parser="python-ast")
    try:
        tree = ast.parse(context.text, filename=context.rel)
    except SyntaxError as exc:
        parsed.errors.append(f"python syntax error at line {exc.lineno}: {exc.msg}")
        return ParseResult(parsed=parsed)
    except (ValueError, RecursionError, MemoryError) as exc:
        parsed.errors.append(f"python parser error: {exc.__class__.__name__}")
        return ParseResult(parsed=parsed)

    module = module_name(context.rel)
    parsed.symbols.append(
        ParsedSymbol(
            kind="module",
            name=module.split(".")[-1],
            qualified_name=module,
            start_line=1,
            end_line=max(1, len(lines)),
            signature=f"module {module}",
            docstring=(ast.get_docstring(tree) or "").strip(),
            body="",
        )
    )
    _collect_imports(tree, parsed)
    _collect_symbols(tree, parsed, lines, module)
    return ParseResult(parsed=parsed)


def _collect_imports(tree: ast.AST, parsed: ParsedFile) -> None:
    seen: set[tuple[int, str]] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                raw = f"import {alias.name}" + (f" as {alias.asname}" if alias.asname else "")
                key = (node.lineno, raw)
                if key in seen:
                    continue
                seen.add(key)
                parsed.imports.append(
                    ParsedImport(
                        raw=raw,
                        module=alias.name,
                        name=alias.name.split(".")[-1],
                        alias=alias.asname or "",
                        line=node.lineno,
                    )
                )
        elif isinstance(node, ast.ImportFrom):
            module = "." * node.level + (node.module or "")
            for alias in node.names:
                suffix = f" as {alias.asname}" if alias.asname else ""
                raw = f"from {module} import {alias.name}{suffix}"
                key = (node.lineno, raw)
                if key in seen:
                    continue
                seen.add(key)
                parsed.imports.append(
                    ParsedImport(
                        raw=raw,
                        module=module,
                        name=alias.name,
                        alias=alias.asname or "",
                        line=node.lineno,
                    )
                )
    parsed.imports.sort(key=lambda item: (item.line, item.raw))


def _collect_symbols(tree: ast.AST, parsed: ParsedFile, lines: list[str], module: str) -> None:
    def visit(node: ast.AST, parent_qual: str, parent_kind: str, depth: int) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                kind = "method" if parent_kind == "class" else "function"
                qualified = f"{parent_qual}.{child.name}" if parent_qual else child.name
                parsed.symbols.append(
                    _function_symbol(child, lines, kind, qualified, parent_qual)
                )
                if depth < 2:
                    visit(child, qualified, "function", depth + 1)
            elif isinstance(child, ast.ClassDef):
                qualified = f"{parent_qual}.{child.name}" if parent_qual else child.name
                parsed.symbols.append(
                    _class_symbol(child, lines, qualified, parent_qual)
                )
                if depth < 3:
                    visit(child, qualified, "class", depth + 1)
            elif isinstance(
                child,
                (
                    ast.If,
                    ast.Try,
                    ast.With,
                    ast.AsyncWith,
                    ast.For,
                    ast.AsyncFor,
                    ast.While,
                    ast.Match,
                ),
            ):
                visit(child, parent_qual, parent_kind, depth)

    visit(tree, "", "module", 0)
    parsed.symbols.sort(key=lambda symbol: (symbol.start_line, symbol.end_line))


def _function_symbol(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    lines: list[str],
    kind: str,
    qualified: str,
    parent: str,
) -> ParsedSymbol:
    start = node.lineno
    if node.decorator_list:
        start = min([start] + [decorator.lineno for decorator in node.decorator_list])
    end = getattr(node, "end_lineno", None) or node.lineno
    return ParsedSymbol(
        kind=kind,
        name=node.name,
        qualified_name=qualified,
        start_line=start,
        end_line=end,
        signature=_signature(node),
        docstring=(ast.get_docstring(node) or "").strip(),
        parent_qualified=parent,
        body=_slice(lines, start, end),
        references=_references(node),
    )


def _class_symbol(
    node: ast.ClassDef, lines: list[str], qualified: str, parent: str
) -> ParsedSymbol:
    start = node.lineno
    if node.decorator_list:
        start = min([start] + [decorator.lineno for decorator in node.decorator_list])
    end = getattr(node, "end_lineno", None) or node.lineno
    bases = []
    for base in node.bases:
        try:
            bases.append(ast.unparse(base))
        except Exception:  # pragma: no cover - defensive
            continue
    signature = f"class {node.name}" + (f"({', '.join(bases)})" if bases else "")
    return ParsedSymbol(
        kind="class",
        name=node.name,
        qualified_name=qualified,
        start_line=start,
        end_line=end,
        signature=signature,
        docstring=(ast.get_docstring(node) or "").strip(),
        parent_qualified=parent,
        body=_slice(lines, start, end),
    )


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    try:
        arguments = ast.unparse(node.args)
    except Exception:  # pragma: no cover - defensive
        arguments = "..."
    signature = f"{prefix} {node.name}({arguments})"
    if getattr(node, "returns", None) is not None:
        try:
            signature += f" -> {ast.unparse(node.returns)}"
        except Exception:  # pragma: no cover - defensive
            pass
    decorators = []
    for decorator in node.decorator_list:
        try:
            decorators.append("@" + ast.unparse(decorator))
        except Exception:  # pragma: no cover - defensive
            continue
    if decorators:
        return "\n".join(decorators + [signature])
    return signature


def _references(node: ast.AST) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            func = child.func
            name = None
            if isinstance(func, ast.Name):
                name = func.id
            elif isinstance(func, ast.Attribute):
                name = func.attr
            if name and name not in seen:
                seen.add(name)
                names.append(name)
    return names[:50]


def _slice(lines: list[str], start: int, end: int) -> str:
    if not lines:
        return ""
    first = max(1, start) - 1
    last = min(len(lines), max(start, end))
    return "\n".join(lines[first:last])
