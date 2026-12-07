from __future__ import annotations

import sys
from pathlib import Path

import pytest

from tokensaver.mcp_server import INSTRUCTIONS, build_server
from tokensaver.tools import TOOL_NAMES


def test_instructions_mention_local_and_savings() -> None:
    assert "local" in INSTRUCTIONS.lower()
    assert "measured" in INSTRUCTIONS.lower()
    assert "get_relevant_context" in INSTRUCTIONS


def test_tool_count() -> None:
    assert len(TOOL_NAMES) == 8


def test_build_server_requires_sdk(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "mcp.server.mcpserver", None)
    monkeypatch.setitem(sys.modules, "mcp.server.fastmcp", None)
    with pytest.raises(RuntimeError) as excinfo:
        build_server()
    assert "MCP SDK" in str(excinfo.value)


def test_build_server_when_available(sample_repo: Path) -> None:
    pytest.importorskip("mcp")
    server = build_server(root=str(sample_repo))
    assert server is not None
