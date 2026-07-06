# Agent-Led Incident Review

LaborForge incident review turns operational signals into Auditor work without
adding a separate incident database. It reuses task dedupe, notification
collapse, bug-report correlation, timeline events, degradation history, and
integrity reports.

## Flow

1. Recovery or incident-producing code emits an `IncidentReviewSignal`.
2. `modules/services/incident_review_service.py` builds a canonical
   `incident_fingerprint` from subsystem, scope, trace/event/report references,
   recovery state, and a time bucket.
3. `TaskService` creates one deduped Auditor task for that fingerprint and
   recovery state.
4. `NotificationService` collapses human-facing alerts with the same fingerprint.
5. Timeline events record whether a review task was created or deduped.
6. The incident review workflow collects bounded evidence and routes it to
   Auditor.

## Multi-Tenant Work Tracking

Incident review is an admin-led system-agent workflow, but follow-up work must
land in the affected tenant's work surfaces. The routing contract is:

- Platform-wide incidents execute in the admin ecosystem.
- Ecosystem incidents execute in the affected ecosystem (`scope=ecosystem`,
  `entity_id=<ecosystem_id>`).
- Agent incidents resolve the agent's ecosystem before running tenant-scoped
  tools.
- MCP-instance incidents resolve the instance ecosystem when the instance is
  ecosystem-scoped; shared platform instances remain admin-scoped.

`IncidentReviewSignal` stores the resolved `target_ecosystem_id` in task input
and evidence. The scheduler honors that field only for system agents, preventing
ordinary tenant agents from using task input to cross ecosystem boundaries.

The internal project and campaign providers are the current supported execution
surface for incident follow-up. They are PostgreSQL-backed and tenant-scoped:

- Project and issue reads/writes join through `InternalProject.ecosystem_id`.
- Campaign reads/writes filter by `Campaign.ecosystem_id`.
- Campaign phase access verifies the parent campaign belongs to the active
  ecosystem before returning or mutating phase data.

External PM providers (Jira, Linear, GitHub, Asana) remain provider-code-ready
but are not part of this incident automation contract yet.

## Security And Performance Rules

- Incident PM tools use a task-level allowlist instead of Auditor's full tool
  surface.
- Native LangGraph planning tools are disabled for incident tasks to avoid loops.
- Incident tasks cap iterations and dedupe by incident fingerprint plus recovery
  state.
- PM writes should create project issues for concrete remediation and campaign
  progress/artifacts for multi-session incident response. Reports alone are not
  enough when actionable work remains.
- If no tenant project/campaign exists, agents should report the missing
  structure and use the internal fallback only when the tool layer exposes it.

## Seeded Agent Skills

- `post-incident-audit-review`: formal recovered-incident review with evidence,
  root cause, recovery verification, follow-up tasks, memory, and authored report.
- `active-incident-evidence-capture`: live evidence preservation during an
  incident, without forcing premature root-cause conclusions.

## Current Producers

- RAG bootstrap batches emit review signals when multiple retryable content items
  are queued for vectorization recovery.
- Stuck task recovery emits review signals when a meaningful batch of stuck work
  is recovered or rescheduled.
- Degradation recovery emits review signals for platform and ecosystem recovery.
- Platform integrity persistence emits review signals when status improves from
  `fail` or `warn`.
- Bug-report processing correlates high-severity, traced, or log-backed reports
  into the same review path.

## Evidence Workflow

`incident-audit-review-workflow` collects logs, tasks, degradation events,
degradation states, integrity reports, timeline events, bug reports, and RAG
counts. The workflow then routes the packet to Auditor. The workflow gathers
evidence; Auditor makes findings and recommendations.

## First Example

The recovered RAG vectorization incident is the initial acceptance target. It
should result in a deduped Auditor task and report covering the model migration,
embedding dimensionality, RAG bootstrap recovery, stale task/session rollback
behavior, manual external-agent validation, and residual queue handling.
