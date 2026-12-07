"""End-to-end workflow through the same tool layer the MCP server exposes."""

from __future__ import annotations

from pathlib import Path

from tokensaver.config import Config
from tokensaver.tools import TokenSaverTools


def test_full_workflow_and_reindex(sample_repo: Path, tmp_path: Path) -> None:
    config = Config.default(sample_repo).with_overrides(
        db_path=tmp_path / "integration.sqlite3",
        workers=1,
        counter="heuristic",
        embed_dim=256,
    )

    with TokenSaverTools(config=config) as tools:
        indexed = tools.index_repository(force=True)
        assert indexed["files_indexed"] >= 8
        assert indexed["symbols_indexed"] > 10

        hits = tools.search_codebase("clamp numeric range", limit=5)
        assert hits["count"] > 0
        assert any(hit["name"] == "clamp" for hit in hits["results"])

        context = tools.get_relevant_context(
            "clamp a numeric range safely", token_budget=1200
        )
        assert context["metrics"]["output_tokens"] <= 1200
        names = {item["qualified_name"] for item in context["items"]}
        assert "clamp" in names

        definition = tools.get_symbol_definition("clamp")
        assert definition["found"] is True
        match = definition["matches"][0]
        assert match["file"] == "src/utils/math.py"
        item = next(
            item for item in context["items"] if item["qualified_name"] == "clamp"
        )
        assert item["body"].strip() == match["body"].strip()

        dependencies = tools.find_dependencies("src/app.py", direction="out")
        assert any(
            entry["path"] == "src/utils/math.py"
            for entry in dependencies["dependencies"]
        )

        savings = tools.get_token_savings()
        assert savings["events"] >= 3
        assert savings["baseline_tokens"] > 0
        assert savings["counter"]["name"] == "heuristic:regex-v1"

        # Edit a file, update incrementally, and confirm the new body is indexed.
        math_file = sample_repo / "src" / "utils" / "math.py"
        math_file.write_text(
            math_file.read_text(encoding="utf-8")
            + "\n\ndef newly_added(value: int) -> int:\n    return value + 1\n",
            encoding="utf-8",
        )
        updated = tools.update_index()
        assert updated["files_indexed"] >= 1
        assert updated["files_skipped"] >= 1

        refreshed = tools.get_symbol_definition("newly_added")
        assert refreshed["found"] is True
        assert "value + 1" in refreshed["matches"][0]["body"]
