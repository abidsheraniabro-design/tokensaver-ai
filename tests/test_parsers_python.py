from __future__ import annotations

from pathlib import Path

from tokensaver.parsers import parse_file
from tokensaver.parsers.base import ParseContext
from tokensaver.parsers.python_ast import module_name, parse_python

SOURCE = '''"""Module docs."""
import os
from collections import OrderedDict as OD


class Outer:
    """Outer class."""

    class Inner:
        def nested(self) -> int:
            return 1

    def method(self, value: int) -> int:
        """Double a value."""
        return helper(value)


def helper(value: int) -> int:
    return value * 2


async def fetch() -> dict:
    return {}
'''


def context(text: str, rel: str = "pkg/mod.py") -> ParseContext:
    return ParseContext(path=Path(rel), rel=rel, language="python", text=text)


def test_python_symbols_and_metadata() -> None:
    result = parse_python(context(SOURCE))
    parsed = result.parsed
    assert parsed.parser == "python-ast"
    assert not parsed.errors

    by_qualified = {symbol.qualified_name: symbol for symbol in parsed.symbols}
    assert "pkg.mod" in by_qualified
    assert "Outer" in by_qualified
    assert "Outer.method" in by_qualified
    assert "Outer.Inner" in by_qualified
    assert "Outer.Inner.nested" in by_qualified
    assert "helper" in by_qualified
    assert "fetch" in by_qualified

    method = by_qualified["Outer.method"]
    assert method.kind == "method"
    assert method.parent_qualified == "Outer"
    assert method.docstring == "Double a value."
    assert "helper(value)" in method.body
    assert "helper" in method.references
    assert method.start_line < method.end_line

    fetch = by_qualified["fetch"]
    assert fetch.signature.startswith("async def fetch")
    assert "-> dict" in fetch.signature


def test_python_imports() -> None:
    parsed = parse_python(context(SOURCE)).parsed
    modules = {item.module for item in parsed.imports}
    assert "os" in modules
    assert "collections" in modules
    assert any(item.alias == "OD" for item in parsed.imports)


def test_module_name_for_package_init() -> None:
    assert module_name("pkg/__init__.py") == "pkg"
    assert module_name("pkg/mod.py") == "pkg.mod"


def test_python_syntax_error_is_reported() -> None:
    parsed = parse_python(context("def broken(:\n    pass\n")).parsed
    assert parsed.errors
    assert any("syntax error" in error for error in parsed.errors)


def test_parse_file_falls_back_for_broken_python() -> None:
    result = parse_file(context("def broken(:\n    return 1\n", rel="broken.py"))
    assert result.parsed.parser.startswith("regex")
    assert result.parsed.symbols
    assert result.parsed.errors
