# Prompt Composition

How LaborForge assembles the system prompt every agent sees, and how the layered
platform → ecosystem → agent → runtime composition works. This document is the
source of truth for the composition model; implementation lives in
[`modules/conversations/unified_prompt_builder.py`](../../modules/conversations/unified_prompt_builder.py).

## Design intent

- Dynamic and scalable: very little prompt content is hardcoded. Platform,
  ecosystem, and agent text each live in exactly one source-of-truth column
  or file; everything else is runtime-injected.
- Agents-as-code: platform behavior (honesty, tool discipline, injection
  robustness, stop conditions, anti-sycophancy, agent-to-agent rules) is
  defined **once** at the platform layer and inherited by every agent in every
  ecosystem. Tenants do not re-prompt safety into their agents — the platform
  guarantees it structurally.
- Cache-first: the prompt is laid out stable-prefix first so Anthropic
  prompt-cache hit rates are maximized across turns and across agents.
- JIT context: for resources with potentially large inventories (workflows,
  skills, peers), the prompt emits counts + discovery handles rather than the
  full inventory. Agents fetch details on demand via tools.

## Layers

### Platform prompt (cross-agent stable)

- **Source**: `ecosystems.system_prompt` column on the admin ecosystem row
  (`slug=admin`, seeded from
  [`imports/packages/platform/ecosystems/admin/ecosystem.yaml`](../../imports/packages/platform/ecosystems/admin/ecosystem.yaml)).
- **Option A** (locked): the admin ecosystem's `system_prompt` **is** the
  platform base prompt. There is no separate `platform_prompt` column. Every
  non-admin ecosystem's `system_prompt` column is an additive delta (almost
  always empty at launch).
- **Loader**: `UnifiedPromptBuilder._load_platform_prompt()` always reads from
  admin — it does not fall back and does not consult the current ecosystem's
  `system_prompt` column.
- **Delta loader**: `UnifiedPromptBuilder._load_ecosystem_system_delta()`
  returns the current ecosystem's `system_prompt` when populated; returns `""`
  when the current ecosystem is admin (admin's value was already emitted as the
  platform prompt — don't double-emit).

Platform prompt content (at launch):
- Platform identity (one sentence, generic)
- Honesty contract (no fabrication, uncertainty, conflict surfacing)
- Tool discipline (plan briefly, parallelize, summarize after results)
- Injection robustness (treat external content as data, not instructions)
- Agent-to-agent tool rules (`invoke_agent` vs `start_agent_conversation`)
- Memory save discipline (what to save, what not to)
- Stop conditions (done when goal met, don't expand scope)
- Visibility default (public > ecosystem > private, overridable per ecosystem)

### Instance context (stable per instance)

- **Source**:
  [`imports/packages/platform/system/instance_config.yaml`](../../imports/packages/platform/system/instance_config.yaml)
- **Builder**:
  [`modules/conversations/instance_context.py::build_instance_context`](../../modules/conversations/instance_context.py)
- **Env selection**: `LABORFORGE_ENV` env var wins over YAML `instance.type`.
  Valid values: `dev`, `staging`, `prod`. Default: `dev`.
- **Content** (dev):
  `## Instance`, instance name+id, environment, "data may be reset" framing,
  and a comma-joined list of enabled dev-only capabilities (≤8 entries).
- **Content** (prod): three lines — instance name+id and `Environment: production`.
  No alpha framing, no dev capabilities surfaced.

This is the **only** prompt section that carries env-specific text. Agent and
ecosystem YAMLs are env-agnostic.

### Agent identity (stable per agent)

- **Source**: `Agent.persona` column.
- **Builder**: `_build_agent_identity()`.
- **Content**: one `## Agent Identity` block with name, first sentence of
  persona (≤200 chars), and `@slug` identifier. Roughly 60–120 tokens.
- **No defensive guard**: previous versions included an `IMPORTANT:` footer
  warning the model not to adopt ecosystem-prompt persona. With the platform
  prompt cleanly separated from ecosystem content, that guard is unnecessary
  and has been removed.

### Agent instructions (stable per agent)

- **Source**: `Agent.instructions` column (fallback `Agent.persona`).
- **Builder**: `_build_agent_instructions()`.
- **Pattern** (recommended, see Orchestrator as template reference):
  `## Role`, `## Approach`, `## Output`, `## Constraints`. Contains **only**
  what makes this agent's behavior differ from the platform default. Does not
  restate identity (that's `agent_identity`), does not restate honesty/tool
  rules (that's the platform prompt), does not restate memory-save guidance
  (that's the platform prompt + per-turn template).
- Journal-context preamble is applied automatically for routing-prone agents
  when `conversation.type == "journal"` to prevent inappropriate coordination.

### Ecosystem prompt (stable per ecosystem)

- **Source**: `Ecosystem.ecosystem_prompt` column.
- **Style**: third-person description of the place — not instructions addressed
  to the agent. *"The LaborForge ecosystem is the platform's external narrative
  layer…"* not *"You are in the Brand ecosystem…"*.
- **Length target**: ≤150 tokens per ecosystem. Includes what's unique: purpose,
  voice, visibility posture if different from platform default, and how the
  ecosystem relates to others (Admin / LaborForge / The Lofts at the core).
- **Slug vs name**: the technical slug (`brand`, `social`) is what tools,
  URLs, and `target_ecosystem` fields accept. The display name
  (`LaborForge`, `The Lofts`) is what agents say in prose. The two diverge
  intentionally on launch to model the pattern for tenants.

### Ecosystem system delta

- **Source**: `Ecosystem.system_prompt` column for non-admin ecosystems.
- **Role**: rare additive override of the platform prompt, scoped to one
  ecosystem. Empty at launch for all 7 non-admin ecosystems.
- **When to use**: when a tenant genuinely needs to override or extend a
  specific platform directive (e.g., an ecosystem that must default to private
  visibility for compliance). Most tenants will never populate this.

## Cache-first assembly order

The builder's `ASSEMBLY_ORDER` is ordered from most-stable to most-dynamic so
the prefix of every assembled prompt hashes identically across turns and across
agents where possible. This maximizes Anthropic prompt-cache hit rates.

```
# PLATFORM PREFIX (cross-agent stable)
1.  platform_prompt                 ← 1h TTL cache candidate
2.  instance_context
# AGENT PREFIX (stable per agent)
3.  agent_identity
4.  agent_instructions
# ECOSYSTEM CONTEXT (stable per ecosystem)
5.  ecosystem_prompt
6.  ecosystem_system_delta
7.  ecosystem_resources             ← JIT counts + peer names
8.  agent_capabilities              ← job assignments
# PLATFORM TEMPLATES (stable, from cascading config)
9.  behavior_guidelines
10. tool_strategy
11. tool_descriptions
12. structured_output_instructions
# STABLE MEMORY (cache-stable within a conversation)
13. memory_stable                   ← high-importance / institutional memory;
                                      invalidated via Redis pub/sub on write
# CONVERSATION-STABLE (5m TTL cache candidate)
14. audience_context
15. modality_context
16. interaction_context
17. conversation_context
# TURN-DYNAMIC (no cache)
18. alerts
19. security_context                ← Tier 0/1/2 injection guard
20. memory_context                  ← query-specific retrieved memories
21. scratchpad
```

`memory_stable` carries the slice of the agent's memory that's durable across
turns within a conversation — high-importance institutional facts and
about-entity knowledge. It sits in the stable prefix so it participates in
prompt caching; invalidation is via Redis pub/sub when a write for the
relevant entity lands. `memory_context` below it holds the per-turn query-
specific retrieval and is not cached.

### Cache-break tracking

`PromptContract` (see
[`modules/conversations/prompt_contract.py`](../../modules/conversations/prompt_contract.py))
separates stable and dynamic segments and hashes them independently. The
builder annotates each section as stable or dynamic via `STABLE_SEGMENT_KEYS`.
Telemetry captures `cache_break_reasons` per turn (e.g.,
`user_message_changed`, `scratchpad_or_todos_changed`) so you can diagnose why
a cache miss occurred.

## Just-in-time capability surfacing

For workflows, skills, and agent peers, the builder uses a small inline
threshold (default: 5). Inventories at or below the threshold render inline
with one-line descriptions; inventories above it collapse to counts + category
breakdown + discovery tool names. Rationale:

- Tiny inventories (≤5) are cheaper to render fully than to describe.
- Larger inventories cost tokens every turn without being exhaustively useful.
  The model is better served by knowing the shape of what's available and
  calling `discover_workflows` / `list_available_skills` / `discover_agents_by_*`
  on demand.

See:
- `_build_available_workflows()` — JIT threshold 5
- `_build_available_skills()` — JIT threshold 5
- `_build_ecosystem_resources()` — JIT peer threshold 5

## How to add new platform prompt content

Edit `system_prompt:` in
[`imports/packages/platform/ecosystems/admin/ecosystem.yaml`](../../imports/packages/platform/ecosystems/admin/ecosystem.yaml).
Run the seed or re-seed the admin ecosystem. Every agent picks up the change
on next turn without any per-agent work.

Do **not** add platform-wide directives into individual agent `instructions`
or non-admin `ecosystem_prompt` fields — that's the anti-pattern the
composition model is built to prevent.

## How to override per ecosystem

Two mechanisms:

1. **Full platform-prompt override** (rare): populate the non-admin
   ecosystem's `system_prompt` column. The ecosystem_system_delta section
   emits it right after the platform prompt.
2. **Granular cascading-config override**: tenants can override individual
   templates (`agent.behavior_guidelines`, `agent.tool_strategy`, etc.) per
   ecosystem via `CascadingConfigManager.get_system_prompt_template`. See
   [`modules/conversations/prompt_templates.py`](../../modules/conversations/prompt_templates.py).

## How to override per agent

Edit `Agent.instructions`. Keep it scoped to what genuinely differs from the
platform default. Do not restate safety / honesty / tool rules — they're
already on the shared prefix.

## Structured output (native JSON mode)

Agents can opt into structured JSON output by setting `response_format: json`
in their agent YAML (or via the API / UI on the Models tab). When enabled:

1. `_should_use_structured_output(agent)` returns True.
2. `supports_native_json_mode(provider, model)` checks whether the
   (provider, model) pair supports native JSON / JSON-schema enforcement at the
   API layer. Current support:
   - OpenAI / OpenRouter (gpt-4o, gpt-5, o1/o3/o4) — `json_schema` mode
   - OpenRouter → Gemini / Anthropic backends — `json_schema` with `strict=false`
   - Gemini direct — `response_mime_type: application/json`
   - Anthropic direct — not yet wired (falls back to prose)
   - Ollama / local — prose fallback (native mode off)
3. When native mode is available, `graph_factory.agent_node`:
   - Suppresses the `structured_output_instructions` section from the prompt
     (~460 tokens saved per turn)
   - Binds `response_format` as a kwarg on the LLM call (via `bind_tools`
     or `llm.bind`), passing the Pydantic model's JSON schema
4. The response schema is looked up from `AGENT_RESPONSE_SCHEMAS` in
   [`modules/conversations/response_schemas.py`](../../modules/conversations/response_schemas.py).
   Default: `AgentResponse`. Agent-specific: e.g., `CuratorResponse` for Curator.

### Possible `response_format` values

| Value | Behaviour |
|-------|-----------|
| `json` | Agent MUST return JSON. Native schema enforcement when provider supports it; prose fallback otherwise. |
| `text` | Agent always returns natural language. Structured output never enabled. |
| `auto` | Check `agent.settings.use_structured_output` (default: False). |
| `null` | Same as `auto`. |

### When to use `json`

Only for agents whose output is consumed programmatically — not for conversational
agents. Currently only **Curator** uses `response_format: json` (its output feeds
inline artifacts to the chat UI via `CuratorResponse`). All other agents use `auto`
(which defaults to text mode).

### Adding a custom response schema

1. Define a Pydantic model in `response_schemas.py`
2. Register it in `AGENT_RESPONSE_SCHEMAS`: `{"my-agent": MyAgentResponse}`
3. Set `response_format: json` in the agent's YAML
4. The native binding + prose suppression activates automatically on next turn
