from __future__ import annotations

from tokensaver.languages import (
    DOCUMENT_LANGUAGES,
    detect_language,
    is_binary_name,
    tree_sitter_name,
)


def test_detect_language_by_extension() -> None:
    assert detect_language("src/app.py") == "python"
    assert detect_language("src/app.ts") == "typescript"
    assert detect_language("src/app.tsx") == "tsx"
    assert detect_language("src/main.go") == "go"
    assert detect_language("src/lib.rs") == "rust"
    assert detect_language("docs/guide.md") == "markdown"
    assert detect_language("config.yaml") == "yaml"
    assert detect_language("unknown.zzz") is None


def test_detect_special_filenames() -> None:
    assert detect_language("Dockerfile") == "dockerfile"
    assert detect_language("Makefile") == "make"


def test_binary_and_noisy_files() -> None:
    assert is_binary_name("logo.png")
    assert is_binary_name("bundle.min.js")
    assert is_binary_name("app.js.map")
    assert not is_binary_name("app.py")


def test_tree_sitter_names() -> None:
    assert tree_sitter_name("python") == "python"
    assert tree_sitter_name("csharp") == "c_sharp"
    assert tree_sitter_name("markdown") is None


def test_document_languages() -> None:
    assert {"markdown", "json", "yaml", "toml", "text"} <= DOCUMENT_LANGUAGES
