# Resource Governance Modernization Plan

**Status**: Phases 1 + 2 shipped; Phase 6 backend (lifecycle discipline) in flight
**Owner**: Platform team
**Started**: 2026-05-17
**Target**: Launch-ready by Phase 4

| Phase | Status | PR |
|---|---|---|
| 1.1 Default-enable budgets | ✅ Shipped | #339 |
| 1.2 Reservation/Settle API | ✅ Shipped | #339 |
| 1.3 graph_executor pre-flight check | ✅ Shipped | #339 |
| 1.4a Redis-backed reservation store | ✅ Shipped | #340 |
| 1.4b/c Hold across LLM call | ✅ Shipped | #340 |
| 1.5a EcosystemSpendToday query | ✅ Shipped | #340 |
| 1.5b `budgets.forecast_within_caps` integrity check | ✅ Shipped | #340 |
| 2.1 Independent provider recovery probe | ✅ Shipped | #341 |
| 2.2 DegradationState lifecycle cleanup | ✅ Shipped | #341 |
| 2.3 Structured `failure_category` enum | 🟡 Deferred (needs migration; not in worktree) | — |
| 2.4 Universal `requires_providers` exemption (additive form) | ✅ Shipped | #341 |
| 2.5 Probe model-id composition + null-model handling | ✅ Shipped | #343 |
| 6.1 `modules/lifecycle/` vocab + SaveTimeValidator registry | ✅ Shipped | #345 |
| 6.2 Wire agent model validator + escalate integrity checks | ✅ Shipped | #345 |
| 6.2.1 Empty-catalog guard on breaker liveness check | ✅ Shipped | #349 |
| 6.3 Probe → breaker recovery link + record_probe_result | ✅ Shipped | #350 |
| 6.4 Credit-pause UX in chat handler | ✅ Shipped | #353 |
| 6.5 Probe budget cap + admin halt observability | ✅ Shipped | #352 |
| 6.6 Theme primitives (StatusPill, EntityHealthDetail, etc.) | 🟡 In flight | #354 |
| 6.7 Compose dashboard + RequiresOperatorAction queue | ⏳ | — |
| 7.0 Seed-time deterministic catalog + snapshot bootstrap | 🟡 In flight | this PR |
| 3 Activate Judge / auto-flag / audit | ⏳ | — |
| 4 Showcase ecosystems | ⏳ | — |
| 5 Productize | ⏳ | — |

This document is the canonical plan for migrating LaborForge's resource
governance stack from "Frankenstein of three design philosophies" to
"the cleanest autonomous-agent governance stack in the category."

It survives across sessions: if work resumes in a new conversation,
this is the starting point.

## Background

Post-2026-05-17 audit surfaced that LaborForge has eight independent
governance layers (seeding gate, activity control, Osprey verdicts,
task execution guard, quota manager, provider circuit breakers, budget
enforcement, threshold monitor) built from three competing design
philosophies:

- **Honor-system compliance overlay** (action points, self-assessment,
  validator agents) — designed for human-driven AI tools needing
  governance ceremony for the CISO. Validation disabled by default;
  the gating layer is largely vestigial.
- **Industrial control systems** (concurrency slots, per-agent quotas,
  stale-reset janitor for deadlock recovery, per-action-type rate
  limit dicts) — overspecified, deadlock-prone defaults, exempts most
  actions as "nested" because the strict model is unworkable in
  practice.
- **SRE telemetry** (circuit breakers, threshold monitors, hysteresis,
  per-tenant scoping, graceful per-category degradation) — well-built,
  multi-tenant-aware, the right pattern, should grow into the primary
  governance layer.

The real-$ enforcement layer (`BudgetEnforcementService` + `EcosystemBudget`)
is the strongest signal in the stack but is **opt-in by default** and
**post-hoc** (blocks on cumulative-spend-already-exceeded, not pre-flight
estimation). This is upside-down: the strongest layer is dormant; the
weakest layer (synthetic points) is the only one actually running.

The plan below makes real-$ the primary gate, fixes the recovery
chicken-and-egg locks, and re-activates the underused capabilities as
demos / dashboards rather than dropping them.

## Guiding principles

1. **Real $ is the primary gate.** Synthetic currency (action points)
   is observational and used for internal agent economies, not as the
   primary blocker.
2. **Pre-flight estimation + reservation/settle** for every spend
   path. Mirror the existing image-gen `_ensure_image_generation_priced`
   pattern.
3. **No chicken-and-egg recovery locks.** Recovery probes must run
   independently of gated agent activity.
4. **Multi-tenant fairness.** Per-tenant scoping for circuits, budgets,
   and concurrency; one tenant's runaway must never starve another.
5. **Defense in depth, not redundant enforcement.** Each layer gates
   on a different real signal; failures in one don't bypass the
   others.
6. **Preserve breadth, hide complexity.** Keep the comprehensive
   capability surface (profiles, modes, per-action-type dicts) but
   default to the simple path; expose advanced controls only in
   "advanced" UI.
7. **Wire what's already built before adding more.** The honor
   system, judge validator, audit sampling, per-action limits exist
   but aren't exercised. Make them visible and testable in demo
   ecosystems before considering removal.
8. **Every decision is auditable.** Every gate trip, every reservation,
   every settle has a row with a reason and lineage.

## Phase 1 — Make real $ the primary gate (1-2 weeks)

**Goal**: Real-$ enforcement is on by default and pre-flight, not opt-in
and post-hoc.

### Phase 1.1 — Default-enable EcosystemBudget [THIS PR]

- Flip `BudgetEnforcementService.get_or_create_budget` default from
  `enabled=False` to `enabled=True` with sane caps read from
  `honor_system_config.yaml` (rather than the current "unlimited /
  no caps").
- Update `honor_system_config.yaml` `cost_budgets` defaults:
  - `enabled: true`
  - `default_daily_budget_usd: 10.00`
  - `default_monthly_budget_usd: 100.00`
  - `default_daily_alert_threshold_pct: 60`
  - `default_monthly_alert_threshold_pct: 80`
  - `auto_halt_on_exceed: true`
- Add per-ecosystem budget seed step in `yaml_seeder` that reads
  optional `governance.budget` override in ecosystem.yaml; falls back
  to system defaults.
- Ecosystems that need higher limits override per-ecosystem (admin,
  brand, high-volume tenants).

### Phase 1.2 — Reservation/Settle API [THIS PR]

- New `BudgetEnforcementService.reserve(ecosystem_id, agent_id, estimated_cost)`
  method returns a `Reservation` dataclass with `id` and TTL.
- New `BudgetEnforcementService.settle(reservation_id, actual_cost)`
  releases reservation and records actual.
- In-memory reservation tracker (process-local) for this PR; Redis-
  backed reservation tracker deferred to Phase 1.4 for multi-worker
  fairness.
- Update `check_budget_allowed` to account for `daily_reserved_usd +
  daily_spent_usd + new_estimate > daily_limit`.
- 60-second reservation TTL with automatic janitor cleanup for
  crashed callers.

### Phase 1.3 — Wire graph_executor pre-LLM site [THIS PR]

- `graph_executor._check_budget_enforcement` switches from
  `check_budget_allowed` → estimate → reserve → call → settle pattern.
- Estimator: rolling 30-call median of (input_tokens + output_tokens) ×
  per-token pricing for the `(agent_id, model)` pair; falls back to
  fixed per-model estimate if no history.
- Reservation released via existing LiteLLM cost callback (already
  fires after every LLM call with actual cost).
- Fail-open on estimator or reservation errors (logs + alert; never
  block chat on estimation bugs).

### Phase 1.4 — Redis-backed reservations [Next PR]

- Migrate in-memory reservation tracker to Redis with same API.
- Each reservation stored at `lf:budget:res:{ecosystem_id}:{res_id}`
  with TTL.
- Per-ecosystem total at `lf:budget:reserved:{ecosystem_id}`.
- Janitor task already exists conceptually; add Celery beat schedule.

### Phase 1.5 — EcosystemSpendToday materialized view [Next PR]

- Live view: current spend + reservations + predicted EOD spend per
  ecosystem.
- Dashboard panel in operator UI.
- Integrity check `budgets.forecast_within_caps` (warns when EOD
  prediction > daily_limit at >80% confidence).

**Phase 1 success criteria**:
- All 9 default-seeded ecosystems have an EcosystemBudget row with
  `is_active=True`.
- `check_budget_allowed` is called pre-flight in graph_executor and
  one budget exceeded actually blocks the next LLM call.
- Reservation never leaks beyond TTL.
- Soak: across 24h of activity, sum of actual settles == sum of
  recorded costs for each ecosystem.
- Regression test pins: default enabled, reserve atomicity, settle
  correctness, halt on exceed.

## Phase 2 — Fix the lifecycle holes (1-2 weeks)

**Goal**: Recovery never depends on chicken-and-egg locks; degradation
state has a defensible lifecycle.

### Phase 2.1 — Independent provider recovery probe

- New Celery beat task `probe_provider_health` running every 5 min.
- For each (provider, ecosystem) pair with an open circuit OR
  degraded ecosystem.llm_provider_health metric: issue a tiny canary
  request (1-token completion) bypassing all gates.
- Cost attributed to platform (admin ecosystem), tagged `operation:
  provider_health_probe`.
- Refreshes `ProviderHealthService.get_health_score` independent of
  agent activity. Breaks the chicken-and-egg lockout pattern that
  caused the 2026-05-17 hipster-energy/polygone/sonder stuckness.

### Phase 2.2 — DegradationState lifecycle cleanup

- `DegradationActionService` janitor: when `status='healthy'` for >10
  minutes, set `recovered_at=now()` and stop counting in
  `get_degradation_summary.active`.
- Audit log of state transitions on each `DegradationEvent`.
- Integrity check `degradation.lifecycle_health` flagging rows stuck
  for >24h or with inconsistent state.

### Phase 2.3 — Structured failure categorization

- Add `Task.failure_category` enum column: `provider_backpressure`,
  `budget_throttle`, `policy_block`, `runtime_error`, `infra_error`,
  `user_cancel`.
- Migration backfill: parse existing `error` text into categories
  using current substring patterns.
- Update `_is_graceful_task_block` to read the enum instead of
  substring-matching error text.
- Same for `WorkflowExecution.failure_category`.

### Phase 2.4 — Universal "doesn't make provider calls" exemption

- The runner exemption in PR #331 is a specific instance of a
  general pattern: dispatcher / scheduler / janitor tasks should
  bypass provider-health gates because they don't make provider
  calls; only their downstream products do.
- Generalize: tag task functions with `requires_providers: bool` at
  registration time. Gate only on tasks where `requires_providers=True`.

**Phase 2 success criteria**:
- Soak: after a forced provider degradation, recovery completes
  without any manual intervention or agent activity.
- No DegradationState rows persist with `status='healthy'` for >10 min.
- `failure_category` is set on 100% of new failed tasks.
- Integrity check `degradation.lifecycle_health` reports PASS.

## Phase 6 — Lifecycle Discipline + Status Discernment (this PR + follow-ups)

**Goal**: Treat platform / ecosystem / agent as proper components with a
real lifecycle. Invalid external data (a model id that doesn't resolve in
the provider catalog) cannot be saved. Existing degradation/breaker/
integrity primitives compose into one operator-facing status surface.

**Context** (2026-05-18 audit): The pieces exist but are not composed.
`validate_model_for_agent` exists and is bypassed by every save path
except a dedicated "preview validation" endpoint. `_check_agent_model_references`
fails open when the snapshot catalog is empty. `inclusionai/ling-2.6-flash`
ships as a documented default in 20+ packages and is invalid on
OpenRouter — three stuck circuits cannot self-heal because the model id
itself is wrong. Four `ValidationResult` classes, three breaker states,
and four `HealthStatus` vocabularies across backend + frontend.

### Phase 6.1 — Canonical lifecycle vocabulary + SaveTimeValidator registry [THIS PR]

- New `modules/lifecycle/`:
  - `states.py` — `LifecycleState`, `RecoverabilityStatus` (`AUTO` /
    `MANUAL`) enums. Replaces ad-hoc status strings.
  - `results.py` — `ValidationResult` dataclass (valid, reason, field,
    recoverability, metadata). Replaces 4 competing `ValidationResult`
    classes.
  - `registry.py` — `@validates_save(Model, on=("insert", "update"))`
    decorator; in-process registry.
  - `dispatcher.py` — SQLAlchemy `before_flush` event handler that
    walks `session.new + session.dirty`, dispatches to registered
    validators, raises `SaveTimeValidationError` on failure.
  - `exceptions.py` — `SaveTimeValidationError` carrying the
    `ValidationResult` for structured API surfacing.
- Permissive mode: `session.info["lifecycle_mode"] = "permissive"` runs
  validators but logs+continues instead of raising. Default is strict.
  Used by seed paths so YAML packages don't hard-break the platform.

### Phase 6.2 — Wire existing validators into save paths [THIS PR]

- Register `validate_agent_model_id_resolves` on Agent insert/update.
  Uses `ProviderModelSnapshot` (cheap catalog lookup, same as the
  integrity check). Strict on API writes; permissive on seed.
- Escalate `_check_agent_model_references`: when `ProviderModelSnapshot`
  count is 0 for a provider that has live agents, that's a `fail` with
  `recoverability=AUTO` ("run model sync") — not a silent `skipped_no_catalog`.
- New `_check_circuit_breakers_reference_valid_models` integrity check.
  Joins open/half-open breakers against `ProviderModelSnapshot`; rows
  referencing unresolvable `(provider, model)` get flagged with
  `recoverability=MANUAL` ("operator must reconfigure the source agent").
  This is exactly what catches the 3 stuck `inclusionai/ling-2.6-flash`
  breakers.

### Phase 6.2.1 — Empty-catalog guard on breaker liveness check [PR #349]

Found during live verification of #345: the new
`_check_circuit_breakers_reference_valid_models` flagged every breaker
as `recoverability=manual` whenever the provider's snapshot catalog was
empty — false positive for the 3 stuck `inclusionai/ling-2.6-flash`
breakers, which actually use a working model. The save-time validator
deliberately returns `ok()` in this case and defers to
`providers.agent_model_catalog_missing` (which surfaces the gap with
`recoverability=auto`). The breaker check needed the same guard;
without it, "catalog hasn't been synced" got escalated to "operator
must reconfigure" — worse triage for the same underlying issue.

### Phase 6.3 — Probe → breaker recovery link [THIS PR]

Found during the same verification: the 3 stuck breakers had been in
`half_open` for 20 hours despite ~240 successful probes. Root cause:
the original Phase 2.1 wiring claimed "probe success flows through the
normal `record_call` path" but there was no such path. The global
LiteLLM cost callback writes a `UnifiedCostRecord` but never touches
breaker state. The probe was a no-op for recovery.

- New `ProviderHealthService.record_probe_result(provider, model,
  success, ...)` — walks **all** breakers for the (provider, model)
  pair across every ecosystem (the regular
  `_get_matching_success_circuits` narrows by call attribution scope,
  which is wrong for the probe's "validate upstream for everyone"
  semantics). On success, increments `half_open_successes` and closes
  the breaker once the threshold is reached. On failure, resets
  half-open progress (so an intermittent provider doesn't accumulate
  phantom recovery credit) but doesn't trip new circuits — the probe
  is signal, not a real call.
- `_probe_pair` explicitly calls `record_probe_result` after every
  call. Passes the raw `(provider, model)` pair (NOT the composed
  litellm model id, which would never match the breaker key).
  Wrapped in best-effort try/except — a recording bug must not mask
  the probe's actual outcome.
- Task summary surfaces `breakers_credited` / `breakers_closed` so
  operators see whether probes are healing the system or just
  running. The original log line only reported probe call counts —
  the recovery-success metric was invisible, which is exactly how the
  20-hour stuckness went unnoticed.

### Phase 6.4 — Credit-pause UX in chat handler [in flight]

Surfaced during the audit of the admin-out-of-credits live state. The
graceful `{paused: true, retryable: true, reason: "Provider credits
exhausted"}` return shape exists in the memory MCP and inbound email
paths (audited by `evaluate_credit_pause_contracts` in
`modules/services/integrity_audit_helpers.py`). The chat handler
didn't return it consistently — a credit-zero ecosystem returned a
generic "budget exceeded" error to the user instead of the structured
paused/retryable shape that hobby-project users actually need to
recognise ("you ran out, top up to resume" vs "platform is broken").

Shipped in this PR (backend only — UI client work tracked in Phase 6.6/6.7):

- Extracted the canonical pause helpers (`is_credit_pause_error`,
  `summarize_pause_reason`, `build_paused_write_response`) from
  `modules/mcp_servers/memory/server.py` into a shared module at
  `modules/services/credit_pause.py`. The memory server now re-imports
  them under the previous private names so existing call-sites + tests
  keep working verbatim.
- Added `enrich_chat_error_with_pause_shape` — an additive helper that
  splices `paused / retryable / reason` into an existing SSE error
  event when the underlying reason matches the pause vocabulary, but
  leaves non-pause errors untouched. Additive on purpose: clients that
  key off the existing `code` / `budget_reason` keep working; new
  pause-aware clients can read the structured fields.
- Updated `graph_executor._build_budget_blocked_error` to run the
  budget-blocked error event through that enricher. Both the cumulative
  `BUDGET_EXCEEDED` and the projection-based `BUDGET_PROJECTED_EXCEED`
  paths benefit, since they share the builder.
- Extended `WRITE_PAUSE_PATTERNS` / `summarize_pause_reason` to
  recognise the `"Budget halted: ..."` and `"Daily/Monthly budget
  exceeded: ..."` phrasings that `BudgetEnforcementService.check_budget_allowed`
  actually emits, normalising all of them to the same user-facing
  reason `"Provider credits exhausted"`. The daily-vs-monthly
  distinction is operator detail, not something a hobby-project user
  needs in the chat pause chip.
- Extended `evaluate_credit_pause_contracts` to drive the real
  `ConversationGraphExecutor._build_budget_blocked_error` with a
  synthetic `"Budget halted: daily_exceeded"` reason and assert the
  same paused/retryable/reason shape the memory MCP cases already
  enforce. A regression that drops the structured fields on the chat
  surface now fails the integrity audit, not just the UI.
- Unit tests at `tests/unit/services/test_credit_pause.py` cover the
  vocabulary, the enricher, source-pins on the chat handler method,
  and the audit extension. Behavioural tests that need the full
  models stack use `pytest.importorskip("pgvector")` so they skip
  cleanly in a bare worktree and run normally in docker / CI.

Deferred follow-up:
- UI client work: render the structured pause shape as a "top up to
  resume" chip in the chat surface. Tracked in Phase 6.6/6.7 alongside
  the broader operator-facing chrome.
- Other surfaces (inbound email, async workflows): the helper now
  lives in a neutral location; any handler that catches a provider /
  budget error can call `enrich_chat_error_with_pause_shape` or
  `build_paused_write_response` to get the same shape.

### Phase 6.5 — Probe budget cap + admin halt observability [THIS PR]

After Phase 6.3 lands, probe-on-stuck-breaker becomes a non-issue: the
breakers actually close, so the probe doesn't fire for them next tick.
But the probe still spends real external $ on every fired call, and
the `is_platform_agent_call=True` exemption bypasses **internal**
gates only — OpenRouter still charges.

- `probe_provider_health_sync` now consults
  `_should_skip_for_probe_budget_cap(db)` BEFORE iterating pairs.
  The cap is on cumulative probe-attributed cost for the UTC day
  (summed from `UnifiedCostRecord` filtered on
  `request_metadata->>'operation' = 'provider_health_probe'`) compared
  against `_DAILY_PROBE_ESSENTIAL_FLOOR_USD = Decimal("0.10")`. When
  the floor is reached the tick logs a warning and returns a
  short-circuit summary carrying `skipped_reason` so operators can
  see why the probe was a no-op.
  - CRITICAL: this does NOT consult
    `BudgetEnforcementService.check_budget_allowed(ADMIN_ECOSYSTEM_ID)`.
    Doing so would re-introduce the chicken-and-egg recovery lock
    Phase 2.1 fixed: admin halted → probe blocked → breakers can't
    close → admin stays halted. The cap is on the probe's own
    attributed spend, not on admin's overall halt status.
  - The floor is a named module-level constant with a docstring
    rationale, not an env knob (per project memory: no operator-
    facing env knobs for safety properties). At <$0.001/probe × 12
    ticks/hr × 24 hr × ~10 distinct degraded pairs, normal daily
    probe spend is well under $0.05; $0.10 is roughly 2x the worst
    legitimate case.
- New integrity check `governance.admin_halt_observability` flags
  admin halts that have persisted >24h with `recoverability=manual`.
  Short halts auto-recover at the next daily reset (UTC midnight)
  and surface as `warn` only. Safe pass-with-note when the admin
  `EcosystemBudget` row doesn't exist (fresh seed). Registered in
  `_safe_check` adjacent to
  `circuit_breakers_reference_valid_models` (Phase 6.2) so all
  Phase 6 governance checks live together for discoverability.

What this PR does NOT do (deferred to future PRs):
- No redesign of budget enforcement.
- No changes to `RECOVERY_ESSENTIAL_TASK_TYPES`.
- No new env vars or feature flags.
- No touching of Phase 6.4 (chat pause UX) or 6.6/6.7 (frontend).

### Phase 6.6 — Theme primitives [THIS PR]

This PR is **primitives only** — none of the new components are wired
into existing pages here (`AgentViewPage`, `PlatformMonitoringPanel`,
`SystemHealthPanel`, etc. stay as-is). Phase 6.7 picks them up. The
separation is deliberate: design review on the primitives in isolation
before committing to placement.

- `<StatusPill>` — canonical severity + icon + tooltip (one component,
  one vocabulary). Frontend mirror of the backend `LifecycleState` enum
  (5 states: `healthy | degraded | blocked | disabled | unknown`).
- `<StatusTimeline>` — composes `DegradationEvent` history (horizontal
  + vertical orientations).
- `<RecoveryActionInline>` — button surface on a degraded entity, one
  canonical action vocabulary (`run_sync | reset_breaker | topup_credits |
  reenable | reconfigure | restart | clear_cache | contact_operator`).
  Component shape only — backend wiring is Phase 6.7.
- `<HealthMetricCard>` — variant of `GameMetricCard` for health scores
  (0–100% + severity tint + optional sparkline). Replaces the inline
  Chart.js doughnut pattern in `SystemHealthPanel`.
- `<EntityHealthDetail scope="platform | ecosystem | agent">` — the
  reusable detail composition; same scope axis as `DegradationBanner`.
- Theme tokens: first-class `--game-degraded`, `--game-disabled`,
  `--game-unknown` plus `-dim` / `-glow` variants in `forge` (signature
  preset) and `minimal` (Catppuccin-aligned baseline). Other presets
  fall back to the closest existing tone (`warning` / `text.muted` /
  `info`) so no preset breaks. Today components reuse
  `success`/`danger`/`warning` for these states.

### Phase 6.7 — Compose the dashboard [follow-up PR]

- `EntityHealthDetail` on `AgentViewPage` (currently shows only
  Enabled/Disabled chip), `EcosystemHealthDetailPage` (doesn't exist
  yet), `PlatformHealthDetailPage`.
- Single `RequiresOperatorAction` queue view: everything across the
  integrity/breaker/degradation systems with `recoverability=MANUAL`
  surfaces here. The 3 stuck breakers + any agent failing model
  validation in permissive mode get pulled into one operator action
  list.
- Cleanup: delete `AgentialWorkflowsDashboard.tsx` (has hardcoded
  placeholder quota numbers at line 137 wired to the "System Monitor"
  menu item). Merge the four overlapping "platform health" panels
  (`SystemOverviewPanel`, `PlatformMonitoringPanel`, `PlatformHealthPanel`,
  `SystemHealthPanel`) into one canonical panel.

**Phase 6 success criteria**:
- Installing an agent package referencing a nonexistent model is
  rejected at the API with a structured `ValidationResult` pointing at
  the field.
- The 3 stuck `inclusionai/ling-2.6-flash` breakers surface in a single
  operator queue with `recoverability=MANUAL`, not in the general
  "things are broken" noise.
- `AgentViewPage`, `EcosystemHealthDetailPage`, `PlatformHealthDetailPage`
  all use the same `EntityHealthDetail` component.
- Zero "skipped_no_catalog" passes on `_check_agent_model_references`
  for providers that have live agents.

## Phase 7 — Launch Readiness (in flight)

**Goal**: when the stack comes up after `lf reset` + seed, every
deterministic piece of state is populated before agents wake up. No
"missing because the periodic task hasn't run yet" gaps.

### Phase 7.0 — Seed-time deterministic catalog + snapshot bootstrap [THIS PR]

Found during the 2026-05-18 integrity-check pass:
`providers.agent_model_catalog_missing` flagged 9 (ecosystem, provider)
pairs with live agents and zero `ProviderModelSnapshot` rows. Root
cause: `scripts/seed/run_seed.py` only called
`sync_all_provider_models()` (HTTP, admin-scoped). Two failure modes
visible in production:

1. **No API keys** → global `ProviderModel` catalog stays empty after
   reset; nothing to validate against.
2. **Keys present** → catalog populates but `ProviderModelSnapshot`
   rows attribute only to admin; every non-admin ecosystem ends up
   with zero snapshots.

Both purely-deterministic helpers existed in `modules/seed_provider_models.py`
(`seed_provider_models`, `_seed_model_snapshots_from_catalog`) and
were previously wired through the now-deprecated `seed_manager.py`.
The migration to `run_seed.py` dropped them.

Wire both back in, in the right order:

1. **Before** `sync_all_provider_models` — `seed_provider_models(db)`
   populates the global catalog from bundled data (free-tier list +
   offline LiteLLM pricing DB + curated YAML overrides). Deterministic;
   no network. A no-keys reset now yields a populated catalog and per-
   ecosystem snapshots immediately.
2. **After** `sync_all_provider_models` — re-run
   `_seed_model_snapshots_from_catalog(db)` so any models the API sync
   discovered get propagated into every ecosystem's snapshot rows
   (idempotent; safe to re-run).

Both safe under the seeding gate: only read `Ecosystem` + bundled
data; only write `ProviderModel` / `ProviderModelSnapshot`. No
network, no Celery, no LLM inference. Best-effort error handling
per-step (a failure in step 1 doesn't abort step 2).

**Success criteria**:
- After a clean `lf reset` + `run_seed.py`, integrity check
  `providers.agent_model_catalog_missing` reports pass even on a
  no-keys deploy.
- The save-time validator has data to validate against from the
  first agent write, not just after the periodic catalog sync task
  fires.
- The 9 stuck pairs from the 2026-05-18 live state are gone on the
  next reset.

## Phase 3 — Activate what's built (2 weeks)

**Goal**: The synthetic governance layer becomes ACTIVE and TESTABLE.
Per the audit revision: the synthetic layer isn't wrong — it just
hasn't been exercised. Wire what exists; don't delete.

### Phase 3.1 — Enable validation_enabled in admin

- Set `validation_enabled: true` in admin ecosystem's resource_management
  config.
- Wire Judge agent to be the validator (already named `validator_agent_slug:
  "judge"` in config).
- Surface `ActionCostAssessment.validation_adjustment` distribution
  in admin dashboard.
- Demo: seed a deliberate over-claiming agent; verify Judge catches it.

### Phase 3.2 — Auto-flag rule consumer

- Wire `auto_flag_rules` evaluator to write to
  `ActionCostAssessment.flagged_as_suspicious + severity + reason`.
- Webhook on `severity=critical` to operator notification channel.
- Dashboard filter: "Show flagged actions" per ecosystem with severity
  grouping and review workflow.

### Phase 3.3 — ActionCostAssessment viewer

- New `/admin/ecosystems/{slug}/agent-activity` page showing every
  action with cost, reasoning, validator notes, flags.
- Per-agent rollups.
- Compliance export (CSV/PDF) for date range with full context.

### Phase 3.4 — Profile discoverability

- `/admin/quota-profiles` page listing all 11 profiles with intent,
  use case, limits comparison table.
- Ecosystem-creation wizard: profile recommender based on tenant's
  expected workload archetype.
- Profile rename: `system_heavy` → `system_high_throughput` etc. for
  operator clarity.

### Phase 3.5 — Per-task-type quota UI

- Builder UI for per-task-type / per-action-type / per-MCP rate
  limit dicts (currently JSON-only).
- Templates for common patterns: "Limit social posts but allow free
  research", "Limit code execution but allow free chat".

**Phase 3 success criteria**:
- Judge live in admin, validation adjustments visible in dashboard.
- Auto-flag rules firing on real data, dashboard shows flagged actions.
- Operator can view per-agent activity log with full reasoning.
- All 11 profiles discoverable in UI.

## Phase 4 — Showcase ecosystems (2 weeks)

**Goal**: Each governance capability has at least one seeded ecosystem
actively exercising it. These are tenants in their own right; failures
are visible to operators.

### Phase 4.1 — "Bureau" ecosystem (internal economy)

- Action points used as primary currency between agents.
- Agents pool/exchange points to fund collaborations.
- Operator dashboard: points-flow graph showing inter-agent transfers.
- Demonstrates the action-points layer is more than ceremonial — it's
  an operator-facing abstraction for autonomous agent economies.

### Phase 4.2 — "Compliance" ecosystem (audit showcase)

- `production_validated` operational mode.
- `audit_sampling_rate: 1.0` (100%), `store_full_context: true`.
- Judge actively scoring assessments.
- Compliance export workflow demonstrating SOC2-style evidence pack.

### Phase 4.3 — "Department" ecosystem (per-task-type limits)

- Agents with differentiated limits per action type.
- Example: writer agent limited to 3 social_posts/hour but 200
  rag_searches/hour.
- Operator dashboard: per-action-type usage visualization.

### Phase 4.4 — "Token Discipline" ecosystem (token budget)

- `daily_token_budget` set in addition to `daily_limit_usd`.
- Both gates active; whichever trips first stops the agent.
- Demonstrates token-budget as a complementary signal to $ budget.

### Phase 4.5 — "Recovery" ecosystem (high-throughput recovery)

- Agents on the `recovery` profile.
- Task-recovery workflow demonstrating the per-task-type overrides
  (`task_recovery: {actions_per_minute: 20, max_concurrent_actions: 2}`).

**Phase 4 success criteria**:
- 5 demo ecosystems active in seed.
- Each demo passes a smoke test exercising its target capability.
- Demos are documented as "see capability X in action by visiting
  ecosystem Y."

## Phase 5 — Productize (ongoing)

**Goal**: Position as the comprehensive enterprise agential governance
toolkit. Differentiate from minimalist competitors (LangSmith, Helicone)
and from generic AI governance overlays (Microsoft Purview AI).

### Phase 5.1 — Cost forecasting per workflow

- Predict total $ before approving an autonomous workflow.
- Show predicted cost in approval UI.
- Block / require operator override if predicted > budget remaining.

### Phase 5.2 — Multi-tenant fairness SLAs

- Per-tenant share-of-shared-provider-capacity caps.
- No tenant can consume >X% of provider rate limit when others are
  active.
- Fairness metric in dashboard.

### Phase 5.3 — Geo-aware circuit breaker tags

- Canadian region failover for sovereignty requirements.
- Circuit breakers track per-region; failover routes around regional
  outages.

### Phase 5.4 — Cost lineage explorer

- Every $ traceable to conversation → agent → workflow → goal.
- Drill-down UI for cost forensics.

### Phase 5.5 — Webhook + Slack alerts

- Budget threshold alerts.
- Cost anomaly alerts.
- Flagged-action alerts.
- All configurable per ecosystem.

### Phase 5.6 — Audit export pack

- SOC2-style report.
- All flagged_as_suspicious + human_reviewed in date range.
- Validator adjustments + reasoning.
- Cost lineage summary.

## Migration notes

### Don't break what works

- All changes preserve existing column shapes; no destructive
  migrations.
- New tables / columns are additive with sane defaults.
- Feature flags for risky changes (e.g., reserve/settle wire-up has a
  fallback to legacy check_budget_allowed if env var
  `LF_BUDGET_RESERVE_DISABLED=1`).

### Order matters

- Phase 1 (budgets) before Phase 2 (lifecycle) so $ enforcement is in
  place when degradation recovery improves (otherwise degradation
  recovery without $ enforcement risks runaway).
- Phase 2 before Phase 3 (activation) because activating the validator
  agent (Judge) increases provider load; need solid recovery first.
- Phase 4 (demos) before Phase 5 (productization) because demos prove
  the capabilities work before they're marketed.

### Rollback paths

- Phase 1.1: revert `get_or_create_budget` default; existing rows
  unaffected.
- Phase 1.2: feature-flag the reserve/settle path; fall back to
  check_budget_allowed.
- Phase 2.1: probe task can be disabled by removing from beat schedule.
- Phase 3.1: `validation_enabled: false` reverts to current behavior.

## Decisions log

| Decision | Rationale |
|---|---|
| Keep action points (not drop) | Operator-facing abstraction over $; enables internal agent economies; demonstrated via Bureau ecosystem |
| Keep honor-system self-assessment | Audit trail (`assessment_reasoning`) is the explainability layer enterprise buyers want; demonstrated via Compliance ecosystem |
| Keep auto-flag rules | Flagging-without-blocking is a feature, not a bug; surface in dashboard |
| Keep audit sampling | This IS the compliance feature; just build the export consumer |
| Keep all 11 quota profiles | Each represents a use-case archetype; surface in UI as templates |
| Keep all 4 operational modes | Each represents a deployment posture; demo each in its own ecosystem |
| Keep per-action-type rate limit dicts | Fine-grained control is the enterprise selling point; build the UI |
| Keep token budget (don't fold into $) | Complementary signal; some providers price weirdly; wire properly |
| Drop substring graceful-block pattern matching | Genuine bug; replace with structured `failure_category` enum |
| Default-enable EcosystemBudget | Opt-in for the strongest signal is upside-down; default-on with sane caps |
| Add reserve/settle to budget enforcement | Single most important missing piece; pre-flight estimation prevents overrun |
| Independent provider recovery probe | Chicken-and-egg recovery lock is the only thing that broke the platform on 2026-05-17 |
| Add `modules/lifecycle/` rather than scattering more enums | Four `ValidationResult` classes today; without a canonical home each new check reinvents the vocabulary |
| `SaveTimeValidator` via SQLAlchemy `before_flush` (not per-API hooks) | Covers every save path uniformly — API, package install, federation, clone — without each caller remembering to validate |
| Permissive mode for seed paths | 20+ shipped agent packages reference `inclusionai/ling-2.6-flash`; hard-failing seed would break `lf reset`. Permissive seed + strict API + integrity check escalation surfaces the data issue without bricking the platform |
| Add `recoverability: AUTO | MANUAL` axis to integrity checks | "Celery flap at 4am" and "this breaker references a model that doesn't exist on OpenRouter" should not share the same `fail` bucket — operators need to know which require action |

## Open questions

1. **Reservation backing store**: Phase 1.2 uses in-memory; Phase 1.4
   switches to Redis. Should we skip in-memory and go straight to
   Redis? (Tradeoff: Redis adds dep; in-memory works for single-worker
   dev.)
2. **Token budget unit**: Currently separate column from $ budget;
   keep them as parallel signals or combine into a "resource budget"
   abstraction with multiple dimensions? (Recommendation: keep
   parallel; complementary signals.)
3. **Validation cost attribution**: Judge agent calls cost $; should
   validation costs be attributed to the validated agent or the
   ecosystem? (Recommendation: ecosystem; validation is an ecosystem
   service, not an agent's cost.)
4. **Demo ecosystem isolation**: should demo ecosystems be in the
   default seed or only in `demo_seed` profile? (Recommendation:
   default seed; visibility-by-default beats hidden-by-default.)

## Cross-references

- `modules/services/budget_enforcement_service.py` — current $ gate
- `modules/resource_management/quota_manager.py` — action points +
  rate limits
- `modules/activity_control/gates.py` — category-based gates
- `modules/services/threshold_monitor_service.py` — degradation
  metrics
- `modules/services/degradation_action_service.py` — degradation
  state transitions
- `modules/integrations/osprey/inline_gate.py` — policy verdicts
- `modules/services/provider_health_service.py` — circuit breakers
- `modules/lifecycle/` — Phase 6 lifecycle vocabulary + SaveTimeValidator
  registry + SQLAlchemy `before_flush` dispatcher
- `modules/providers/capability_validator.py` — capability-level
  validation (function_calling, vision, etc.); save-time gate uses
  `ProviderModelSnapshot` lookup, not this
- `modules/services/platform_integrity_service.py` — `_check_agent_model_references`,
  `_check_circuit_breakers_reference_valid_models` (Phase 6.2)
- `imports/packages/platform/system/resource_management/honor_system_config.yaml`
  — quota profiles, operational modes, budget defaults
- `docs/architecture/CREDENTIAL_ARCHITECTURE.md` — adjacent (credentials,
  not resources, but referenced for tenant-scoping pattern)
