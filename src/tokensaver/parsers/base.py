"""Shared parser types."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..models import ParsedFile


@dataclass(slots=True)
class ParseContext:
    path: Path
    rel: str
    language: str
    text: str


@dataclass(slots=True)
class ParseResult:
    parsed: ParsedFile
    notes: list[str] = field(default_factory=list)
