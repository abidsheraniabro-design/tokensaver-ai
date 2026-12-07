"""Language detection, ignore rules and tree-sitter grammar names."""

from __future__ import annotations

from pathlib import PurePosixPath

# Extension -> internal language name.
LANGUAGE_BY_EXT: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "tsx",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".rb": "ruby",
    ".php": "php",
    ".cs": "csharp",
    ".swift": "swift",
    ".c": "c",
    ".h": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".m": "objc",
    ".mm": "objc",
    ".scala": "scala",
    ".sh": "bash",
    ".bash": "bash",
    ".zsh": "bash",
    ".lua": "lua",
    ".ex": "elixir",
    ".exs": "elixir",
    ".vue": "vue",
    ".svelte": "svelte",
    ".astro": "astro",
    ".sql": "sql",
    ".graphql": "graphql",
    ".proto": "proto",
    ".md": "markdown",
    ".markdown": "markdown",
    ".rst": "rst",
    ".txt": "text",
    ".json": "json",
    ".jsonc": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".ini": "config",
    ".cfg": "config",
    ".conf": "config",
    ".env": "config",
}

# Internal language -> grammar name understood by tree-sitter-language-pack.
TREE_SITTER_NAMES: dict[str, str] = {
    "python": "python",
    "javascript": "javascript",
    "typescript": "typescript",
    "tsx": "tsx",
    "go": "go",
    "rust": "rust",
    "java": "java",
    "kotlin": "kotlin",
    "ruby": "ruby",
    "php": "php",
    "csharp": "c_sharp",
    "swift": "swift",
    "c": "c",
    "cpp": "cpp",
    "scala": "scala",
    "bash": "bash",
    "lua": "lua",
    "elixir": "elixir",
}

# Filenames without a useful suffix.
SPECIAL_FILENAMES: dict[str, str] = {
    "dockerfile": "dockerfile",
    "containerfile": "dockerfile",
    "makefile": "make",
    "gnumakefile": "make",
    "procfile": "config",
    ".env": "config",
    ".env.local": "config",
    ".env.development": "config",
    ".env.production": "config",
    ".env.test": "config",
    ".env.example": "config",
    ".env.sample": "config",
}

# Languages that only produce a single "document" symbol.
DOCUMENT_LANGUAGES = {"markdown", "rst", "text", "json", "yaml", "toml", "config", "sql", "graphql", "proto"}

DEFAULT_IGNORE_DIRS = frozenset(
    {
        ".git", ".hg", ".svn", ".bzr",
        "node_modules", "bower_components", "jspm_packages",
        "vendor", "vendors", "third_party", "third-party",
        ".venv", "venv", "env", ".env.d", "virtualenv",
        "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox",
        ".nox", ".cache", ".parcel-cache", ".next", ".nuxt", ".svelte-kit",
        "dist", "build", "out", "target", "bin", "obj", "coverage", "htmlcov",
        ".idea", ".vscode", ".gradle", ".mvn", "Pods", "DerivedData",
        ".tokensaver", ".terraform", ".serverless", "site-packages",
        "eggs", ".eggs", "wheels", ".yarn", ".pnpm-store",
    }
)

# Filenames that are never useful as context.
IGNORED_FILENAMES = frozenset(
    {
        "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lockb",
        "poetry.lock", "Pipfile.lock", "uv.lock", "Cargo.lock",
        "composer.lock", "Gemfile.lock", "go.sum", "npm-shrinkwrap.json",
        ".DS_Store", "Thumbs.db",
    }
)

BINARY_EXTENSIONS = frozenset(
    {
        ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".tif", ".tiff",
        ".pdf", ".zip", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".tar",
        ".whl", ".jar", ".war", ".class", ".pyc", ".pyo", ".so", ".dylib",
        ".dll", ".exe", ".bin", ".o", ".a", ".lib", ".mp3", ".mp4", ".mov",
        ".avi", ".mkv", ".wav", ".flac", ".ogg", ".woff", ".woff2", ".ttf",
        ".otf", ".eot", ".sqlite", ".sqlite3", ".db", ".lockb", ".wasm",
    }
)

# Generated / minified files that add noise without value.
NOISY_SUFFIXES = (
    ".min.js", ".min.css", ".min.mjs", ".bundle.js", ".chunk.js",
    ".map", ".generated.ts", ".generated.js", ".g.dart", ".pb.go",
)


def detect_language(path: str) -> str | None:
    """Return the internal language name for a path, or ``None`` if unknown."""
    name = PurePosixPath(path).name
    lower = name.lower()
    special = SPECIAL_FILENAMES.get(lower)
    if special is not None:
        return special
    suffix = PurePosixPath(lower).suffix
    return LANGUAGE_BY_EXT.get(suffix)


def is_binary_name(path: str) -> bool:
    lower = path.lower()
    if any(lower.endswith(suffix) for suffix in BINARY_EXTENSIONS):
        return True
    return any(lower.endswith(suffix) for suffix in NOISY_SUFFIXES)


def tree_sitter_name(language: str) -> str | None:
    return TREE_SITTER_NAMES.get(language)
