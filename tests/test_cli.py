from __future__ import annotations

import json
from pathlib import Path

from tokensaver.cli import main


def run(args, capsys):
    code = main(args)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def index_args(sample_repo: Path, db: Path) -> list[str]:
    return ["--root", str(sample_repo), "--db", str(db), "index", "--workers", "1"]


def test_index_and_stats(sample_repo: Path, tmp_path: Path, capsys) -> None:
    db = tmp_path / "cli.sqlite3"
    code, out, err = run(index_args(sample_repo, db), capsys)
    assert code == 0, err
    assert "Repository:" in out
    assert "indexed" in out

    code, out, err = run(
        ["--root", str(sample_repo), "--db", str(db), "stats"], capsys
    )
    assert code == 0
    assert "Files:" in out
    assert "Token counter:" in out

    code, out, err = run(
        ["--root", str(sample_repo), "--db", str(db), "--json", "stats"], capsys
    )
    assert code == 0
    payload = json.loads(out)
    assert payload["files"] >= 8
    assert payload["indexed"] is True


def test_search_context_symbol_deps_structure(sample_repo: Path, tmp_path: Path, capsys) -> None:
    db = tmp_path / "cli.sqlite3"
    assert run(index_args(sample_repo, db), capsys)[0] == 0

    code, out, err = run(
        ["--root", str(sample_repo), "--db", str(db), "search", "clamp", "--limit", "3"],
        capsys,
    )
    assert code == 0
    assert "result(s)" in out
    assert "src/utils/math.py" in out

    code, out, err = run(
        [
            "--root", str(sample_repo), "--db", str(db),
            "context", "user lookup", "--budget", "600",
        ],
        capsys,
    )
    assert code == 0
    assert "# TokenSaver AI context" in out

    code, out, err = run(
        ["--root", str(sample_repo), "--db", str(db), "deps", "src/app.py"],
        capsys,
    )
    assert code == 0
    assert "Dependencies for src/app.py" in out
    assert "src/services/users.py" in out

    code, out, err = run(
        ["--root", str(sample_repo), "--db", str(db), "symbol", "clamp"], capsys
    )
    assert code == 0
    assert "match(es)" in out
    assert "src/utils/math.py" in out

    code, out, err = run(
        ["--root", str(sample_repo), "--db", str(db), "structure", "src", "--depth", "1"],
        capsys,
    )
    assert code == 0
    assert "files)" in out


def test_json_search_and_context(sample_repo: Path, tmp_path: Path, capsys) -> None:
    db = tmp_path / "cli.sqlite3"
    assert run(index_args(sample_repo, db), capsys)[0] == 0

    code, out, err = run(
        [
            "--root", str(sample_repo), "--db", str(db), "--json",
            "search", "clamp", "--limit", "3",
        ],
        capsys,
    )
    assert code == 0
    payload = json.loads(out)
    assert payload["count"] > 0
    assert "metrics" in payload

    code, out, err = run(
        [
            "--root", str(sample_repo), "--db", str(db), "--json",
            "context", "user lookup", "--budget", "500",
        ],
        capsys,
    )
    assert code == 0
    payload = json.loads(out)
    assert payload["metrics"]["output_tokens"] <= 500
    assert payload["items"]


def test_savings_report(sample_repo: Path, tmp_path: Path, capsys) -> None:
    db = tmp_path / "cli.sqlite3"
    assert run(index_args(sample_repo, db), capsys)[0] == 0
    assert run(
        ["--root", str(sample_repo), "--db", str(db), "search", "clamp"], capsys
    )[0] == 0

    code, out, err = run(
        ["--root", str(sample_repo), "--db", str(db), "savings"], capsys
    )
    assert code == 0
    assert "Events:" in out
    assert "Baseline:" in out


def test_watch_runs_requested_cycles(sample_repo: Path, tmp_path: Path, capsys) -> None:
    db = tmp_path / "cli.sqlite3"
    code, out, err = run(
        [
            "--root", str(sample_repo), "--db", str(db),
            "watch", "--cycles", "1", "--interval", "0.2",
        ],
        capsys,
    )
    assert code == 0
    assert "completed 1 cycle(s)" in err


def test_empty_query_returns_error(sample_repo: Path, tmp_path: Path, capsys) -> None:
    db = tmp_path / "cli.sqlite3"
    assert run(index_args(sample_repo, db), capsys)[0] == 0
    code, out, err = run(
        ["--root", str(sample_repo), "--db", str(db), "search", ""], capsys
    )
    assert code == 1
    assert "error:" in err
