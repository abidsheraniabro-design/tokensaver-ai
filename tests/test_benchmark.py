"""A benchmark-style integration test on a synthetic, realistically sized repo.

It does not assert a fixed number (tokenizers differ); it asserts the properties
that matter: the budget is respected, savings are measured and positive, and
every returned item carries a real file path and line range.
"""

from __future__ import annotations

from pathlib import Path

from tokensaver.config import Config
from tokensaver.engine import Engine


def build_repository(root: Path, modules: int = 24, functions: int = 12) -> None:
    (root / "pkg").mkdir(parents=True)
    shared = [
        '"""Shared helpers used by every module."""',
        "",
        "def normalize(value: int) -> int:",
        '    """Normalize a value into a positive integer."""',
        "    return max(0, int(value))",
        "",
    ]
    (root / "pkg" / "shared.py").write_text("\n".join(shared), encoding="utf-8")
    for module in range(modules):
        lines = [
            f'"""Module {module} for the {module} domain pipeline."""',
            "from pkg.shared import normalize",
            "",
        ]
        for function in range(functions):
            name = f"handler_{module}_{function}"
            lines.extend(
                [
                    f"def {name}(payload: dict) -> dict:",
                    f'    """Process a payload in the {module} domain."""',
                    f'    value = normalize(payload.get("value", {function}))',
                    "    total = 0",
                    "    for item in range(value):",
                    "        total += item * 2",
                    '    return {"total": total, "name": "' + name + '"}',
                    "",
                ]
            )
        (root / "pkg" / f"module_{module}.py").write_text(
            "\n".join(lines), encoding="utf-8"
        )


def test_context_saves_measured_tokens_on_larger_repo(tmp_path: Path) -> None:
    root = tmp_path / "bench"
    build_repository(root)
    config = Config.default(root).with_overrides(
        db_path=tmp_path / "bench.sqlite3",
        workers=1,
        counter="heuristic",
        embed_dim=256,
    )

    with Engine(config) as engine:
        indexed = engine.index(force=True)
        assert indexed["files_indexed"] >= 20
        assert indexed["symbols_indexed"] >= 200

        result = engine.context(
            "process payload total for the domain pipeline handler",
            token_budget=1200,
            max_items=8,
        )
        metrics = result["metrics"]
        assert metrics["token_budget"] == 1200
        assert metrics["output_tokens"] <= 1200
        assert metrics["baseline_tokens"] > metrics["output_tokens"], metrics
        assert metrics["saved_tokens"] > 0
        assert metrics["saved_tokens"] == (
            metrics["baseline_tokens"] - metrics["output_tokens"]
        )
        assert result["omitted"]

        for item in result["items"]:
            assert item["file"].startswith("pkg/")
            assert item["start_line"] >= 1
            assert item["end_line"] >= item["start_line"]
            assert item["body"]

        savings = engine.savings()
        assert savings["events"] == 1
        assert savings["saved_tokens"] > 0
        assert savings["savings_pct"] > 0


def test_full_repo_is_far_larger_than_context(tmp_path: Path) -> None:
    root = tmp_path / "bench2"
    build_repository(root, modules=16, functions=8)
    config = Config.default(root).with_overrides(
        db_path=tmp_path / "bench2.sqlite3",
        workers=1,
        counter="heuristic",
        embed_dim=256,
    )
    with Engine(config) as engine:
        engine.index(force=True)
        result = engine.context("domain pipeline handler", token_budget=800)
        assert result["metrics"]["full_repo_tokens"] > result["metrics"]["output_tokens"]
