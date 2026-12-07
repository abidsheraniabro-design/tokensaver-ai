from __future__ import annotations

from pathlib import Path

from tokensaver.parsers.base import ParseContext
from tokensaver.parsers.regex_parser import (
    extract_imports,
    extract_symbols,
    leading_comment,
    parse_regex,
)

JS = '''import { api } from "./api";
import type { User } from "./types";

/** Fetch a user. */
export async function fetchUser(id: number): Promise<User> {
  return api.get(`/users/${id}`);
}

export class UserClient {
  constructor(private baseUrl: string) {}

  async load(id: number): Promise<User> {
    return fetchUser(id);
  }
}

export interface Options {
  verbose: boolean;
}

export type Id = string | number;

export const double = (n: number) => n * 2;
'''

GO = '''package main

import (
    "fmt"
    "os"
)

type Config struct {
    Port int
}

func Load(path string) (*Config, error) {
    return &Config{Port: 8080}, nil
}

func (c *Config) Address() string {
    return fmt.Sprintf(":%d", c.Port)
}
'''

RUST = '''use std::collections::HashMap;

pub struct Cache {
    items: HashMap<String, String>,
}

impl Cache {
    pub fn new() -> Self {
        Self { items: HashMap::new() }
    }
}

pub fn helper(x: i32) -> i32 {
    x + 1
}
'''


def context(text: str, language: str, rel: str = "file") -> ParseContext:
    return ParseContext(path=Path(rel), rel=rel, language=language, text=text)


def names(symbols) -> set[str]:
    return {symbol.name for symbol in symbols}


def test_javascript_symbols() -> None:
    parsed = parse_regex(context(JS, "typescript", "web.ts")).parsed
    found = names(parsed.symbols)
    assert {"fetchUser", "UserClient", "Options", "Id", "double"} <= found
    methods = {symbol.qualified_name for symbol in parsed.symbols}
    assert "UserClient.load" in methods
    arrow = next(symbol for symbol in parsed.symbols if symbol.name == "double")
    assert "n: number" in arrow.signature


def test_javascript_imports() -> None:
    imports = extract_imports("typescript", JS.splitlines())
    modules = {item.module for item in imports}
    assert modules == {"./api", "./types"}


def test_go_symbols_and_imports() -> None:
    parsed = parse_regex(context(GO, "go", "main.go")).parsed
    by_name = {symbol.name: symbol for symbol in parsed.symbols}
    assert by_name["Config"].kind == "struct"
    assert by_name["Load"].kind == "function"
    assert by_name["Address"].kind == "method"
    modules = {item.module for item in parsed.imports}
    assert modules == {"fmt", "os"}


def test_rust_symbols_and_imports() -> None:
    parsed = parse_regex(context(RUST, "rust", "lib.rs")).parsed
    pairs = {(symbol.name, symbol.kind) for symbol in parsed.symbols}
    assert ("Cache", "struct") in pairs
    assert ("new", "function") in pairs
    assert ("helper", "function") in pairs
    assert any(symbol.kind == "impl" for symbol in parsed.symbols)
    assert parsed.imports and parsed.imports[0].module.startswith("std::collections")


def test_python_import_extraction() -> None:
    lines = ["import os", "from pkg.mod import thing as other"]
    imports = extract_imports("python", lines)
    assert {item.module for item in imports} == {"os", "pkg.mod"}
    assert any(item.alias == "other" for item in imports)


def test_unknown_language_gets_module_placeholder() -> None:
    parsed = parse_regex(context("some opaque content\n", "zig", "main.zig")).parsed
    assert len(parsed.symbols) == 1
    assert parsed.symbols[0].kind == "module"
    assert "opaque content" in parsed.symbols[0].body


def test_empty_file_has_no_symbols() -> None:
    parsed = parse_regex(context("   \n\n", "javascript", "empty.js")).parsed
    assert parsed.symbols == []


def test_leading_comment() -> None:
    lines = ["// First line", "// Second line", "function foo() {}"]
    assert leading_comment(lines, 2) == "First line\nSecond line"


def test_generic_symbols_for_unmapped_language() -> None:
    text = "function alpha() {\n  return 1\n}\n\nclass Beta {\n}\n"
    symbols = extract_symbols("zig", text.splitlines())
    assert {"alpha", "Beta"} <= names(symbols)
