from __future__ import annotations

from pathlib import Path

from tokensaver.parsers import documents, parse_file, parser_backends
from tokensaver.parsers.base import ParseContext
from tokensaver.parsers.documents import parse_document


def context(text: str, rel: str, language: str) -> ParseContext:
    return ParseContext(path=Path(rel), rel=rel, language=language, text=text)


def test_markdown_document_symbol() -> None:
    text = "# Guide\n\nSome **content** here.\n"
    parsed = parse_document(context(text, "docs/guide.md", "markdown")).parsed
    assert parsed.parser == "document"
    assert len(parsed.symbols) == 1
    symbol = parsed.symbols[0]
    assert symbol.kind == "document"
    assert symbol.qualified_name == "docs/guide.md"
    assert symbol.body == text
    assert symbol.docstring == "Guide"
    assert symbol.start_line == 1


def test_document_truncation_is_reported(monkeypatch) -> None:
    monkeypatch.setattr(documents, "MAX_DOCUMENT_CHARS", 20)
    text = "x" * 50
    parsed = parse_document(context(text, "notes.txt", "text")).parsed
    assert len(parsed.symbols[0].body) == 20
    assert any("truncated" in error for error in parsed.errors)


def test_empty_document() -> None:
    parsed = parse_document(context("", "empty.md", "markdown")).parsed
    assert len(parsed.symbols) == 1
    assert parsed.symbols[0].body == ""


def test_parser_dispatch_for_documents_and_python() -> None:
    assert parser_backends()["python_ast"] is True
    assert parser_backends()["regex"] is True

    markdown = parse_file(context("# Title\n", "README.md", "markdown")).parsed
    assert markdown.parser == "document"

    python = parse_file(context("def f():\n    return 1\n", "a.py", "python")).parsed
    assert python.parser == "python-ast"


def test_parser_dispatch_for_other_languages() -> None:
    text = "export function hello() {\n  return 1;\n}\n"
    parsed = parse_file(context(text, "hello.ts", "typescript")).parsed
    assert parsed.parser in {"tree-sitter", "regex"}
    assert any(symbol.name == "hello" for symbol in parsed.symbols)
