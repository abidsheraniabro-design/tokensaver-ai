from __future__ import annotations

from pathlib import Path

import pytest

from tokensaver.db import Database
from tokensaver.embedder import HashingEmbedder, serialize
from tokensaver.models import ParsedFile, ParsedImport, ParsedSymbol


def parsed_file(path: str = "a.py", name: str = "alpha") -> ParsedFile:
    return ParsedFile(
        path=path,
        language="python",
        parser="python-ast",
        token_count=10,
        content_hash="hash-" + path,
        size=100,
        mtime_ns=1,
        symbols=[
            ParsedSymbol(
                kind="function",
                name=name,
                qualified_name=name,
                start_line=1,
                end_line=3,
                signature=f"def {name}()",
                docstring=f"{name} helper",
                body=f"def {name}(): pass",
                references=["beta"],
                token_count=5,
            )
        ],
        imports=[ParsedImport(raw="import os", module="os", name="os", line=1)],
    )


def vectors_for(parsed: ParsedFile) -> list[bytes]:
    embedder = HashingEmbedder(32)
    return [serialize(embedder.embed_symbol(symbol)) for symbol in parsed.symbols]


def test_store_and_read(tmp_path: Path) -> None:
    with Database(tmp_path / "index.sqlite3") as db:
        parsed = parsed_file()
        file_id = db.store_parsed_file(parsed, vectors_for(parsed))
        assert file_id > 0

        counts = db.counts()
        assert counts["files"] == 1
        assert counts["symbols"] == 1
        assert counts["imports"] == 1
        assert counts["vectors"] == 1
        assert counts["total_file_tokens"] == 10

        row = db.get_file("a.py")
        assert row is not None and row["language"] == "python"
        assert db.file_state()["a.py"]["content_hash"] == "hash-a.py"

        symbol = db.symbols_for_file("a.py")[0]
        assert symbol["name"] == "alpha"
        assert symbol["token_count"] == 5

        full = db.get_symbol(int(symbol["id"]))
        assert full is not None
        assert full["path"] == "a.py" and full["language"] == "python"

        assert db.find_symbols("alpha")[0]["name"] == "alpha"
        assert db.find_symbols("alp")[0]["name"] == "alpha"
        assert db.symbols_under("a.py")[0]["name"] == "alpha"

        assert db.tokens_for_paths(["a.py"]) == 10
        assert db.tokens_for_paths(["missing.py"]) == 0
        assert db.tokens_for_prefix("a.py") == 10
        assert db.tokens_for_prefix("") == 10

        metadata = db.vectors_with_metadata()
        assert len(metadata) == 1
        assert metadata[0]["path"] == "a.py"

        assert db.like_rows(["alpha"], 10)[0]["name"] == "alpha"
        if db.fts_enabled:
            assert db.keyword_rows('"alpha"', 10)[0]["name"] == "alpha"
        else:  # pragma: no cover - depends on the SQLite build
            assert db.keyword_rows('"alpha"', 10) == []


def test_replacing_a_file_removes_old_rows(tmp_path: Path) -> None:
    with Database(tmp_path / "index.sqlite3") as db:
        db.store_parsed_file(parsed_file(name="alpha"), vectors_for(parsed_file(name="alpha")))
        db.store_parsed_file(parsed_file(name="beta"), vectors_for(parsed_file(name="beta")))
        assert db.counts()["files"] == 1
        assert db.counts()["symbols"] == 1
        assert db.find_symbols("beta")
        assert db.find_symbols("alpha") == []
        if db.fts_enabled:
            assert db.keyword_rows('"alpha"', 10) == []


def test_vector_length_mismatch_is_rejected(tmp_path: Path) -> None:
    with Database(tmp_path / "index.sqlite3") as db:
        with pytest.raises(ValueError):
            db.store_parsed_file(parsed_file(), [])


def test_delete_and_remove_missing(tmp_path: Path) -> None:
    with Database(tmp_path / "index.sqlite3") as db:
        db.store_parsed_file(parsed_file("a.py"), vectors_for(parsed_file("a.py")))
        db.store_parsed_file(parsed_file("b.py", "beta"), vectors_for(parsed_file("b.py", "beta")))
        assert db.remove_missing(["a.py"]) == 1
        assert db.get_file("b.py") is None
        assert db.get_file("a.py") is not None
        assert db.delete_file("a.py") is True
        assert db.delete_file("a.py") is False
        counts = db.counts()
        assert counts["files"] == 0 and counts["symbols"] == 0 and counts["vectors"] == 0


def test_generation_counter(tmp_path: Path) -> None:
    with Database(tmp_path / "index.sqlite3") as db:
        assert db.generation() == 0
        assert db.bump_generation() == 1
        assert db.bump_generation() == 2
        assert db.get_meta("generation") == "2"


def test_signed_savings_events(tmp_path: Path) -> None:
    with Database(tmp_path / "index.sqlite3") as db:
        db.record_event("search_codebase", "q", baseline_tokens=100, output_tokens=40, counter="c")
        db.record_event("search_codebase", "q", baseline_tokens=10, output_tokens=30, counter="c")
        summary = db.savings_summary()
        assert summary["events"] == 2
        assert summary["baseline_tokens"] == 110
        assert summary["output_tokens"] == 70
        assert summary["saved_tokens"] == 40
        assert summary["savings_pct"] == pytest.approx(36.36, abs=0.01)
        assert summary["by_tool"]["search_codebase"]["saved_tokens"] == 40
        assert summary["counters"] == {"c": 2}
        assert summary["last_event_at"]

        none = db.savings_summary(since="2999-01-01")
        assert none["events"] == 0 and none["saved_tokens"] == 0


def test_edges_round_trip(tmp_path: Path) -> None:
    with Database(tmp_path / "index.sqlite3") as db:
        first = db.store_parsed_file(parsed_file("a.py"), vectors_for(parsed_file("a.py")))
        second = db.store_parsed_file(
            parsed_file("b.py", "beta"), vectors_for(parsed_file("b.py", "beta"))
        )
        db.replace_edges([(first, second, "b", "b.py", "import", 1)])
        edges = db.edges()
        assert len(edges) == 1
        assert edges[0]["src_file_id"] == first
        assert edges[0]["dst_file_id"] == second
        assert edges[0]["resolved"] == 1

        db.replace_edges([])
        assert db.edges() == []


def test_in_memory_database() -> None:
    with Database(":memory:") as db:
        db.store_parsed_file(parsed_file(), vectors_for(parsed_file()))
        assert db.counts()["files"] == 1
