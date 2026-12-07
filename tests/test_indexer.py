from __future__ import annotations

from pathlib import Path


def test_initial_index_is_complete(engine) -> None:
    stats = engine.stats()
    assert stats["indexed"] is True
    assert stats["files"] >= 8
    assert stats["symbols"] > 10
    assert stats["vectors"] == stats["symbols"]
    assert stats["parsers"]["python_ast"] is True
    assert stats["token_counter"]["name"] == "heuristic:regex-v1"


def test_incremental_update_skips_unchanged(engine) -> None:
    result = engine.update()
    assert result["files_indexed"] == 0
    assert result["files_skipped"] == result["files_scanned"]


def test_changed_and_deleted_files(engine, sample_repo: Path) -> None:
    path = sample_repo / "src" / "app.py"
    path.write_text(path.read_text(encoding="utf-8") + "\n# changed\n", encoding="utf-8")
    result = engine.update()
    assert result["files_indexed"] >= 1
    assert result["files_skipped"] >= 1

    path.unlink()
    result = engine.update()
    assert result["files_removed"] >= 1
    assert engine.db.get_file("src/app.py") is None


def test_force_reindexes_every_file(engine) -> None:
    result = engine.index(force=True)
    assert result["files_indexed"] == result["files_scanned"]
    assert result["files_skipped"] == 0


def test_parser_errors_are_reported(engine) -> None:
    result = engine.index(force=True)
    assert any("broken.py" in entry["path"] for entry in result["errors"])


def test_parser_usage_and_languages(engine) -> None:
    result = engine.index(force=True)
    usage = result["parser_usage"]
    assert "python-ast" in usage
    assert "document" in usage
    assert any(name.startswith("regex") for name in usage)
    assert result["languages"]["python"] >= 3
    assert result["languages"]["typescript"] >= 3
    assert result["languages"]["go"] == 1


def test_generation_advances_on_changes(engine, sample_repo: Path) -> None:
    before = engine.db.generation()
    path = sample_repo / "src" / "utils" / "math.py"
    path.write_text(path.read_text(encoding="utf-8") + "\n# touched\n", encoding="utf-8")
    engine.update()
    assert engine.db.generation() > before


def test_watch_runs_cycles(engine) -> None:
    from tokensaver.watch import watch

    seen: list[dict] = []
    cycles = watch(engine, interval=0.2, on_cycle=seen.append, max_cycles=2)
    assert cycles == 2
    assert len(seen) == 2
    assert seen[0]["files_scanned"] == seen[1]["files_scanned"]
