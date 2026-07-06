# Integration Watch Platform

## Purpose

The Integration Watch Platform gives LaborForge one durable, tenant-scoped runtime for push, poll, and hybrid subscriptions. Instead of each provider implementing its own event queue, polling loop, and routing logic, providers register watches, emit normalized `InboundEvent` rows, and dispatch through shared execution paths.

## Core Tables

- `IntegrationWatch`: durable registration for one provider/account/resource combination.
- `IntegrationWatchDelivery`: delivery targets for workflows, agents, service callbacks, or notifications.
- `InboundEvent`: normalized event envelope with dedupe, payload, processing status, and replay history.

## Current First-Class Consumers

- Email providers now onboard to this lifecycle.
- `google_mail` and `microsoft_mail` use `hybrid` watch mode with OAuth-aware state and poll fallback.
- SMTP/IMAP-style providers use `poll` mode.
- Webhook providers use `push` mode.
- Polling and webhooks both write `InboundEvent` rows before dispatch.
- Default email deliveries route into the existing `InboundEmailService`, which preserves current agent inbox behavior while making the ingress durable and replayable.
- Calendar providers now onboard to the same durable watch inventory for connected-account association and recurring health polling.
- `google_calendar` currently uses `poll` watch mode with periodic calendar-list verification and sync-state updates.
- Calendar watch onboarding currently covers account/watch health, connected-account association, and operator visibility.
- Deeper calendar change-event ingestion and routing is still a follow-on step.

## Runtime Contract

Provider adapters are responsible for:

- `build_watch()`
- `register_watch()`
- `renew_watch()`
- `cancel_watch()`
- `pull_changes()`
- `normalize_push_event()`
- `build_dedupe_key()`
- `health_check()`

The shared runtime is responsible for:

- persisting watch state per ecosystem
- scheduling poll work and renewals through Celery
- writing normalized `InboundEvent` rows before side effects
- dispatching to service callbacks, workflows, and direct agent execution
- exposing watch health through `/api/integration-watches`

## Operator Model

Use two distinct but related states:

- Provider connection state: configured, authenticated, active, revoked, expired.
- Watch runtime state: configured, connected, watching, degraded, paused, expired.

This separation matters because a provider can be connected while its watch is degraded, paused, or behind on polling.

The current operator surfaces are:

- `Email Providers` tab: provider-level watch badges, timestamps, and health.
- `Integration Hub`: stream-level watch counts and degraded-watch visibility.
- `/api/integration-watches`: inventory, summary, pause/resume, delivery targets, event history, replay.

## Execution Targets

`InboundEvent` dispatch supports:

- Service callback:
  `inbound_email` currently routes through `InboundEmailService`.
- Workflow target:
  creates a `WorkflowExecution` and queues it with `trigger_type="watch"`.
- Agent target:
  creates a watch-scoped conversation and runs the existing graph executor.

## Email Migration Notes

Email no longer depends on direct webhook/poll side effects alone:

- polling writes `InboundEvent` then dispatches
- webhook ingress writes `InboundEvent` then dispatches
- dedupe is keyed by mailbox + provider + message id
- watch state tracks `last_event_at`, `last_polled_at`, `next_sync_at`, `lease_expires_at`, and `last_error`

## Onboarding Matrix

Future streams should reuse the same contract rather than creating new runtime paths.

### Phase 2 candidates

- Calendar:
  one watch per connected calendar resource; deliveries can target workflows, reminders, and agent planning loops.
  Current build already covers provider/account watch inventory and health polling, so the remaining work is deeper event production and dispatch.
- Communication:
  one watch per channel/thread subscription; service callbacks can reuse existing inbound communication services.
- Content and RAG:
  watches for ingestion completion, indexing, or sync-delta events; deliveries can trigger workflow automations and operator notifications.

### Advanced consumers

- MCP and WebMCP:
  map resource subscriptions and long-running runtime streams onto `InboundEvent` semantics where durable replay or operator visibility is needed.
- Provider health, degradation, integrity, dashboard snapshots:
  emit internal events through the same envelope for automations and operator visibility.
- External SaaS:
  GitHub, Jira, Linear, Slack, Discord, Drive, and similar systems should implement adapter methods only, not new queueing/routing architectures.
- Federation, A2A, ActivityPub:
  treat these as event producers and/or delivery transports, while keeping the internal event persistence contract stable.

## Guardrails

- Do not bypass `InboundEvent` persistence for new provider event flows.
- Keep provider-specific state in adapter/config payloads, not in shared dispatch code.
- Prefer replayable event rows over direct side effects.
- Keep Celery as the only background scheduler for renewals and poll fallback.
- Keep watch naming generic; do not bake email-only assumptions into core abstractions.
