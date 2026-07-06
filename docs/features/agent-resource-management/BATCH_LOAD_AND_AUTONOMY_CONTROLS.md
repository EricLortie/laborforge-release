# Batch Load And Autonomy Controls

**Status**: Implemented  
**Date**: 2026-04-13

---

## Overview

LaborForge now has a first-class runtime load-state system for heavy seed/import/reindex/onboarding windows, plus expanded autonomy quota controls for platform and tenant agents.

The goal is not to pretend the platform is fully degraded whenever a big batch is running. Instead, the system now distinguishes:

- **Soft load shaping**: Chat still works, but autonomy, summarization, or search may lag.
- **Hard maintenance**: A load state can escalate into a real `DegradationState` when operators choose a hard maintenance window or the work would be unsafe to run alongside normal usage.

This keeps the platform honest during large initialization bursts without collapsing tenant capability into a binary up/down model.

---

## Core Concepts

### 0. Tiered Degradation Ladder

The runtime contract now distinguishes four operator-visible tiers instead of treating every incident like generic degradation:

- `load_state` soft shaping: chat can still work, but non-critical autonomy and backfill may defer.
- `ecosystem paused/degraded`: tenant-local background work is blocked or slowed because that ecosystem crossed a stopper threshold.
- `platform degraded`: the platform is still up, but admin/platform-agent stopper conditions are active, so platform automation and background processing are constrained globally.
- `platform maintenance`: hard blocking state where interactive and background capabilities are intentionally unavailable.

The important refinement is that **admin ecosystem stopper conditions are now interpreted as platform-impacting**. If ecosystem `1` loses provider capacity or otherwise cannot operate platform agents, the platform enters `degraded` rather than leaving the incident looking like eight unrelated tenant failures.

### 1. Runtime `LoadState`

`LoadState` is a persisted runtime model for active load windows.

Key fields:

- `scope`: `platform` or `ecosystem`
- `entity_id`: ecosystem ID when scope is ecosystem-scoped
- `state_type`: `seed`, `import`, `reindex`, `onboarding_burst`, `maintenance`
- `status`: `running`, `warming`, `draining`, `completed`, `failed`
- `impact_level`: `soft`, `elevated`, `hard`
- `progress`
- `capability_hints`
- `status_metadata`
- optional links to `SitewideNotice` and `DegradationState`

Primary implementation:

- `modules/_models_core.py`
- `modules/services/load_state_service.py`
- `alembic/versions/2b598748cb08_add_load_state_and_autonomy_quota_fields.py`

### 2. Capability Hints

Load states map to user-facing hints rather than immediate hard blocking.

Current hint vocabulary includes:

- `chat_degraded`
- `autonomy_deferred`
- `summarization_delayed`
- `search_partial`
- `onboarding_in_progress`

These hints are aggregated by `LoadStateService.get_effective_summary()` and exposed through:

- `GET /api/notices/capability-hints`

This endpoint is intended for both authenticated and public surfaces to explain temporary behavior during large batch work.

### 3. Notice And Degradation Cooperation

The system now separates roles cleanly:

- `LoadState`: source of truth for active runtime load windows
- `SitewideNotice`: user/operator messaging for active load windows
- `DegradationState`: only used when load shaping becomes hard maintenance
- `seeding_gate`: Redis-based startup/seeding coordination, now synchronized with platform `LoadState`

Behavior:

- Active soft/elevated load states create or update a non-dismissable `load_state` notice.
- Hard load states additionally create/update a linked `DegradationState(status="maintenance")`.
- Completing or failing the load state deactivates the linked notice and recovers any linked maintenance degradation.

---

## Seeding And Warmup Behavior

The seeding gate was extended from a hidden Redis flag into a visible runtime signal.

Current behavior:

- `set_seeding_in_progress(True)` opens a platform `LoadState(state_type="seed")`
- `set_seeding_in_progress(False)` completes that platform load state
- warmup remains a separate post-seed concept, but it is folded into the effective capability summary
- warmup now explicitly allows critical recovery/onboarding/summarization task types:
  - `task_recovery`
  - `initial_behavioral_interview`
  - `required_summarization`

Relevant files:

- `modules/seeding_gate.py`
- `modules/config/startup_config.py`
- `modules/tasks/scheduled_tasks.py`

---

## Autonomy And Quota Configuration

Resource-management config now supports named quota profiles and load-aware autonomy shaping through the existing cascading config path.

Config lives under:

- `ecosystems.settings["resource_management"]`

New/expanded sections:

- `quota_profile`
- `quota_profiles`
- `quota_defaults.default_quota_profile`
- `quota_defaults.default_action_type_limits`
- `quota_defaults.default_task_type_limits`
- `quota_defaults.default_mcp_rate_limits`
- `autonomy.default_quota_profile`
- `autonomy.platform_agent_profiles`
- `autonomy.load_state.task_rules`

### Profile Intent

The implementation ships with profiles aimed at real platform workloads:

- `standard`
- `system_heavy`
- `observer`
- `recovery`
- `summarizer`
- `onboarding`

Admin defaults now map platform agents onto more appropriate profiles, for example:

- `robopsychologist` -> `onboarding`
- `summarizer` -> `summarizer`
- `guard` / `resilience-engineer` -> `recovery`
- `admin` / `orchestrator` -> `system_heavy`

Primary files:

- `modules/cascading_config.py`
- `modules/api/resource_management.py`
- `modules/resource_management/action_costs.py`
- `modules/resource_management/quota_manager.py`
- `imports/packages/platform/ecosystems/admin/ecosystem.yaml`
- `imports/packages/platform/system/resource_management/honor_system_config.yaml`

---

## Enforcement Paths

### Scheduled Work

`modules/tasks/scheduled_tasks.py` now evaluates active load-state policy before harder degradation/provider-health gates.

That means:

- non-critical work can be deferred during heavy seed/import windows
- deferred tasks are rescheduled by setting `next_run` instead of being treated as terminal failures
- skipped vs deferred behavior is explicit in the returned guard result

### Onboarding

`modules/tasks/onboarding_tasks.py` now checks load-state policy for `initial_behavioral_interview` before running a full onboarding burst.

This prevents a first-seed onboarding storm from competing blindly with more important initialization work while still allowing onboarding when policy says it is required.

### Summarization Backfill

`modules/tasks/summary_bootstrap_tasks.py` now respects load-state policy for:

- `document_summarization_backfill`
- `conversation_summarization_backfill`

This lets the platform defer backfill while still keeping a lane open for required summarization.

### Conversation Execution

`modules/conversations/graph_executor.py` now passes richer quota context into message-cost and pre-action checks, including:

- scheduled-task context
- workflow slug
- task type
- system-agent identity
- agent-to-agent/autonomous context

It also now honors provider-wide budget/auth circuit state more consistently and produces credit-specific user messaging when no healthy fallback remains.

### MCP Calls

`modules/mcp/client_manager.py` now forwards MCP server context into quota checks so per-server MCP buckets can be enforced.

---

## Frontend And Operator UX

Two frontend surfaces now expose the new runtime state:

- `frontend/src/components/notices/SitewideNoticeBanner.tsx`
- `frontend/src/components/monitoring/QuotaStatusWidget.tsx`
- `frontend/src/components/public/PublicLayout.tsx`

Behavior:

- normal persisted `SitewideNotice` rows still render as before
- `GET /api/notices/capability-hints` now includes a normalized `degradation` summary alongside load-state data
- the main notice stack deduplicates overlapping load-state and provider/degradation signals
- public surfaces now render the same top-level degradation messaging as the authenticated app shell
- quota monitoring can show the current load-state message alongside quota status

This makes seed/import bursts legible to both operators and tenants without requiring them to infer state from delayed agent behavior.

---

## Provider Budget And Admin Escalation

No-credit handling is now treated as a first-class provider-budget incident rather than a generic provider outage:

- provider health metrics track `budget_error_calls` separately from rate-limit/auth/transient failures
- provider-level circuit notices now say `credits exhausted` explicitly
- provider-wide circuit checks are honored before model-scoped checks
- admin ecosystem stopper conditions feed platform degradation through `platform.admin_ecosystem_stopper`

Operationally, that means a low-budget local/dev workflow settles into a legible state:

- interactive tenant chat may still be available when safe
- platform automation, summaries, memory extraction, vectorization, and similar background lanes pause or defer
- notices and public status explain whether the issue is ecosystem-local, provider-budget-related, or platform-wide because admin is impaired

---

## Default Task Shaping

Current default load-state policy is intentionally asymmetric:

Deferred first:

- `agent_check_in`
- `reflection_journal`
- `exploratory_knowledge_graph`
- summarization backfill lanes

Allowed first:

- `task_recovery`
- `integrity_check`
- `initial_behavioral_interview`
- `required_summarization`
- `maintenance`

The point is to preserve essential recovery and usability work while pausing self-observation and non-critical maintenance loops.

---

## Operational Notes

- This system is runtime state, not static ecosystem configuration. Do not store active load windows in `ecosystems.settings`.
- Soft load states are the default during import/seed bursts.
- Hard maintenance should be explicit and rare.
- The canonical API for frontend capability messaging is `GET /api/notices/capability-hints`.
- After changing these models, the matching migrations are:
  - `2b598748cb08_add_load_state_and_autonomy_quota_fields`
  - `e4f4c301001a_add_provider_budget_health_metric`

---

## Related Docs

- `docs/features/agent-resource-management/README.md`
- `docs/features/ACTION_POINT_SYSTEM_MAPPING.md`
- `docs/features/agential-workflows/RESOURCE_MANAGEMENT_INTEGRATION.md`
- `docs/planning/STARTUP_READINESS_SYSTEM.md`
