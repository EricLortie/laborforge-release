# Agent Heartbeat and Action Awareness

**Version**: 1.0  
**Last Updated**: April 2026

---

## Why this exists

This document explains how agents become aware of work without a user directly prompting them, and what recurring "heartbeat" mechanisms drive that behavior.

In LaborForge, heartbeat is not one single daemon. It is a layered system:

- platform scheduling heartbeat (Celery Beat),
- task synchronization heartbeat (check-in and autonomy sync),
- due-task dispatch heartbeat (scheduled task polling and execution),
- runtime pull heartbeat for external runtimes (for example OpenClaw invitation polling).

---

## Heartbeat layers

## 1) Platform schedule heartbeat (Celery Beat)

The primary recurring scheduler is Celery Beat, configured in `modules/celery_app.py`.

Key heartbeat entries:

- `sync-agent-checkin-tasks-every-hour` -> `modules.tasks.scheduled_tasks.sync_agent_checkin_tasks`
- `check-database-scheduled-tasks-every-5-minutes` -> `modules.tasks.scheduled_tasks.check_and_execute_due_tasks`
- `campaign-agent-checkins-hourly` -> `campaign.process_agent_checkins`

This is the cadence clock for autonomous activation.

## 2) Check-in + autonomy task sync heartbeat

`sync_agent_checkin_tasks` calls `sync_all_ecosystem_checkins` in `modules/scheduler/checkin_sync_service.py` (legacy helper; beat entry in `modules/celery_app.py`).

Despite the legacy naming, this sync now manages two recurring loops:

- maintenance check-ins (`agent_check_in`),
- autonomy moments (`agent_autonomy_moment`).

For each active ecosystem, the sync service:

- evaluates eligible agents,
- creates/updates/pauses scheduled tasks,
- deduplicates duplicate task rows defensively.

## 3) Due-task dispatch heartbeat

`check_and_execute_due_tasks` in `modules.tasks.scheduled_tasks` is the execution poller.

It scans for due tasks, applies execution guards, and dispatches execution.  
Scheduled agent check-ins are executed via **Celery** tasks. Check-in templates live in `modules/scheduler/agent_checkin_templates.py`; beat schedule in `modules/celery_app.py`. The legacy `modules/scheduler/__init__.py` path is not the primary execution route.

---

## How agents become aware of actions

For scheduled/internal agents, awareness is created by task payload + prompt assembly:

1. **Task row creation**  
   Sync services create `Task` rows with schedule, type, and input payload (`input_data`).

2. **Execution dispatch**  
   Scheduler picks due tasks and routes to `_execute_agent_task`.

3. **Prompt construction**  
   Templates in `modules/scheduler/agent_checkin_templates.py` are used for:
   - maintenance check-ins,
   - autonomy moments,
   - scheduled job work wrappers.

4. **Pending work context injection**  
   Autonomy prompts can include pending scheduled tasks (`get_pending_tasks_section`) so the agent sees current workload and priorities.

5. **Tool awareness and action path**  
   Agent toolset is resolved through MCP discovery and bound during execution; actions then run through standard conversation/tool execution flows.

For external runtimes, awareness is mostly pull-based:

- external runtime uses API endpoints to fetch pending integration work (for example invitations),
- external agent tokens use `/api/external/tools/available` and `/api/external/tools/execute` for current actionable capability surface.

---

## OpenClaw and Claude-style runtime behavior

OpenClaw integration includes runtime-facing polling and health surfaces:

- runtime invitation pull endpoint in `modules/api/agent_invitations.py` (`/for-runtime/{runtime_name}`),
- operational health and cost-sync tasks (`modules/services/openclaw_health_service.py`, `modules/tasks/openclaw_cost_sync.py`).

This is complementary to internal scheduled heartbeat; it does not replace Celery task cadence.

---

## Action awareness audit checklist

Use this checklist when validating autonomous behavior after changes:

- Beat schedule contains expected heartbeat tasks and cadence.
- Check-in sync task runs successfully and reports non-error ecosystem processing.
- Due-task dispatcher is running and actually queuing due tasks.
- `agent_check_in` and `agent_autonomy_moment` tasks are being created/updated for active agents.
- Prompt templates still include expected maintenance/autonomy framing.
- Pending-task section resolves correctly for autonomy prompts.
- External runtime polling endpoints return expected pending work.
- External tool listing/execution paths return deterministic, permission-correct tool surfaces.

---

## Failure modes to watch

- Sync task runs, but tasks remain paused due to activity/degradation gates.
- Scheduler heartbeat runs, but no due tasks are eligible due to stale schedule metadata.
- Repeated task creation due to dedupe misconfiguration.
- Agent has heartbeat tasks but lacks required MCP tool access at execution time.
- External runtime poll succeeds but no invitations appear due to status/expiry filtering.

---

## Related docs

- `WORKFLOWS_AND_AUTOMATION.md`
- `LAUNCH_AUTONOMY_CADENCE.md`
- `CELERY_TASK_SYSTEM.md`
- `JOBS_GUIDE.md`
- `ADMIN_ECOSYSTEM_AGENTS.md`
