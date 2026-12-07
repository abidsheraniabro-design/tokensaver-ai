"""Parser registry.

Dispatch order for a file:

1. Python -> the standard-library ``ast`` parser (accurate, always available).
2. Document/config formats -> a single document symbol.
3. tree-sitter -> when ``tree-sitter`` and a grammar pack are installed.
4. Regex backend -> a tested heuristic parser for the remaining languages.

Every backend returns the same :class:`~tokensaver.models.ParsedFile` shape and
records which backend produced it, so callers always know how precise a file's
symbols are.
"""

from __future__ import annotations

from .base import ParseContext, ParseResult
from .documents import parse_document
from .python_ast import parse_python
from .regex_parser import parse_regex
from .treesitter import parse_treesitter, treesitter_available
from ..languages import DOCUMENT_LANGUAGES

__all__ = ["ParseContext", "ParseResult", "parse_file", "parser_backends"]


def parser_backends() -> dict[str, bool]:
    return {"python_ast": True, "tree_sitter": treesitter_available(), "regex": True}


def parse_file(context: ParseContext) -> ParseResult:
    language = context.language
    if language == "python":
        result = parse_python(context)
        if result.parsed.symbols or not context.text.strip():
            return result
        # A syntax error or exotic construct: keep the AST error and try regex.
        fallback = parse_regex(context)
        fallback.parsed.errors = result.parsed.errors + fallback.parsed.errors
        fallback.parsed.parser = "regex (python ast failed)"
        return fallback

    if language in DOCUMENT_LANGUAGES:
        return parse_document(context)

    if treesitter_available():
        result = parse_treesitter(context)
        if result.parsed.symbols or not context.text.strip():
            return result
        fallback = parse_regex(context)
        if result.parsed.errors:
            fallback.parsed.errors = result.parsed.errors + fallback.parsed.errors
        return fallback

    return parse_regex(context)
