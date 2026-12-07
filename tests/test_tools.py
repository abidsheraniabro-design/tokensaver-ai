from __future__ import annotations

from pathlib import Path

import pytest

from tokensaver.tools import TOOL_NAMES, TokenSaverTools


def test_all_eight_tools(sample_repo: Path, config) -> None:
    with TokenSaverTools(config=config) as tools:
        indexed = tools.index_repository(force=True)
        assert indexed["files_indexed"] > 0

        search = tools.search_codebase("clamp", limit=3)
        assert search["count"] > 0
        assert search["results"][0]["file"]

        context = tools.get_relevant_context("user lookup", token_budget=600)
        assert context["context"].startswith("# TokenSaver AI context")
        assert context["metrics"]["output_tokens"] <= 600

        structure = tools.get_file_structure("src", depth=1, include_symbols=False)
        assert structure["tree"]["children"]

        dependencies = tools.find_dependencies("src/app.py", direction="out")
        assert dependencies["found"] is True
        assert dependencies["dependencies"]

        symbol = tools.get_symbol_definition("make_service")
        assert symbol["found"] is True
        assert symbol["matches"][0]["file"] == "src/services/users.py"

        updated = tools.update_index()
        assert updated["files_indexed"] == 0

        savings = tools.get_token_savings()
        assert savings["events"] >= 4
        assert "note" in savings


def test_tool_names_are_stable() -> None:
    assert TOOL_NAMES == (
        "index_repository",
        "search_codebase",
        "get_relevant_context",
        "get_file_structure",
        "find_dependencies",
        "get_symbol_definition",
        "update_index",
        "get_token_savings",
    )


def test_invalid_arguments_are_rejected(config) -> None:
    with TokenSaverTools(config=config) as tools:
        with pytest.raises(ValueError):
            tools.search_codebase("   ")
        with pytest.raises(ValueError):
            tools.get_relevant_context("")
        with pytest.raises(ValueError):
            tools.find_dependencies("")
        with pytest.raises(ValueError):
            tools.get_symbol_definition("")


def test_multi_root_switches_active_repository(tmp_path: Path, config) -> None:
    other = tmp_path / "other"
    (other / "pkg").mkdir(parents=True)
    (other / "pkg" / "mod.py").write_text(
        "def other_function():\n    return 42\n", encoding="utf-8"
    )

    with TokenSaverTools(config=config) as tools:
        result = tools.index_repository(root=str(other))
        assert result["root"] == str(other.resolve())
        assert tools.engine().config.root == other.resolve()

        hits = tools.search_codebase("other_function", root=str(other))
        assert hits["count"] >= 1
        assert hits["results"][0]["file"] == "pkg/mod.py"
