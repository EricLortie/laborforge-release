# Instinct gutcheck — plan

> Status: plan (branch `claude/instinct-gutcheck`, 2026-06-29)
> Owner: platform
> Builds on: the instinct rail (`modules/services/instinct_service.py`,
> `instinct_contracts.py`) and the `consult_instinct` MCP tool. See
> [[project_instinct_agents]] / `docs/architecture/INSTINCTS.md`.

## Summary

A **gutcheck** runs a curated/selected set of instincts (the constrained reflex
agents) against one target — an agent's output, a decision, a draft, a policy —
and returns a **panel of verdicts**. It's an on-demand reflex battery: "run my
gut on this." Agents control it (pick the instincts or a profile); it is
configurable from seeding through runtime; and it is tenant-scoped and
cost-attributed correctly across ecosystems.

This is **not** a new agent class and **not** a per-turn-on-everything hook
(that would be the wasteful trap). It's a deliberate, granted, on-demand
capability layered on the existing per-instinct rail.

## Goals / non-goals

**Goals**
- Agents can run a panel and **select which instincts** to include (explicit
  slugs or a named profile), and **discover** what's available to them.
- Configurable: profiles + caps are data, **seeded** with sensible defaults and
  **overridable per-ecosystem** via cascading config (ecosystem → admin →
  default).
- Multi-tenant safe: an agent only ever sees/runs instincts its ecosystem can
  access; only judges data it owns; cost is attributed to and gated by the
  **caller's** ecosystem.
- Efficient: parallel cheap-tier calls, result caching, curation — not 9× waste.
- Exists end-to-end: **seed → service → MCP tools → REST API → (frontend)**.

**Non-goals**
- No automatic per-turn panel. No new agent type. No change to single
  `consult_instinct` semantics. Frontend UI is a later phase, not P0.

## Concept & agent UX

Two granted MCP tools on the `agent_control` server (next to `consult_instinct`):

- `list_instincts()` → the instincts the **caller's ecosystem** can use, each
  with `{ slug, kind, description }`, plus the available gutcheck `profiles`.
  This is the discovery half of "select the instincts."
- `gutcheck(target, instincts?: string[], profile?: string)` → runs the panel
  and returns `{ verdicts: [{ slug, kind, ok, verdict, latency_ms, error? }],
  cached: bool, ran: n, skipped: [...] }`.
  - `instincts` — explicit selection (validated against availability).
  - `profile` — a named set (e.g. `output-quality`). If neither is given, the
    ecosystem's **default profile** is used.

Typical agent flow: `list_instincts()` to see options → `gutcheck(target,
instincts=[...])` or `gutcheck(target, profile="output-quality")`.

## Architecture

### Service: `GutcheckService` (thin orchestrator over the instinct rail)
`modules/services/gutcheck_service.py`:
1. Resolve the **available** instinct set for the caller ecosystem (see Security).
2. Resolve the **selected** set = explicit `instincts` ∩ available, or
   `profile`'s slugs ∩ available, or the default profile. Reject (clear error)
   any requested slug not in the available set; cap the count (config).
3. Run the selected instincts **in parallel** (`asyncio.gather` /
   `asyncio.to_thread` over the existing `invoke_instinct`), each with the
   caller context.
4. **Cache** per `(caller_ecosystem_id, instinct_slug, instinct_version,
   input_hash)` → verdict; skip instincts whose verdict is cached & fresh.
5. Aggregate into the panel result; emit one `gutcheck_invoked` timeline event
   (plus the per-instinct `instinct_invoked` events the rail already emits).

Per-instinct purity is preserved (each verdict is a real independent reflex),
which is exactly what makes "select the instincts" meaningful.

### Availability & security (cross-ecosystem)
The available instinct set for ecosystem `E` =
`{ agents where is_instinct AND ( is_platform_agent (system-agent cascade to all
ecosystems, except the "Admin Agent" exclusion) OR ecosystem_id == E ) }`,
filtered through the **same agent-availability rules** the rest of the platform
uses (don't invent a parallel access path). Consequences:
- An agent in ecosystem A **cannot** select or run a tenant instinct owned by
  ecosystem B — requesting it returns "not available", never executes.
- The target data is whatever the caller supplies/has access to in its own
  ecosystem — the gutcheck adds no new data reach.

### Cost attribution & gating (the cross-eco decision)
Today `invoke_instinct` runs `call_context(ecosystem_id=eco_id)` where `eco_id`
is the **instinct's** home ecosystem (admin, for platform instincts). For a
tenant's gutcheck that would silently bill the platform and bypass the tenant's
budget. **Decision:** gutcheck attributes cost to and gates on the **caller's**
ecosystem. Implementation: extend `invoke_instinct` to accept an optional
`billing_ecosystem_id` / caller context so `call_context` uses the consumer
ecosystem (with `is_platform_agent_call` still true for platform instincts), and
the call is subject to the caller's autonomy/budget gate
([[project_autonomy_gating_spine]]). A gutcheck of N instincts = N gated LLM
calls; the per-gutcheck cap (config) bounds the blast radius. Health: if the
backbone is down, instincts fail gracefully per-verdict (the panel returns
errors, not an exception).

### Profiles (seeded + cascading-config)
Named instinct sets resolved ecosystem → admin → default:
- **Seed default** in the platform package (a `gutcheck_profiles.yaml`), e.g.
  `output-quality: [shipit, onvoice, gatekeeper, sentiment]`,
  `decision: [gonogo, gatekeeper]`, `full: [all]`.
- **Runtime override** via `ecosystem.settings.gutcheck_profiles` (+
  `gutcheck_default_profile`). New settings keys must be added to
  `SETTINGS_TO_SYNC` ([[feedback_ecosystem_settings_whitelist]]). Resolution
  goes through `cascading_config`.

### Result caching
Keyed by `(caller_ecosystem_id, instinct_slug, instinct_version, sha256(input))`.
Backed by Redis (preferred) or a small table; short TTL + invalidate when the
instinct agent version changes. Makes re-running a gutcheck on unchanged input
free and keeps the panel cheap.

### Config knobs (cascading_config — no invented numeric defaults)
- `gutcheck_profiles` (map) and `gutcheck_default_profile` (string).
- `gutcheck_max_instincts` — cap per call (from config; `None` = no cap).
- `gutcheck_cache_ttl_seconds`.
- Tier: reuse the instinct rail's existing cheap-tier resolution; no new model
  hardcoding (per the never-hardcode-models rule).

## Surfaces — seeding → runtime

| Layer | What | Where |
|---|---|---|
| **Seed** | default `gutcheck_profiles.yaml`; grant the `gutcheck` + `list_instincts` tools (bump the relevant `job.yaml` + `_seed_jobs`, as `consult_instinct` was granted to delegator/general-coordinator) | `imports/packages/platform/...`, job packages |
| **Service** | `GutcheckService` (availability, selection, parallel run, cache, aggregate) | `modules/services/gutcheck_service.py` |
| **Agent tools** | `list_instincts`, `gutcheck` | `modules/mcp_servers/agent_control/server.py` (+ tool YAML + capability) |
| **REST API** | `GET /api/instincts` (available set for the eco), `POST /api/instincts/gutcheck` | `modules/api/` |
| **Frontend** (P1) | a GameTheme "gutcheck panel" — pick instincts/profile, run on an agent/output, show verdicts | `frontend/src/...` |

## Efficiency & future optimization (P2 — deferred, with trigger)
P0 is **parallel per-instinct calls + result cache + curation** on the cheap
tier — preserves reflex purity and the select-instincts UX. Two further
optimizations were scoped:
- (a) a **single multi-lens call** mode (one prompt, all selected contracts →
  array of verdicts) for ~1/N cost; and
- (b) **prompt-prefix caching** by restructuring the per-instinct prompt so the
  shared target is a `cache_control` prefix and the per-instinct
  persona/directive comes after (calls 2..N get an input discount).

**Decision (2026-06-29): both are deferred, not built for launch.** Rationale:
- (a) sacrifices the **per-instinct purity** the whole design rests on (each
  verdict being an independent reflex is what makes "select the instincts"
  meaningful) and complicates contract validation (one call must satisfy N
  heterogeneous output contracts).
- (b) requires reordering the prompt inside `invoke_instinct`, which changes
  behaviour for the **entire reflex rail** — every `consult_instinct` call, not
  just gutcheck — for a discount that is marginal while targets are small (the
  shared, cacheable prefix is the target, which is typically short). Touching
  the shared rail for unproven benefit right before launch is the wrong trade.

Neither is justified by a **measured** cost problem. **Trigger to revisit:** when
cost telemetry ([[project_cost_accuracy_provider_reported]] / the cost ledger)
shows gutcheck panels are a non-trivial line item — concretely, panels routinely
running many instincts over large shared targets and dominating cheap-tier spend.
At that point, prefer (b) (preserves purity) and gate the prompt restructure
behind a flag so the rest of the reflex rail is unaffected until proven.

## Declared tool catalog — canonical source (gotcha)
An MCP server's tool catalog is **declared** in two places that must not drift:
- **Canonical (seeds the DB):** `imports/packages/mcp_servers/<slug>/server.yaml`
  → `capability_metadata.mcp_tools`. This is what `seed_mcp_definitions` reads
  into `MCPServerDefinition.capability_metadata`. **A new tool MUST be added
  here** or the declared catalog (read by `contract_audit` and integrity
  reporting) goes stale.
- **Reference only:** `imports/packages/platform/system/tools/internal/<slug>.yaml`
  is consumed for package-stats counting + audit fallback, **not** for seeding.
  Editing it alone does nothing to the DB.

Runtime tool *availability* is independent of both — internal servers introspect
the live `@mcp_tool` decorators in `modules/mcp_servers/<slug>/server.py`. So a
stale declared catalog never blocks a tool from running; it only makes the
declared/audit metadata wrong. Keep all three (canonical YAML, reference YAML,
server.py) in sync when adding tools.

## Phased implementation (the commits after this plan)
1. ✅ **This doc** (commit 1).
2. ✅ **Service + cache + profile resolution** (`GutcheckService`, cascading
   `gutcheck_profiles`, result cache) + `invoke_instinct` caller-ecosystem
   attribution + unit tests (`tests/unit/services/test_gutcheck_service.py`, 29
   deterministic tests).
3. ✅ **MCP tools** `list_instincts` + `gutcheck` (agent_control) + tool YAML +
   job grant bump (delegator + general-coordinator, 1.1.0 → 1.2.0). `_seed_jobs`
   cuts the new JobRelease on next seed.
4. ✅ **Seed** default `gutcheck_profiles.yaml` + `SETTINGS_TO_SYNC` whitelist
   entries (`gutcheck_profiles`, `gutcheck_default_profile`,
   `gutcheck_max_instincts`, `gutcheck_cache_ttl_seconds`).
5. ✅ **REST API** `GET /api/instincts`, `POST /api/instincts/gutcheck`
   (`modules/api/instincts.py`, mounted in `runtime/api.py`).
6. ✅ **Frontend** gutcheck panel (GameTheme) — `frontend/src/pages/GutcheckPanel.tsx`
   + `frontend/src/api/instincts.ts` + route + render test (PR #1406, merged).
7. ⏸️ **P2 single-call / prefix-cache optimization — deliberately deferred.** See
   "Efficiency & future optimization" below for the trigger.

> **As-built note (2026-06-29):** P0 is complete end-to-end (seed → service →
> MCP tools → REST). The `instinct_version` cache token is the instinct agent's
> `updated_at` (changes invalidate the cache). The result cache is fail-soft:
> with Redis down, every instinct simply runs. Per-instinct purity is preserved
> (each verdict is an independent `invoke_instinct` call). A panel of N instincts
> is N gated cheap-tier calls, bounded by `gutcheck_max_instincts` and a hard
> fan-out ceiling of 8 parallel workers.

## Resolved decisions (2026-06-29)
- **Cost attribution → the CALLER ecosystem.** Gutcheck (and the per-instinct
  calls it makes) bill and gate on the consuming tenant's autonomy/budget, not
  the instinct's platform home. Requires the `invoke_instinct` caller-eco
  attribution change.
- **Grant → same as `consult_instinct`** (delegator, general-coordinator). Add
  the gutcheck tools to those jobs' grants (versioned `job.yaml` bump +
  `_seed_jobs`); broaden later if needed.
- **No "run every instinct" profile.** Only named profiles or explicit
  selections — no `full`/all. Keeps panels curated and discourages the wasteful
  pattern. (`gutcheck_max_instincts` still caps explicit selections.)
