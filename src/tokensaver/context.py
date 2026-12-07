"""Compile a token-budgeted context package for an AI coding agent.

Guarantees:

* the returned text is measured with the configured :class:`TokenCounter`;
* the baseline is the measured token count of the *full files* whose symbols
  were returned (so savings are never inflated);
* every candidate that was not included is listed with a reason - nothing is
  dropped silently.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from .config import Config
from .db import Database
from .models import ContextItem, ContextResult, OmittedItem, SearchHit
from .search import Searcher
from .tokens import TokenCounter

_WHITESPACE = re.compile(r"\s+")
_RELATED_KINDS = {"function", "class", "method", "interface", "struct", "trait", "type", "enum"}
_HEADER_RESERVE = 220
_OMITTED_RESERVE = 260
_OMITTED_SHOWN = 8


class ContextCompiler:
    def __init__(
        self,
        db: Database,
        searcher: Searcher,
        counter: TokenCounter,
        config: Config,
    ) -> None:
        self.db = db
        self.searcher = searcher
        self.counter = counter
        self.config = config

    def build(
        self,
        task: str,
        token_budget: int | None = None,
        files: list[str] | str | None = None,
        max_items: int | None = None,
    ) -> ContextResult:
        budget = max(200, int(token_budget or self.config.token_budget))
        max_items = max(1, int(max_items or self.config.max_context_items))
        prefixes = _normalise_files(files)
        hits = self._gather_hits(task, prefixes, max_items)

        candidates: list[tuple[SearchHit, sqlite3.Row]] = []
        seen: set[int] = set()
        for hit in hits:
            if hit.symbol_id in seen:
                continue
            row = self.db.get_symbol(hit.symbol_id)
            if row is None:
                continue
            seen.add(hit.symbol_id)
            candidates.append((hit, row))

        counts = self.db.counts()
        full_repo_tokens = counts["total_file_tokens"]
        item_budget = max(80, budget - _HEADER_RESERVE - _OMITTED_RESERVE)
        items: list[ContextItem] = []
        omitted: list[OmittedItem] = []
        included_ids: set[int] = set()
        included_ranges: list[tuple[str, int, int, str]] = []
        used = 0

        for hit, row in candidates:
            if len(items) >= max_items:
                omitted.append(
                    _omitted(row, "max_items", self._tokens_for(row, row["body"] or ""))
                )
                continue
            body = row["body"] or ""
            if row["kind"] == "module" and not body.strip():
                # Structural placeholders carry no code; do not spend a slot.
                omitted.append(_omitted(row, "module placeholder (no code body)", 0))
                continue
            if body.strip():
                covering = _overlaps(included_ranges, row)
                if covering is not None:
                    omitted.append(
                        _omitted(
                            row,
                            f"overlaps `{covering}` (already included)",
                            self._tokens_for(row, body),
                        )
                    )
                    continue
            item = _make_item(row, body, hit.score, False)
            tokens = self.counter.count(self._render_item(item))
            item.tokens = tokens
            if used + tokens <= item_budget:
                items.append(item)
                included_ids.add(int(row["id"]))
                if body.strip():
                    included_ranges.append(
                        (item.file, item.start_line, item.end_line, item.qualified_name)
                    )
                used += tokens
                continue
            remaining = item_budget - used
            if remaining >= 100 and body.strip():
                truncated = _truncate(body, remaining - 40, self.counter)
                if truncated:
                    item = _make_item(row, truncated, hit.score, True)
                    item.tokens = self.counter.count(self._render_item(item))
                    items.append(item)
                    included_ids.add(int(row["id"]))
                    used += item.tokens
                    continue
            omitted.append(_omitted(row, "token_budget", tokens))

        related_budget = max(0, budget - _HEADER_RESERVE - _OMITTED_RESERVE - used)
        related = self._related(items, included_ids, related_budget, omitted)

        baseline = self._baseline(items)
        files_referenced = sorted({item.file for item in items})
        shown = _OMITTED_SHOWN

        def assemble() -> str:
            return self._assemble(
                task,
                items,
                related,
                omitted,
                budget,
                counts,
                full_repo_tokens,
                baseline,
                len(candidates),
                shown,
            )

        text = assemble()

        while items and self.counter.count(text) > budget:
            removed = items.pop()
            omitted.append(
                OmittedItem(
                    file=removed.file,
                    qualified_name=removed.qualified_name,
                    reason="token_budget (final fit)",
                    tokens=removed.tokens,
                )
            )
            baseline = self._baseline(items)
            files_referenced = sorted({item.file for item in items})
            text = assemble()
        while related and self.counter.count(text) > budget:
            removed = related.pop()
            omitted.append(
                OmittedItem(
                    file=removed["file"],
                    qualified_name=removed["qualified_name"],
                    reason="token_budget (related signature)",
                    tokens=removed["tokens"],
                )
            )
            text = assemble()
        while shown > 0 and self.counter.count(text) > budget:
            shown -= 1
            text = assemble()

        output_tokens = self.counter.count(text)
        saved = baseline - output_tokens
        self.db.record_event(
            "get_relevant_context",
            task,
            baseline,
            output_tokens,
            self.counter.name,
            {
                "items": len(items),
                "omitted": len(omitted),
                "budget": budget,
                "files": len(files_referenced),
                "pool": len(candidates),
            },
        )
        return ContextResult(
            task=task,
            text=text,
            items=items,
            omitted=omitted,
            baseline_tokens=baseline,
            output_tokens=output_tokens,
            saved_tokens=saved,
            counter=self.counter.name,
            token_budget=budget,
            full_repo_tokens=full_repo_tokens,
            files_referenced=files_referenced,
        )

    # -- gathering -----------------------------------------------------------

    def _gather_hits(self, task: str, prefixes: list[str], max_items: int) -> list[SearchHit]:
        limit = max(max_items * 4, 30)
        merged: dict[int, SearchHit] = {}
        if prefixes:
            if task.strip():
                for prefix in prefixes:
                    for hit in self.searcher.search(task, limit=limit, path_prefix=prefix):
                        merged.setdefault(hit.symbol_id, hit)
            if not merged:
                for prefix in prefixes:
                    for row in self.db.symbols_under(prefix, limit=limit):
                        merged.setdefault(
                            int(row["id"]),
                            SearchHit(
                                symbol_id=int(row["id"]),
                                file=row["path"],
                                name=row["name"],
                                qualified_name=row["qualified_name"],
                                kind=row["kind"],
                                start_line=int(row["start_line"]),
                                end_line=int(row["end_line"]),
                                signature=row["signature"],
                                docstring=row["docstring"],
                                score=0.0,
                                source="files",
                            ),
                        )
        else:
            for hit in self.searcher.search(task, limit=limit):
                merged.setdefault(hit.symbol_id, hit)
        hits = list(merged.values())
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits

    def _related(
        self,
        items: list[ContextItem],
        included_ids: set[int],
        budget: int,
        omitted: list[OmittedItem],
    ) -> list[dict[str, Any]]:
        if budget <= 40 or not self.config.include_related_signatures or not items:
            return []
        file_ids = {}
        files_by_id = {}
        for row in self.db.all_files():
            file_ids[row["path"]] = int(row["id"])
            files_by_id[int(row["id"])] = row
        included_files = {item.file for item in items}
        candidates: list[sqlite3.Row] = []
        seen: set[int] = set(included_ids)
        for path in included_files:
            for row in self.db.symbols_for_file(path):
                if int(row["id"]) in seen or row["kind"] not in _RELATED_KINDS:
                    continue
                seen.add(int(row["id"]))
                candidates.append(row)
        dependency_files: set[str] = set()
        included_file_ids = {file_ids[path] for path in included_files if path in file_ids}
        for edge in self.db.edges():
            if int(edge["src_file_id"]) in included_file_ids and edge["dst_file_id"] is not None:
                target = files_by_id.get(int(edge["dst_file_id"]))
                if target is not None:
                    dependency_files.add(target["path"])
        for path in sorted(dependency_files - included_files):
            for row in self.db.symbols_for_file(path):
                if int(row["id"]) in seen or row["kind"] not in {"function", "class"}:
                    continue
                seen.add(int(row["id"]))
                candidates.append(row)

        related: list[dict[str, Any]] = []
        used = 0
        for row in candidates:
            if len(related) >= 20:
                omitted.append(_omitted(row, "max_items (related signature)", 0))
                continue
            line = (
                f"- `{row['path']}:{row['start_line']}` {row['qualified_name']} "
                f"({row['kind']}) — {_one_line(row['signature'])}"
            )
            tokens = self.counter.count(line)
            if used + tokens <= budget:
                related.append(
                    {
                        "line": line,
                        "file": row["path"],
                        "qualified_name": row["qualified_name"],
                        "tokens": tokens,
                    }
                )
                used += tokens
            else:
                omitted.append(_omitted(row, "token_budget (related signature)", tokens))
        return related

    def _baseline(self, items: list[ContextItem]) -> int:
        total = 0
        for path in {item.file for item in items}:
            row = self.db.get_file(path)
            if row is not None:
                total += int(row["token_count"])
        return total

    def _tokens_for(self, row: sqlite3.Row, body: str) -> int:
        item = _make_item(row, body, 0.0, False)
        return self.counter.count(self._render_item(item))

    # -- rendering -----------------------------------------------------------

    def _render_item(self, item: ContextItem) -> str:
        if item.end_line and item.end_line != item.start_line:
            location = f"{item.start_line}-{item.end_line}"
        else:
            location = str(item.start_line)
        header = f"### `{item.file}:{location}` — {item.qualified_name} ({item.kind})"
        if item.body:
            fence = _fence(item.body)
            block = f"{header}\n{fence}{item.language}\n{item.body}\n{fence}"
        else:
            block = f"{header}\n{item.signature}"
        if item.truncated:
            block += "\n_(truncated to fit the token budget; the full symbol is longer)_"
        return block

    def _assemble(
        self,
        task: str,
        items: list[ContextItem],
        related: list[dict[str, Any]],
        omitted: list[OmittedItem],
        budget: int,
        counts: dict[str, int],
        full_repo_tokens: int,
        baseline: int,
        pool: int,
        omitted_shown: int = _OMITTED_SHOWN,
    ) -> str:
        task_text = task.strip() if task and task.strip() else "(no task text provided)"
        lines = [
            "# TokenSaver AI context",
            f"Task: {task_text}",
            f"Index: {counts['files']} files · {counts['symbols']} symbols · ~{full_repo_tokens} tokens.",
            (
                f"Budget: {budget} tokens · selected {len(items)} symbols from "
                f"{len({item.file for item in items})} files · search pool {pool} matches."
            ),
            "",
        ]
        if items:
            for item in items:
                lines.append(self._render_item(item))
                lines.append("")
        else:
            lines.append(
                "No indexed symbol matched. Run `update_index` or broaden the task text."
            )
            lines.append("")
        if related:
            lines.append("## Related signatures (not expanded)")
            lines.extend(entry["line"] for entry in related)
            lines.append("")
        if omitted:
            lines.append("## Omitted (explicit)")
            if omitted_shown > 0:
                for entry in omitted[:omitted_shown]:
                    suffix = f" (~{entry.tokens} tokens)" if entry.tokens else ""
                    lines.append(
                        f"- `{entry.file}` {entry.qualified_name} — {entry.reason}{suffix}"
                    )
            hidden = len(omitted) - max(0, min(omitted_shown, len(omitted)))
            if hidden > 0:
                lines.append(
                    f"- … and {hidden} more omitted to respect the token budget; "
                    "see the structured `omitted` list in the tool response."
                )
            lines.append("")
        lines.append(
            f"_Counter: {self.counter.name}. Baseline: {baseline} tokens of full files; "
            f"context measured on this text. Full-repo index: {full_repo_tokens} tokens._"
        )
        return "\n".join(lines)


def _make_item(row: sqlite3.Row, body: str, score: float, truncated: bool) -> ContextItem:
    return ContextItem(
        symbol_id=int(row["id"]),
        file=row["path"],
        qualified_name=row["qualified_name"],
        kind=row["kind"],
        start_line=int(row["start_line"]),
        end_line=int(row["end_line"]),
        signature=row["signature"] or "",
        body=body,
        score=score,
        tokens=0,
        truncated=truncated,
        language=row["language"] if "language" in row.keys() else "",
    )


def _omitted(row: sqlite3.Row, reason: str, tokens: int) -> OmittedItem:
    return OmittedItem(
        file=row["path"],
        qualified_name=row["qualified_name"],
        reason=reason,
        tokens=tokens,
    )


def _overlaps(
    ranges: list[tuple[str, int, int, str]], row: sqlite3.Row
) -> str | None:
    """Return the name of an already-included symbol whose lines intersect."""
    start = int(row["start_line"])
    end = int(row["end_line"])
    for file, other_start, other_end, qualified in ranges:
        if file != row["path"]:
            continue
        if start <= other_end and end >= other_start:
            return qualified
    return None


def _normalise_files(files: list[str] | str | None) -> list[str]:
    if not files:
        return []
    values = [files] if isinstance(files, str) else list(files)
    result: list[str] = []
    for value in values:
        if not value:
            continue
        cleaned = value.replace("\\", "/").strip()
        while cleaned.startswith("./"):
            cleaned = cleaned[2:]
        cleaned = cleaned.strip("/")
        if cleaned:
            result.append(cleaned)
    return list(dict.fromkeys(result))


def _fence(body: str) -> str:
    longest = max((len(match) for match in re.findall(r"`+", body)), default=0)
    return "`" * max(3, longest + 1)


def _one_line(text: str, limit: int = 160) -> str:
    return _WHITESPACE.sub(" ", text or "").strip()[:limit]


def _truncate(text: str, max_tokens: int, counter: TokenCounter) -> str:
    if max_tokens <= 0 or not text:
        return ""
    if counter.count(text) <= max_tokens:
        return text
    suffix = "\n# … truncated"
    allowance = max_tokens - counter.count(suffix)
    if allowance <= 0:
        return ""
    low, high = 0, len(text)
    best = ""
    while low <= high:
        middle = (low + high) // 2
        candidate = text[:middle]
        if counter.count(candidate) <= allowance:
            best = candidate
            low = middle + 1
        else:
            high = middle - 1
    if not best:
        return ""
    newline = best.rfind("\n")
    if newline > len(best) * 0.5:
        best = best[:newline]
    return best.rstrip() + suffix
