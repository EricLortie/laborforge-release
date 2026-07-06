# Instincts — a class of constrained-output reflex agents

> Status: building (branch `claude/instinct-agents`, 2026-06-28)
> Owner: platform
> Related: [autonomy gating spine](AUTONOMY_GATING.md · if present), `imports/packages/agents/bot/`,
> `modules/conversations/sub_agent_executor.py`, `modules/evals/judge.py`

## 1. What an Instinct is

An **Instinct** is an agent whose **identity is a closed output contract**, not a
free-form persona. Where an ordinary agent's behaviour space is too large to
validate, an Instinct's possible outputs are small enough to *reason about every
one of them*. That predictability is the whole value: narrow, auditable agents
you can trust to guard or annotate the work of broad ones.

The defining trait is **not** that an Instinct is small or cheap — it is that its
output is **constrained and known in advance**. `GoNoGo` only ever emits
`{"decision": "go"|"no_go", ...}`. `Sentiment` only ever emits one of three
polarities. The constraint is enforced (prose contract → tolerant parse →
Pydantic validation today; native JSON-schema mode later) rather than hoped for.

### The lineage (so we don't oversell the novelty)

The mechanism is well-trodden CS; the novelty is the *packaging and role* inside
a multi-tenant agent-management platform:

- **Simple reflex agents** (Russell & Norvig) — condition → action, no
  deliberation. "Instinct" is a friendlier brand for the same thing.
- **Subsumption architecture** (Brooks, 1986) — fast reflex layers under
  deliberative ones. Here: `Bot`/orchestrators are the deliberative layer;
  reflex Instincts sit underneath and are *called down to*.
- **System 1 / System 2** (Kahneman) — Instincts are System 1: fast, automatic,
  no introspection. The caller is System 2.
- **LLM-as-judge / critic** — `GoNoGo`, `ShipIt`, `OnVoice` are constrained
  judges. The platform already ships this pattern (`modules/evals/judge.py`,
  `modules/evals/persona_judge.py`); Instincts re-house it as first-class,
  addressable agents.

## 2. Bot is already an Instinct

`imports/packages/agents/bot/agent.yaml` is the prototype: a fully capable agent
whose **visible output is constrained** ("Bot." / "Bot!" + emojis). It validates
that "constrained output as identity" is a coherent agent design. Instincts
generalise it into a class.

Bot sits at the **capable end** of the spectrum (full tools, full graph,
constrained *style*). The new agents we add for launch sit at the **reflex end**
(no tools, single LLM call, constrained *schema*).

## 3. The spectrum (two execution paths, one class)

| | Reflex Instinct (new) | Capable Instinct (Bot) |
|---|---|---|
| Examples | GoNoGo, Gatekeeper, OnVoice, ShipIt, Router, LoveIt, TLDR, Sentiment, Duplicate | Bot |
| Tools | none | full grant |
| Iteration | single LLM call | multi-step graph + tools |
| Conversation row | **none** | isolated sub-conversation |
| Execution path | `InstinctService.invoke()` (this doc) | `SubAgentExecutor.execute()` / `summon_bot` |
| Cost | one cheap-tier completion | normal turn |
| Latency | ~one round-trip | full turn |

Both are the same *class* — defined by the closed output contract — but they run
on different rails. **This document is primarily about the reflex rail**, which
is the net-new machinery. The capable rail already exists
(`modules/conversations/sub_agent_executor.py`).

### Why the reflex rail is not just `summon_bot`

`summon_bot` (→ `SubAgentExecutor`) creates a `Conversation`, a
`SubAgentExecution` record, and runs the full `graph_executor.execute_turn()`
with memory retrieval, tool selection, and a checkpointer. That is the *heavy*
path — correct for a tool-using sub-agent, wasteful for "is this a go?".

The reflex rail deliberately skips all of it. It is the same shape as
`judge_response_llm` (`modules/evals/judge.py:124`): load agent → compile a
system prompt → resolve cheapest tier → `get_llm_client(...)` → `llm.chat([...])`
→ parse. **No `Conversation`, no `Message`, no graph, no memory, no tools, no
checkpointer.** This is what answers "can an Instinct be a stepping point inside
an ongoing turn or workflow without fresh-conversation overhead?" — yes, because
it is a function call on the existing DB `Session`, invocable from inside a
parent agent's graph node or from a workflow step.

## 4. Data representation — no migration

An Instinct is an ordinary `Agent` row (`modules/_models_core.py:728`). We do
**not** add a column. The class is expressed with fields the model already has:

- **`tags`** includes `"instinct"` (cheap discovery/filtering; array column).
- **`settings.instinct`** holds the contract:
  ```yaml
  settings:
    instinct:
      kind: gonogo            # which output contract (see registry §6)
      reflex: true            # true → reflex rail; false → capable rail (Bot)
      tier: background        # cheapest capable tier for the call
  ```
- **`response_format: json`** (existing column, validated set `text|json|auto`)
  for the reflex schema instincts.
- **`capabilities`** carries `reflex.judge` / `reflex.react` etc. (taxonomy
  extension, §6) so job-assignment and tool-surfacing behave predictably.

The API read model exposes a **computed** `agent_class` field
(`"instinct"` when `settings.instinct` is present, else `"standard"`), so the
frontend gets a clean discriminator without a schema change. See
`modules/services/instinct_service.py::classify_agent`.

Rationale: a dedicated `agent_class` column would be marginally cleaner to query
but (a) requires an Alembic migration, which can't be `--autogenerate`d from a
worktree, and (b) the platform already distinguishes agent kinds via
`is_platform_agent` + `tags` + `settings`. If a first-class column is wanted
later it is a clean, additive follow-up (autogenerate on a live DB, backfill
from the tag). The contract for "what is an Instinct" lives in code
(`InstinctService`), not in the column, so the representation is swappable.

## 5. The reflex invoke path — `InstinctService`

`modules/services/instinct_service.py`. Modelled on `judge_response_llm`, but
generalised over a registry of output contracts and hardened for first-class
use (cost attribution + audit).

```
invoke_instinct(db, slug, typed_input, *, caller_agent_id=None,
                caller_conversation_id=None, ecosystem_id=None) -> InstinctResult
```

Steps:
1. **Resolve** the Instinct agent by slug (admin ecosystem for platform
   instincts; same fallback rule as `SubAgentExecutor._get_sub_agent`). Refuse
   if `enabled=False` (degradation respect — never auto-run a disabled agent).
2. **Look up the contract** from `settings.instinct.kind` against
   `INSTINCT_CONTRACTS` (§6) → a Pydantic output model + a prompt suffix.
3. **Build the system prompt** with `compile_prompt_for_debug(..., include_memory=False)`
   (same call the judge uses) so the Instinct's seeded `persona`/`instructions`
   (which *are* the contract spec) are honoured, minus memory overhead.
4. **Resolve the cheapest capable tier** via
   `unified_model_resolver.resolve_tier_override(ecosystem_id, agent_id, tier)`
   (tier from `settings.instinct.tier`, default `background`), fail-closed to
   the agent's own provider/model.
5. **Attribute + call**: wrap `llm.chat([...])` in
   `litellm_cost_callback.call_context(ecosystem_id=…, agent_id=<instinct>,
   conversation_id=<caller_conversation_id>, is_platform_agent_call=True,
   operation="instinct.<kind>")` so the Instinct's tokens bill to *itself*, not
   the caller, and show up in the trace-correlated cost surface.
6. **Parse + validate**: tolerant JSON extract (reuse the judge's
   `_parse_evaluator_json` logic) → `OutputModel.model_validate(...)`. On
   failure return a typed `InstinctResult(ok=False, error=...)` — never raise
   into the caller's turn.
7. **Audit**: emit one lightweight event (`operation="instinct.<kind>"`,
   instinct slug, caller, latency, ok/err) so reflex calls are observable.

`InstinctResult` is a small dataclass: `ok`, `kind`, `slug`, `output` (the
validated dict), `raw`, `error`, `latency_ms`, `tier`, `model`.

Native JSON-schema mode (`structured_output.resolve_native_response_format`) is
**deferred**: `BaseLLMClient.chat()` is prose-only; native mode requires the
LangChain `.bind()` path. The prose-contract + Pydantic-validate path is the
proven judge approach and is provider-agnostic. Tracked as future work (§11).

## 6. Output contracts — the registry

`modules/services/instinct_contracts.py` — a dict `INSTINCT_CONTRACTS: {kind ->
Contract}` where `Contract` carries the Pydantic output model, a one-line prompt
suffix appended to the user message ("Return JSON matching X. No prose."), and a
short human description. Adding a new contract is a code change here +
a seeded agent package (§7).

Launch contracts:

| kind | output model (fields) |
|---|---|
| `gonogo` | `decision: "go"\|"no_go"`, `reason: str` |
| `gatekeeper` | `verdict: "allow"\|"block"`, `category: str`, `reason: str` |
| `onvoice` | `in_voice: bool`, `fidelity_score: float`, `failure_modes: list[str]` |
| `shipit` | `passed: bool`, `score: float`, `reasoning: str` |
| `router` | `label: str` (must be one of the caller-supplied `labels`) |
| `loveit` | `reaction: str` (favourable, ≤140 chars) |
| `tldr` | `gist: str` (one line) |
| `sentiment` | `polarity: "pos"\|"neg"\|"neutral"`, `confidence: float` |
| `duplicate` | `novel: bool`, `dupe_of: str\|null` |
| `grounded` | `grounded: bool`, `groundedness_score: float`, `unsupported_claims: list[str]` |

`router` is special: its allowed `label` set is supplied per-call in
`typed_input.labels`, so the model is built with a runtime-validated enum check
rather than a fixed Literal. `grounded` similarly needs an extra input field
(`sources` alongside `answer`); with no sources it fails safe (nothing is
grounded), which is why it is kept out of the generic gutcheck profiles.

## 7. Launch roster (seeded agent packages)

Each is a standalone package under `imports/packages/agents/<slug>/`
(`manifest.json` + `agent.yaml` + `README.md`), `is_platform_agent: true`,
`target_ecosystem: admin`, `tags: [instinct, …]`, `settings.instinct: {…}`,
`response_format: json`, `tools: []` (reflexes need none),
`autonomy_enabled: false`, `chat_policy: disabled`, cheapest-tier model_config.

**Load-bearing (gate/route real behaviour):**

| slug | kind | role |
|---|---|---|
| `gonogo` | gonogo | binary action gate; drop in front of high-stakes actions / AEP gates |
| `gatekeeper` | gatekeeper | judgment layer above the code-level content-safety floor |
| `onvoice` | onvoice | persona-fidelity check before publish/send (re-houses `persona_judge`) |
| `shipit` | shipit | quality gate for autonomous publish (re-houses `judge_response_llm`) |
| `router` | router | cheap classification/branch step inside workflows |
| `grounded` | grounded | groundedness / hallucination guard — flags answer claims unsupported by the provided sources (needs a `sources` input; own `grounding` gutcheck profile) |

**Flavour (cheap, demonstrative):**

| slug | kind | role |
|---|---|---|
| `loveit` | loveit | bounded favourable reaction (stateless; spam-control is the caller's job) |
| `tldr` | tldr | one-line gist |
| `sentiment` | sentiment | polarity + confidence |
| `duplicate` | duplicate | dedup primitive (also what `loveit`'s caller uses to avoid spamming) |

Plus: **mark `bot`** as the capable-end instinct (`tags += instinct`,
`settings.instinct: {kind: bot, reflex: false}`) so the class is complete and
the UI shows Bot as an Instinct.

> Statefulness note: `loveit`/`duplicate` are strictly stateless reflexes.
> "Don't be spammy" requires memory of prior reactions; that lives in the
> **caller** (rate-limit / call `duplicate` first), never inside the Instinct.
> The moment an Instinct needs cross-call memory, it stops being an Instinct.

## 8. Tools / MCP — how a caller invokes one

A new tool `consult_instinct(slug, input, labels?)` on the **agent_control** MCP
server (`modules/mcp_servers/agent_control/server.py`, alongside `summon_bot`),
backed by `InstinctService.invoke()`. Returns the validated contract output as a
compact dict the calling agent can branch on.

- Tool definition YAML:
  `imports/packages/platform/system/tools/internal/agent_control.yaml`
  (sibling of the existing `summon_bot` entry) so it is grantable.
- Capability: `reflex.consult` (taxonomy extension) — granted to orchestrator-
  class agents via their job, the same way `summon_bot` is surfaced.
- The reflex rail is intentionally callable in-process too
  (`from modules.services.instinct_service import invoke_instinct`) for workflow
  nodes and other server-side steps that aren't going through MCP.

## 9. Frontend

Reuse GameTheme (`frontend/src/components/game/`) — never bespoke.

- **`Agent` type** (`frontend/src/types.ts`): add `agent_class?: 'instinct' |
  'standard'` (computed by the API, §4).
- **`AgentCard`** (`frontend/src/components/AgentCard.tsx`): add a left-side
  `CardHeaderBadge` `{label: 'Instinct', color: 'info', variant: 'filled'}` when
  `agent_class === 'instinct'`, beside the existing Platform/Custom badge.
- **`AgentsPage`** (`frontend/src/pages/AgentsPage.tsx`): add an "Instincts" tab
  to the existing tab config.
- **Invoke panel**: a small GamePanel on the agent view that takes a typed input
  and shows the constrained output — the first real "run an agent with one input,
  see one output" surface (no chat). Backed by a thin REST endpoint over
  `InstinctService.invoke()`.

## 10. Where this pays off

The highest-value placement is as **evaluators at the autonomy gates** (the AEP
chokepoint): a mandatory `gonogo`/`gatekeeper` reflex in front of a high-stakes
action is exactly the cheap, narrow, auditable gate that design wants — small
enough to validate, logged in the same trace, versionable independently of the
agent it guards. `gonogo` before an action beats `loveit` on a post as the
flagship use.

## 11. Future work

- **Native JSON-schema enforcement** for reflexes via the LangChain `.bind()`
  path (`structured_output.resolve_native_response_format`), replacing
  prose+parse where the provider supports it.
- **First-class `agent_class` column** (additive migration, backfill from tag)
  if querying/indexing by class becomes hot.
- **Instinct gates wired into the AEP ladder** as declarative pre-action checks.
- **Per-call structured input schemas** surfaced to the invoke panel for typed
  form generation.

## 12. Testing

- Unit (`tests/unit/instincts/`): contract schema validation; `InstinctService`
  with a stubbed `get_llm_client` (no real LLM) — happy path, unparseable
  output, disabled-agent refusal, router-label enforcement, cost-context wrap.
- Seeding presence (`tests/unit/seeding/`): each roster slug seeds with
  `tags∋instinct`, `settings.instinct.kind` set, `response_format=json`.
- End-to-end is validated by the maintainers after a fresh `lf reset` + seed
  (worktrees can't run the full stack).
