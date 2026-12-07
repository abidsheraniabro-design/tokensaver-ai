"""Typed records exchanged between the scanner, parsers, index and tools."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class ParsedImport:
    """One import statement as written in a source file."""

    raw: str
    module: str = ""
    name: str = ""
    alias: str = ""
    line: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ParsedSymbol:
    """A function, class, method, type or document block."""

    kind: str
    name: str
    qualified_name: str
    start_line: int
    end_line: int
    signature: str = ""
    docstring: str = ""
    parent_qualified: str = ""
    body: str = ""
    references: list[str] = field(default_factory=list)
    token_count: int = 0

    @property
    def location(self) -> str:
        if self.end_line and self.end_line != self.start_line:
            return f"{self.start_line}-{self.end_line}"
        return str(self.start_line)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["location"] = self.location
        return data


@dataclass(slots=True)
class ParsedFile:
    """The complete parse result for one file."""

    path: str
    language: str
    parser: str
    symbols: list[ParsedSymbol] = field(default_factory=list)
    imports: list[ParsedImport] = field(default_factory=list)
    token_count: int = 0
    content_hash: str = ""
    size: int = 0
    mtime_ns: int = 0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "language": self.language,
            "parser": self.parser,
            "symbols": [symbol.to_dict() for symbol in self.symbols],
            "imports": [item.to_dict() for item in self.imports],
            "token_count": self.token_count,
            "content_hash": self.content_hash,
            "size": self.size,
            "mtime_ns": self.mtime_ns,
            "errors": list(self.errors),
        }


@dataclass(slots=True)
class SearchHit:
    """A ranked search result pointing at a symbol."""

    symbol_id: int
    file: str
    name: str
    qualified_name: str
    kind: str
    start_line: int
    end_line: int
    signature: str
    docstring: str
    score: float
    source: str = "hybrid"

    @property
    def location(self) -> str:
        if self.end_line and self.end_line != self.start_line:
            return f"{self.start_line}-{self.end_line}"
        return str(self.start_line)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["location"] = self.location
        return data


@dataclass(slots=True)
class ContextItem:
    symbol_id: int
    file: str
    qualified_name: str
    kind: str
    start_line: int
    end_line: int
    signature: str
    body: str
    score: float
    tokens: int
    truncated: bool = False
    language: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class OmittedItem:
    file: str
    qualified_name: str
    reason: str
    tokens: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ContextResult:
    task: str
    text: str
    items: list[ContextItem]
    omitted: list[OmittedItem]
    baseline_tokens: int
    output_tokens: int
    saved_tokens: int
    counter: str
    token_budget: int
    full_repo_tokens: int = 0
    files_referenced: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task": self.task,
            "context": self.text,
            "items": [item.to_dict() for item in self.items],
            "omitted": [item.to_dict() for item in self.omitted],
            "files_referenced": list(self.files_referenced),
            "metrics": {
                "baseline_tokens": self.baseline_tokens,
                "output_tokens": self.output_tokens,
                "saved_tokens": self.saved_tokens,
                "savings_pct": round(
                    (self.saved_tokens / self.baseline_tokens * 100.0)
                    if self.baseline_tokens
                    else 0.0,
                    2,
                ),
                "token_budget": self.token_budget,
                "full_repo_tokens": self.full_repo_tokens,
                "counter": self.counter,
            },
        }


@dataclass(slots=True)
class IndexStats:
    root: str
    files_scanned: int = 0
    files_indexed: int = 0
    files_skipped: int = 0
    files_removed: int = 0
    symbols: int = 0
    imports: int = 0
    errors: list[dict[str, Any]] = field(default_factory=list)
    duration_ms: int = 0
    parser_usage: dict[str, int] = field(default_factory=dict)
    languages: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
