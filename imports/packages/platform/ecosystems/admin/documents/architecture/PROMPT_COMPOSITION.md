# Prompt Composition (Layered, Cache-First)

> Source of truth: [`modules/conversations/unified_prompt_builder.py`](../../../../../../modules/conversations/unified_prompt_builder.py).
> This document is indexed into platform-tier RAG so agents across every
> ecosystem can answer questions about how their own prompts are assembled.

## Principle: agents-as-code, one platform prompt, per-turn dynamicity

Every agent on LaborForge receives a 21-section prompt assembled fresh each
turn by `UnifiedPromptBuilder`. Platform behaviour (honesty, tool discipline,
injection robustness, agent-to-agent rules) is defined **once** in the admin
ecosystem's `system_prompt` column and inherited by every agent in every
tenant ecosystem. Tenants do **not** re-prompt safety into their own agents;
the platform provides it structurally.

## Layers

1. **Platform prompt** — `ecosystems.system_prompt` on the admin ecosystem
   (`slug = admin`). Under Option A, this column IS the platform base prompt.
   No separate table. Every agent's platform_prompt section loads from here.
2. **Instance context** — env/capabilities pulled from
   `imports/packages/platform/system/instance_config.yaml` via
   `modules/conversations/instance_context.py`. Only prompt section that
   carries env-specific text; agent and ecosystem YAMLs stay env-agnostic.
3. **Agent identity** — persona-derived, short, stable.
4. **Agent instructions** — role-specific behaviour; only what differs from
   platform defaults. Must not restate identity, honesty, or tool rules.
5. **Ecosystem prompt** — third-person description of the place, ≤150 tokens.
6. **Ecosystem system delta** — rare additive override of the platform prompt
   for a single tenant ecosystem. Usually empty.
7. **Platform templates** — behavior_guidelines, tool_strategy,
   tool_descriptions, structured_output_instructions (cascading config).
8. **Stable memory** — `memory_stable` section carries the high-importance /
   institutional memory slice. Lives in the stable prefix so it participates
   in prompt caching; invalidated via Redis pub/sub when a write for the
   relevant entity lands.
9. **Runtime-injected** — audience, modality, interaction, conversation,
   alerts, security (Tier 0/1/2), query-specific memory, scratchpad.

## Cache-first layout

The builder's `ASSEMBLY_ORDER` is stable-prefix-first so prompt prefixes hash
identically across turns and across agents where possible, maximizing
Anthropic prompt-cache hit rates (1-hour TTL on platform/agent/ecosystem
content, 5-minute TTL on conversation-stable content, no-cache on turn-dynamic).

## JIT capability surfacing

For workflows, skills, and agent peers, the builder uses a small inline
threshold (default 5). Tiny inventories render fully; larger inventories
collapse to counts + discovery-tool names. Agents fetch details on demand via
`discover_workflows` / `list_available_skills` / `discover_agents_by_*`.

## How to update platform behaviour

Edit `system_prompt:` in
`imports/packages/platform/ecosystems/admin/ecosystem.yaml`. Re-seed the admin
ecosystem. Every agent on every ecosystem picks up the change on the next turn
without any per-agent work.

Do not add platform-wide directives to individual agent `instructions` or
non-admin `ecosystem_prompt` fields — that's the anti-pattern the composition
model is built to prevent.

## Structured output (native JSON mode)

Agents can opt into structured JSON output by setting `response_format: json`
in their agent YAML (or via the Models tab in the UI). When a provider supports
native JSON-schema enforcement (OpenAI, Gemini, OpenRouter with modern
backends), the ~460-token prose schema section is suppressed from the prompt
and the schema is enforced at the API layer instead. Agents with custom output
shapes register a Pydantic model in `AGENT_RESPONSE_SCHEMAS`; the default is
`AgentResponse`.

Possible `response_format` values: `json` (always structured), `text` (always
natural language), `auto` (check settings, default off), `null` (same as auto).

Currently only **Curator** uses `response_format: json` — its output feeds
inline artifacts to the chat UI via `CuratorResponse`. All conversational
agents use `auto`.

## Validation

The composition system is checked by `modules/import_package/analyzer.py` on
every reset. Slug alignment, platform_prompt presence, stale-rebrand absence,
and ASSEMBLY_ORDER integrity are all cross-package checks that halt the
reset on `verdict=reject`. Run ad-hoc with `lf analyze`.
