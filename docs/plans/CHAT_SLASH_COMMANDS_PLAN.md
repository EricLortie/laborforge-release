# Chat Slash Commands — Architecture & Phased Plan

Status: PLANNING (this commit is the plan; subsequent commits work through it)
Owner: opened by Eric (2026-06-02), authored with Claude
Branch: claude/vigilant-bartik-a09d7f (off main)

## Why this exists

GameChat (the canonical chat surface in this repo, [GameChatContainer.tsx](frontend/src/components/game-chat/GameChatContainer.tsx)) already supports `@`-mentions for **agents**. There is no equivalent for the *much* larger set of concepts the user might want to invoke or attach: skills, workflows, MCP tools, memory operations, agent configuration, chat-session modes. Today the only ways to nudge the agent are (a) free-text in natural language, hoping the LLM picks the right tool, or (b) `@another-agent` which is a topology change, not an instruction.

This plan adds `/` as the **explicit, structured, autocompleted way to tell the agent what the user wants done** — backed by everything in the catalog (skills, workflows, tools, memory) and the built-in chat-control commands every modern chat client has.

## Constraints carried into the design

- **Don't greenfield what already works.** `@`-mentions already debounce-search the right API, render a Paper popover, support keyboard nav, and serialize cleanly. The slash-command UX mirrors that architecture (parallel hook, parallel popover, parallel chip).
- **Multi-tenant by default.** The catalog returned to the dropdown is filtered by `X-Ecosystem-ID` + the active agent's policy. No cross-ecosystem leakage. See `CLAUDE.md` → Multi-Tenancy.
- **Agent-instructable, not text-mangled.** Commands are sent as a **structured array** in `message_metadata.commands` — NOT embedded as `/skill-slug` text the LLM has to re-parse. The chip in the UI is the user's view of what's already a typed record on the wire.
- **No new operator env knobs.** Per the memory rule (`feedback_no_operator_env_knobs`), no `SLASH_COMMANDS_ENABLED=1`. Cascading config + agent capability is the gate, not env vars.
- **Reuse, don't duplicate.** Skills, workflows, tools, and memory all have working list/execute endpoints. The slash-command system *consumes* those — it does not re-implement them.
- **No new migrations from a worktree.** Per `feedback_alembic_in_worktrees`, anything that would touch alembic is deferred or flagged as a hard merge blocker. The current design avoids new schema entirely; everything threads through existing `message_metadata` JSON and the cascading config.

## Industry-standard reference (so "innovative flavor" doesn't drift into reinvention)

| System | Trigger | What it returns | Notable pattern |
|---|---|---|---|
| **Discord** | `/` | App-installed commands, per-server | Structured payload, not text. Each command is a named, schemaed app interaction. |
| **Slack** | `/` | Installed app commands (`/giphy`, `/remind`, `/topic`) | Each command is owned by an app and serialized as a typed event. |
| **Cursor** | `/` for actions, `@` for context | Code actions for `/`; files/docs/web/symbols for `@` | Both render as **chips** in the input, both go to the model as structured context. |
| **Claude Code / Claude.ai** | `/` | Skills + slash commands | Same model: skills are autoloaded based on session context; selecting one becomes a structured invocation. |
| **ChatGPT** | `/picture`, `/search`, plugins | Tool calls / function calls | Less rich palette; relies more on the model to route. |
| **Notion AI** | `/` | Block menu + AI actions under `/ai` | Composable with text — you can have one block be `/ai` and the rest free text. |
| **Linear** | `/` | Templates, status changes, links | Per-workspace catalog, fuzzy-match by name and description. |

**The pattern is consistent**: structured catalog, fuzzy search, **chip** in the input, **typed payload** on the wire. The variation is what concepts each platform exposes.

**LaborForge's "innovative flavor"** (what differentiates without diverging):
1. **Per-ecosystem, per-agent cascade.** The catalog respects ecosystem skills/workflows AND the agent's own enabled tools. Two agents in the same ecosystem can have different slash menus.
2. **Composable with `@`-mentions.** A single message can carry multiple commands and multiple agent mentions; the backend processes them as one envelope.
3. **Mixed-channel intent.** Some commands (`/recall`, `/save`) operate on the **memory system** as first-class; some (`/skill`, `/workflow`) invoke executable artifacts that *stream their own results* back into the chat as system messages; some (`/help`, `/clear`, `/config model=…`) are **chat-control** and never round-trip to an LLM.
4. **Catalog as a first-class endpoint.** The same endpoint that powers the dropdown can power a `/help`-style overview and a discoverability surface elsewhere (status bar, onboarding, command palette).

---

## Current state (verified against the code)

**Frontend:**
- [`GameChatContainer.tsx`](frontend/src/components/game-chat/GameChatContainer.tsx) renders the chat.
- [`GameChatInput.tsx`](frontend/src/components/game-chat/GameChatInput.tsx) is the input control; line 41 imports `MentionAutocomplete`.
- [`useMentionAutocomplete.ts`](frontend/src/hooks/useMentionAutocomplete.ts) detects `@`, debounce-searches `/api/a2a`, manages popover state.
- [`MentionAutocomplete.tsx`](frontend/src/components/chat/MentionAutocomplete.tsx) is the popover Paper.
- [`useGameChat.ts`](frontend/src/components/game-chat/useGameChat.ts) serializes the message as `MessageCreateRequest{role, content, content_type, metadata}` — mention is in `content` as `@<id>`.

**Backend:**
- [`modules/api/conversations.py`](modules/api/conversations.py) `add_message()` (≈ line 1630). Sections: auth → agent lifecycle → @-mention parse (lines ~1702–1745) → graph execution → mention notifications.
- [`modules/services/mention_parser.py`](modules/services/mention_parser.py) regex-extracts `@<slug-or-id>` and resolves to agent.
- [`modules/services/conversation_upgrade.py`](modules/services/conversation_upgrade.py) upgrades `user-agent` → `mixed-group` when other agents are mentioned.

**Existing concepts that should be surfaced as slash commands (with their endpoints):**

| Concept | List endpoint | Execute / use endpoint | Per-ecosystem scoping |
|---|---|---|---|
| Skills | `GET /api/skills/catalog` (cascading ecosystem → system → public) | `POST /api/skills/{id}/execute` | Yes, via `visibility` + `ecosystem_id` |
| Workflows | `GET /api/workflows/` | `POST /api/workflows/{slug}/execute` (SSE) | Yes, cascading from admin ecosystem (id 1) |
| MCP tools | `GET /api/tools/registry?ecosystem_id=…` | Invoked by the agent via tool-call; user surfaces it as a *hint* | Yes, via `X-Ecosystem-ID` |
| Memory | `GET /api/memory` (list); store via `LaborForgeMemoryStore` | Recall via memory tool; save via memory tool | Tenant-isolated (RLS) |
| Agent personas | `GET /api/agents` | Switching active agent (alternative to `@`) | Per-ecosystem membership |

**Slash commands**: **none today.** Greenfield in the chat input.

---

## Target architecture

### 1. Wire shape

```jsonc
// frontend → POST /api/conversations/{slug}/messages
{
  "role": "user",
  "content": "make a short writeup of the polling results then save the key takeaways",
  "content_type": "text",
  "metadata": {
    "commands": [
      {
        "kind": "skill",                 // "skill" | "workflow" | "tool" | "memory" | "control"
        "ref": "summarize-document",     // slug for catalog items, name for built-ins
        "id": 87,                        // optional numeric id when applicable
        "params": { "style": "brief" },  // optional, validated against the catalog entry's schema
        "label": "Summarize document",   // for round-trip display + audit
        "source": "catalog:skill:ecosystem"  // provenance: where the entry came from
      },
      {
        "kind": "memory",
        "ref": "save",
        "params": { "scope": "ecosystem" },
        "label": "Save to memory"
      }
    ],
    "telemetry": { "modality": "text", "surface": "game_chat_container", ... }
  }
}
```

The `content` field carries the **user's natural-language intent** only. Commands sit in `metadata.commands` as a typed array. The chip in the UI is the rendering of that array — there is no `/skill-slug` text in the message body. (Inspired by Cursor's `@file` chips and Discord's interaction payloads.)

### 2. Catalog endpoint

`GET /api/conversations/{slug}/commands?q=<query>&limit=20`

Returns a merged, ranked list scoped to the conversation's ecosystem + active agent:

```jsonc
{
  "items": [
    { "kind": "skill",    "ref": "summarize-document", "id": 87, "name": "Summarize document", "description": "…", "icon": "summarize", "tags": ["content"], "category": "content", "params_schema": { … }, "source": "catalog:skill:ecosystem" },
    { "kind": "workflow", "ref": "research-topic",     "id": 12, "name": "Research a topic",   "description": "…", "icon": "search",    "tags": ["research"],                  "params_schema": { … }, "source": "catalog:workflow:ecosystem" },
    { "kind": "tool",     "ref": "web.fetch",                   "name": "Fetch URL",           "description": "…", "icon": "language",                                          "params_schema": { … }, "source": "mcp:web" },
    { "kind": "control",  "ref": "help",                        "name": "Help",                "description": "List available commands", "icon": "help",                       "params_schema": null,  "source": "builtin" },
    { "kind": "memory",   "ref": "recall",                      "name": "Recall memory",       "description": "Search agent memory for a phrase", "icon": "psychology",       "params_schema": { "query": "string" }, "source": "builtin" }
  ],
  "next_cursor": null
}
```

Backed by a new `CommandCatalogService` that:
1. Calls `SkillService.list_for_ecosystem(ecosystem_id, include_system=True, include_public=True)`.
2. Calls `WorkflowService.list_for_ecosystem(ecosystem_id)`.
3. Calls `ToolDiscoveryService.get_all_mcp_tools(ecosystem_id)`, then intersects with the active agent's permitted tools.
4. Adds built-in `control` and `memory` commands (static registry in code, not DB).
5. Fuzzy-matches `q` across `name`, `description`, `tags`, `ref`.
6. Ranks: exact-prefix > word-prefix > substring; built-ins floated when `q` is empty so a brand-new user sees `/help` first.

Cache: TanStack Query on the frontend, in-memory `lru_cache` keyed by `(ecosystem_id, agent_id, q)` with a short TTL on the backend.

### 3. Frontend integration

Mirrors the @-mention architecture exactly:

- New hook: `frontend/src/hooks/useSlashCommandAutocomplete.ts`. Detects `/` at cursor when (a) cursor is at start of input or (b) preceded by whitespace — same defensive check as `useMentionAutocomplete` but for `/`.
- New component: `frontend/src/components/chat/SlashCommandAutocomplete.tsx`. Paper popover with grouped sections (Skills, Workflows, Tools, Memory, Controls), keyboard nav, fuzzy highlight.
- New chip: `frontend/src/components/chat/SlashCommandChip.tsx`. Renders **above** the textarea (alongside attachments in `GameAttachmentBar`), shows label + kind icon + a small ✕ to remove. Mirrors the attachment chip pattern so users don't have to learn a new metaphor.
- New API client: `frontend/src/api/chatCommands.ts`. Single function `searchChatCommands(slug, q)`.
- `GameChatInput.tsx`: lifts both `mentions` and `commands` arrays into state; passes them to `onSend` so `useGameChat.ts` can put them in `metadata`. Selecting a command from the popover **removes the `/` and any partial query from the textarea** and pushes a chip — exactly the discoverability of Cursor's `@`-chips.

### 4. Backend interpretation

In `modules/api/conversations.py::add_message`, after the existing mention block (~ line 1745):

```python
# Parse commands from envelope (not text).
commands = (message.metadata or {}).get("commands", [])
if commands:
    catalog = CommandCatalogService(db).for_ecosystem(ecosystem_id, agent_id=agent.id)
    resolved = CommandIntentService.resolve(commands, catalog)  # validates against catalog
    # Built-in 'control' commands may short-circuit (e.g. /clear, /help).
    short_circuit = CommandIntentService.handle_controls(resolved, conversation, db)
    if short_circuit is not None:
        return short_circuit  # synthetic system response, no LLM round-trip
    # Otherwise, attach to graph context for the LLM turn.
    graph_context["user_commands"] = resolved
```

The graph executor then prepends a **system message** describing the user's selected commands:

> *The user explicitly invoked these commands alongside their message: `Summarize document (skill)`, `Save to memory (memory.save)`. Treat them as direct user intent and prefer them over re-deriving intent from natural language.*

This is the same pattern as Anthropic's tool-use guidance: give the model structured, high-confidence intent and let it decide how to compose it with the free text.

For `skill` / `workflow` commands, the executor can either:
- **Inline-pass to the agent**, letting the agent call the corresponding tool itself (preserves agent agency).
- **Pre-execute** and inject the result as a system message before the agent turn (faster, but less agentic).

The default per-kind:
- Skills → pre-execute (skills are deterministic templates, designed to be invoked).
- Workflows → pre-execute, stream result as a system message.
- Tools → inline-pass as a hint (the agent still owns the tool call).
- Memory → built-in handler runs directly against `LaborForgeMemoryStore` (no LLM).
- Control → built-in handler runs directly, short-circuits the turn.

### 5. Built-in command set (Phase 4 scope)

| Command | Kind | Behavior |
|---|---|---|
| `/help` | control | Renders catalog as a system message; no LLM. |
| `/clear` | control | Soft-clears the current conversation context window; no DB delete. |
| `/recall <query>` | memory | Searches `agent_memories` via `LaborForgeMemoryStore`, injects top-K as a system message. |
| `/save <content>` | memory | Stores the current message content (or selected substring) via `LaborForgeMemoryStore`. |
| `/forget <id\|query>` | memory | Marks memory entries inactive (no hard delete; respects existing classifier). |
| `/config model=… temperature=…` | control | Per-session override (in-memory, scoped to this conversation). Does not write to agent row. |
| `/agent <slug>` | control | Alternative to `@<slug>` — switches active agent for the turn. |
| `/skill <slug>` | skill | Picks a skill from the catalog and pre-executes. |
| `/workflow <slug>` | workflow | Picks a workflow and pre-executes (SSE streams into chat). |
| `/tool <name>` | tool | Hints the agent to use this tool (the agent still chooses to call it). |

`/config model=…` is **never persisted** — this matches the existing "don't update database agent models without user approval" rule in `CLAUDE.md`. Per-session overrides are ephemeral.

### 6. What we explicitly are NOT doing in this branch

- No new alembic migration. (Worktree rule + the design fits in existing `message_metadata` JSON.)
- No DB-backed command-customization. The built-in command set is a static Python registry. Tenant-specific commands come for free via the existing skills/workflows catalog.
- No changes to `MentionParser` or the conversation-upgrade flow. Commands are orthogonal to mentions.
- No UI rework of `GameChatContainer`. Only `GameChatInput` and a couple of new files under `components/chat/`.
- No removal or deprecation of existing UI surfaces (MCPToolSelectorModal, NodePalette, etc.). They serve different jobs.

---

## Phased commit plan

Each phase is **one or two commits** (per `CLAUDE.md` → Commit Granularity: one logical change per commit). Branch merges with rebase-and-merge so each phase lands as a separately revertable commit on main.

### Phase 0 — Plan (this commit)
- `docs/plans/CHAT_SLASH_COMMANDS_PLAN.md` (this file).

### Phase 1 — Backend foundation
Commit 1.a: `feat(chat): CommandCatalogService + GET /conversations/{slug}/commands`
- `modules/services/command_catalog.py` — merges skills + workflows + tools + built-ins, fuzzy search.
- `modules/schemas/chat_commands.py` — `MessageCommandRef`, `CommandCatalogItem`, `CommandCatalogResponse`.
- `modules/api/conversations.py` — new route handler.
- Unit tests: `tests/unit/test_command_catalog.py` (filtering, scoping, ranking).

### Phase 2 — Frontend hook + UI
Commit 2.a: `feat(frontend): slash command autocomplete hook + popover`
- `frontend/src/hooks/useSlashCommandAutocomplete.ts`
- `frontend/src/components/chat/SlashCommandAutocomplete.tsx`
- `frontend/src/components/chat/SlashCommandChip.tsx`
- `frontend/src/api/chatCommands.ts`
- Wire into `GameChatInput.tsx` (alongside the existing `MentionAutocomplete` import).

### Phase 3 — Envelope serialization end-to-end
Commit 3.a: `feat(chat): serialize selected slash commands into message_metadata.commands`
- `useGameChat.ts` accepts the commands array from `GameChatInput` and writes it into `metadata.commands`.
- `conversations.add_message` reads `metadata.commands` and threads it into the graph executor context as `user_commands`.
- New service `modules/services/command_intent.py` validates the array against the catalog (defense in depth — never trust the client).
- Integration test: send a message with a fake skill ref → catalog rejects → 400.

### Phase 4 — Built-in handlers
Commit 4.a: `feat(chat): built-in slash commands (/help /clear /recall /save /config /agent)`
- `modules/services/command_intent.py` gets `handle_controls()` and `handle_memory()`.
- System-message synthesizer for `/help` and `/recall` results.
- Per-session override registry for `/config` (in-memory, conversation-scoped).
- Tests for short-circuit behavior (no LLM call for `/help`, `/clear`, `/forget`).

### Phase 5 — Hand off
After Phase 4 lands, this branch is mergeable. Per the local worktree-testing memory, the full-stack rebuild + UI smoke happens **on main, not in this worktree**:

1. Open the PR from this branch.
2. Merge (rebase-and-merge — multi-commit branch, per the granularity rule).
3. On main:
   ```bash
   docker compose -f docker/docker-compose.dev.yml build api frontend && \
   docker compose -f docker/docker-compose.dev.yml up -d api worker worker-low celery-beat frontend
   ```
4. Re-bootstrap the external agent if a reset happened (per `feedback_post_reset_external_agent_bootstrap`).
5. Manual UI test: open GameChat in an ecosystem with at least one skill, type `/`, verify the popover; select a built-in `/help`, verify the system response; select a skill, verify it executes; type `/` then `@agent` and free text in the same message, verify all three land in the envelope.
6. Smoke gate: `lf tools call smoke` to confirm no regression in tool-integration.

---

## Open questions to revisit during implementation

- **Should `/skill` always pre-execute, or should the agent decide?** Default in this plan: pre-execute. If the agent's capability profile says "prefer agentic invocation", that flips. Will revisit when Phase 4 lands and we see real usage.
- **Argument forms for skills with params.** Phase 2 ships text-only command insertion. Skills with required `params` get a popover form in a follow-up. Don't block on this in Phase 2.
- **Most-recently-used at top.** Per-user MRU list (localStorage on FE, optional `user_metadata` later). Defer to a follow-up.
- **Voice mode.** Voice-input commands ("Claude, summarize this") map to the same envelope by passing transcribed text through the same parser. Out of scope here; will add in the voice rollout.
- **Cross-ecosystem commands (e.g., `/install-skill <slug-from-public>`)** — explicit deferred until we have a story for cross-tenant skill auditing. Today's `/skill` is **strictly catalog-scoped**.
