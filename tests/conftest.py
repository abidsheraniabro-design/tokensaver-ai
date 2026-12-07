"""Shared fixtures: a small but realistic multi-language repository."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from tokensaver.config import Config  # noqa: E402
from tokensaver.engine import Engine  # noqa: E402


def write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def sample_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()

    write(
        root,
        "src/app.py",
        '''"""Application entry point."""
from services.users import UserService
from utils.math import clamp


def create_app(config: dict) -> dict:
    """Build the app container."""
    service = UserService(config.get("db", "sqlite://"))
    return {"service": service, "limit": clamp(config.get("limit", 10), 1, 100)}


def main() -> int:
    app = create_app({})
    return 0 if app else 1
''',
    )
    write(
        root,
        "src/services/users.py",
        '''"""User domain service."""
from utils.math import clamp


class UserService:
    """Reads and writes users."""

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn
        self.cache: dict[int, str] = {}

    def get_user(self, user_id: int) -> dict:
        """Return a user by id."""
        name = self.cache.get(user_id, "unknown")
        return {"id": user_id, "name": name}

    def list_users(self, limit: int = 10) -> list[dict]:
        return [self.get_user(i) for i in range(clamp(limit, 1, 50))]


def make_service(dsn: str = "sqlite://") -> UserService:
    return UserService(dsn)
''',
    )
    write(root, "src/services/__init__.py", "from .users import UserService, make_service\n")
    write(
        root,
        "src/utils/math.py",
        '''"""Small numeric helpers."""


def clamp(value: int, low: int, high: int) -> int:
    """Clamp value into [low, high]."""
    if low > high:
        raise ValueError("low must be <= high")
    return max(low, min(value, high))
''',
    )
    write(root, "src/utils/__init__.py", "")
    write(
        root,
        "src/ghost.py",
        '''"""Imports a module that does not exist."""
from does.not.exist import thing


def use_thing() -> object:
    return thing
''',
    )
    write(
        root,
        "src/broken.py",
        '''"""Intentionally invalid Python for error handling tests."""


def broken(:
    return 1
''',
    )
    write(
        root,
        "src/web.ts",
        '''import { api } from "./api";
import type { User } from "./types";

/** Fetch a user from the API. */
export async function fetchUser(id: number): Promise<User> {
  const response = await api.get(`/users/${id}`);
  return response.data;
}

export class UserClient {
  constructor(private baseUrl: string) {}

  async load(id: number): Promise<User> {
    return fetchUser(id);
  }
}

export const double = (n: number) => n * 2;
''',
    )
    write(root, "src/api.ts", "export const api = { get: async (path: string) => ({ data: path }) };\n")
    write(root, "src/types.ts", "export interface User { id: number; name: string }\n")
    write(
        root,
        "src/server.go",
        '''package main

import (
    "fmt"
    "os"
)

type Config struct {
    Port int
}

func Load(path string) (*Config, error) {
    if path == "" {
        return nil, fmt.Errorf("empty path")
    }
    return &Config{Port: 8080}, nil
}

func (c *Config) Address() string {
    return fmt.Sprintf(":%d", c.Port)
}
''',
    )
    write(
        root,
        "docs/guide.md",
        '''# User Guide

TokenSaver indexes a repository locally and builds compact context packages.

## Installation

Run `pip install tokensaver-ai` and then `tokensaver index`.
''',
    )
    write(root, "config.json", '{"name": "demo", "features": ["search", "context"]}\n')
    write(root, "README.md", "# Demo repository\n\nA fixture used by the test suite.\n")

    # Things the scanner must ignore.
    write(root, "node_modules/left-pad/index.js", "module.exports = function () {};\n")
    write(root, ".git/config", "[core]\n\trepositoryformatversion = 0\n")
    write(root, "src/bundle.min.js", "var a=1;function b(){};\n")
    (root / "src" / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00")
    return root


@pytest.fixture
def config(sample_repo: Path, tmp_path: Path) -> Config:
    return Config.default(sample_repo).with_overrides(
        db_path=tmp_path / "index.sqlite3",
        workers=1,
        counter="heuristic",
        embed_dim=256,
    )


@pytest.fixture
def engine(config: Config):
    engine = Engine(config)
    engine.index(force=True)
    try:
        yield engine
    finally:
        engine.close()
