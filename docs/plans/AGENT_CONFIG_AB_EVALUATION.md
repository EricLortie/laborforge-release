# Agent-configuration A/B evaluation — proving config changes against capability targets

> Status: plan / next steps (2026-06-29)
> Owner: platform
> Related: [[CAPABILITY_EXPRESSION_SYSTEM]] (`docs/plans/CAPABILITY_EXPRESSION_SYSTEM.md`),
> `docs/architecture/INSTINCT_GUTCHECK.md`, `docs/architecture/INSTINCTS.md`

## TL;DR

We keep wanting to change agent **configurations** to cut cost or lift quality.
The first concrete case is the **summarizer** (can it do the same job for fewer
tokens?). Today we can *version* a config and *diff* it, but we cannot **prove**
a change is a win: there is no way to replay a fixed workload through the old vs
new config and compare **cost + correctness** side by side.

This doc proposes a small **offline A/B evaluation harness** that replays an eval
set through two agent-config versions, scores both (judge + cost ledger), and
writes the result as **capability evidence** so a promotion is gated on proof,
not a hunch. The summarizer token-reduction is **case #1**, not the framework.

This is deliberately a *write-up*, not a build. The point is to put the
measure-first path in the codebase before refactoring a critical workflow.

## Motivating case: the summarizer (and the trap to avoid)

The summarizer (`imports/packages/agents/summarizer/agent.yaml`) is an **agentic
workflow turn** that bundles ~10 judgments (summary, key_points, tags, sentiment,
intent, quality, escalation, audit-flag, revision, entities) into one
`create_summary` tool call. It runs **deepseek-v4-flash — already the Tier-2
background tier** — event-driven (5-min inactivity / post-RAG), not hot-path.

The obvious plan — "offload the cheap judgments to instincts" — **does not save
tokens here**, and saying so plainly is the whole reason to measure first:

- **No tier arbitrage.** The instinct rail resolves to the *same* background tier
  the summarizer already runs on. Moving a judgment from one `$0.10/M` call to
  another `$0.10/M` call saves nothing per token.
- **The bundled judgments are output-side, ~free.** sentiment/intent/tags add a
  few hundred *output* tokens to a call whose cost is dominated by *input*
  (agent scaffold + 18 tool schemas + content, paid once). Splitting them into
  separate reflexes makes each reflex re-pay its own scaffold → *more* total
  tokens across more calls.

The levers that **do** plausibly cut tokens are structural, with instincts as the
cheap **gating / routing** primitives — not as cheaper substitutes for the
bundled fields:

1. **Semantic pre-gate** — a tiny `duplicate`/`gonogo` reflex on *metadata only*
   (message delta since last summary, prior-summary digest) decides "enough new
   signal to re-summarize?" The cheapest token is the one never spent; today the
   gates are purely mechanical (inactivity, dedup reservation, backbone health).
2. **Slim the per-call surface + structured output** — return the summary as
   structured output instead of reasoning its way to a `create_summary` tool call
   (which is also the source of the "ran out of retries without calling the tool"
   failure), and pull escalation/routing/audit/entity tools *off* this call. Cuts
   input tokens on every run and kills a failure class.
3. **Reflex-driven routing ("loop in the right agent")** — run `router`
   (labels = specialist roles) / `gonogo` on the *short summary*, then dispatch
   label→specialist **deterministically** in code. Replaces a multi-round-trip
   agentic routing sub-dialogue and lets you drop discovery/task tools (feeds #2).
4. **Keep the cheap output fields bundled.** Splitting them is pure overhead.

**Every one of these is a bet** on cost↓ at quality-hold. We must not refactor a
launch-critical workflow on a bet. → we need the harness below.

## Where this sits: between two systems

| System | Answers | Status |
|---|---|---|
| **Capability Expression** (`CAPABILITY_EXPRESSION_SYSTEM.md`, `modules/models/capability_expression.py`) | *What* to measure + the maturity bar (`wired → proven_once → proven_reliable`); **cost is already first-class dynamic evidence** bound to a capability via `UnifiedCostRecord` | P0 shipped (static evidence), P1 (dynamic telemetry) in progress |
| **A/B config evaluation** (this doc) | *Whether* config B beats config A against that capability's metrics — the method that produces the evidence | **gap** |

The capability system defines the target and records the verdict; A/B evaluation
is the experiment that earns it. They compose: an A/B run is a structured way to
generate a `CapabilityMaturityRecord` evidence entry for a *candidate config*.

## What exists vs. the gap

| Piece | State | Gap for A/B |
|---|---|---|
| Entity versioning + workspaces (`version_service.py`: `compare_versions`, `deploy_version`) | ✅ versions + dev/staging/prod deploy | `compare_versions` is **config diff only** — no runtime metrics; no side-by-side run |
| Eval datasets + judge (`modules/models/evals.py`: `EvalDataset`/`EvalRun`/`EvalResult`; `modules/evals/judge.py`: `judge_response`, `judge_response_llm`) | ✅ golden cases, per-case scoring | single-config regression only; no "run A and B on the same set, compare". `judge_response_llm` exists but is not yet wired in |
| Cost telemetry (`unified_cost_service.py`, `UnifiedCostRecord`) | ✅ tokens + cost per agent/run/conversation | nothing reads it *for a paired A/B diff* |
| Agent impact (`agent_impact_service.py`: `measure_peer_impact_comparison`) | ✅ side-by-side **across different agents** | not same-agent-two-configs; consumption signals, not task correctness |

**The missing ~10%:** a harness that replays one eval set through two config
versions and emits a scored comparison → capability evidence. Everything it needs
already exists; it's glue, not green-field.

## Proposed harness (offline-first)

**Inputs:** `capability_id`, a baseline config ref `A` + candidate config ref `B`
(entity-version refs), an `EvalDataset` (golden inputs), and a judge config.

**Flow (deterministic replay, zero user impact):**
1. For each case: run the input through config `A`, then through config `B`.
2. Judge each output (`judge_response` / `judge_response_llm`, or — see open
   decisions — a cheap **instinct** as judge); read `UnifiedCostRecord` for each
   run's tokens + cost.
3. Aggregate per config: `pass@1`, cost/run, latency, and task-specific metrics
   (for the summarizer: escalation precision/recall vs a labeled set).
4. **Verdict:** `B` is promotable iff quality ≥ `A` within tolerance **and** cost
   materially lower (or the symmetric quality-win-at-equal-cost case).
5. Write the verdict as a `CapabilityMaturityRecord` evidence entry — rationale
   e.g. *"B: 49/50, $0.0008/run vs A 49/50 $0.0021 over 50 golden cases; promote"*
   — so the claim is evidence-backed, never a bare assertion.

**Modes:**
- **P0 — offline replay.** The summarizer fits perfectly: batch, structured
  judgeable output, and a corpus of past conversations to replay.
- **Later — live shadow / canary** (traffic-split with auto-rollback), gated by
  the autonomy spine. Out of scope for the first pass.

## The summarizer as case #1 — concrete

- **Capability:** `content.summarize` (defined in `capability_taxonomy.yaml`),
  plus a triage/route capability for the escalation path.
- **A** = current bundled config. **B** = pre-gate + structured-output +
  reflex-route config (the levers above).
- **Metrics:** tokens/run + cost (ledger); summary quality (judge over golden
  conversations); escalation precision/recall (labeled set); re-summary
  redundancy rate.
- **The three ratios that decide whether B even helps** (measure before building):
  1. **Per-call token split** — scaffold/tools vs content vs output. Scaffold-heavy
     → lever 2 wins; content-heavy → only lever 1 (skipping runs) helps.
  2. **Escalation rate** — low → lever 3 is mostly about *removing tools*, not the
     rare delegate.
  3. **Re-summary redundancy** — high → lever 1 (the pre-gate) is the jackpot.

If the harness shows B does not clear the bar, that is a *successful* outcome: we
avoided shipping a bet.

## Phasing

- **P0 — offline A/B replay harness.** Glue over versioning + `EvalDataset` +
  judge + cost ledger → a scored comparison report. No new infra.
- **P1 — evidence binding.** Write the verdict as a `CapabilityMaturityRecord`
  evidence entry; optionally gate `deploy_version(... production)` on a passing
  comparison.
- **P2 — summarizer golden suite + run case #1.** Build the labeled corpus, run
  A vs B, decide the refactor on evidence.
- **P3 (optional) — live shadow / canary** traffic-split with auto-rollback,
  autonomy-gated.

## Integration map

| Concern | Anchor |
|---|---|
| Config versions + compare/deploy | `modules/services/version_service.py` |
| Golden inputs + per-case results | `modules/models/evals.py` (`EvalDataset`/`EvalRun`/`EvalResult`) |
| Scoring | `modules/evals/judge.py` (`judge_response`, `judge_response_llm`) |
| Cost/token per run | `modules/services/unified_cost_service.py` (`UnifiedCostRecord`) |
| Evidence + maturity verdict | `modules/models/capability_expression.py` (`CapabilityMaturityRecord`) |
| Cheap judges / reflex routing | the instinct rail (`modules/services/instinct_service.py`, gutcheck) |
| Summarizer workflow under test | `imports/packages/agents/summarizer/agent.yaml`, `modules/tasks/summary_tasks.py`, `conversation-analysis.yaml` |

## Open decisions

- **Judge: heuristic vs LLM vs instinct.** `judge_response` is heuristic;
  `judge_response_llm` costs tokens. A neat option: use a cheap **instinct**
  (`shipit`/`onvoice`) as the A/B judge over the short summary — the gutcheck rail
  judging the configs. Recursion worth considering.
- **Replay corpus + tenancy.** If we replay real past `Summary` subjects, the
  replay must respect tenant isolation (memory RLS). Prefer a curated,
  tenant-scoped golden set over live data.
- **Promotion gate location.** Whether `deploy_version(... production)` should
  hard-require a passing A/B verdict, or just surface it.

## Honest caveats

- **Offline replay ≠ production.** Distribution shift is real; `proven_reliable`
  still needs the production-trace window the capability system already defines.
- **This is measurement infra, not a feature.** Its value is conditional on
  actually using it to gate changes — otherwise it's shelfware.
- **Don't let the harness itself get expensive.** Replaying a large corpus through
  two configs (and an LLM judge) burns tokens. Keep corpora small + curated and
  prefer cheap (instinct) judges.
- **The summarizer is already cheap-tier.** The win, if any, is *tokens per run*
  and *number of runs* — modest in unit cost, meaningful only at volume. The
  harness is what tells us whether the volume math actually pays for the
  refactor's complexity.
