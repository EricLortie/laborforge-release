# Capability Expression System

**Status:** refined plan (research pass complete). The model and boundaries are
fixed; phasing + the open decisions below are for ratification before build.

Grounded in five parallel research threads (4 codebase maps + 1 external survey),
all findings verified against the tree. Relates to:
`frontend/public/capability_census.json`, `imports/packages/platform/system/capability_taxonomy.yaml`,
`docs/audit/CAPABILITY_INVENTORY.md`, `docs/audit/ACCESS_CAPABILITY_MATRIX.md`,
`docs/architecture/AGENTIAL_AUTONOMY_GATING_SPINE.md`,
`docs/architecture/CAPABILITY_BASED_TOOL_RESOLUTION.md`,
[CONSOLE_SITE_CONTROL_CHANNEL.md](CONSOLE_SITE_CONTROL_CHANNEL.md), and the `/stats` codebase artifact.

---

## Why this exists

LaborForge's worth can't be read off any single metric. Line count says "big,"
runtime activity says "busy," host specs say "powerful" — **none says "this is what
the platform can reliably do."** The usual rulers (feature lists, PMF, LOC) don't
size an *unbounded, generative, multi-actor autonomous* system, because for this
class **"shipped" ≠ "works"**: shipped = wired; works = the agent reliably performs
when the backbone is up. (External research confirms this is *the* field-wide
failure mode — the MLTRL "valley of death," ~88% of agent projects never reaching
reliable production.)

This system expresses the platform's real capabilities by connecting the evidence
that, together, make a capability claim honest — as a **living, maintained** artifact.

## Headline finding: this is ~70–80% latent, not greenfield

The research overturned the original framing. The pieces largely **already exist**;
what's missing is the **maintained spine** that turns them from a hand-built
snapshot into a continuously-computed, evidence-bound verdict.

**Already built (verified):**
- **Vocabulary** — `capability_taxonomy.yaml` (~dozens of categories, **308 capabilities**),
  the single source of truth; mirrored in `modules/mcp/capability_inference.py`.
- **Declarations** — agents (`capabilities`), jobs (`required_capabilities` + `tool_policy`),
  tools (`ToolProfile`/`MCPDiscoveredTool.capabilities`), package manifests. Tool→capability
  inference is live (`capability_inference.py`).
- **A census snapshot** — `frontend/public/capability_census.json`: 25 domains, 308
  capabilities, a maturity axis (Shipped 256 / Partial 21 / Mature 27 / Dormant 4),
  a proven axis (Built 215 / Proven 90 / Unknown 3), an access matrix, and a `liveOverlay`.
- **Audit docs** — `docs/audit/CAPABILITY_INVENTORY.md` (BUILT-vs-PROVEN with live-confirmed
  numbers) + `ACCESS_CAPABILITY_MATRIX.md` (capability × public/user/agent).
- **Rich runtime telemetry** — `MCPToolCallLog` (per-tool success/error_type/duration_ms/`trace_id`),
  `WorkflowExecution` + `WorkflowMetricsSnapshot` (success rates, p50/p95/p99), `UnifiedCostRecord`
  (attributed cost), `AgentEvent`, `DegradationState`, throughput/rate metrics
  (`modules/api/public/metrics.py`, `modules/services/metrics/rates.py`).
- **A governance tie-in** — capabilities already key the **autonomy gating spine**
  (`OversightPolicyService`, keyed by `capability_taxonomy.yaml` ids per tenant/agent/region/env).

**Missing (the actual build):**
1. A **maintained capability registry + maturity verdict** — the census is a manual
   snapshot with a *binary* Built/Proven axis; there's no computed, evidence-bound,
   per-capability tier that refreshes.
2. **Evidence binding** — nothing yet joins capability → its tools → the runtime
   tables to *compute* a tier. (The signals exist; the aggregation doesn't.)
3. The **three-tier ladder** formalized (today's binary → wired/proven-once/proven-reliable).
4. **Surfacing** as a maintained readout (Console lens + `/stats` headline).

## The model — four evidence layers, one connective spine

A capability is only honestly expressible when these tie together:

1. **Substrate** — what the host *allows*. *Source: Console host telemetry (`appservice/hoststats.go`).*
2. **Built** — what *exists* in code. *Source: `/stats` artifact + structure counts + code→capability units.*
3. **Running** — what's *firing now* + *how reliably*. *Source: `MCPToolCallLog`, `WorkflowExecution`,
   `UnifiedCostRecord`, `AgentEvent`, `DegradationState`.*
4. **Proven** — per capability: **wired / proven-once / proven-reliable**, evidence from 2–3.
   *Source: this system — the maturity spine.*

The spine binds each capability to its static + dynamic evidence and produces a verdict.

## The maturity ladder (research-validated)

Maps onto **MLTRL** gates (ML-adapted Technology Readiness Levels), `pass@k`/`pass^k`,
SRE SLI/SLO, and SAE-style oversight posture. Each tier is a *gate* (evidence + threshold
+ oversight posture), not a vibe.

| Tier | Claim | Evidence gate | Threshold (calibrated, see caveats) | Oversight |
|---|---|---|---|---|
| **wired** | built, executes end-to-end ≥once off-prod | tools invoke + structurally-valid result; integration path exercised | ≥1 success; passes contract checks | never autonomous |
| **proven-once** | completes its real task on real data, measured | use-case golden suite passes; real success check (state change), not a demo | `pass@1` ≥ target on the suite | human-in-the-loop |
| **proven-reliable** | does it consistently in prod within an error budget | golden suite + repeated-trial consistency + a window of production-trace evidence + drift/rollback | `pass^k` ≥ SLO over k trials **and** rolling production SLI ≥ SLO over a window | may run autonomous-within-scope, monitored |

**Composition rule (from IRL/SRL):** a workflow's tier = the **minimum** of its
constituent capabilities **and** their integrations. Because per-step reliability
compounds (10 steps × 98% ≈ 82% end-to-end), a chain of proven-reliable steps is
**not** automatically proven-reliable — the chain must clear the bar *as a whole*.

**Reconcile with the census's two axes:** the census currently mixes *maturity*
(Shipped/Partial/Mature/Dormant = completeness) with *proven* (Built/Proven/Unknown =
exercised). This ladder is the **proven** axis, made evidence-bound and three-valued;
completeness stays a separate, orthogonal tag.

## Evidence-binding contract

Per capability: `capability_id → tools (via existing inference) → { static evidence, dynamic evidence } → tier`.

- **Static evidence** (layer 2): code locations / structure counts that implement it
  (MCP package, job, workflow, service, API) + tests present. Units already enumerable
  (52 MCP packages, 121 jobs, 72 agents, 314 services, 224 API modules).
- **Dynamic evidence** (layer 3), queryable **today**:
  - *exercised / reliability*: `MCPToolCallLog` success-rate + latency for the capability's tools
    over a window; `WorkflowExecution`/`WorkflowMetricsSnapshot` for workflow capabilities.
  - *cost*: `UnifiedCostRecord` attributed via agent/workflow.
  - *health*: `DegradationState` for the owning agents/ecosystems.
  - *trace*: `trace_id` correlation (Message → MCPToolCallLog → cost) — **multi-table join
    today; no single turn→tool→cost trace yet** (known observability gap). Early tiers use
    coarse per-tool success rates; reliability sharpens as tracing matures.

## Registry substrate (recommendation + open decision)

**Hybrid, building on what exists:**
- **Source of truth stays the YAML taxonomy** (`capability_taxonomy.yaml`) — versioned, auditable.
- **Add a computed maturity layer.** Two viable forms (OPEN DECISION — see below):
  - **(A) DB table** `CapabilityMaturityRecord` (capability × ecosystem × tier × evidence JSONB ×
    last_confirmed) — supports per-tenant maturity + an audit trail + per-request freshness.
  - **(B) Generated artifact** — evolve `capability_census.json` from a manual snapshot into a
    *generated* one (like `codebase_stats.json`), computed by a script/task from the evidence.
  - Likely both: a generated artifact for the public/headline read, backed by the table for
    per-tenant/live queries.
- **Instrumentation**: emit `capability_exercised(capability, ecosystem, success)` on tool/workflow
  dispatch → aggregate (Celery) → feed the maturity layer. (Raw signals already logged; this adds
  the capability-level rollup the runtime agent flagged as missing.)

## Surfacing

- **One backend seam, two surfaces.** Add a `capabilities` group to `/api/public/stats`
  (`resolve_public_platform_stats`): the Console Overview already consumes that `_flat` map
  (`appservice/stats.go` → `app.go` `Stats()`) and `PublicStatsPage` already renders metric
  groups — so a 4th Console lens (beside Host/Activity/Platform) and a `/stats` capability
  headline both light up from it. Optional later: `/console/capabilities` on the control channel.
- **Governance reuse.** The same registry feeds the autonomy gating spine (capabilities already
  key `OversightPolicyService`), so maturity ("can it?") and oversight ("may it, unattended?")
  share one vocabulary — a strong reason to make the registry first-class.

## Honest caveats (from the external survey — do not manufacture consensus)

- **No agreed numeric thresholds for "reliable."** The "nines" heuristics are commentary, not
  standards. Per the project's *no-invented-numerical-defaults* rule, thresholds come from
  `cascading_config`, calibrated to our own baseline — never hardcoded.
- **`pass^k` is emerging, not standardized**; choice of k is unsettled.
- **Benchmark scores don't transfer** — a public-benchmark number is not proof for our deployment;
  the use-case golden suite is the authority.
- **No standard for multi-agent / orchestration reliability** — the compounding math is sound,
  a measurement standard is absent; express orchestration reliability separately, proven-as-whole.
- **Don't define a top rung you can't evidence** (SAE L5 still doesn't exist after a decade).
- **The valley-of-death is the point** — the value of the ladder is *forcing* the
  wired→proven-once→proven-reliable gates to be explicit, the exact step teams skip.

## Open decisions (for ratification)

1. **Registry substrate:** DB table, generated artifact, or both (recommendation: both)?
2. **Tenant scope:** platform-wide maturity, per-ecosystem, or both?
3. **Maturity vs completeness:** keep both axes (recommended) or collapse?
4. **Thresholds + window + k:** the `cascading_config` keys + defaults to calibrate.
5. **Build vs reuse the census:** evolve `capability_census.json` into the generated artifact, or new?

## Phasing

- **P0 — spine.** Formalize the 3-tier ladder + evidence-binding contract; pick the substrate;
  seed from the existing taxonomy + census (static evidence first). Honest, coarse, maintained.
- **P1 — dynamic binding.** `capability_exercised` instrumentation + aggregation → bind
  `MCPToolCallLog`/`WorkflowExecution` evidence → compute `wired`/`proven-once`.
- **P2 — surface.** `/api/public/stats` capabilities group → Console lens + `/stats` headline.
- **P3 — reliability + orchestration.** `pass^k`/SLO over windows for `proven-reliable`; deepen as
  trace correlation matures; express workflow/orchestration tiers (composition rule).

> **Downstream consumer:** [AGENT_CONFIG_AB_EVALUATION.md](AGENT_CONFIG_AB_EVALUATION.md)
> proposes an offline A/B harness that replays a workload through two agent-config
> versions and writes the cost+quality verdict back as `CapabilityMaturityRecord`
> evidence — i.e. a structured way to *earn* a tier for a candidate config (first
> case: the summarizer token-reduction).

## Integration map (verified anchors)

| Concern | Location |
|---|---|
| Vocabulary | `imports/packages/platform/system/capability_taxonomy.yaml`; `modules/mcp/capability_inference.py` |
| Census / audits | `frontend/public/capability_census.json`; `docs/audit/CAPABILITY_INVENTORY.md`; `docs/audit/ACCESS_CAPABILITY_MATRIX.md` |
| Declarations | agent/job/package YAML; `Agent.capabilities`, `JobTemplate.required_capabilities`, `ToolProfile`/`MCPDiscoveredTool.capabilities` |
| Runtime evidence | `MCPToolCallLog`, `WorkflowExecution`/`WorkflowMetricsSnapshot`, `UnifiedCostRecord`, `AgentEvent`, `DegradationState` (`modules/_models_core.py`) |
| Metrics endpoints | `modules/api/public/metrics.py`; `modules/services/metrics/rates.py`; `modules/api/public/status.py` (`resolve_public_platform_stats`) |
| Capability API | `modules/api/tool_capabilities.py` (taxonomy/tools/patterns/refresh) |
| Governance | `docs/architecture/AGENTIAL_AUTONOMY_GATING_SPINE.md` (`OversightPolicyService`); `AgentMCPPermission`, `EcosystemToolApprovalRule` |
| Surfaces | Console `cli/internal/appservice/{stats,snapshot,hoststats}.go` + `cli/desktop/app.go`; `frontend/src/pages/PublicStatsPage.tsx`; `/api/public/stats`, `/api/public/stats/codebase` |
