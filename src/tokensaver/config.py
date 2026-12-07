"""Configuration loading (TOML + environment) with safe defaults."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from .languages import DEFAULT_IGNORE_DIRS

CONFIG_FILENAMES = ("tokensaver.toml", ".tokensaver.toml")

DEFAULT_EXCLUDES: tuple[str, ...] = (
    "*.min.js",
    "*.min.css",
    "*.min.mjs",
    "*.map",
    "*.generated.*",
    "*.lock",
)


@dataclass(slots=True)
class Config:
    """Resolved configuration for one repository root."""

    root: Path
    db_path: Path
    ignore_dirs: frozenset[str] = DEFAULT_IGNORE_DIRS
    exclude_globs: tuple[str, ...] = DEFAULT_EXCLUDES
    include_globs: tuple[str, ...] = ()
    max_file_bytes: int = 1_500_000
    workers: int = 0
    embed_dim: int = 512
    token_budget: int = 4000
    search_limit: int = 10
    max_context_items: int = 12
    counter: str = "auto"
    embedder: str = "hashing"
    include_related_signatures: bool = True

    @property
    def index_dir(self) -> Path:
        return self.db_path.parent

    def effective_workers(self, file_count: int) -> int:
        """Choose a sensible worker count without oversubscribing tiny scans."""
        if self.workers and self.workers > 0:
            return min(self.workers, max(1, file_count))
        cpu = os.cpu_count() or 2
        auto = max(1, min(8, cpu - 1))
        if file_count < 8:
            return 1
        return min(auto, max(1, file_count // 4))

    def with_overrides(self, **kwargs: Any) -> "Config":
        clean = {key: value for key, value in kwargs.items() if value is not None}
        if "db_path" in clean:
            clean["db_path"] = _resolve(self.root, clean["db_path"])
        if "ignore_dirs" in clean and clean["ignore_dirs"] is not None:
            clean["ignore_dirs"] = frozenset(clean["ignore_dirs"]) | DEFAULT_IGNORE_DIRS
        if "exclude_globs" in clean:
            clean["exclude_globs"] = tuple(clean["exclude_globs"])
        if "include_globs" in clean:
            clean["include_globs"] = tuple(clean["include_globs"])
        return replace(self, **clean)

    @classmethod
    def default(cls, root: str | Path) -> "Config":
        resolved = Path(root).expanduser().resolve()
        return cls(root=resolved, db_path=resolved / ".tokensaver" / "index.sqlite3")

    @classmethod
    def load(
        cls,
        root: str | Path | None = None,
        config_path: str | Path | None = None,
    ) -> "Config":
        env_root = os.environ.get("TOKENSAVER_ROOT")
        base_root = Path(root or env_root or os.getcwd()).expanduser().resolve()
        config = cls.default(base_root)

        path = Path(config_path) if config_path else _find_config(base_root)
        if path and path.is_file():
            with path.open("rb") as handle:
                data = tomllib.load(handle)
            section = data.get("tokensaver", data)
            config = config.with_overrides(**_coerce_section(section))

        config = config.with_overrides(**_env_overrides())
        config.db_path = _resolve(config.root, config.db_path)
        return config


def _find_config(root: Path) -> Path | None:
    for name in CONFIG_FILENAMES:
        candidate = root / name
        if candidate.is_file():
            return candidate
    return None


def _resolve(root: Path, value: str | Path) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = root / path
    return path.resolve()


def _coerce_section(section: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "db_path",
        "ignore_dirs",
        "exclude_globs",
        "include_globs",
        "max_file_bytes",
        "workers",
        "embed_dim",
        "token_budget",
        "search_limit",
        "max_context_items",
        "counter",
        "embedder",
        "include_related_signatures",
    }
    # Accept the friendlier names used in config.example.toml.
    aliases = {"exclude": "exclude_globs", "include": "include_globs"}
    result: dict[str, Any] = {}
    for key, value in section.items():
        name = aliases.get(key, key)
        if name in allowed:
            result[name] = value
    return result


def _env_overrides() -> dict[str, Any]:
    mapping = {
        "TOKENSAVER_DB_PATH": ("db_path", str),
        "TOKENSAVER_WORKERS": ("workers", int),
        "TOKENSAVER_EMBED_DIM": ("embed_dim", int),
        "TOKENSAVER_TOKEN_BUDGET": ("token_budget", int),
        "TOKENSAVER_SEARCH_LIMIT": ("search_limit", int),
        "TOKENSAVER_MAX_FILE_BYTES": ("max_file_bytes", int),
        "TOKENSAVER_COUNTER": ("counter", str),
        "TOKENSAVER_EMBEDDER": ("embedder", str),
    }
    result: dict[str, Any] = {}
    for env_name, (field_name, caster) in mapping.items():
        raw = os.environ.get(env_name)
        if raw is None or raw == "":
            continue
        try:
            result[field_name] = caster(raw)
        except ValueError:
            continue
    return result
