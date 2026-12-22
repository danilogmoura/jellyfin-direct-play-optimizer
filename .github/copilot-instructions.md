# Project Guidelines

## Memory graph (MCP server `memorygraph`)

This workspace has a persistent memory graph — tools appear as `mcp_claude-memory_*`.
It is the project's long-term memory. Consult it before re-deriving context, and keep it fed
**without waiting to be asked**.

### Store one when the session produces

- a decision with a trade-off (why X over Y) → `solution` / `technology`
- a bug or failure + its root cause + the fix applied → `error` / `fix`
- a non-obvious command that worked, with the exact flags → `command`
- a non-trivial discovery about a tool, API or file format → `code_pattern`
- a constraint that outlives the session → `project`

### Never store

Secrets, tokens or credential-shaped data. What the repo already documents — reference the
file instead. Transient state. Anything obtainable with one command.

### How

1. **Search first** — `search_memories` (by tag) or `recall_memories`. If it exists,
   `update_memory` it instead of creating a near-duplicate.
2. **Write** with `store_memory`, passing `context: {"tenant_id": "jellyfin-direct-play-optimizer"}`.
3. **Always link** — add `create_relationship` (`SOLVES`, `CAUSES`, `ADDRESSES`, `REQUIRES`,
   `RELATED_TO`) with a `context` string that names the concrete components. That text is what
   `search_relationships_by_context` matches on later; components are extracted from it
   automatically.
4. Titles: short and specific, written in the language of the conversation.

### Conventions

- `tags`: lowercase; always include acronyms and tool names (`mcp`, `sqlite`, `nvenc`, `ffmpeg`)
  — exact-tag search is the only reliable way to find acronyms later.
- `importance`: `0.9` architectural decision · `0.7` useful fix · `0.5` minor note.
- Write `<` and `>` literally in content, never HTML entities such as `&lt;`.
