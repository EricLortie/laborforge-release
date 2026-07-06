# Agent Operating Modes & Resumption — Pre-Launch Architecture Keystone

**Status:** Approved plan, pre-build. This is the first commit of the initiative branch.
**Authored:** 2026-06-14 (component anchors accurate as of this date; prefer the cited
*symbol names* over line numbers when they drift — `git grep` the symbol).
**Audience:** Anyone building on or reasoning about agent execution, scoping, autonomy,
recovery, cost/observability, governance, or the agent-surfaced UI.

> **Why this is a keystone.** "Operating modes" and "resume-after-bug" are deliberately
> cross-cutting. A *mode* re-scopes the tool / job / workflow / prompt surface and must
> respect autonomy gating, cost attribution, audit, and the UI. *Resume* spans
> checkpointing, error capture, prompt surfacing, recovery tasks, idempotency, and comms.
> Specifying them end-to-end forces an explicit map of the agent infrastructure — which is
> the lasting value of this document even apart from the build it scopes. Treat Part I as a
> short-to-medium-term benchmark of the agent spine; Parts II–VII as the initiative that
> threads through it.

---

# Part I — The agent infrastructure map

The agent spine is best read as several **planes** that meet at one object: the
**conversation** and its `conversation_metadata`. That dict is the runtime carrier that
threads per-invocation intent into graph construction — today it carries `model_tier`;
after this initiative it also carries `operating_mode` and a resume marker. Everything
below either *produces*, *reads*, or *reacts to* a turn built from that carrier.

## 1. Execution core
The per-turn machine: build a graph, stream it, persist it.

| Component | Where | Role | Ties to |
|---|---|---|---|
| Graph factory | `modules/conversations/graph_factory.py` | Builds the per-turn LangGraph: resolves model/provider, assembles the tool surface (`_get_agent_tools`), composes the prompt, compiles with the checkpointer | Reads `conversation_metadata` (`model_tier` @ `:1297`); calls scoping (lifecycle), prompt builder, checkpointer, action critic |
| Graph executor | `modules/conversations/graph_executor.py` | Streams the graph; gates tools (`safe_tool_node`); classifies provider errors (`_classify_provider_error`); records `last_execution_error` / `consecutive_errors`; persists | Cost callback, degradation, checkpointer, audit escalation (`_create_audit_escalation_task`) |
| Prompt builder | `modules/conversations/unified_prompt_builder.py` | 20-section **cache-first** prompt; stable vs dynamic segments | `prompt_contract.py`, `prompt_budget.py`; scratchpad §22 (`_build_scratchpad_context` @ ~`:2468`); **(new)** mode-posture §, resumption § |
| Checkpointer | `modules/conversations/checkpointer.py` | `AsyncPostgresSaver`, per-conversation `langgraph_thread_id` — durable graph state across failures | The substrate that makes resume *possible* (state already survives) |
| Working memory | `modules/conversations/scratchpad.py`, `extended_state.py` | Scratchpad + todos across tool calls; rendered into the prompt | Resume's "what I'd already done"; plan reconstruction |
| Action critic | `safe_tool_node` in `graph_factory.py` | Pre-execution approval gate (`tool_requires_approval` → `WorkflowApprovalRequest`) | Mode-entry / destructive-resume gating |

## 2. Agent definition & scoping plane
What an agent *is* and what it's allowed to touch.

| Component | Where | Role | Ties to |
|---|---|---|---|
| Agent model | `modules/_models_core.py` (`Agent`) | `persona` / `instructions` / `capabilities` / `tools` / `settings` / `lifecycle_status` / `lifecycle_restrictions` | The entity a mode re-scopes; gets a new `mode_policy` |
| Tool gating primitive | `modules/agents/lifecycle.py` | `is_tool_allowed()` (`:98`, wildcard/prefix/exact) + `DEFAULT_LIFECYCLE_RESTRICTIONS` (`:22`, `allowed_tools`/`allowed_capabilities`/`allowed_job_categories`) | **The exact shape a mode reuses**; archiving is already a de-facto restricted mode |
| Tool resolution | `_get_agent_tools` in `graph_factory.py` | Merges ecosystem defaults → dynamic policy → agent tools → job-stack policy → MCP load → filter | Where a mode applies as a **final narrowing layer** |
| Cascading config | `modules/cascading_config.py` | Platform → ecosystem → agent knob resolution | Mode enablement / defaults (never operator env knobs) |
| Model tiers | `modules/providers/unified_model_resolver.py` (`resolve_tier_override` @ `:272`) | Maps a tier → capability → concrete `(provider, model)`, **gated by the agent's `model_override_policy`** | **The template the mode-override chain imitates** |

## 3. Work & autonomy plane
What an agent *does* unprompted, and the three axes that can pause it.

| Component | Where | Role | Ties to |
|---|---|---|---|
| Jobs | `modules/_models_core.py` (`JobTemplate`/`JobRelease`/`JobInstall`/`AgentJobAssignment`) | Authored, versioned, installable units of work with `tool_policy` / `workflow_policy` / `mcp_requirements` | A mode is *posture-shaped* where a job is *task-shaped*; both scope tools |
| Scheduling | `modules/jobs/scheduling.py` | Computes due schedules; fans out per-agent `Task`s; threads `job_contract.model_tier` (`:206`) → scheduled-task dataclass (`:36`) → `Task` metadata (`:447`) → `conversation_metadata` | **The exact seam `operating_mode` threads through** |
| Workflows | `modules/workflows/` (`executor.py`, `compiler.py`) | Multi-step graphs that can invoke agents (Agent Caller node) | Mode propagation into agent-call nodes |
| Beat scheduler | `modules/celery_app.py` (`beat_schedule`) | ~150 periodic tasks drive ambient autonomous work | All autonomy gating below |
| Activity-readiness gate | `LoadState` / provisioning sweep | Pauses ambient work until executable + vectorized + onboarded (never `interactive_chat`) | One of three autonomy axes (see `AGENTIAL_AUTONOMY_GATING_SPINE.md`) |
| Activity control | `modules/activity_control/gates.py` (`check_activity_allowed` @ `:175`, `ActivityDecision` @ `:55`) | Runtime pause/block per activity category, in `ecosystems.settings.activity_control` | **The mode resolver must intersect this** — a mode never re-enables a paused category |
| Degradation | `modules/_models_core.py` (`DegradationState`/`DegradationEvent`), `modules/services/degradation_action_service.py` | Disables/pauses entities on threshold breach; auto-fires comms | Resume is degradation-adjacent; repeated-resume escalates here |
| LLM gate | `modules/tasks/_llm_gate.py` (`llm_backbone_blocked`, `skip_if_backbone_down`) | Account-wide circuit check; defers work when the backbone is down | Resume must not retry into an open circuit |

## 4. Resilience & recovery plane
How half-finished work survives a bug. **The substrate exists; the gap is *communication*.**

| Component | Where | Role | Ties to |
|---|---|---|---|
| Checkpointer | `checkpointer.py` | Durable per-thread graph state (above) | Resume reads it |
| Task recovery | `modules/tasks/task_recovery.py` | Finds stuck tasks; reschedules with **backbone-aware deferral that doesn't burn retries**; `seen_keys` dedup | The closer base for a resume *trigger* |
| Bootstrap doctor | `modules/tasks/summary_bootstrap_tasks.py` | Detects stale `draft` reservations past TTL, releases + re-queues | Template for "detect stuck intermediate, retry" |
| Plan reconstruction | `modules/services/plan_reconstruction_service.py` | Walks `Message.routing_decision` + `SkillExecution` + `WorkflowNodeExecution` → flat step list (no LLM) | "Here's what was tried" for resume + timeline |
| Idempotency | `WRITE_SPINE_CONVERGENCE.md`, `summary_dedupe_service`, `task_recovery` dedup | Service-layer choke points so re-runs don't double-write | Resume-safe re-execution (B2) |
| **The gap** | `unified_prompt_builder.py` (verified: no resume section) | The agent is **never told** it's resuming or why — `last_execution_error` / `consecutive_errors` are captured but never reach the prompt | What Capability B closes |

## 5. Observability & economics plane
Nothing is "done" until it's logged, attributed, and surfaced — or it's a phantom-zero.

| Component | Where | Role | Ties to |
|---|---|---|---|
| Structured logs | `modules/_models_core.py` (`LogEntry`) | `level`/`category`/`ecosystem_id`/`agent_id`/`conversation_id`/`context` rows behind `get_recent_logs` | Mode/resume transition logs |
| Event bus | `modules/monitoring/event_bus.py` (`MonitoringEventType` @ `:22`, `MonitoringEventBus` @ `:158`, `emit_agent_event` @ `:355`, `emit_task_event` @ `:279`) | Typed events → WebSocket / metrics / subscribers | `AGENT_MODE_ENTERED/EXITED`, `TASK_RESUMED_AFTER_ERROR` |
| Cost ledger | `modules/services/unified_cost_service.py` (`record_usage` @ `:364`; `retry_tokens` @ `:101`; `request_metadata`) | Canonical per-call cost row (`UnifiedCostRecord`) across all modalities | Mode/resume cost attribution |
| Cost attribution context | `modules/providers/litellm_cost_callback.py` (`call_context` @ `:53`, `extra_metadata`) | **Auto-fires on every provider call**; `extra_metadata` → `request_metadata` | Tag `operating_mode` / `resume_attempt` here |
| Metrics / status | `modules/services/metrics/costs.py` (`CostMetricsCollector.collect` @ `:32`) + cost-analytics API | Aggregates the ledger for dashboards / public status | **Must add mode + retry-waste dimensions or they read 0** |
| Budget | `modules/services/budget_enforcement_service.py` | Reservation → settlement; per-ecosystem/agent quotas | Resume re-runs re-spend budget (made *visible*, not refunded) |

## 6. Communication & governance plane
When and how a transition reaches a human.

| Component | Where | Role | Ties to |
|---|---|---|---|
| Notifications | `modules/_models_core.py` (`Notification`), `notification_service.py` | `action_buttons` / `action_url` / `dedupe_key` / `group_key` | Out-of-thread mode-suggest / resume prompts |
| Event-driven comms | `modules/tasks/comms_strategy_tasks.py` (`dispatch_event_driven_comms`), `comms_strategy_service.py` | **Auto-dispatched** on `DegradationEvent`; deduped via `CommsStrategyDispatchLog` | Repeated-resume escalation channel |
| Work-follow-up backbone | escalate / approve / notify / report tools | How agents surface work mid-task | Mode/resume surfacing primitives |
| Audit | `_create_audit_escalation_task` in `graph_executor.py` (`:423`) | Routes a Task to Guard/Auditor | Privilege-escalating mode entry; repeated/destructive resume |
| Approval | `WorkflowApprovalRequest` + `safe_tool_node` | Pause-pending-approval gate | Gate mode entry / destructive resume |

## 7. Agent-surfaced UI plane
The **already-shipped** generative-UI stack. Rule: the backend emits existing shapes; the
frontend already renders them.

| Component | Where | Role |
|---|---|---|
| Message renderer | `frontend/src/components/MessageRenderer.tsx` | Switches on `metadata`/`content_type`; renders `_meta.ui` via `UIResourceRenderer` + agent-declared trigger resolver (`:541-645`); renders `artifacts` via `ArtifactRenderer` (`:652`) |
| Suggested actions | `Message.suggested_actions` (`modules/_models_core.py:1669`; via `AgentResponse.suggested_actions`, `response_schemas.py:384`) | Quick-reply pills — the lightweight "agent suggests a mode" |
| Artifacts | `frontend/src/components/.../ArtifactRenderer` (`quick_action` / `custom_field_form` / `approval_request`) | Richer pick-one-of-N mode selection |
| Approval affordance | `frontend/src/components/game-chat/GameApprovalCard.tsx`, `ApprovalToast.tsx` | In-thread "Resume / Adjust / Abandon" (reused for resume) |
| Selector pattern | `frontend/src/components/chat/ChatModeSelector.tsx` | ToggleButtonGroup to mirror for an operating-mode toggle (distinct from display-mode) |
| Chips / badges | `frontend/src/components/game/GameChip.tsx` | Active-mode indicator |
| WebMCP | `frontend/src/webmcp/WebMCPBridge.ts` (`PAGE_TOOL_PATTERNS`), `UIControlBridge.ts`, `tools/ecosystemTools.ts` | Browser-context agent drive (`_ui_command`, page tool registry) |
| Entity-management UI | `frontend/src/pages/AgentsPage.tsx`, `AgentEditPage.tsx` | The CRUD pattern to mirror for OperatingMode |

## 8. External integration & verification plane
The agents-as-code self-verification loop.

| Component | Where | Role |
|---|---|---|
| Local Coding Agent | `POST /api/external/tools/execute`; `../features/LOCAL_CODING_AGENT_INTEGRATION.md` | The external-agent profile (`mcp_direct`, full tool surface) — *you ARE the external agent* |
| Platform skills | `laborforge-platform`, `laborforge-smoke-test` | Call tools from host with the `lf_ext_` token; `send_message_to_agent` / `invoke_agent` chat a platform agent and assert |
| Python tests | `tests/unit`, `tests/integration`; `../development/TESTING.md` | pytest layers (Docker) |
| Frontend tests | `frontend/vitest.config.ts` (~117 specs); Playwright `frontend/tests/e2e/browser/` (`test_chat_flow`, `test_gamechat_llm_flow`, `test_agent_crud`) | Unit/component + browser E2E (tsc broken repo-wide → typecheck-budget gate) |

## 9. How a turn flows — and where modes/resume hook in

```
HTTP /api/chat  ── or ──  scheduler (jobs/scheduling.py)
        │                         │  job_contract.{model_tier, operating_mode}
        ▼                         ▼
   Conversation.conversation_metadata  ◄── the runtime carrier
        │  { model_tier, operating_mode, <resume marker> }
        ▼
   GraphFactory.build (graph_factory.py)
     1. resolve provider/model   ── resolve_tier_override (gated by model_override_policy)
     1b. resolve operating_mode  ── OperatingModeResolver  (gated by NEW mode_policy)   ◄── A7
     2. _get_agent_tools          ── job-stack policy ∩ lifecycle ∩ MODE (is_tool_allowed) ◄── A7
                                    ∩ activity_control (check_activity_allowed)            ◄── A7
     3. unified_prompt_builder    ── + mode-posture §                                      ◄── A7
                                    ── + "Resumption Context" § (if last_execution_error)  ◄── B1
     4. compile with checkpointer (AsyncPostgresSaver, langgraph_thread_id)
        ▼
   GraphExecutor.stream (graph_executor.py)
     · safe_tool_node gate (approval) ·· tool calls ·· cost callback (call_context+extra_metadata) ◄── §5 tag
     · on error: record last_execution_error / consecutive_errors; checkpointer persists state      ◄── B substrate
        ▼
   emit: LogEntry + MonitoringEvent + UnifiedCostRecord(request_metadata) + (conditional) comms/audit ◄── Part IV
        ▼
   save → SSE/WS → MessageRenderer (suggested_actions / artifacts / GameApprovalCard)               ◄── Part V
```

**The two new threads are deliberate mirrors of existing ones:**
- *Operating mode* mirrors the **model-tier override chain** (carrier → resolver → policy gate
  → applied in `_get_agent_tools` + prompt), so it inherits a proven, fail-closed path.
- *Resume* mirrors the **error-capture** that already happens in `graph_executor.py`; it only
  adds the *surfacing* (prompt section + tool) the executor never wired to the prompt.

---

# Part II — The initiative: context & locked decisions

Two capabilities are missing for structured, resilient autonomous agent work:

1. **Operating modes** — an agent should run in a purpose-built posture (plan / investigate /
   audit / content-creation) that scopes it to a *subset* of tools, jobs, and workflows plus a
   focused behavioral instruction. LaborForge has every primitive but no mode concept. Not every
   agent needs one — modes are **opt-in**.
2. **Resume-after-bug** — when an autonomous task hits a bug, the agent should pick up where it
   left off. The durable substrate exists; the agent is **never told it is resuming or why it
   stopped**. The gap is *communication + safe re-execution*, not storage.

**Decisions locked with the stakeholder:**
- Modes = **first-class authored entity** (table + package YAML + versioning + MCP authoring
  tools), mirroring agents/jobs/skills — operator-curatable & round-trippable.
- Activation = **both** job/schedule-declared (autonomous backbone) **and** an agent self-select
  tool (interactive / self-directed).
- Resume scope (v1) = **communicate + recovery-context tool + idempotency hardening** (defer the
  autonomous auto-resume orchestrator).

**A (modes)** and **B (resume)** can ship independently. Recommended order: B's communication
slice is small and de-risks A's autonomous runs, so land **B1 → A → B2**.

---

# Part III — Capability A — Operating Modes (first-class entity)

### A1. Data model + migration
New `OperatingMode` ORM model in `modules/models.py`, ecosystem-scoped and shaped like
`JobTemplate` (owner_ecosystem_id, slug, canonical_id, display_name, description, visibility,
assignability, is_published). Behavioral payload mirrors the two proven scoping shapes —
`DEFAULT_LIFECYCLE_RESTRICTIONS` (`modules/agents/lifecycle.py:22`) and job
`tool_policy`/`workflow_policy`:

- `tool_policy` JSONB — `allowed_tools` (wildcard patterns), `always_exclude`, `max_tools`
- `capability_policy` JSONB — `allowed_capabilities`
- `job_policy` JSONB — `allowed_job_categories`
- `workflow_policy` JSONB — `categories_allowed` / `always_exclude`
- `prompt_addition` Text — the posture instruction injected into the system prompt
- `skill_slugs` JSONB (optional) — skills to inject when the mode is active
- `model_tier` String (optional) — reuse the tier→capability resolver, **never** a model literal
- `enforcement` String — `strict` (filter tool surface) vs `advisory` (prompt-only); default `strict`

Migration via `alembic revision --autogenerate` **in a non-worktree checkout** (worktree
`down_revision` goes stale → multiple-heads at merge). Hard merge constraint.

### A2. Entity service (write-spine)
`OperatingModeService` in `modules/services/entity_management/`, following
[`ENTITY_SERVICE_PATTERN.md`](./ENTITY_SERVICE_PATTERN.md) and mirroring `JobService`. All four
doors (Import / Seed / REST API / MCP) converge here — **no direct ORM writes**. Add
`OperatingMode` to `WATCHED_ENTITIES` in `scripts/maintenance/check_direct_orm_writes.py`.

### A3. Authoring surface (package-as-code)
- **Reader:** `OperatingModePackageReader` in `modules/import_package/reader.py` (alongside
  `JobPackageReader`), exposing `.validate()` for the analyzer.
- **Schema:** add `operating_mode` schema under `_templates/ecosystem/schemas/`; **read the
  existing schemas + `capability_taxonomy.yaml` + `models.py` first** (peer YAML is informal).
- **Analyzer/signature:** wire into `modules/import_package/analyzer.py`; manifest edits require
  re-signing via `signature_verifier.py`.
- **REST + MCP:** thin router in `modules/api/` + authoring tools on an existing admin/authoring
  MCP server (`create_operating_mode`, `list_operating_modes`, `assign_mode`, `enter_mode`).
  Rebuild the affected `mcp-*` container after edits.

### A4. Versioning registration
Add `"operating_mode": OperatingMode` to `ENTITY_MODELS` and a field list to `SNAPSHOT_FIELDS`
in `modules/services/version_service.py:65` (8th entity type). Auto-versioning hooks
(`services/auto_versioning.py`) fire on significant-field changes.

### A5. Activation path 1 — job/schedule-declared (autonomous backbone)
Thread `operating_mode` through the **exact seams** `model_tier` already uses
(`modules/jobs/scheduling.py:206`): `manifest.job_contract.operating_mode` → per-schedule
override → scheduled-task dataclass (next to `model_tier`, `:36`) → `Task` metadata (`:447`) →
`conversation_metadata`.

### A6. Activation path 2 — agent self-select tool
An `enter_mode(mode_slug)` MCP tool that writes `operating_mode` into the live
`conversation_metadata`, gated by the agent's `mode_policy` (A7). Symmetric `exit_mode`. In
*suggest* form (vs. apply) it emits a `suggested_actions` pill / artifact (Part VI) targeting the
gated mode-set endpoint instead of switching silently.

### A7. Runtime application (the enforcement core)
Mirror the tier-override chain (`graph_factory.py:1297` reads `conversation_metadata["model_tier"]`;
resolved by `resolve_tier_override`, `unified_model_resolver.py:272`, gated by `model_override_policy`):

- New `OperatingModeResolver` resolves `conversation_metadata.operating_mode` → a mode record,
  **gated by a new agent `mode_policy`** (allow / deny / allowlist). Fail-closed: unknown/forbidden
  mode → no mode (current behavior).
- **Tool scoping** applied as a *final restriction layer* inside `_get_agent_tools` (after job-stack
  policy, where lifecycle restrictions already filter), reusing `is_tool_allowed()` verbatim. Modes
  **narrow, never grant** (intersection wins on a mode+job conflict).
- **Prompt posture** injected as a new *dynamic* section in `unified_prompt_builder.py` (near the
  scratchpad section, ~`:2468`); keep it short under the cache-first contract (`prompt_budget.py`).
- **Job/workflow gating** filters the assignable job stack + workflow categories by the mode's
  policies. **Skills** in `skill_slugs` injected via the skills prompt path.
- `model_tier` (if set) flows through the existing resolver — no model literals.
- **Intersect with `activity_control`:** read `check_activity_allowed()` (`activity_control/gates.py:175`)
  so a mode never re-enables a paused activity category.

### A8. Opt-in + seed
Modes apply only when an agent has `mode_policy != deny` and a mode is selected/declared — default
off, so existing agents are unaffected. Seed 3–4 canonical **system** modes in the admin ecosystem
(cascade to all): `investigate` (read/search, no writes), `audit` (read + diagnostics, writes
excluded), `plan` (planning/memory, no destructive), `content_creation` (content write-spine +
publish). Author per the migration-template README.

---

# Part IV — Capability B — Resume-After-Bug

### B1. Communicate the interruption (the core gap)
- **Capture → surface:** error fields are already recorded in `graph_executor.py`
  (`last_execution_error`, `consecutive_errors`, `_classify_provider_error`). Add a new
  **"Resumption Context"** dynamic section to `unified_prompt_builder.py`, built like
  `_build_scratchpad_context`: when resuming after a recorded error, render *what interrupted you,
  the error class, and your scratchpad/todos so far*. Absent on clean turns.
- **On-demand tool:** `get_recovery_context()` returning `{ resuming?, last_error_class,
  last_error_detail, completed_steps, pending_todos, retries_left, backbone_healthy }` — assembled
  from the checkpointer thread + scratchpad + `task_recovery` budget + `llm_backbone_blocked()`.
- Reuse `plan_reconstruction_service` to render "here's what was tried."
- **Surface it:** feed `get_recovery_context` into a `GameApprovalCard` ("Resume / Adjust /
  Abandon") in-thread + a `Notification` for out-of-thread/autonomous cases (Part VI — reuse the
  affordance, distinct trigger).

### B2. Idempotency hardening
Make re-runs safe. Extend existing patterns: write-spine convergence
([`WRITE_SPINE_CONVERGENCE.md`](./WRITE_SPINE_CONVERGENCE.md)), `task_recovery` dedup, and
`summary_dedupe_service`. Concretely: a per-step **idempotency key** on mutating tool actions
(conversation + step + action signature) so a replayed step is a no-op if already applied.
Prioritize the highest-frequency autonomous side effects (content writes, memory writes, social
events) which already have service-layer choke points.

### B3. Reuse, don't rebuild
The auto-resume *orchestrator* is **deferred**. Existing `task_recovery` (backbone-aware deferral
that doesn't burn retries) + `bootstrap_doctor` already cover most re-queueing; v1 only adds the
*communication* layer so a re-run is intelligent.

---

# Part V — Cross-cutting integration (logging · events · cost · comms · audit · timeline)

Both capabilities produce state transitions that must be **logged, attributed, surfaced, and (when
appropriate) communicated** — or they become the next phantom-zero. What fires **automatically**
vs. needs **explicit wiring**:

| Concern | Auto? | Seam to call / extend |
|---|---|---|
| LLM **cost rows** | ✅ litellm callback on every provider call | — |
| Mode / resume **cost dimension** | ❌ wire | `extra_metadata={operating_mode, resume_attempt, original_task_id}` to `call_context()` (`litellm_cost_callback.py:53`) → `UnifiedCostRecord.request_metadata`. A mode's `model_tier` already changes the model, so pricing is auto-correct — only the *tag* is needed |
| Cost **analytics / status** | ❌ wire (else phantom-zero) | Extend `CostMetricsCollector.collect()` (`metrics/costs.py:32`) + cost-analytics to group by `operating_mode` and count `resume_attempt>0` (retry-waste) |
| **Structured log** | ❌ wire | `LogEntry` (category `agent_operating_mode` / `task_recovery`; INFO, WARNING if privilege-escalating) — pattern in `degradation_action_service.py` |
| **Monitoring event** | ❌ wire | `emit_agent_event` / `emit_task_event` (`event_bus.py`); add `AGENT_MODE_ENTERED/EXITED` + `TASK_RESUMED_AFTER_ERROR` |
| **Human comms** | ⚠️ conditional | Repeated-resume/escalation → `DegradationEvent(event_type="escalation")` **auto-fires** `dispatch_event_driven_comms`; privilege-escalating mode entry → `Notification` (reuse `dedupe_key`) |
| **Audit** | ❌ wire | `_create_audit_escalation_task` (`graph_executor.py:423`) → Guard/Auditor |
| **Timeline** | ❌ wire | Extend `plan_reconstruction_service` to read the mode/resume `LogEntry` categories (or a `routing_decision`-style marker it already ingests) |
| **Approval gate** | ❌ wire (opt-in) | `tool_requires_approval` / `WorkflowApprovalRequest` at `safe_tool_node` |

**Communicate-if-appropriate thresholds** (avoid alert fatigue; reuse dedupe):
- Clean single resume → log + event only, **no human ping**.
- Repeated resume (≥ N on the same task) or resume of a destructive/irreversible action →
  `DegradationEvent` escalation (auto-comms) + audit task.
- Privilege-*narrowing* mode (investigate/audit) → log + event only.
- Privilege-*escalating* mode, or self-selecting an allowlisted-only mode → notify + optional approval.

**`activity_control` intersection:** the mode resolver reads `check_activity_allowed()`
(`activity_control/gates.py:175`) and intersects — a mode never re-enables a paused category.
Mode = authored scoping entity; `activity_control` = runtime pause axis; they compose.

**Resume cost is real money:** every re-run hits the budget again. v1 makes it *visible* (tag
`resume_attempt`/`original_task_id`; report gross-vs-retry-waste). A budget "credit" is **out of scope**.

---

# Part VI — Frontend & agent-surfaced UI (reuse our existing primitives)

LaborForge already ships the agent-surfaced / generative-UI stack. The rule: **the backend tools
emit the existing shapes — the frontend already renders them.** The genuine new build is the
*management* surface + an *active-mode indicator*.

| Surface | Reuse (existing primitive) | New? |
|---|---|---|
| Agent **suggests** a mode (lightweight) | `Message.suggested_actions` (`_models_core.py:1669`; via `response_schemas.py:384`) → quick-reply pills | reuse |
| Agent **suggests** a mode (pick-one-of-N) | `Message.artifacts` `quick_action`/`custom_field_form` → `ArtifactRenderer` (`MessageRenderer.tsx:652`) | reuse |
| Bespoke mode **widget** (optional) | `_meta.ui.resourceUri="ui://…"` → `UIResourceRenderer` + trigger resolver (`MessageRenderer.tsx:541-645`) | reuse |
| **Active-mode indicator** | metadata badge in `MessageRenderer` + `GameChip` near composer | small build |
| Persistent **toggle** (optional) | mirror `ChatModeSelector` (`chat/ChatModeSelector.tsx`) | optional build |
| **Resume / abandon** prompt | `GameApprovalCard` (`game-chat/GameApprovalCard.tsx`; has approvals test) + `ApprovalToast`; feed Resumption Context into the body | reuse affordance, new trigger |
| Out-of-thread suggest/resume | `Notification.action_buttons` → `NotificationItem` | reuse |
| **Mode management (CRUD)** | mirror `AgentsPage` + `AgentEditPage` | build |
| Browser-context drive (WebMCP) | register mode tools in `PAGE_TOOL_PATTERNS` / `ecosystemTools.ts`; `UIControlBridge` `_ui_command` | reuse |

**The tie-in work is the backend emitting these shapes, not new components.** Whichever way a mode
is suggested/selected, the click dispatches to the **`mode_policy`-gated** mode-set endpoint
server-side — the affordance never bypasses the gate.

**Nuance — the resume endpoint is approval-scoped:** `POST /{slug}/resume`
(`modules/api/conversations.py:4799`) resumes **after tool approval/denial**, not after an error.
Resume-after-bug reuses the *card + button affordance* but is a **distinct trigger** — wire it to
the pause/resume mechanism (the autonomous pause/resume near `conversations.py:5926` is the closer
base); do **not** assume the approval endpoint covers it.

---

# Part VII — Execution

## Sequencing (granular, one logical change per commit)
1. **B1a** — Resumption Context prompt section (read-back of existing error fields). *Small, high-leverage.*
2. **B1b** — `get_recovery_context` MCP tool.
3. **B1c** — Resume instrumentation (inseparable): `LogEntry` (`task_recovery`) +
   `emit_task_event(TASK_RESUMED_AFTER_ERROR)` + cost-tag (`resume_attempt`/`original_task_id`).
4. **A1–A2** — `OperatingMode` model + migration + `OperatingModeService` (write-spine).
5. **A3–A4** — package reader/schema/analyzer + versioning registration.
6. **A7** — runtime resolver + `mode_policy` gate + tool/prompt/job/workflow scoping + `activity_control` intersection.
7. **A7b** — Mode instrumentation: `LogEntry` + `emit_agent_event(AGENT_MODE_ENTERED/EXITED)` + cost-tag;
   audit-escalation + approval gate for privilege-escalating entry.
8. **A5/A6** — job-contract threading + `enter_mode`/`exit_mode` tools.
9. **A8** — seed canonical system modes.
10. **A9 (frontend)** — OperatingMode management UI (mirror `AgentsPage`/`AgentEditPage`) + active-mode
    indicator; register mode tools in the WebMCP page registry. *Suggestion + resume rendering is reuse.*
11. **Surfacing (closes phantom-zeros)** — extend `CostMetricsCollector` + cost-analytics (mode + retry-waste);
    extend `plan_reconstruction_service` for mode/resume timeline steps; add to status/admin metrics.
12. **B2** — idempotency keys on the top mutating tool paths.

Each is its own commit; instrumentation (3, 7) ships *with* its feature; multi-commit branch →
**Rebase and merge** (preserves revertability).

## Risks & gotchas
- **Migration in a worktree** → multiple-heads. Author A1's migration on a non-worktree checkout.
- **Enforcement at the tool-surface, not advisory-only** — the action critic blocks *after* the LLM
  decides; `strict` modes must filter `_get_agent_tools` so forbidden tools never appear.
- **Cache-first prompt** — mode posture + resumption section are dynamic; oversized additions bust the
  cache (`prompt_budget.py` may silently truncate). Keep them tight.
- **No operator env knobs / no model literals** — `mode_policy` + cascading config; model via tier resolver only.
- **MCP staleness** — rebuild affected `mcp-*` containers after authoring-tool / module edits.
- **Least-privilege intersection** — a mode can only *narrow*, never escalate (security-review the resolver).
- **Phantom-zero** — a logged-but-unaggregated transition still reads "0"; every dimension needs the write
  AND the collector/status query.
- **Comms spam** — human notification only behind the thresholds; reuse `dedupe_key` / `CommsStrategyDispatchLog`.
- **Budget double-count** — resume re-runs re-spend; v1 makes it *visible*, does not refund.
- **Don't fork a new UI primitive** — emit the existing shapes; the `/resume` endpoint is approval-scoped.

## Verification
Lean on documented infra: [`../development/TESTING.md`](../development/TESTING.md), the
`laborforge-smoke-test` + `laborforge-platform` skills, and
[`../features/LOCAL_CODING_AGENT_INTEGRATION.md`](../features/LOCAL_CODING_AGENT_INTEGRATION.md).

- **Unit:** resolver returns the correct *intersected* tool set; `mode_policy` honor/refuse;
  Resumption Context renders only when an error is recorded; idempotency key makes a replay a no-op.
  `docker exec laborforge-dev-api-1 pytest tests/unit/ -v`.
- **Integration:** seed a mode → declare it in a job contract → run the job-schedule runner → assert
  the tool surface is scoped and the prompt carries the mode section; simulate a mid-turn tool failure →
  assert the checkpoint persists, the re-run injects Resumption Context, and no duplicate side effects.
- **Integration (instrumentation):** after a mode-enter and a simulated resume, assert a `LogEntry`,
  a `MonitoringEvent`, and a `UnifiedCostRecord` with the `operating_mode`/`resume_attempt` tag exist;
  assert `CostMetricsCollector.collect()` returns non-zero mode + retry-waste dimensions (no phantom-zero);
  assert the transition appears in `plan_reconstruction`; assert privilege-escalating entry creates the
  audit task / approval request.
- **Smoke (no-LLM):** `lf tools call smoke`; round-trip the authoring tools.
- **Package round-trip:** `ecosystem_round_trip --action install` includes the mode; export under
  `AdminSessionLocal` preserves it.
- **Agents-as-code (self-chat):** via the external integration (`POST /api/external/tools/execute`),
  drive an agent into `investigate` mode and `invoke_agent` with a prompt that would normally hit a write
  tool → assert refusal/narrowing; trigger a mid-task error → assert the Resumption Context +
  `GameApprovalCard` surface. Browser self-chat: live at laborforge.local (Chrome-MCP) or a
  `test_gamechat_llm_flow`-style Playwright spec. *Agent-chat needs a healthy provider — default to the
  no-LLM smoke on the throwaway dev stack and gate agent-chat on provider health.*
- **Frontend:** vitest unit/component (`frontend/vitest.config.ts`; don't rely on `tsc` — typecheck-budget
  gate) + Playwright E2E in `frontend/tests/e2e/browser/` (add a mode-scope + resume-card spec).

---

## Related documentation
- [`ENTITY_SERVICE_PATTERN.md`](./ENTITY_SERVICE_PATTERN.md) · [`WRITE_SPINE_CONVERGENCE.md`](./WRITE_SPINE_CONVERGENCE.md) — the write-spine this entity joins
- [`PROMPT_COMPOSITION.md`](./PROMPT_COMPOSITION.md) — the cache-first prompt the new sections live in
- [`AGENTIAL_AUTONOMY_GATING_SPINE.md`](./AGENTIAL_AUTONOMY_GATING_SPINE.md) — the autonomy axes a mode intersects
- [`MEMORY.md`](./MEMORY.md) · [`AGENT_MEMORY_SCRATCHPAD_ANALYSIS.md`](./AGENT_MEMORY_SCRATCHPAD_ANALYSIS.md) — scratchpad/working memory
- [`EXTERNAL_AGENT_INTEGRATION.md`](./EXTERNAL_AGENT_INTEGRATION.md) · [`../features/LOCAL_CODING_AGENT_INTEGRATION.md`](../features/LOCAL_CODING_AGENT_INTEGRATION.md) — the verification loop
- [`AI_AGENT_REFERENCE_INDEX.md`](./AI_AGENT_REFERENCE_INDEX.md) — the broader agent-doc index
