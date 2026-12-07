"""TokenSaver AI - local codebase context compiler for AI coding agents.

The package is intentionally import-light. Heavy or optional integrations
(tree-sitter, tiktoken, numpy, the MCP SDK) are imported lazily where used so
that the core engine works on any Python 3.11+ platform.
"""

from __future__ import annotations

__version__ = "0.1.0"
__all__ = ["__version__"]
