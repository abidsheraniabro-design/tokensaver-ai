"""Parser for documentation and configuration files.

These formats have no code symbols, so a single ``document`` symbol carries the
file content. The content is real and untruncated up to a documented safety cap;
when the cap is hit the parse records an explicit error so nothing is silently
dropped.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from ..models import ParsedFile, ParsedSymbol
from .base import ParseContext, ParseResult

MAX_DOCUMENT_CHARS = 200_000


def parse_document(context: ParseContext) -> ParseResult:
    text = context.text
    lines = text.splitlines()
    parsed = ParsedFile(path=context.rel, language=context.language, parser="document")
    body = text
    if len(body) > MAX_DOCUMENT_CHARS:
        body = body[:MAX_DOCUMENT_CHARS]
        parsed.errors.append(
            f"document body truncated at {MAX_DOCUMENT_CHARS} characters for indexing"
        )
    name = PurePosixPath(context.rel).name
    parsed.symbols.append(
        ParsedSymbol(
            kind="document",
            name=name,
            qualified_name=context.rel,
            start_line=1,
            end_line=max(1, len(lines)),
            signature=f"document {name}",
            docstring=_summary(text),
            body=body,
        )
    )
    return ParseResult(parsed=parsed)


def _summary(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            return stripped.lstrip("#").strip()[:300]
        if stripped and not stripped.startswith(("---", "+++", "===")):
            return stripped[:300]
    return ""


def _first_heading(text: str) -> str:  # retained for API completeness
    match = re.search(r"^#+\s+(.+)$", text, re.MULTILINE)
    return match.group(1).strip() if match else ""
