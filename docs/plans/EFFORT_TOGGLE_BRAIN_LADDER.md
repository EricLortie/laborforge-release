# Effort Toggle — The Brain Ladder

**Status:** PLAN ONLY (design for review — no code yet). Decisions locked with user; two
open items researched and resolved (see §7).
**Author:** design pass, 2026-07-04 (rev 2 — folds in Q4 gating research + Q5 agent dig)
**Scope:** a per-reply "effort" control that trades speed/cost for depth, by scaling
LaborForge's existing turn / reasoning / agent levers together.

---

## 1. Motivation

Users want to dial how much a single reply costs them in time and money against how
good it is. Every mainstream wrapper now ships some version of this. LaborForge's
**differentiator**: the dial scales not just *reasoning* but *agents* — a big ask can
pull collaborators into the reply.

The dial is memey on purpose:

| Level | | One-liner |
|-------|--|-----------|
| **Smooth brain** | 🫠 | fast, lean, just answer |
| **Mid brain** | 🙂 | today's behavior (default) |
| **Big brain** | 🤯 | think harder + a helper |
| **Galaxy brain** | 🧠 | pull in the ecosystem |

*(Emoji ramp decided: melting → smile → mind-blown → pure brain. Full meme on the chip.)*

**Phasing (decided):** Phase 1 is the single-agent **depth** dial — low-risk, ships
first. Phase 2 is the **multi-agent** axis — harder, its own design pass (now grounded,
see §4).

---

## 2. The levers (grounded in the codebase)

The knobs already exist:

| Lever | Where | Today |
|-------|-------|-------|
| **Iteration depth** | `graph_executor.py:3457` / `prompt_budget.py:254` — `max_agent_iterations` from cascading `prompt_runtime` config | default **25** loops per reply |
| **Reasoning / thinking** | thinking-capable models (qwen3, deepseek-r1, claude-thinking) + reasoning tier | on/off per model; not user-controlled |
| **Instincts** | assembled in `unified_prompt_builder.py` | always included |
| **Multi-agent** | `multi_agent.py` nodes, `reflection_node`/`quality_evaluation`, `ecosystem_groupchat`, `agent_discovery`, platform agents | exists, not wired to a per-reply dial |
| **Transport** | `message_metadata` already flows send → executor (attachments + commands ride it) | reuse verbatim |

---

## 3. Phase 1 — The Depth Dial (single agent) — SHIP FIRST

### 3.1 Transport
Composer sends `message_metadata.effort ∈ {smooth, mid, big, galaxy}` — the **same
channel** as attachments/slash-commands. Absent/unknown ⇒ `mid` (existing behavior;
nothing changes for current users or API callers).

### 3.2 Level → lever mapping *(iteration ladder confirmed)*

| Level | `max_iterations` | Thinking | Instincts |
|-------|:---------------:|----------|-----------|
| 🫠 smooth | ~6 | **off** | optional stripped, core kept |
| 🙂 mid *(default)* | 25 | model default | normal |
| 🤯 big | ~50 | **on** | normal |
| 🧠 galaxy | ~100* | **on** | normal |

\*capped by the tenant/session ceiling (§5). Tunable constants; 6/25/50/100 confirmed as
the starting ramp, to be tuned from telemetry.

### 3.3 Model behavior (decided: keep the model, add thinking)
Big/galaxy make the agent **think harder without changing who it is**: keep the
configured model, set `reasoning_effort` / enable thinking where supported. Fall back to
the reasoning-tier model of the same family **only** if the model has no thinking mode.
*Research confirms this is the industry default (OpenAI `reasoning_effort`, Claude
thinking toggle) — model-swap is the surprising behavior everyone avoids.*

### 3.4 Instincts at smooth brain *(BUILD FINDING: deferred — doesn't map)*
Original plan: smooth strips **optional** instincts to lean out the prompt, via a new
`Agent.is_core_instinct` flag read during prompt assembly.

**But the build surfaced that this doesn't map to reality.** `GutcheckService` (the
instinct system) is invoked **only on-demand** — `modules/api/instincts.py` and an
`agent_control` MCP tool — **never in the chat turn's prompt assembly or graph**.
Instincts are an on-demand reflex battery, **not automatic turn content**, so there is
nothing in a normal turn to strip: smooth-stripping would **not** reduce turn cost.

Deferred. If we still want an instinct axis it must be repurposed (e.g. "smooth ⇒ an
agent's *self-invoked* gutcheck runs core-only") — marginal value, indirect plumbing
through the MCP tool. Not built; no migration. The two real depth levers (iterations +
thinking) carry Phase 1.

### 3.5 Backend: one effort resolver
A single resolver maps `effort → { max_iterations, thinking_params, instinct_policy }`,
consumed where `max_iterations` resolves. It **layers on top of** cascading config —
never below the tenant floor, never above the ceiling. One place = one tunable ladder.

### 3.6 Frontend: the brain chip *(sticky decided)*
- A brain chip in the composer next to the mode selector — showing the current level's
  emoji (🫠 / 🙂 / 🤯 / 🧠) and full memey label.
- **Sticky per conversation** (remembers last-used), default **mid**.
- A subtle latency/cost hint (galaxy is slow + pricey).
- Emits `effort` in message metadata; accessible (labeled, not hover-only).

### 3.7 Why Phase 1 is low-risk
Bounded override of an existing config value + a thinking flag + an instinct filter — all
reversible, all defaulting to today's behavior.

---

## 4. Phase 2 — The Multi-Agent Axis (design-first) — Q5 RESOLVED

| Level | Who joins the reply |
|-------|--------------------|
| 🫠 smooth | solo agent, optional instincts off |
| 🙂 mid | solo agent |
| 🤯 big | **+ a dedicated Critic/Refiner support agent** — one draft → critique → refine pass |
| 🧠 galaxy | **dynamic fan-out** — context-relevant agents contribute; primary synthesizes; attribution shown |

### 4.1 Big brain's support agent — a NEW dedicated `Critic/Refiner` (decided)
The question was "is there an orchestrator agent or something more suitable?" — dug into
the roster:

- **Orchestrator** (`imports/packages/agents/orchestrator/agent.yaml`, `multi_agent.py`
  `OrchestratorNode`) — a terse workflow planner. Great to **coordinate** galaxy's
  fan-out; deliberately **anti-reflective**, so wrong to *be* the critic.
- **Evaluator** (`imports/packages/agents/evaluator/agent.yaml`) — closest posture
  (`listed:false`, `chat_policy:disabled`, `memory_scope:none`, frontier model
  `z-ai/glm-5.2` + `sonnet-4.6` fallback) and already the platform's agent-critic. But
  **score-only** — its persona disclaims "helping accomplish anything," so it can be the
  *critique* step but not emit an improved reply.
- **Auditor** — retrospective, audit-independent chronicler; wrong altitude for improving
  a live reply.

**Recommendation:** add ONE new backstage agent (`Critic`/`Refiner`), modeled on
Evaluator's posture (`listed:false`, `chat_policy:disabled`, `memory_scope:none`,
frontier model + fallback) but with a **generative contract**: read
`primary_reply + user_goal + context` → return a critique **and** an improved reply. This
is a genuine roster gap (the removed 2026-02 `judge`/`moderator` packages were redundant;
a critique-AND-refine role is not).

### 4.2 Build it as a THIN COMPOSITION — reuse, don't write new orchestration
All confirmed in `modules/workflows/nodes/multi_agent.py` / `modules/conversations/`:
1. **`_run_canonical_agent_turn(persist_conversation=False)`** — runs an ephemeral
   system-agent "thinking turn" and re-anchors cost rows to the parent conversation.
   Invoke the Critic through this: out-of-band (no operator-visible conversation),
   cost-attributed to the parent. Same path the Judge/Orchestrator/Participant nodes use.
2. **`reflection_node` + `quality_evaluation`** — already a draft→critique→refine skeleton
   (`evaluate_response_quality → should_retry_response → generate_improved_prompt →
   re-run`). Today the "critic" is the same primary agent self-correcting; **swap in the
   separate frontier Critic** and you get the requested topology with the control flow
   reused verbatim. Lowest-effort, highest-reuse path.
3. **`JudgeNode` + `system_agents.judge` cascade** — a drop-in critique step; point a
   `system_agents.critic` slug at the new agent so tenants can override/disable it.
4. **`collaborative-synthesis.yaml`** (platform workflow) — already encodes draft →
   multi-perspective critique → synthesis; callable as a subworkflow for **galaxy**.
5. Containment: cap the critique pass under `PromptBudgetManager` + the resolver's
   `max_iterations`.

**Big's flow:** primary drafts → Critic (`_run_canonical_agent_turn`, ephemeral) produces
critique+refine → **primary stays the voice and synthesizes** (coherence). Galaxy's
dynamic fan-out (agent_discovery selects K, parallel contribute, primary synthesizes,
attribution shown) is deferred to its own pass.

### 4.3 Still open for Phase 2
- New `system_agents.critic` cascade key vs overloading `system_agents.judge` (API-shape).
- Galaxy fan-out count K + relevance scoring; galaxy quota's storage home.

---

## 5. Cost, ceilings & gating — Q4 RESOLVED

Effort multiplies **tokens × latency × $** (hypothesis envelope, to calibrate from
telemetry: smooth ~0.3× · mid 1× · big ~3–5× · galaxy ~10–20×). Research across ChatGPT,
Claude, Perplexity, Poe, Gemini, Copilot shows a consistent stack: **tier unlocks a mode,
per-tier quota throttles the expensive one, cheap modes trend free, the single deepest
agentic mode stays gated even for payers.** Credit/points models (Poe, the OpenAI API)
collapse tier+quota into one spendable budget — the best fit for LaborForge, which already
has `PaymentGateService`, pay-gate cards, a credit/budget notion, `PromptBudgetManager`,
and session limits.

**The gating, per level:**

| Level | Dev | Prod |
|-------|-----|------|
| 🫠 smooth (~0.3×) | open | **free/open** — cheaper than default; gating it would be perverse |
| 🙂 mid (1×) | open | **free/open** (baseline budget) — today's behavior, default |
| 🤯 big (~3–5×) | open | **credit-metered, not plan-locked** — deducts from tenant balance via `PaymentGateService`; **small free monthly "taste"** for free/trial tenants (acquisition funnel), then the pay-gate card |
| 🧠 galaxy (~10–20×) | open | **stack all three** — plan-locked to top tier **+** credit-metered **+** per-tenant daily/weekly quota; lower tiers see disabled-with-reason + upgrade path |

**Dev** (`LABORFORGE_ENV=local/dev`): **all four open**, no pay-gate/credit charge — only
the hard ceilings apply (resolver scales `max_agent_iterations` within tenant
floor/ceiling; `PromptBudgetManager` + `max_turns`/`max_duration` cap galaxy). Wire the
resolver + **telemetry first** so prod prices are calibrated from real numbers, not the
hypothesis multipliers.

**Mechanism (reuse, don't build new):** effort→price via the `PaymentGateService` cost
resolver (extend cost-per-tool → cost-per-effort-level); galaxy plan-lock via existing
entitlement/pay-gate cards; hard containment via `PromptBudgetManager` + session limits as
the ceiling the resolver scales *within*. Cost/latency hint on the chip so galaxy is a
conscious spend.

---

## 6. Rollout & telemetry
- Phase 1 behind a **feature flag**, default **mid** (zero change until users reach for
  the chip).
- Telemetry per level (usage, realized cost, latency, thumbs) to **tune the ladder** and
  **calibrate prod prices** — the numbers above are hypotheses.
- Phase 2 only after Phase 1 is validated in the stack.

---

## 7. Decisions (resolved) + residual unknowns

**Resolved with the user / by research:**
1. **Instincts** — no existing optional-vs-core field → **add a new flag** (§3.4).
2. **Iteration ladder** — 6 / 25 / 50 / 100 confirmed as the start.
3. **Sticky** — chip remembers per conversation, default mid.
4. **Gating** — dev fully open; prod smooth/mid free, big credit-metered (+free taste),
   galaxy plan-locked + metered + quota (§5).
5. **Big's support agent** — new dedicated `Critic/Refiner`, thin composition of existing
   primitives (§4).
6. **Naming** — full meme on the chip; emoji 🫠 / 🙂 / 🤯 / 🧠.

**Residual unknowns (need the user or a stack check):**
- Big's free "taste" size + big/galaxy credit prices — **calibrate from Phase-1 dev
  telemetry**, not the hypothesis multipliers.
- Which concrete plan tiers exist and which is "top tier" for galaxy's plan-lock — needs
  the entitlement/plan model (install_posture axis + `PaymentGateService` rows).
- `PaymentGateService` is described as **placeholder mode** — confirm real credit
  deduction is live before big's metering can actually charge.
- Extending the cost resolver from cost-per-tool → cost-per-effort-level (and whether
  `output_key` is the right per-level discriminator) — needs a look at the resolver
  internals.
- `system_agents.critic` new key vs overload `system_agents.judge` — API-shape choice.
- Galaxy per-tenant quota storage — existing rate-limit table vs new counter.

---

## 8. Risks
- **Runaway cost** → hard ceilings + pay-gates + plan-gating.
- **Voice drift** → the keep-the-model decision (§3.3).
- **Multi-agent coherence** → primary-synthesizes; Phase 2 gets its own pass.
- **Latency surprise** → cost/latency hint on the chip.
- **Verification** → backend parts land in the planned big stack test.
