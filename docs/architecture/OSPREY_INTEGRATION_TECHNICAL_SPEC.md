# Osprey Integration Technical Specification (Implementation-Ready)

## Document Control

- Status: Approved for development
- Audience: Backend, platform, infra, and agent runtime engineers
- Scope: Integrate Osprey as deterministic policy decisioning for LaborForge
- Effective date: 2026-04-02
- Replaces: prior draft of this document

---

## 1. Executive Summary

This document defines the production-intent Osprey integration for LaborForge with decisions locked before implementation.

Osprey is integrated as a deterministic policy rail for multi-tenant agent operations. It does not replace LangGraph execution, MCP architecture, or existing degradation/integrity systems.

The integration is intentionally constrained to deliver value without platform bloat:

1. Observe-first and enforce only where risk justifies latency.
2. Reuse existing stack primitives (TaskService, Celery queues, integrity checks, degradation actions).
3. Keep policy decisions tenant-safe and lineage-validated.
4. Provide rollback-safe rollout controls at ecosystem scope.

---

## 2. Product Quality Bar (No Slop)

All implementation must satisfy these quality constraints:

- No speculative abstractions without a phase-bound use case.
- No duplicate source of truth for mode, fail policy, or policy bundle activation.
- No post-facto "reject" for side-effecting operations; enforcement must happen pre-dispatch for gated actions.
- No global blast radius: every path is ecosystem-scoped and idempotent.
- No migration debt: schema changes are minimal, explicit, and test-covered.
- No UI-first expansion in early phases; API and operational correctness first.

---

## 3. Goals and Non-Goals

### 3.1 Goals

- Add deterministic policy decisioning for runtime events.
- Maintain strict ecosystem boundary across event emission, verdict ingest, and action enforcement.
- Integrate with existing subsystems:
  - tasks/jobs (`Task`, `TaskService`, Celery)
  - degradation/recovery (`DegradationState`, `DegradationEvent`, `DegradationActionService`)
  - integrity reporting (`PlatformIntegrityService`, `/api/integrity`)
- Support lifecycle controls:
  - policy bundle activation/versioning
  - mode rollout (`observe`, `enforce_selected`, `enforce_full`)
  - replay and audit.

### 3.2 Non-Goals

- Replacing LangGraph orchestration.
- Replacing MCP runtime/tooling architecture.
- Full Osprey UI embedding in initial launch scope.
- Introducing mandatory external stream infrastructure for MVP (Kafka/PubSub optional, not required for launch).

---

## 4. Locked Architecture Decisions

These decisions are final for pre-launch implementation:

1. **Transport strategy (MVP)**
   - Use DB outbox + publisher abstraction + internal verdict ingest endpoint.
   - Optional external stream adapter (Kafka/PubSub) remains behind interface; not required for launch.
2. **Config precedence**
   - `OspreyIntegrationConfig` table is authoritative for Osprey mode/fail policy/inline action types.
   - Cascading config provides defaults only when integration config row does not exist.
3. **Inline gate scope**
   - Inline gating applies only to configured high-risk action classes in `enforce_selected`/`enforce_full`.
4. **Failure policy**
   - Default `fail_open=true` for MVP.
   - Per-action fail policy override supported (`fail_closed` for critical outbound writes where explicitly configured).
5. **Source of truth for policy bundles**
   - DB metadata is authoritative for active bundle per ecosystem.
   - Artifact location is immutable and referenced by checksum + URI.
6. **Self-healing behavior**
   - Sustained Osprey unhealthy state downgrades affected ecosystems to `observe`.
   - Recovery does not auto-promote to enforcement unless explicitly configured.

---

## 5. Current Stack Mapping (Ground Truth)

Integration anchors:

- Tenancy resolution: `modules/api/dependencies.py` (`get_current_ecosystem_id`)
- Conversation runtime: `modules/conversations/graph_executor.py`
- Monitoring event bus: `modules/monitoring/event_bus.py`
- Task queue/scheduling: `modules/celery_app.py`, `modules/tasks/*`, `Task` in `modules/_models_core.py`
- Integrity: `modules/services/platform_integrity_service.py`, `modules/api/integrity.py`
- Degradation/self-healing: `modules/services/degradation_action_service.py`, `modules/tasks/self_healing_tasks.py`
- API registration: `runtime/api.py`

---

## 6. Target System Architecture

```text
LaborForge Runtime (FastAPI + LangGraph + Celery)
    |
    | policy events (ecosystem-scoped)
    v
LaborForge Osprey Adapter
  - event mapper
  - outbox writer
  - publisher transport adapter
    |
    v
Osprey decisioning
    |
    | verdict payloads
    v
LaborForge Verdict Consumer
  - schema validation + signature/source validation
  - lineage verification (event->ecosystem binding)
  - dedupe/idempotency
  - action mapping and execution
  - audit persistence
    |
    +--> DegradationActionService
    +--> TaskService/Celery
    +--> Integrity + admin APIs
```

---

## 7. Mode Model and Resolution

### 7.1 Modes

- `disabled`: no emit, no consume.
- `observe`: emit + persist verdicts; no blocking enforcement.
- `enforce_selected`: enforce only configured action classes.
- `enforce_full`: enforce all mapped enforceable verdicts.

### 7.2 Resolution Order

1. `OspreyIntegrationConfig` row for ecosystem.
2. Admin ecosystem default from cascading settings.
3. Platform default: `observe`.

Resolved mode is cached per request/turn for consistency during execution.

---

## 8. Contracts

### 8.1 OspreyEventV1 (Outbound)

Mandatory fields:

- `event_id`
- `occurred_at`
- `tenant.ecosystem_id`
- `action.type`
- `payload`

Rules:

- `event_id` is immutable and unique per ecosystem.
- `correlation_id` must propagate from runtime context where available.
- Payload must be redacted/normalized per event type policy.

### 8.2 OspreyVerdictV1 (Inbound)

Supported outcomes:

- `allow`, `challenge`, `reject`, `escalate`, `label_only`

Required validation:

- Valid schema version.
- Trusted source/auth verification.
- Event lineage exists and matches `ecosystem_id`.
- Verdict dedupe key not previously applied.

Reject verdict processing when any validation fails.

---

## 9. Event Taxonomy (Phase 1 Required)

1. Conversation lifecycle
   - `conversation.turn.started`
   - `conversation.turn.completed`
   - `conversation.turn.failed`
2. Tool execution
   - `tool.call.requested`
   - `tool.call.completed`
   - `tool.call.failed`
3. Task/job execution
   - `task.started`
   - `task.succeeded`
   - `task.failed`
   - `task.retried`
4. Integrity/degradation
   - `integrity.report.created`
   - `degradation.state.changed`

All emitted events include ecosystem scope and event lineage metadata.

---

## 10. Data Model

Add models in `modules/_models_core.py`:

1. `OspreyIntegrationConfig`
2. `OspreyPolicyBundle`
3. `OspreyEventOutbox`
4. `OspreyVerdict`
5. `OspreyActionExecution`

### 10.1 Required Constraints

- Unique: (`ecosystem_id`, `event_id`) for outbox.
- Unique: (`ecosystem_id`, `verdict_id`) for verdicts.
- Unique: `idempotency_key` for action execution.
- Indexed: `ecosystem_id`, outcome/action types, publish/applied statuses.

### 10.2 Retention

- Outbox retention window configurable.
- Verdict and action execution retention configurable by compliance profile.
- Retention jobs must be ecosystem-safe and non-blocking.

---

## 11. Service and Module Design

Create package: `modules/integrations/osprey/`

Files:

1. `contracts.py` - Pydantic contracts (`OspreyEventV1`, `OspreyVerdictV1`)
2. `event_mapper.py` - internal events -> Osprey events
3. `outbox_service.py` - transactional outbox writes
4. `publisher.py` - transport adapter + retry/backoff
5. `consumer.py` - ingest/validate/dedupe/lineage verify
6. `action_mapper.py` - verdict effects -> internal actions
7. `enforcement_service.py` - action execution + idempotent audit
8. `health_service.py` - transport lag/error health metrics
9. `mode_service.py` - mode resolution and transitions

---

## 12. Inline Gate Design (No Ambiguity)

### 12.1 Where the gate lives

Gate must run at the tool/integration dispatch boundary before side effects occur, not only on telemetry callbacks.

Primary integration points:

- Tool adapter wrappers used by conversation runtime.
- Outbound integration service boundaries (email/webhook/external writes).

### 12.2 Gate behavior

When mode requires enforcement for action type:

1. Build request with lineage metadata.
2. Await decision with strict timeout.
3. Apply decision:
   - `allow`: continue.
   - `challenge`: route to approval/human checkpoint.
   - `reject`: block execution and return safe message.
   - `escalate`: create admin review task and block/hold per policy.

### 12.3 Timeouts and fallback

- Default inline timeout: 300ms (configurable).
- On timeout/unhealthy:
  - If action configured `fail_open`: continue + emit warning.
  - If action configured `fail_closed`: block + create escalation task.

---

## 13. Enforcement Mapping (Execution Layer)

Map effects:

1. `label_add` -> label/flag persistence in target scope.
2. `escalate` -> follow-up admin review task through `TaskService`.
3. `reject` -> inline block for gated operation.
4. `degrade_entity` -> `DegradationActionService.execute_action(...)`.
5. `recover_entity` -> existing recovery path via degradation services.

Mandatory checks before apply:

- ecosystem match
- idempotency check
- action authorization
- durable audit write in `OspreyActionExecution`

---

## 14. Celery and Scheduling

Add `modules/tasks/osprey_tasks.py`:

- `osprey.flush_outbox` (default)
- `osprey.consume_verdicts` (high_priority)
- `osprey.reconcile_failed_actions` (low_priority)
- `osprey.health_check` (default)
- `osprey.replay_events` (low_priority, admin-triggered)

### 14.1 Operational constraints

- Avoid high-frequency polling explosion.
- Prefer long-running consumer process for verdict ingest when environment allows.
- If polling is used, interval must be explicitly justified and backlog-aware.

---

## 15. API Surface

Add `modules/api/osprey.py` and register in `runtime/api.py`.

Admin/superuser + ecosystem-aware:

- `GET /api/osprey/config`
- `PUT /api/osprey/config`
- `GET /api/osprey/policy-bundles`
- `POST /api/osprey/policy-bundles/activate`
- `GET /api/osprey/verdicts`
- `GET /api/osprey/action-executions`
- `POST /api/osprey/replay`
- `GET /api/osprey/health`

Internal service endpoint:

- `POST /api/osprey/internal/verdicts`

Security:

- Internal verdict endpoint requires scoped internal JWT.
- Public/admin endpoints enforce ecosystem authorization.

---

## 16. Integrity and Self-Healing

Extend `PlatformIntegrityService` checks:

- `osprey.transport.health`
- `osprey.outbox.backlog`
- `osprey.verdict.consumer_lag`
- `osprey.verdict.apply_error_rate`
- `osprey.policy.coverage`

Self-healing extension in `modules/tasks/self_healing_tasks.py`:

- sustained unhealthy Osprey -> downgrade affected ecosystems to `observe`.
- emit degradation event + notify admins.
- restore recommendation after sustained healthy window.
- auto-restore to prior enforcement mode only when explicitly configured.

---

## 17. Security and Compliance Requirements

Required controls:

- Never trust verdict tenant field without lineage check.
- Enforce ecosystem filter on all writes/reads.
- Verify verdict source authenticity.
- Redact secrets/PII from outbound payloads.
- Maintain immutable audit trail for verdict apply/skips/failures.

Define explicit payload redaction policy by event type before implementation starts.

---

## 18. Observability

Metrics:

- outbox pending by ecosystem
- publish success/failure
- verdict ingest rate
- verdict->action latency
- action failure by effect type
- inline timeout rate
- enforce->observe fallback count

Logging fields:

- `ecosystem_id`, `event_id`, `verdict_id`, `action_type`, `correlation_id`

Tracing:

- propagate `correlation_id` from event emission through action execution.

---

## 19. Rollout Plan and Exit Criteria

### Phase 1: Observe Foundation

Deliver:

- contracts, mapper, outbox, publisher, verdict persistence
- no blocking enforcement

Exit:

- stable emit/ingest
- no tenant leakage
- API-visible verdict history

### Phase 2: Control Plane

Deliver:

- integration config, policy bundles, health endpoints
- mode resolution and governance controls

Exit:

- activation and rollback validated
- integrity checks active

### Phase 3: Enforce Selected

Deliver:

- inline gate for selected high-risk action classes
- fail policy overrides per action class

Exit:

- acceptable false positive rate
- no material UX regression
- deterministic idempotent action apply

### Phase 4: Self-Healing Closure

Deliver:

- automatic degrade to observe on sustained failure
- clear recovery workflow and restoration policy

Exit:

- outage simulation validates fallback and recovery

---

## 20. Test Strategy (Required)

### 20.1 Unit

- contract validation
- mapping correctness
- mode resolution
- dedupe/idempotency
- lineage validation logic

### 20.2 Integration

- outbox -> publish -> ingest -> apply flow
- ecosystem isolation (A cannot affect B)
- degradation/recovery effect mapping

### 20.3 E2E

- conversation/tool flow through policy rail
- task failure -> escalation creation
- integrity report includes Osprey checks

### 20.4 Failure Modes

- Osprey unavailable
- verdict lag
- duplicate verdict delivery
- malformed verdict
- partial action apply with retry
- inline timeout with fail_open/fail_closed behavior

No phase exits without corresponding automated tests.

---

## 21. File-by-File Implementation Plan

### 21.1 New Files

- `modules/integrations/osprey/contracts.py`
- `modules/integrations/osprey/event_mapper.py`
- `modules/integrations/osprey/outbox_service.py`
- `modules/integrations/osprey/publisher.py`
- `modules/integrations/osprey/consumer.py`
- `modules/integrations/osprey/action_mapper.py`
- `modules/integrations/osprey/enforcement_service.py`
- `modules/integrations/osprey/health_service.py`
- `modules/integrations/osprey/mode_service.py`
- `modules/tasks/osprey_tasks.py`
- `modules/api/osprey.py`
- tests under `tests/unit/integrations/osprey/` and `tests/integration/osprey/`

### 21.2 Existing Files to Modify

- `modules/_models_core.py`
- `alembic/versions/*` (autogenerated migration)
- `modules/conversations/graph_executor.py` (event emission + inline gate integration point)
- tool/integration dispatch wrappers for pre-dispatch policy check
- `modules/celery_app.py` (routes + beat/consumer scheduling)
- `modules/services/platform_integrity_service.py`
- `modules/tasks/self_healing_tasks.py`
- `runtime/api.py`

---

## 22. Pre-Development Readiness Checklist

Before writing production code:

- Confirm redaction policy by event type.
- Confirm action classes in initial `inline_action_types`.
- Confirm default fail policy per action class.
- Confirm verdict auth/signature mechanism.
- Confirm transport adapter enabled for environment profile.
- Confirm migration naming and ownership.

Development does not start until all checklist items are decided.

---

## 23. Definition of Done

Done means all are true:

- Required events emitted from conversation, task, and integrity/degradation pathways.
- Verdicts ingested, validated, persisted, and applied idempotently.
- Ecosystem-scoped mode controls enforced with clear precedence.
- Integrity includes Osprey health and effectiveness checks.
- Self-healing can safely downgrade enforcement under sustained unhealthy conditions.
- Replay and audit APIs work for incident review.
- Automated unit/integration/E2E/failure-mode tests pass in Dockerized environment.
- Operational runbook validated by dry-run simulation.

---

## 24. Suggested PR Slices (Execution Order)

1. Schema + contracts + outbox
2. Publisher + verdict ingest + persistence
3. Enforcement mapping + action execution + API controls
4. Inline gate for selected actions
5. Integrity checks + self-healing downgrade logic
6. E2E/failure-mode tests + runbook validation

