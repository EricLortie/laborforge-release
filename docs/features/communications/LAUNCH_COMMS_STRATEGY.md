# Launch Comms Strategy

## Overview
LaborForge now has a first-class `comms_strategy` contract that connects seeded ecosystem settings, scheduled cadence evaluation, workflow orchestration, notification delivery, and launch-facing observability.

The implementation is intentionally compositional:

- `ecosystems.settings.comms_strategy` is the source of truth for platform defaults and tenant overrides.
- `CascadingConfigManager.get_comms_strategy_config()` resolves the contract with admin inheritance.
- `CommsStrategyService` previews due lanes, maps channels to executors, evaluates degraded-mode fallback, and records execution history in `Task` rows.
- `modules.tasks.comms_strategy_tasks.run_due_comms_strategies` is the scheduled evaluator.
- Seeded communication workflows provide reusable orchestration shells for launch announcements, incidents, digests, ecosystem broadcasts, and operator alerts.

## Contract Shape
The `comms_strategy` contract covers:

- strategy identity, enablement, mode, and phase
- audience definitions
- per-channel delivery policy
- cadence lanes
- approval and fallback behavior
- quiet hours
- watch-event defaults
- job/profile preferences
- observability defaults

Admin defines the platform default in `imports/packages/platform/ecosystems/admin/ecosystem.yaml`, and tenant ecosystems can override just the fields they need.

## Scheduler And Orchestration
The runner is a scheduled task, not a monolithic campaign engine.

- Celery Beat evaluates due comms lanes every 15 minutes through `run_due_comms_strategies`.
- Each due lane becomes a normalized execution intent.
- Notification-only lanes can dispatch directly through `NotificationService`.
- Other lanes queue seeded workflows and record the outcome in a communication-category `Task`.

This keeps cadence deterministic while leaving branching and delivery fanout reusable.

## Channel Surface
The strategy service exposes an executor registry that maps channels to current LaborForge delivery paths:

- `notifications` -> `NotificationService`
- `social` -> social workflows and social MCP tools
- `content` -> content workflows and content MCP tools
- `email` / `sms` / `voice` -> communication MCP tools and provider-backed services
- `federation` -> workflow/hook surface backed by federation settings

The watch-event dispatcher now supports `notification` deliveries directly, which closes the earlier gap between watch configuration and operator-facing notification output.

## Workflow Seeds
The following system workflows are now seeded under `imports/packages/platform/system/workflows/communication/`:

- `launch-announcement-fanout`
- `incident-degradation-comms`
- `scheduled-digest-fanout`
- `ecosystem-update-broadcast`
- `operator-alert-review-queue`

These are orchestration-layer assets: they prepare, summarize, and log comms payloads consistently so operators can reuse them across ecosystems.

## Job Presets
Launch-oriented reusable jobs are now seeded:

- `operator-notifier`
- `incident-communicator`
- `digest-curator`
- `ecosystem-social-publisher`

These are capability presets, not the system of record. They complement `comms_strategy` by giving agents a reusable tool/workflow surface when an ecosystem wants agent-assisted comms execution.

`campaign-manager` remains the existing coordination preset for longer multi-phase rollout work.

## Operator UX
The authenticated settings shell now includes a `Comms Strategy` tab that supports:

- inspecting the resolved config and inheritance state
- editing a JSON override
- resetting to inherited defaults
- previewing due lanes
- running the strategy evaluator on demand
- reviewing recent execution records

The integrations hub also surfaces a launch-comms summary and links into the dedicated settings tab.

## Integrity Coverage
Platform integrity now validates the comms contract directly through `evaluate_comms_strategy_contract()` and reports it as `graceful_failure.comms_strategy_contract`.

This check verifies that:

- `comms_strategy` resolves for an ecosystem
- cadence and watch sections are present
- preview intents are shaped correctly
- the executor registry exposes core channels

## Operational Notes

- Execution records are stored in `Task` rows with `action_type="comms_strategy_lane"` and `task_category="communication"`.
- Degraded states can defer nonessential channels while still allowing operator notifications.
- The runner intentionally reuses existing workflows and services instead of introducing a separate campaign runtime.
