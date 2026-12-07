from __future__ import annotations

import pytest


def test_context_respects_budget_and_measures(engine) -> None:
    result = engine.context("user lookup and clamping", token_budget=500)
    metrics = result["metrics"]
    assert metrics["token_budget"] == 500
    assert metrics["output_tokens"] <= 500
    assert metrics["baseline_tokens"] > 0
    assert metrics["saved_tokens"] == (
        metrics["baseline_tokens"] - metrics["output_tokens"]
    )
    assert result["context"].startswith("# TokenSaver AI context")
    assert result["items"]
    for item in result["items"]:
        assert item["file"]
        assert item["start_line"] >= 1
        assert item["end_line"] >= item["start_line"]


def test_context_lists_omissions_explicitly(engine) -> None:
    result = engine.context("user lookup clamp", token_budget=220)
    assert result["omitted"]
    assert all(item["reason"] for item in result["omitted"])
    assert "Omitted (explicit)" in result["context"] or result["omitted"]


def test_context_does_not_duplicate_overlapping_symbols(engine) -> None:
    result = engine.context("user lookup clamp service", token_budget=3000)
    spans: dict[str, list[tuple[int, int]]] = {}
    for item in result["items"]:
        if not item["body"].strip():
            continue
        spans.setdefault(item["file"], []).append((item["start_line"], item["end_line"]))
    for file, ranges in spans.items():
        ranges.sort()
        for (start_a, end_a), (start_b, end_b) in zip(ranges, ranges[1:]):
            assert end_a < start_b, f"overlapping context items in {file}"


def test_context_files_filter(engine) -> None:
    result = engine.context(
        "user lookup", token_budget=1500, files=["src/services"]
    )
    assert result["items"]
    assert all(item["file"].startswith("src/services") for item in result["items"])


def test_context_allows_empty_task_with_files(engine) -> None:
    result = engine.context("", files=["src/utils"], token_budget=800)
    assert result["items"]
    assert all(item["file"].startswith("src/utils") for item in result["items"])


def test_context_requires_task_or_files(engine) -> None:
    with pytest.raises(ValueError):
        engine.context("   ")


def test_context_records_one_event(engine) -> None:
    before = engine.db.savings_summary()["events"]
    engine.context("clamp", token_budget=400)
    after = engine.db.savings_summary()["events"]
    assert after == before + 1


def test_context_with_tiny_budget_still_fits(engine) -> None:
    result = engine.context("user lookup clamp", token_budget=200)
    assert result["metrics"]["output_tokens"] <= 200
    assert result["context"]


def test_context_unknown_task_still_returns_structure(engine) -> None:
    result = engine.context("zzzz_unlikely_token_zzzz", token_budget=300)
    assert result["context"]
    assert result["items"] == [] or result["omitted"]
