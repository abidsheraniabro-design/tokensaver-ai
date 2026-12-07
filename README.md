# TokenSaver AI

**A local codebase indexer and context compiler for AI coding agents.**
It parses your repository, stores a searchable symbol index in SQLite, and gives
an agent only the code it needs — with exact file paths and line ranges, a hard
token budget, and an explicit list of everything that was left out.

- **Local only.** No network calls, no telemetry, no code leaves the machine.
- **MCP server included.** Eight tools for Claude Desktop, Cursor, VS Code,
  Continue, or any MCP client.
- **Measured savings.** Token counts come from the actual text sent and the
  actual full files it replaces. Nothing is estimated.
- **Honest omissions.** Every candidate that did not fit the budget is returned
  with a reason. Nothing is silently dropped.
- **Works without heavy dependencies.** Python uses the standard-library AST.
  Other languages use tree-sitter when installed and a tested regex backend
  otherwise.

---

## Why

AI coding agents burn context on irrelevant files. TokenSaver AI indexes the
repository once, then answers “what code matters for this task?” with a compact,
line-referenced package that fits a token budget.

It never invents codebase facts. If a file cannot be parsed, the error is stored
with the index and reported. If a symbol does not fit, it is listed as omitted.
If a dependency cannot be resolved, the raw import is returned as unresolved.

## Features

- Incremental indexing by content hash — unchanged files are skipped.
- Symbol-level parsing: functions, methods, classes, interfaces, structs,
  traits, enums, modules and documents.
- Imports and a dependency graph with best-effort resolution per language.
- Hybrid search: SQLite FTS5 keyword search + local vector similarity, fused
  with reciprocal rank fusion.
- Token-budgeted context packing with overlap suppression, truncation and
  explicit omission reasons.
- Built-in, deterministic, dependency-free embedder (signed feature hashing).
- Exact token counts with `tiktoken` when available; deterministic fallback
  counter otherwise, always named in the output.
- CLI and MCP server share the same engine, so behaviour is identical.

---

## Install

Requires **Python 3.11+**.

```bash
pip install tokensaver-ai
```

From source:

```bash
git clone https://github.com/abidsheraniabro-design/tokensaver-ai.git
cd tokensaver-ai
pip install -e .
```

Optional extras:

```bash
pip install "tokensaver-ai[tokens]"       # exact tiktoken counts
pip install "tokensaver-ai[treesitter]"   # precise multi-language parsing
pip install "tokensaver-ai[numpy]"        # faster vector search
pip install "tokensaver-ai[all]"          # everything above
```

`requirements.txt` lists every optional dependency for standard Linux/macOS/
Windows machines. On unusual platforms (for example Android/Termux aarch64)
some wheels may not build; the tool still works with its fallbacks. Install the
core only:

```bash
pip install mcp
pip install --no-deps -e .
```

Verify what your machine is using:

```bash
tokensaver stats
```

The output reports the active parser backends, token counter and embedder.

---

## Quick start

```bash
cd /path/to/your/repo

# 1. Build the index (stored in .tokensaver/index.sqlite3)
tokensaver index

# 2. Search for a symbol or concept
tokensaver search "user authentication"

# 3. Compile a context package for a task
tokensaver context "add rate limiting to the login endpoint" --budget 3000

# 4. Inspect structure, dependencies and definitions
tokensaver structure src --depth 2
tokensaver deps src/api/auth.py --direction both --depth 2
tokensaver symbol verify_password

# 5. See measured savings
tokensaver savings
```

Add `--json` to any command for machine-readable output. Global options
(`--root`, `--config`, `--db`, `--json`) work before or after the subcommand.

Keep an index fresh while editing:

```bash
tokensaver watch --interval 2
```

`watch` re-hashes files each cycle and only reparses what changed.

### Example context output

```
# TokenSaver AI context
Task: add rate limiting to the login endpoint
Index: 214 files · 1,930 symbols · ~182,441 tokens.
Budget: 3000 tokens · selected 8 symbols from 3 files · search pool 46 matches.

### `src/api/auth.py:42-71` — AuthService.login (method)
```python
    def login(self, email: str, password: str) -> Session:
        ...
```

## Related signatures (not expanded)
- `src/api/auth.py:12` AuthService (class) — class AuthService

## Omitted (explicit)
- `src/api/auth.py` AuthService.verify_password — token_budget (~94 tokens)
- `src/models/session.py` Session — max_items (~48 tokens)

_Counter: tiktoken:cl100k_base. Baseline: 9,812 tokens of full files; context
measured on this text. Full-repo index: 182,441 tokens._
```

Every item has a real `path:line-line` reference. The `omitted` array in the
JSON response contains the complete list, even when the text shows only the
first few entries.

---

## MCP integration

Run the server over stdio (the default):

```bash
tokensaver-mcp --root /absolute/path/to/repo
```

Both MCP Python SDK generations are supported: v1 (`FastMCP`) and v2
(`MCPServer`). `pip install 'mcp>=1.2'` installs the current release.

Or:

```bash
python -m tokensaver.mcp_server --root /absolute/path/to/repo
```

### Claude Desktop

Edit `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "tokensaver": {
      "command": "tokensaver-mcp",
      "args": ["--root", "/absolute/path/to/repo"]
    }
  }
}
```

### Cursor

Create `.cursor/mcp.json` in your project:

```json
{
  "mcpServers": {
    "tokensaver": {
      "command": "tokensaver-mcp",
      "args": ["--root", "/absolute/path/to/repo"]
    }
  }
}
```

### VS Code

Create `.vscode/mcp.json`:

```json
{
  "servers": {
    "tokensaver": {
      "type": "stdio",
      "command": "tokensaver-mcp",
      "args": ["--root", "/absolute/path/to/repo"]
    }
  }
}
```

Ready-to-copy files live in [`examples/mcp/`](examples/mcp/). A recommended
agent prompt is in [`examples/agent-instructions.md`](examples/agent-instructions.md).

### HTTP transports

```bash
tokensaver serve --transport sse --host 127.0.0.1 --port 8000
tokensaver serve --transport streamable-http --host 127.0.0.1 --port 8000
```

The server has no authentication. Keep it bound to loopback.

---

## The eight tools

| Tool | Purpose | Key arguments |
| --- | --- | --- |
| `index_repository` | Build or refresh the full index | `root`, `force`, `workers` |
| `search_codebase` | Find symbols by meaning and keywords | `query`, `limit`, `mode` (`hybrid`/`keyword`/`semantic`), `path` |
| `get_relevant_context` | Compile a token-budgeted context package | `task`, `token_budget`, `files`, `max_items` |
| `get_file_structure` | Indexed directory tree, optionally with symbols | `path`, `depth`, `include_symbols` |
| `find_dependencies` | Imports and importers of a file | `path`, `direction` (`out`/`in`/`both`), `depth` |
| `get_symbol_definition` | Exact definition body plus known call sites | `name`, `path`, `limit` |
| `update_index` | Incremental re-index of changed files | `workers` |
| `get_token_savings` | Measured savings from recorded calls | `since` |

Every tool also accepts an optional `root` so one server can serve several
checkouts. The last explicitly used root becomes the active default.

### Response shape

- `search_codebase`: `{ query, mode, count, results[], metrics }`
- `get_relevant_context`: `{ task, context, items[], omitted[], files_referenced[], metrics }`
- `get_file_structure`: `{ path, file_count, tree, metrics }`
- `find_dependencies`: `{ path, found, error, direction, depth, dependencies[], unresolved[], metrics }`
- `get_symbol_definition`: `{ name, found, matches[], metrics }`
- `index_repository` / `update_index`: counts, parser usage, languages, errors, duration
- `get_token_savings`: totals, per-tool breakdown, counters, last event

`metrics` always contains `baseline_tokens`, `output_tokens`, `saved_tokens`,
`savings_pct`, `counter` and `counter_exact`.

---

## How token savings are measured

This is deliberately strict:

1. **Baseline** = the measured token count of the **full files** that contain
   the symbols actually returned. For structure requests it is the full indexed
   tree under the requested path. For dependency requests it is the source file
   plus every resolved dependency file.
2. **Output** = the measured token count of the exact text/JSON returned by the
   tool.
3. **Saved** = `baseline - output`. It is **signed**: a negative value means the
   response was larger than the full files, which can happen on tiny
   repositories or broad searches. The CLI labels this explicitly.
4. The counter used is recorded with every event (`tiktoken:cl100k_base` or
   `heuristic:regex-v1`). The heuristic counter is applied identically to both
   sides, so ratios remain meaningful, and it is never presented as exact.

No number is estimated, extrapolated or hard-coded.

---

## Configuration

Copy [`config.example.toml`](config.example.toml) to `tokensaver.toml` at the
repository root:

```toml
[tokensaver]
db_path = ".tokensaver/index.sqlite3"
max_file_bytes = 1500000
workers = 0
embed_dim = 512
token_budget = 4000
search_limit = 10
max_context_items = 12
include = []
exclude = ["*.min.js", "*.min.css", "*.map", "*.generated.*", "*.lock"]
ignore_dirs = []
counter = "auto"
embedder = "hashing"
include_related_signatures = true
```

Environment overrides: `TOKENSAVER_ROOT`, `TOKENSAVER_DB_PATH`,
`TOKENSAVER_WORKERS`, `TOKENSAVER_EMBED_DIM`, `TOKENSAVER_TOKEN_BUDGET`,
`TOKENSAVER_SEARCH_LIMIT`, `TOKENSAVER_MAX_FILE_BYTES`,
`TOKENSAVER_COUNTER`, `TOKENSAVER_EMBEDDER`.

`index` and `update` accept `--force` and `--workers`. `context` accepts
`--budget`, `--files` and `--max-items`.

---

## Supported languages

| Parser | Languages | Notes |
| --- | --- | --- |
| Python AST | Python (`.py`, `.pyi`) | Accurate symbols, signatures, docstrings, imports, call references |
| tree-sitter | JS/TS/TSX, Go, Rust, Java, Kotlin, Ruby, PHP, C#, Swift, C/C++, Scala, Bash, Lua, Elixir | Used automatically when `tree-sitter-language-pack` is installed |
| Regex fallback | All of the above plus generic languages | Tested heuristics; records the backend used |
| Document | Markdown, reStructuredText, text, JSON, YAML, TOML, config, SQL, GraphQL, Proto | One searchable `document` symbol per file |

Unsupported or malformed files never abort an index. They are stored with an
`error` note and, where possible, a full-file `module` symbol so they remain
searchable.

---

## Privacy and safety

- The index is a local SQLite file under `.tokensaver/` (git-ignored).
- No network access is performed by the indexer, parser, embedder, search or
  MCP server. The optional `tiktoken` package may download its encoding the
  first time it is used; use `counter = "heuristic"` if that is not acceptable.
- Symlinks are not followed. Binary and generated files are skipped.
- File reads are capped by `max_file_bytes`; truncation is reported.
- MCP HTTP transports have no auth — bind to loopback.

---

## Development

```bash
pip install -e ".[dev]"
pytest
pytest --cov=tokensaver --cov-report=term-missing
```

The suite covers tokens, language detection, scanning, every parser backend,
storage, embeddings, search fusion, the dependency graph, context packing,
incremental indexing, the tools, the CLI, the MCP wrapper, and a benchmark-style
end-to-end test on a synthetic repository.

GitHub Actions runs the suite on Python 3.11, 3.12 and 3.13, both with only the
core dependency (fallbacks exercised) and with all optional extras (tree-sitter,
tiktoken, NumPy exercised).

### Project layout

```
src/tokensaver/
  cli.py            command-line interface
  mcp_server.py     FastMCP wrappers (SDK imported lazily)
  tools.py          the eight tools as plain, testable methods
  engine.py         facade shared by CLI and MCP
  indexer.py        scan -> hash -> parse -> store -> graph
  scanner.py        repository walking, ignore rules, safe reads
  parsers/          python_ast, treesitter, regex_parser, documents
  db.py             SQLite schema, FTS5, vectors, token events
  search/           keyword, semantic, hybrid (RRF)
  graph.py          import resolution and dependency queries
  context.py        budgeted context compiler
  embedder.py       local hashing embedder
  tokens.py         tiktoken + deterministic fallback counter
  config.py         TOML/environment configuration
  watch.py          polling re-indexer
tests/              unit, integration, CLI, MCP and benchmark tests
examples/           MCP client configs and agent instructions
docs/               architecture notes
```

See [`docs/architecture.md`](docs/architecture.md) for the data model and
algorithm details.

---

## Limitations

- The built-in embedder is a deterministic hashing model, not a neural network.
  It ranks well on identifiers, docstrings and code sub-tokens, but it is not a
  substitute for a hosted embedding model. Hybrid search with FTS5 compensates.
- The regex parser is a fallback. Install the `treesitter` extra for precise
  multi-language parsing.
- Without `tiktoken`, token counts are heuristic (always labelled).
- Dependency resolution is best-effort. Unresolvable imports are returned
  explicitly rather than guessed.
- Context is budgeted by design. For tasks that genuinely require whole-file or
  whole-repository reasoning, read the omitted items too — they are listed for
  exactly that reason.

---

## License

MIT. See [LICENSE](LICENSE).
