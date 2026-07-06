# Activity-Readiness Gate

**Status:** Implemented (2026-06-13). All five phases shipped; gate wiring
live-validated on the dev stack. Seed-integration end-to-end runs with the next
reset (provider healthy). See "Implementation phases" + "Validation" below.
**Problem owner:** prod launch — ambient agent activity fires before ecosystems are ready.

## Problem

During the laborforge.io `prod_launch` seed, ambient autonomous tasks
(`social_room_tasks.process_social_events`, `summary_tasks.check_conversation_inactivity`,
`scheduled_tasks.check_and_execute_due_tasks`, `workflow_tasks.recover_stale_workflow_executions`)
fired on their normal beat cadence **while the seed was still running and before
content archives were vectorized** (vectorization stuck at 9/724). This causes:

1. **Low-quality work** — an agent posting socially, generating content, or
   summarizing without its RAG/content archive is acting without its knowledge
   grounding. The archive *is* the value.
2. **Uncontrolled token burn** — ambient LLM activity during/before a launch,
   on a stack that isn't ready, spending against work that will be redone.

Root cause: the seed's single binary gate (`seeding_gate.set_seeding_in_progress`)
is cleared **early** — `scripts/seed/run_seed.py:824`, before the content audit —
"to let deferred vectorization run." But clearing that one gate un-gates *every*
ambient task platform-wide, not just vectorization. There is no per-ecosystem
"this tenant isn't ready to act yet" state distinct from "this tenant is
degraded/failed".

## Principle

Activity-readiness is a **lifecycle**, cascading platform → ecosystem → agent,
exactly like a post-launch buildout: a tenant is *provisioned* (seeded,
vectorized, agents onboarded) and only then becomes *active* (ambient autonomous
activity flows). The seed must drive this same lifecycle rather than activating
everything at creation time. This is a third gating axis, complementary to the
two that already exist:

| Axis | Question | Mechanism |
|------|----------|-----------|
| Oversight (AEP) | *May this tool call proceed?* | Osprey `check_oversight` / InlineGate |
| Provider health (#728) | *Is the LLM backbone up?* | `_llm_gate.skip_if_backbone_down` |
| **Activity-readiness (this)** | *Is this tenant/agent ready to act at all yet?* | **below** |

## Mechanism — reuse, don't invent

### The "not-yet-active" flag
- **Agents:** reuse the existing `Agent.awaiting_onboarding` (`_models_core.py:900`).
  It already means "not yet onboarded", keeps the agent `enabled=False` *without*
  the degradation semantics, and is already special-cased at the execution
  chokepoint (`graph_executor.py:1945` → `AGENT_AWAITING_ONBOARDING`, an info code
  not a fault). Ambient schedulers already skip `not enabled` agents.
- **Ecosystems:** reuse `LoadStateService` (`services/load_state_service.py`) — a
  per-ecosystem, cascading, task-typed allow/block/defer service that already
  emits `autonomy_deferred` hints and a sitewide notice. Add a
  `state_type="provisioning"` load-state. **Do NOT** use `Ecosystem.is_active=False`
  for provisioning — it is consumed as a *fault* by `graph_executor.py:1924`,
  `activity_control/gates.py:198`, `_should_skip_task` (`scheduled_tasks.py:274`),
  and `EcosystemReadinessValidator` (treats every inactive eco as a recovery
  target, `ecosystem_readiness_service.py:486`).

### The single chokepoint
`activity_control/gates.py::check_activity_allowed(category="autonomous_tasks")`
(`gates.py:175`) is the centralized cascading gate (ecosystem kill-switch →
admin `settings.activity_control` → ecosystem `settings.activity_control` →
agent `enabled` → conversation pause). Add **one** readiness branch: if the
ecosystem has an active `provisioning` load-state (or fails the readiness
predicate), return `allowed=False, effective_mode="paused"` for
`autonomous_tasks` while leaving `interactive_chat` allowed.

**Gap to close:** some ambient tasks bypass the layered guard and only call
`skip_if_backbone_down` — notably `social_room_tasks.process_social_events`
(iterates ecosystem rows directly at `social_room_tasks.py:138/178/277`). Route
those per-ecosystem loops through `check_activity_allowed("autonomous_tasks")`
(or the layered `scheduled_tasks._should_skip_task`).

### The readiness predicate (when a tenant flips to active)
An ecosystem is **ready** when all three hold:
1. **Executable** — `EcosystemReadinessValidator.validate(strict=False)` passes
   (enabled agents, resolved models, provider configured).
2. **Content vectorized** — that ecosystem's bucket reports `ok` from
   `collect_post_seed_content_audit` (`post_seed_content_audit.py:334`); i.e. no
   `vector_pending/failed/inconsistent`. (No-embedding-provider environments gate
   on `vector_pending==0` only — the audit already separates `vector_deferred`.)
3. **Onboarding done** — `Agent.filter(ecosystem_id==X, awaiting_onboarding==True).count()==0`.

## Seed integration

Replace the early global gate-clear (`run_seed.py:824`) with per-ecosystem
provisioning:
1. At seed start, every seeded ecosystem gets a `provisioning` load-state and its
   agents start `awaiting_onboarding=True` (agents already do).
2. Deferred vectorization/summarization still run (those are the seed's own work,
   gated only by the seeding-in-progress flag, not the readiness gate).
3. A **per-ecosystem** flip-to-ready, evaluated **after** the content audit:
   for each ecosystem, when the readiness predicate passes, `complete_load_state`
   for it. Ready ecosystems start acting while slow ones stay gated — no
   all-or-nothing.

## Post-launch buildout parity

`EcosystemService.create` (`ecosystem_service.py:182`) today births an ecosystem
`is_active=True` with no content. Give the create path the same `provisioning`
load-state, cleared by the same readiness predicate. `bootstrap_active_ecosystems`
(already called post-create) only *schedules* tasks; the activity gate prevents
them from *firing* until ready. Result: seed and runtime-create use one lifecycle.

## What's new vs reused

- **Reused:** `awaiting_onboarding`, `LoadStateService`, `check_activity_allowed`,
  `EcosystemReadinessValidator`, `collect_post_seed_content_audit`,
  `bootstrap_active_ecosystems`, cascading config.
- **New (small):** a `provisioning` load-state `state_type`; one readiness branch
  inside `check_activity_allowed`; a `compute_ecosystem_ready(ecosystem_id)`
  predicate composing the three checks; the per-ecosystem flip loop in the seed;
  the provisioning set in `EcosystemService.create`; routing the stray
  `skip_if_backbone_down`-only loops through the chokepoint.

## Collision warnings

1. **Never** overload `is_active`/`enabled` for provisioning (degradation owns them).
2. `settings.activity_control` has a degradation writer (`source="degradation"`,
   preserves interactive chat). A readiness writer must use a distinct `source`
   (e.g. `"provisioning"`) and not clobber a concurrent degradation pause — which
   is why the separate `LoadState` table is the safer vehicle for the ecosystem gate.
3. `run_seed.py:824` `set_seeding_in_progress(False)` is the exact line that
   un-gates everything early.

## Implementation phases

1. ✅ **Predicate** — `compute_ecosystem_ready(db, ecosystem_id)` (executable +
   content-vectorized + onboarding-done) + 6 unit tests.
   (`modules/services/activity_readiness.py`)
2. ✅ **Gate branch** — readiness check inside `check_activity_allowed` (blocks
   every non-`interactive_chat` category when the `provisioning` load-state is
   active), keyed on `is_ecosystem_provisioning`; routed the stray ambient loop in
   `social_room_tasks.process_social_events` through the gate. 4 unit tests.
   (`modules/activity_control/gates.py`)
3. ✅ **Seed lifecycle** — mark every tenant ecosystem provisioning at the
   global-seeding-gate → per-ecosystem handoff (before the gate clears, so ambient
   work never runs ungated); flip converged ecosystems after the content audit;
   content-audit gaps are no longer a hard seed failure (was exit 14) — slow
   vectorization leaves an ecosystem provisioning, not the launch blocked. New
   `flip-ready-provisioning-ecosystems` beat sweep (5 min, no LLM) converges the
   rest. 3 unit tests. (`scripts/seed/run_seed.py`,
   `modules/tasks/activity_readiness_tasks.py`, `modules/celery_app.py`)
4. ✅ **Create parity** — `mark_ecosystem_provisioning` at the end of
   `EcosystemService._run_post_create_hooks` (runtime-only seam; seed/import skip
   it; admin id=1 never marked). 3 unit tests.
   (`modules/services/entity_management/ecosystem_service.py`)
5. ✅ **Validation** — gate wiring live-validated against the dev DB (see below).
   Seed-integration end-to-end (marks during seed, exit 0 on cold vectorization,
   beat flips on convergence) runs with the next reset under a healthy provider.

## Validation

**Gate wiring — live, dev stack, no LLM burn** (`scripts/debug/readiness_live_validate.py`):
delta-isolating run measuring each category's decision with and without a
provisioning mark on a real tenant ecosystem. Result **PASS**:

- With the mark, `autonomous_tasks` and `agent_to_agent` are owned by the
  readiness gate — `scope=ecosystem`, reason "Ecosystem is provisioning" — firing
  **above** the system policy layer.
- `interactive_chat` is **unchanged** by the mark (the gate never touches it).
- `compute_ecosystem_ready` correctly reported a converged tenant ready;
  `flip_ready_ecosystems` flipped it and cleared the load-state; the autonomous
  decision reverted to its baseline.

**Gate priority (design decision surfaced by validation):** the readiness branch
sits in `check_activity_allowed` *above* the system/degradation pause. So a
provisioning tenant is attributed precisely (eco scope, clear "provisioning"
reason) instead of being masked by a broader system pause. During the validation
the dev admin happened to be system-paused (LLM provider health critical — the
OpenRouter key was paused), which is exactly why the first naive run looked like a
failure: the *baseline* was already fully blocked at system scope. The
delta-isolating method is the correct way to test the gate on a degraded stack.

**No deadlock** (verified by audit): the only `check_activity_allowed` callers
that gate ambient work are `social_room_tasks`, `agent_outreach_executor`,
`scheduled_tasks`, and `graph_executor` (agent-only turns). RAG vectorization and
agent onboarding do **not** gate on activity, and onboarding turns explicitly
bypass the gate — so a provisioning ecosystem always has a path to convergence.

16 unit tests total across phases 1–4
(`tests/unit/services/test_activity_readiness.py`,
`tests/unit/services/test_flip_ready_ecosystems.py`,
`tests/unit/services/test_ecosystem_create_provisioning.py`,
`tests/unit/test_activity_gate_provisioning.py`).
