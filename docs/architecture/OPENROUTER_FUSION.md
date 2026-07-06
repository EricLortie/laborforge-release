# OpenRouter Fusion — Multi-Model Deliberation

Fusion is OpenRouter's multi-model **deliberation** engine. A *panel* of models
answers a prompt in parallel (with `openrouter:web_search`/`web_fetch`), a
*judge* model compares them and returns structured analysis — consensus,
contradictions, coverage gaps, unique insights, blind spots — and a final
answer is synthesized from that.

It is exposed three ways:

| Mode | Invocation | Notes |
|------|------------|-------|
| **Router** | `model: "openrouter/fusion"` | It's just a model name. |
| **Plugin** | `plugins: [{ id: "fusion", ... }]` in the request body | Can attach to your own model. |
| **Server tool** | `{ "type": "openrouter:fusion" }` in `tools` | The model calls it when worthwhile. |

Panel/judge are configured **per request** (`analysis_models` 1–8, `model` =
judge, `max_tool_calls`, `temperature`, …) or default to OpenRouter's "Quality"
preset. There is **nothing to set up on the OpenRouter dashboard** — any API key
with credits can use it.

**Cost:** N panel calls + 1 judge **on top of** the request → roughly **4–5× a
single completion** at the default 3-model panel, scaling linearly with panel
size. This is why Fusion is strictly opt-in and kept off ambient/background work.

Docs: [router](https://openrouter.ai/docs/guides/routing/routers/fusion-router) ·
[plugin](https://openrouter.ai/docs/guides/features/plugins/fusion) ·
[server tool](https://openrouter.ai/docs/guides/features/server-tools/fusion)

---

## Integration approach — phased, opt-in

The platform is LiteLLM-first and **capability-centric**: a model declares
capabilities, a tier maps to a capability, and the actual model for a capability
comes from cascading config (agent → ecosystem → admin). Fusion rides those
existing seams so it never touches other providers, the bulk of OpenRouter
models, or ambient tiers.

### Phase 1 — Router as an opt-in catalog model ✅ (this change)

`openrouter/fusion` is registered as a **selectable** model carrying a distinct
`DELIBERATION` capability. It is **inert by default**: it exists in the catalog
so an operator can point an agent at it, but nothing resolves to it on its own.

- **Capability:** `Capability.DELIBERATION` (`multi_model_deliberation`) —
  `modules/providers/capability_system.py`. A distinct capability so it never
  attaches to ordinary text models.
- **Canonical ids/helpers:** `modules/providers/fusion.py`
  (`FUSION_ROUTER_MODEL`, `FUSION_DELIBERATION_TAG`, `is_fusion_model`).
- **Catalog entry:** `modules/providers/capability_data/top_tier_models.yaml`
  (`openrouter/fusion`), seeded into `ProviderModel` by
  `seed_from_curated_yaml` and tagged `deliberation`.
- **Cost:** no static pricing — Fusion is multi-completion, and OpenRouter
  returns the true per-call cost, which `UnifiedCostService` records as
  `provider_reported` (static numbers would be wrong, so none are invented).
- **Tier safety:** `DELIBERATION` is in **no** `MODEL_TIER_CAPABILITY` entry, so
  background/economy/working/frontier tiers can never resolve to it.

**Deliberate Phase-1 limitations** (router mode):
- `function_calling: false` — the router returns a synthesized answer, not an
  outer tool-calling loop. **Tool-using agents should wait for Phase 2.**
- `streaming: false` — server-side deliberation is multi-step; treated as a
  non-streaming completion until verified end-to-end.
- No `context_window` — effective context is bounded by the panel models, not
  the router; left unset rather than guessed.
- Model string reaches LiteLLM double-prefixed as `openrouter/openrouter/fusion`
  (LiteLLM strips the leading `openrouter/` and sends `openrouter/fusion`).
  **Verify this routes cleanly in the full-stack test.**

### Phase 2 — Server tool as a per-agent capability ✅ (builds on #880)

Keep the agent's normal model; when the agent holds the grant **and** is on
OpenRouter, append `{ "type": "openrouter:fusion" }` to the request `tools` so
the *model* decides per turn whether the ~4–5× cost is worth it.

- **Grant (migration-free):** add a token to the agent's `capabilities` JSONB
  list — `multi_model_deliberation` (= `Capability.DELIBERATION.value`), or the
  aliases `fusion` / `openrouter:fusion`.
- **Injection point:** graph chat runs through `ChatLiteLLM`
  (`LiteLLMUnifiedProvider.to_langchain_model`), so by the time tools are bound
  they live on the bound runnable's `.kwargs['tools']`. `maybe_attach_fusion_tool`
  (`modules/providers/fusion.py`) reads that list, appends the raw server-tool
  (which `bind_tools` cannot carry — it only marshals *function* tools), and
  re-`.bind`s the full list. Wired in at `graph_factory.py`'s agent-node bind
  site — the same seam as native structured-output binding — covering the
  has-tools, response-format-only, and toolless paths.
- **Gating:** OpenRouter-only **and** grant-only; every other turn skips it.
- **Fail-safe:** any error in the injection returns the original runnable, so a
  normal chat turn can never break because of Fusion.

**Verify in the full-stack test:** that `ChatLiteLLM` → litellm forwards the raw
non-function tool entry to OpenRouter, and OpenRouter accepts it alongside the
agent's function tools. This is the one part not exercisable without the live
OpenRouter API.

**Not covered (future):** non-graph callers (workflow LLM nodes, classifiers,
sync `chat()`) and multi-agent sub-graphs — Phase 2 targets the primary
single-agent chat path.

---

## How to turn it on

First, ensure the ecosystem has an OpenRouter credential with credits (same as
any OpenRouter model). Then pick the mode per agent:

**Always-deliberate (Phase 1, router).** Point a **specific** agent's model at
`openrouter/fusion` (gated by the agent's `model_override_policy`). Every turn
that agent takes deliberates (~4–5× cost). Best for Q&A / research / "compare
and contrast" agents that don't depend on MCP tool-calling.

**Deliberate-as-needed (Phase 2, server tool).** Keep the agent's normal model
and add a grant token to its `capabilities` list — `multi_model_deliberation`
(or `fusion`). The agent keeps all its normal tools and *also* gets Fusion as a
tool it can choose to call on hard turns. Best for tool-using agents; only the
turns the model decides to deliberate cost extra.

Either way, only that one agent is affected; nothing else changes.

---

## Operator full-stack checklist (after the next rebuild + seed)

- [ ] Reseed the catalog (`seed_from_curated_yaml` / full reset) and confirm a
      `ProviderModel` row exists: `provider=openrouter`, `model_name=openrouter/fusion`,
      `tags` contains `deliberation`, no static price.
- [ ] Confirm it appears as a selectable model in the agent model picker.
- [ ] Point a throwaway agent at `openrouter/fusion` and send a research-style
      chat message; confirm a coherent synthesized answer comes back.
- [ ] Confirm the turn is recorded with `pricing_source = provider_reported`
      and a non-trivial cost (~multiples of a normal turn).
- [ ] Confirm **no** other agent changed behavior and ambient/background jobs
      never selected it.
- [ ] Note streaming/latency behavior (expected: non-streaming, slower) to
      inform whether `streaming` can later be enabled.

**Phase 2 (server tool):**

- [ ] Grant a tool-using agent: add `multi_model_deliberation` (or `fusion`) to
      its `capabilities`. Send a hard, multi-perspective question and confirm the
      model invokes the `openrouter:fusion` tool (visible as a tool call) and
      uses the returned analysis. **This is the key wire-level check** — that
      `ChatLiteLLM` → litellm forwards the raw `{"type":"openrouter:fusion"}`
      entry to OpenRouter alongside the agent's function tools, and OpenRouter
      accepts it. If litellm rejects the non-function tool type, the fallback is
      to pass it via `extra_body`/`model_kwargs` on the `ChatLiteLLM` (the
      injection point stays the same).
- [ ] Confirm an **ungranted** agent on OpenRouter sends NO fusion tool, and a
      granted agent on a **non-OpenRouter** provider also sends none.
- [ ] Confirm the granted agent's normal MCP tool-calling still works on turns
      where it does *not* invoke fusion (the tool is additive, not a takeover).
