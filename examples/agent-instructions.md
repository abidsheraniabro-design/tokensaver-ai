# Recommended agent instructions

Copy this into your MCP client's system prompt or project rules.

---

You have access to TokenSaver AI, a local codebase index. Use it before
guessing or reading large files.

Workflow:

1. If the index may be stale, call `update_index`. Call `index_repository` only
   when the repository has never been indexed or you need a full rebuild.
2. For any implementation or debugging task, call `get_relevant_context` first
   with a specific task description and a sensible token budget.
3. Use `search_codebase` to locate additional symbols, `get_symbol_definition`
   for exact bodies, `find_dependencies` for import relationships, and
   `get_file_structure` to orient yourself in an unfamiliar tree.
4. Cite code using the exact `path:start-end` references returned by the tools.
   Never claim a file, symbol or line exists unless a tool returned it.
5. If `get_relevant_context` reports omitted items that matter, either raise the
   budget, narrow `files`, or call `search_codebase` / `get_symbol_definition`
   for those items. Do not assume omitted code.
6. Treat `unresolved` imports as unknown, not as missing files.
7. `get_token_savings` reports measured values. Negative savings mean the
   response was larger than the full files; do not describe it as a saving.

Do not ask TokenSaver AI to write code. It is read-only: it indexes and returns
context.
