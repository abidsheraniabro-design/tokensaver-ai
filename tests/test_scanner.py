from __future__ import annotations

from pathlib import Path

from tokensaver.config import Config
from tokensaver.scanner import (
    hash_file,
    matches_any,
    read_source,
    scan_repository,
)


def test_scan_ignores_noise(sample_repo: Path, config: Config) -> None:
    entries = scan_repository(sample_repo, config)
    rels = {entry.rel for entry in entries}
    assert "src/app.py" in rels
    assert "src/web.ts" in rels
    assert "src/server.go" in rels
    assert "docs/guide.md" in rels
    assert not any(rel.startswith("node_modules/") for rel in rels)
    assert not any(rel.startswith(".git/") for rel in rels)
    assert "src/bundle.min.js" not in rels
    assert "src/logo.png" not in rels
    assert all(entry.language for entry in entries)


def test_scan_include_and_exclude_globs(sample_repo: Path, config: Config) -> None:
    only_python = config.with_overrides(include_globs=("*.py",))
    rels = {entry.rel for entry in scan_repository(sample_repo, only_python)}
    assert rels
    assert all(rel.endswith(".py") for rel in rels)

    no_docs = config.with_overrides(exclude_globs=("docs/*",))
    rels = {entry.rel for entry in scan_repository(sample_repo, no_docs)}
    assert not any(rel.startswith("docs/") for rel in rels)


def test_matches_any_matches_basename_and_path() -> None:
    assert matches_any("src/app.min.js", ("*.min.js",))
    assert matches_any("src/app.min.js", ("src/*.js",))
    assert not matches_any("src/app.js", ("*.min.js",))


def test_hash_file_is_deterministic(tmp_path: Path) -> None:
    path = tmp_path / "a.txt"
    path.write_text("hello", encoding="utf-8")
    first = hash_file(path)
    assert first == hash_file(path)
    path.write_text("hello!", encoding="utf-8")
    assert hash_file(path) != first


def test_read_source_handles_missing_and_binary(tmp_path: Path) -> None:
    text, error = read_source(tmp_path / "missing.py", 1000)
    assert text == ""
    assert error and "could not read" in error

    binary = tmp_path / "blob.py"
    binary.write_bytes(b"abc\x00def")
    text, error = read_source(binary, 1000)
    assert text == ""
    assert error and "binary" in error

    oversized = tmp_path / "big.py"
    oversized.write_text("x" * 200, encoding="utf-8")
    text, error = read_source(oversized, 10)
    assert text == ""
    assert error and "max_file_bytes" in error


def test_read_source_returns_text(tmp_path: Path) -> None:
    path = tmp_path / "ok.py"
    path.write_text("print('hi')\n", encoding="utf-8")
    text, error = read_source(path, 1000)
    assert text == "print('hi')\n"
    assert error is None
