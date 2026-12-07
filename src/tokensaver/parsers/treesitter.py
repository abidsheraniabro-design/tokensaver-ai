"""Optional tree-sitter backend.

Uses ``tree-sitter-language-pack`` (preferred) or the older
``tree-sitter-languages`` package when either is installed. If no grammar is
available the caller falls back to the regex backend; this module never raises
out of :func:`parse_treesitter`.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from ..languages import tree_sitter_name
from ..models import ParsedFile, ParsedSymbol
from . import regex_parser
from .base import ParseContext, ParseResult

SYMBOL_TYPES: dict[str, dict[str, str]] = {
    "python": {"function_definition": "function", "class_definition": "class"},
    "javascript": {
        "function_declaration": "function",
        "generator_function_declaration": "function",
        "class_declaration": "class",
        "method_definition": "method",
    },
    "typescript": {
        "function_declaration": "function",
        "class_declaration": "class",
        "method_definition": "method",
        "interface_declaration": "interface",
        "type_alias_declaration": "type",
        "enum_declaration": "enum",
        "abstract_class_declaration": "class",
    },
    "tsx": {
        "function_declaration": "function",
        "class_declaration": "class",
        "method_definition": "method",
        "interface_declaration": "interface",
        "type_alias_declaration": "type",
        "enum_declaration": "enum",
    },
    "go": {
        "function_declaration": "function",
        "method_declaration": "method",
        "type_declaration": "type",
    },
    "rust": {
        "function_item": "function",
        "struct_item": "struct",
        "enum_item": "enum",
        "trait_item": "trait",
        "impl_item": "impl",
        "mod_item": "module",
    },
    "java": {
        "class_declaration": "class",
        "interface_declaration": "interface",
        "enum_declaration": "enum",
        "record_declaration": "class",
        "method_declaration": "method",
        "constructor_declaration": "method",
    },
    "kotlin": {
        "class_declaration": "class",
        "object_declaration": "class",
        "function_declaration": "function",
    },
    "ruby": {
        "method": "method",
        "singleton_method": "method",
        "class": "class",
        "module": "module",
    },
    "php": {
        "function_definition": "function",
        "class_declaration": "class",
        "interface_declaration": "interface",
        "trait_declaration": "trait",
        "method_declaration": "method",
    },
    "csharp": {
        "class_declaration": "class",
        "interface_declaration": "interface",
        "struct_declaration": "struct",
        "method_declaration": "method",
    },
    "swift": {
        "function_declaration": "function",
        "class_declaration": "class",
        "struct_declaration": "struct",
        "protocol_declaration": "protocol",
    },
    "c": {"function_definition": "function", "struct_specifier": "struct", "enum_specifier": "enum"},
    "cpp": {
        "function_definition": "function",
        "class_specifier": "class",
        "struct_specifier": "struct",
        "enum_specifier": "enum",
        "namespace_definition": "namespace",
    },
    "scala": {
        "class_definition": "class",
        "object_definition": "object",
        "trait_definition": "trait",
        "function_definition": "function",
    },
    "bash": {"function_definition": "function"},
    "lua": {"function_declaration": "function", "function_definition": "function"},
    "elixir": {"def": "function", "defp": "function"},
}

CLASS_TYPES = {
    "class_definition",
    "class_declaration",
    "abstract_class_declaration",
    "interface_declaration",
    "struct_item",
    "impl_item",
    "trait_item",
    "object_declaration",
    "object_definition",
    "class_specifier",
    "struct_specifier",
    "class",
    "module",
    "namespace_definition",
}

IDENT_TYPES = {
    "identifier",
    "field_identifier",
    "property_identifier",
    "type_identifier",
    "constant",
    "name",
}

_DOC_RE = re.compile(
    r'^\s*(?:async\s+)?(?:def|class)\b[^\n]*:\s*(?:"""|\'\'\')(.*?)(?:"""|\'\'\')',
    re.DOTALL,
)


@lru_cache(maxsize=1)
def _loader() -> Any:
    try:
        from tree_sitter_language_pack import get_parser  # type: ignore import-not-found

        return get_parser
    except Exception:
        pass
    try:
        from tree_sitter_languages import get_parser  # type: ignore import-not-found

        return get_parser
    except Exception:
        return None


@lru_cache(maxsize=32)
def _parser_for(grammar: str) -> Any:
    loader = _loader()
    if loader is None:
        return None
    try:
        return loader(grammar)
    except Exception:
        return None


def treesitter_available() -> bool:
    return _loader() is not None


def parse_treesitter(context: ParseContext) -> ParseResult:
    parsed = ParsedFile(path=context.rel, language=context.language, parser="tree-sitter")
    grammar = tree_sitter_name(context.language)
    if grammar is None:
        parsed.errors.append(f"no tree-sitter grammar mapped for {context.language}")
        return ParseResult(parsed=parsed)
    parser = _parser_for(grammar)
    if parser is None:
        parsed.errors.append(f"tree-sitter grammar not available: {grammar}")
        return ParseResult(parsed=parsed)
    try:
        data = context.text.encode("utf-8")
        tree = parser.parse(data)
        lines = context.text.splitlines()
        parsed.imports = regex_parser.extract_imports(context.language, lines)
        symbols = _walk(tree.root_node, context, data, lines)
        if context.language in {"javascript", "typescript", "tsx"}:
            symbols = _merge_regex(symbols, lines, context.language)
        parsed.symbols = symbols
    except Exception as exc:  # pragma: no cover - depends on optional grammar
        parsed.errors.append(f"tree-sitter parse failed: {exc.__class__.__name__}")
    return ParseResult(parsed=parsed)


def _walk(root: Any, context: ParseContext, data: bytes, lines: list[str]) -> list[ParsedSymbol]:
    types = SYMBOL_TYPES.get(context.language, {})
    if not types:
        return []
    symbols: list[ParsedSymbol] = []
    stack = [root]
    while stack:
        node = stack.pop()
        kind = types.get(node.type)
        if kind:
            name = _find_name(node, data)
            if name:
                symbols.append(_symbol(node, kind, name, context, data, lines))
        stack.extend(node.children)
    return _dedup(symbols)


def _merge_regex(
    symbols: list[ParsedSymbol], lines: list[str], language: str
) -> list[ParsedSymbol]:
    try:
        extra = regex_parser.extract_symbols(language, lines)
    except Exception:  # pragma: no cover - defensive
        return symbols
    existing = {(symbol.qualified_name, symbol.start_line) for symbol in symbols}
    for symbol in extra:
        if (symbol.qualified_name, symbol.start_line) in existing:
            continue
        symbols.append(symbol)
    return _dedup(symbols)


def _find_name(node: Any, data: bytes, depth: int = 0) -> str:
    if depth > 3:
        return ""
    field = node.child_by_field_name("name")
    if field is not None:
        text = _text(field, data).strip()
        if text:
            return text
    for child in node.children:
        if child.type in IDENT_TYPES:
            text = _text(child, data).strip()
            if text:
                return text
    for child in node.children:
        if child.type in {"type_spec", "declarator", "function_declarator"}:
            text = _find_name(child, data, depth + 1)
            if text:
                return text
    return ""


def _symbol(
    node: Any,
    kind: str,
    name: str,
    context: ParseContext,
    data: bytes,
    lines: list[str],
) -> ParsedSymbol:
    start = node.start_point[0] + 1
    end = node.end_point[0] + 1
    body = _text(node, data)
    parent = _parent_name(node, data)
    qualified = f"{parent}.{name}" if parent else name
    doc = _python_doc(body) if context.language == "python" else regex_parser.leading_comment(
        lines, start - 1
    )
    return ParsedSymbol(
        kind=kind,
        name=name,
        qualified_name=qualified,
        start_line=start,
        end_line=end,
        signature=_first_line(body),
        docstring=doc,
        parent_qualified=parent,
        body=body,
    )


def _parent_name(node: Any, data: bytes) -> str:
    current = node.parent
    while current is not None:
        if current.type in CLASS_TYPES:
            name = _find_name(current, data)
            if name:
                return name
        current = current.parent
    return ""


def _python_doc(body: str) -> str:
    match = _DOC_RE.match(body)
    return match.group(1).strip()[:2000] if match else ""


def _first_line(body: str) -> str:
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if "{" in stripped:
            stripped = stripped.split("{")[0].strip()
        return stripped[:300]
    return ""


def _text(node: Any, data: bytes) -> str:
    return data[node.start_byte : node.end_byte].decode("utf-8", "replace")


def _dedup(symbols: list[ParsedSymbol]) -> list[ParsedSymbol]:
    seen: set[tuple[str, int, str]] = set()
    result: list[ParsedSymbol] = []
    for symbol in symbols:
        key = (symbol.qualified_name, symbol.start_line, symbol.kind)
        if key in seen:
            continue
        seen.add(key)
        result.append(symbol)
    result.sort(key=lambda item: (item.start_line, item.end_line))
    return result
