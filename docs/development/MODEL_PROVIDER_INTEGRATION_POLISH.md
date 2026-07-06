# Model & Provider Integration — Polish & Per-Invocation Tiering Plan

**Status:** Proposed (2026-06). Foundation-first; new capability last.
**Owner:** TBD. **Driver:** a mid-2026 cost/usage audit of the live stack.

## Why this exists

A live audit surfaced that **82% of LLM spend is one implicit decision** — every
agent defaults to the premium tier. From the stack's own data:

| Model | Blended $/Mtok (actual) | Agents on it | Share of LLM spend |
|---|---|---|---|
| `deepseek-v4-pro` | $0.67 | 54 | ~82% |
| `claude-sonnet-4.6` | $3.60–4.70 | 1 | ~11% |
| `deepseek-v4-flash` | $0.10 (**6.6× cheaper**) | 6 (summarizer) | ~7% |

The ambient fleet's work is ~**10:1 input:output** (read context → emit a short
journal/check-in/post) — a profile that fits a cheap "flash" tier, which the
summarizer already proves produces quality output here. The right lever is to
let **the work pick the model tier** instead of statically pinning every agent
to premium. Implementing that cleanly first requires fixing three pre-existing
fragilities the audit exposed. **Foundation before feature.**

## Goals

1. One model-resolution path; one canonical model-id form; one authoritative
   pricing/capability catalog.
2. A **per-invocation model/provider override**: a caller (job/task/workflow)
   recommends a tier; an agent-level setting decides whether to honor it;
   existing health-aware fallback still protects it.
3. Everything declarable **from seeding onward** (job tier, agent override
   policy live in YAML).

## Non-goals

- Reassigning which models specific agents use — that's a config decision for
  *after* the foundation lands (and requires sign-off; the platform forbids
  unilateral DB model changes).
- Naming/choosing new external models. This plan is provider-agnostic; tiers map
  to whatever the catalog offers.

## Current-state map (grounded)

- **Resolver:** `modules/providers/unified_model_resolver.py::UnifiedModelResolver`
  resolves capability→(provider, model) via a priority **candidate chain**
  (`AGENT → ECOSYSTEM_PRIMARY → ECOSYSTEM_FALLBACK → ADMIN_PRIMARY →
  ADMIN_FALLBACK → PROVIDER_DEFAULT`) with health-aware fallback
  (`is_healthy`/`health_score`). Its docstring states it **replaces** the legacy
  `ModelResolver` + `provider_rules`.
- **But the legacy is still live:** `modules/providers/model_resolver.py`
  (4-tier `ModelResolver`) and `provider_rules.py` are still referenced across
  ~30 files (some legitimately for the `resolve_model_name` prefix helper, some
  the old 4-tier). The cutover is unfinished.
- **Model-id format is inconsistent in live data:** agents store the bare form
  (`deepseek-v4-pro`); seed YAML / ecosystem config / catalog use the prefixed
  form (`deepseek/deepseek-v4-pro`). Live `unified_cost_records` contain **both**
  for the same model, splitting cost attribution. PR #717 made the *validator*
  match either, but stored values are still mixed.
- **Three overlapping model catalogs:** `provider_models` (3,385 rows, rich
  schema — `input_price_per_1k_tokens`, `context_window`, `supports_function_calling`…),
  `model_pricing_data` (**0 rows, empty**), `provider_model_snapshots` (21,602
  rows but `raw_discovery` is `{source}`-only, no pricing/context).
  `sync_model_pricing` (twice-daily beat) **skips entirely unless OpenRouter is
  configured** and writes `ProviderModel`, not `model_pricing_data`.
- **Per-invocation override:** does **not** exist. The workflow agent-call node
  (`modules/workflows/nodes/agents.py`) and the conversation path resolve the
  model from config only.
- **Useful precedent:** `conversation_rules` already carries per-invocation
  *tool* overrides (`tool_allowlist`, `tool_choice`) — a model recommendation is
  the same shape. `agent.settings` (JSON) exists as a home for an override gate.

---

## Phase 1 — Foundation: consolidate to one resolver

**Problem:** two resolution systems co-exist; adding any new tier means adding it
twice and divergence risk.

**Plan**
1. Audit the ~30 call sites referencing `model_resolver.ModelResolver` /
   `provider_rules`. Classify each as (a) legacy 4-tier resolution, or (b) the
   `resolve_model_name` prefix helper (legitimate).
2. Migrate all (a) sites to `UnifiedModelResolver`.
3. Fold the prefix helper into the unified resolver (or keep it as a thin,
   clearly-scoped normalization utility the unified resolver owns).
4. Delete the legacy 4-tier `ModelResolver`; update `model-flow-architecture.md`.

**Files:** `unified_model_resolver.py`, `model_resolver.py` (remove),
`provider_rules.py`, `litellm_unified.py`, `agents/factory.py`,
`api/conversations.py`, the ~30 call sites; `tests/unit/providers/*`,
`tests/unit/services/test_agent_service_model_resolution.py`.

**Acceptance:** capability→model resolution flows through `UnifiedModelResolver`
only; legacy 4-tier removed; prefix normalization happens at exactly one place;
existing resolver tests green + a regression test asserting single-path.

**Risk:** core chat path — phase behind tests; no behavior change intended.

---

## Phase 2 — Foundation: one canonical model-id form

**Problem:** bare vs prefixed model ids diverge across seed/DB/resolver/ledger,
splitting cost attribution and forcing the #717 dual-match to be load-bearing.

**Plan**
1. **Decide the canonical stored form** (see Open Decisions). Recommended:
   store **native/bare** in `agent.model` + ecosystem config, and prefix to
   `provider/model` at **exactly one boundary** — the litellm call
   (`_add_provider_prefix`) — matching the intended design.
2. Normalize at the write boundary (`yaml_seeder`, `agent_service`) so seeds and
   API writes always store the canonical form.
3. Backfill existing rows (`agents.model`, ecosystem `model_config`) to canonical.
4. Make the cost callback log the canonical form so `unified_cost_records` stops
   splitting one model across two `model_name` values.

**Acceptance:** one stored form everywhere; cost rows report one `model_name`
per model (fixes the attribution split); #717's dual-match becomes
belt-and-suspenders, not required. Migration is autogenerate + a data backfill
(run from a non-worktree checkout — see repo migration rules).

**Risk:** data backfill — verify against a snapshot; idempotent.

---

## Phase 3 — Issue: one authoritative, populated pricing/capability catalog

**Problem:** pricing/context live (or should) in `provider_models`, but a redundant
empty `model_pricing_data` and a shallow `provider_model_snapshots` muddy the
picture, and the refresh is silently gated on OpenRouter config. Tier and budget
decisions — and accurate per-token cost math — have no reliable basis. (Connects
to the ~30× cost-attribution undercount flagged separately.)

**Plan**
1. Designate **`provider_models`** the single authoritative catalog (richest
   schema). Confirm `sync_model_pricing` populates its pricing/context and runs
   when OpenRouter is configured; verify prices are live, not stale YAML seed.
2. Retire or clearly re-scope `model_pricing_data` (empty/redundant) and
   `provider_model_snapshots` (discovery-only, or enrich `raw_discovery`).
3. Expose a small helper: `get_model_economics(provider, model) ->
   {input_price, output_price, context_window, supports_tools}` reading the
   authoritative catalog — used by tiering (Phase 5) and budget caps.

**Acceptance:** one catalog with live pricing + context + tool-support per model;
a resolver/budget call can read real prices; sync verified to populate (not skip)
when credits/keys are present.

**Risk:** low (additive + cleanup); depends on an OpenRouter key for live refresh.

---

## Phase 4 — Feature: per-invocation model/provider override

**Problem:** the work can't tell the agent which tier to use; tiering is impossible
without it.

**Plan**
1. Add `CandidateSource.REQUEST` at **priority 0** (above `AGENT`) in
   `UnifiedModelResolver`. When the invocation context carries a recommended
   provider/model **and** the agent's policy allows it **and** the candidate is
   healthy → use it; else fall through the existing chain (so a down override
   degrades gracefully — resilience preserved).
2. **Carrier:** thread the recommendation through the invocation context —
   `conversation_rules` (precedent), task `input_data`, and the workflow
   agent-call node params → into the resolver.
3. **Agent gate:** `agent.settings.model_override_policy` ∈
   `{allow, deny, allowlist:[…]}`. Default per Open Decisions.

**Acceptance:** a caller can recommend a model; an `allow` agent honors it; a
`deny` agent ignores it; an unhealthy override falls back to the agent default;
`UnifiedModelResolver` remains the single resolution path. Unit tests for each
branch.

**Risk:** medium — touches the resolver core; covered by Phase 1's single-path +
tests.

---

## Phase 5 — Feature: job-level model tier, seeded

**Problem:** the recommendation needs to originate from the *work*, declaratively,
from seeding.

**Plan**
1. Add `model_policy` / `tier` to `job.yaml` (e.g., `tier: routine` |
   `premium`). Tier→model resolved either by a fixed map or as a capability hint
   against the Phase 3 catalog (see Open Decisions).
2. Job-assignment → scheduled `Task` → agent invocation carries the job's tier as
   the Phase 4 recommendation.
3. `agent.yaml` declares `model_override_policy` → `agent.settings`.
4. Seed-time validation (analyzer): unknown tier / disallowed override flagged.

**Acceptance:** a job seeded `tier: routine` causes its agent invocations to run
on the cheap tier *when the agent allows*; verified end-to-end from a reseed.

**Risk:** low (additive seed schema) once Phase 4 lands.

---

## Sequencing

```
Phase 1 (consolidate) ─┐
Phase 2 (model-id)    ─┴─► Phase 3 (catalog) ─► Phase 4 (REQUEST tier) ─► Phase 5 (job tier)
   foundation              issue                 feature                  feature
```

Phases 1–2 are independent and can land in parallel. Phase 3 enables catalog-based
tiering in Phase 5. Phase 4 depends on Phase 1 (single resolver).

## Open decisions (need sign-off before Phase 2 / Phase 4 / Phase 5)

1. **Canonical model-id form:** bare-native + single prefix step *(recommended,
   least churn)*, or prefixed everywhere.
2. **Default `model_override_policy`:** `allow` for system/worker agents +
   `deny` for public/branded agents *(recommended)*, or global default.
3. **Tier→model mapping:** fixed map (`routine→flash`, `premium→pro`) *(simple)*,
   or capability hint resolved against the Phase 3 catalog *(flexible; needs
   Phase 3)*.

## Validation discipline

Each phase ships behind tests; the ambient-fleet model change that motivated this
is **out of scope** until the foundation lands and the tier mechanism is proven
(pilot flash on a worker subset, compare output, then roll out — the data
decides, not assumptions).
