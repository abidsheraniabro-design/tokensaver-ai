# Architecture

TokenSaver AI is split into a thin interface layer (CLI + MCP), a shared engine
facade, and independent components for scanning, parsing, storage, search,
graph analysis and context compilation. Nothing in the core imports the MCP SDK,
NumPy, tiktoken or tree-sitter at module load time; each is optional and loaded
lazily.

## Pipeline

```
repository
   │
   ▼
scanner.py        walk + ignore rules + size/binary checks + content hash
   │
   ▼
parsers/          dispatch: Python AST → documents → tree-sitter → regex
   │
   ▼
indexer.py        parse changed files (process pool, sequential fallback)
   │
   ▼
db.py             SQLite: files, symbols, imports, refs, edges, vectors, FTS5
   │
   ├── graph.py      resolve imports → file_edges (resolved or explicit)
   ├── embedder.py   local hashing vectors per symbol
   └── token_events  measured baseline/output per tool call
   │
   ▼
search/           keyword (FTS5) + semantic (cosine) → hybrid (RRF)
   │
   ▼
context.py        budgeted packing + overlap suppression + explicit omissions
   │
   ▼
tools.py          the eight tools (plain methods, JSON-serialisable results)
   │
   ├── cli.py
   └── mcp_server.py  (FastMCP wrappers, stdio/SSE/streamable HTTP)
```

## Storage schema

One SQLite database per repository root, normally
`.tokensaver/index.sqlite3`.

| Table | Contents |
| --- | --- |
| `meta` | schema version, root, embed dimension, counter name, generation |
| `files` | path, language, parser backend, size, mtime, content hash, token count, symbol count, error |
| `symbols` | kind, name, qualified name, parent, line range, signature, docstring, body, token count |
| `imports` | raw statement, module, imported name, alias, line |
| `symbol_refs` | call names referenced by each symbol, with file and line |
| `file_edges` | resolved and unresolved import edges |
| `embeddings` | float32 vector blob per symbol |
| `token_events` | tool, query, baseline tokens, output tokens, signed saved tokens, counter, metadata |
| `fts_symbols` | FTS5 index over name, qualified name, signature, docstring, body, path |

`generation` is bumped whenever files are added, changed or removed. The
semantic searcher caches its vector matrix per generation and invalidates it
when the generation changes.

Writes replace a file atomically: old FTS rows and the old `files` row are
deleted (foreign keys cascade to symbols, imports, refs, vectors and edges),
then the new parse is inserted. All writes use a re-entrant lock and a single
connection configured with WAL and `synchronous=NORMAL`.

## Parsing

`parsers.parse_file` dispatches in this order:

1. **Python** → standard-library `ast`. Produces module, class, function and
   method symbols with signatures (via `ast.unparse`), docstrings, line ranges,
   imports and call references. On a syntax error the errors are kept and the
   regex backend is tried.
2. **Document/config formats** → one `document` symbol carrying the real file
   content, capped at 200,000 characters. Hitting the cap is recorded as an
   error, never hidden.
3. **tree-sitter** when `tree-sitter-language-pack` (or the older
   `tree-sitter-languages`) is importable. Grammar failures fall back to regex.
4. **Regex backend** for everything else. It detects brace-delimited and
   indentation/keyword-delimited blocks per language, extracts declarations,
   imports and leading comments, and never fabricates a symbol. If it finds
   nothing, a full-file `module` symbol keeps the file searchable.

Every parse records the backend in `files.parser`, so callers always know how
precise a file's symbols are.

## Search

- **Keyword**: tokenises the query, expands camelCase/snake_case identifiers,
  and issues an FTS5 prefix-match query ranked by `bm25`. If FTS5 is
  unavailable or returns nothing, it falls back to parameterised `LIKE`.
- **Semantic**: maps text to a 512-dimensional (configurable) vector using
  signed feature hashing over identifiers, sub-tokens and character trigrams.
  Hashing uses `blake2b`, so vectors are deterministic across processes. Vectors
  are L2-normalised and ranked by cosine similarity. NumPy is used for a matrix
  multiply when installed; otherwise a pure-Python loop is used.
- **Hybrid**: reciprocal rank fusion (`k = 60`) of the keyword and semantic
  rankings. This is the default.

The semantic cache is rebuilt only when the index generation changes.

## Dependency graph

Each import is converted to one or more candidate module strings (for example a
Python `from pkg.mod import name` yields `pkg.mod` and `pkg.mod.name`). Language
resolvers map those to repository files:

- Python: absolute, relative (`.`/`..`) and a unique suffix fallback for
  `src/` layouts.
- JavaScript/TypeScript: relative specifiers with extension and `index.*`
  probing.
- Go: package-path suffix matched against directories.
- Rust: `crate::`, `self::` and `super::` paths to `.rs` / `mod.rs`.
- JVM: dotted names to `.java` files.
- C/C++: relative and repository-relative includes.
- Generic: exact or suffix path match.

An import that cannot be resolved is stored as an edge with
`resolved = 0` and returned in `unresolved`. Resolution is never guessed from
fuzzy names.

## Context compiler

`ContextCompiler.build(task, token_budget, files, max_items)`:

1. **Gather** up to `max(max_items * 4, 30)` hybrid search hits, optionally
   restricted by file/directory prefixes. With prefixes and no task text it
   enumerates symbols under those prefixes instead.
2. **Pack** candidates in score order:
   - enforce `max_items`;
   - skip structural module placeholders that carry no body;
   - suppress a candidate whose line range intersects an already-included
     symbol in the same file (prevents a class body and its methods from being
     duplicated);
   - include the full symbol if it fits;
   - otherwise truncate the body on a line boundary to the remaining budget;
   - otherwise record an explicit omission with the reason `token_budget`.
3. **Related signatures**: one-line signatures of other symbols in the same
   files and in directly imported files, if budget remains. These are not
   expanded.
4. **Final fit**: while the measured text exceeds the budget, remove items,
   then related signatures, then shown omission lines. The structured
   `omitted` array always retains the complete list.
5. **Measure** the final text and the full files of the included symbols, record
   a `token_events` row, and return `ContextResult`.

The returned `context` text is a ready-to-use Markdown document with
`### path:start-end — qualified_name (kind)` headers and fenced code blocks.

## Token accounting

`TokenCounter` uses `tiktoken` (`cl100k_base`) when available and reports
`tiktoken:cl100k_base` with `exact = true`. Otherwise it uses a deterministic
regex tokenizer and reports `heuristic:regex-v1` with `exact = false`.

Savings are always:

```
baseline = measured tokens of the full files replaced by the response
output   = measured tokens of the exact response payload/text
saved    = baseline - output          # signed, can be negative
```

Per-tool events are stored in `token_events`; `get_token_savings` aggregates
them, including negative events, per-tool breakdown and the counters used. No
value is estimated.

## Concurrency and failure handling

- Indexing hashes files first, then parses only changed files.
- Parsing runs in a `ProcessPoolExecutor` when more than one worker is selected;
  if the platform cannot start processes, the error is recorded and the same
  payloads are parsed sequentially.
- Every parser and the indexer catch exceptions per file and store an error
  note. One bad file never aborts a run.
- File reads reject binary content, oversized files and unreadable paths with a
  human-readable reason.
- The MCP layer is a set of thin wrappers over `TokenSaverTools`; the SDK is
  imported only inside `build_server`, so the rest of the package works without
  it.

## Security

- No network calls in the indexer, parsers, embedder, search, graph, context
  compiler, CLI or MCP server.
- The optional `tiktoken` package may download its encoding on first use; set
  `counter = "heuristic"` to avoid that.
- Symlinks are not followed; `.git`, dependency directories, build output and
  binary/generated files are skipped.
- HTTP MCP transports have no authentication; bind them to loopback.
