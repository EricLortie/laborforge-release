# Platform Chat

Two persistent chat rooms in the **admin ecosystem** (id=1) that the
platform itself reads, writes to, and treats as a first-class context
surface for platform agents and operators.

| Room | Slug | Audience | Posts come from |
|---|---|---|---|
| Public Square | `platform-public` | Platform-wide read | High-signal lifecycle + milestone events; platform agents |
| Operations | `platform-private` | Superusers + admin agents | Failures, degradations, comms incidents, security findings |

These are not per-tenant rooms. They live exclusively in the admin
ecosystem and surface platform-level signal.

## What's in the box

- **Idempotent seeder** — creates / repairs both rooms on startup +
  hourly self-heal. Existing operator tweaks (e.g., manually-added
  participants) are preserved.
- **MonitoringEventBus → chat bridge** — subscribes to the in-process
  event bus and re-publishes a curated subset of events as
  `sender_type=system` messages. Tiered routing + per-event-class
  rolling rate limit with burst coalescing.
- **MCP tools** for read + post (mounted on `platform-debug` and
  `admin` servers) so any platform agent — internal or external,
  including the local coding agent — can interact with the rooms.
- **Celery beat self-heal task** + Celery worker init signal so events
  emitted in worker tasks (where most platform signal originates) flow
  through to the rooms.

## Files

| Path | Role |
|---|---|
| [`modules/services/platform_chat/__init__.py`](../../modules/services/platform_chat/__init__.py) | Public API surface |
| [`modules/services/platform_chat/rooms.py`](../../modules/services/platform_chat/rooms.py) | Slug constants + lookup helpers |
| [`modules/services/platform_chat/publisher.py`](../../modules/services/platform_chat/publisher.py) | `post_platform_chat_message` (sync + async) and `fetch_platform_chat_messages` |
| [`modules/services/platform_chat/bridge.py`](../../modules/services/platform_chat/bridge.py) | EventBus subscriber, routing table, formatters, rate limit |
| [`modules/services/platform_chat/bootstrap.py`](../../modules/services/platform_chat/bootstrap.py) | One-shot startup hook (`bootstrap_platform_chat`) |
| [`modules/services/platform_chat/mcp_tools.py`](../../modules/services/platform_chat/mcp_tools.py) | `PlatformChatToolsMixin` — tool methods consumed by both servers |
| [`modules/conversations/platform_chat_rooms_seeder.py`](../../modules/conversations/platform_chat_rooms_seeder.py) | The idempotent seeder |
| [`modules/tasks/platform_chat_tasks.py`](../../modules/tasks/platform_chat_tasks.py) | `self_heal_platform_chat` + `post_to_platform_chat_task` |
| [`tests/smoke_test_platform_chat.py`](../../tests/smoke_test_platform_chat.py) | Round-trip smoke through the external agent integration |

## Wiring

```text
                    ┌──────────────────────────┐
                    │ MonitoringEventBus        │   in-process singleton
                    │  (modules/monitoring)     │   per API + worker process
                    └───────────┬──────────────┘
                                │
                                ▼
            ┌──────────────────────────────────────┐
            │ start_platform_chat_bridge()          │
            │   subscribe('platform_chat_bridge')   │
            └───────────┬──────────────────────────┘
                        │
                        │ tiered routing, formatters,
                        │ rolling burst-coalesce window
                        ▼
   ┌─────────────────────────────────────────────────────────┐
   │  apost_platform_chat_message(room='public' | 'private') │
   └─────────────────────────────┬───────────────────────────┘
                                  │
                                  ▼  Conversation row in admin ecosystem
                          ┌──────────────────┐
                          │ Postgres          │
                          │  Message + WS pub │
                          └──────────────────┘
                                  │
                                  ▼
              Frontend chat (public room visible to all,
              private room gated to superusers + admin agents)
                                  │
                                  ▼
              MCP tools for agents:
                get_platform_chat_messages
                post_platform_chat_message
                list_platform_chat_rooms
```

The bridge runs in **both** the API process and every Celery prefork
worker. The API process is wired via [runtime/api.py](../../runtime/api.py)
inside the existing `_runner()` background-services task, and workers
are wired via the `worker_process_init` signal in
[modules/celery_app.py](../../modules/celery_app.py). Either path
calls `bootstrap_platform_chat(db)` which runs the idempotent seeder
then subscribes the bridge.

## Routing table

The bridge re-publishes a curated subset of `MonitoringEventType`s.
Routing is defined in
[`modules/services/platform_chat/bridge.py`](../../modules/services/platform_chat/bridge.py)
under `_ROUTES` — to add or move an event class, edit that table.

**Public room** (`platform-public`):
- `WORKFLOW_COMPLETED` — workflow lifecycle milestones
- `SOCIAL_POST_CREATED` — cross-tenant social activity
- `SKILL_CREATED` — platform capability changes
- `MODEL_PRICING_UPDATED` — pricing catalog updates

**Private room** (`platform-private`):
- `WORKFLOW_FAILED`, `WORKFLOW_NODE_FAILED`
- `AGENT_ERROR`
- `TOOL_FAILED`
- `QUOTA_EXCEEDED`, `QUOTA_WARNING`
- `LOG_ERROR`, `LOG_CRITICAL`
- `COMMS_PERMANENT_FAILURE`, `COMMS_PROVIDER_DEGRADED`,
  `COMMS_BUDGET_EXCEEDED`, `COMMS_RATE_ANOMALY`
- `SECURITY_FINDING_DETECTED`, `SECURITY_TOOL_BLOCKED`
- `SKILL_EXECUTION_FAILED`

### Rate limit + burst coalescing

A rolling 30-second window allows up to 3 events per event class. After
that, the bridge suppresses individual posts and emits a single
**coalesced summary** when the window rolls:

```
(coalesced) 7 additional log_error event(s) in the last 30s —
e.g. Tool failed: webhook (agent 12, ecosystem 4); …
```

This stops a noisy source from flooding a room without losing visibility
that something noisy is happening.

## How to use it

### From a Celery task or service (recommended for jobs)

```python
from modules.services.platform_chat import post_platform_chat_message

post_platform_chat_message(
    room="private",
    content="Migration 0042 backfill complete: 5.2M rows in 18m",
    event_type="ops.migration_complete",
    metadata={"migration": "0042_user_schema", "rows": 5_200_000},
)
```

Fire-and-forget from inside a request handler? Use the Celery task:

```python
from modules.tasks.platform_chat_tasks import post_to_platform_chat_task

post_to_platform_chat_task.delay(
    room="public",
    content=f"Workflow {wf.slug} completed in {duration}s",
    event_type="workflow.completed",
)
```

### From an MCP tool / agent context

The mixin is mounted on both `platform-debug` and `admin`. An LLM agent
running inside one of those servers sees three tools:

- `list_platform_chat_rooms` — discover slugs + bridge status
- `get_platform_chat_messages(room='public'|'private', limit=50)`
- `post_platform_chat_message(room=..., content=..., event_type=...)`

The calling agent's id is resolved from the MCP context, so posts are
attributed correctly without a separate impersonation seam.

### From the local coding agent (external integration)

Both tools are categorized as platform-debug tools, so the local coding
agent's default token has access without further configuration. After
`lf` reset, re-bootstrap the agent (per
[CLAUDE.md](../../CLAUDE.md#re-bootstrap-the-external-agent-after-every-reset))
and call:

```bash
lf tools call get_platform_chat_messages --param room=public --param limit=10
lf tools call post_platform_chat_message \
    --param room=private \
    --param content='Operator note: starting maintenance window'
```

## Verification — round-trip smoke test

Run the focused smoke test to verify the rooms exist, the bridge is
subscribed, and the round-trip through the external agent integration
works end-to-end (no LLM inference required):

```bash
docker exec laborforge-dev-api-1 python tests/smoke_test_platform_chat.py
```

What it checks:

1. `list_platform_chat_rooms` reports both rooms + bridge running.
2. `post_platform_chat_message` lands a tagged message in both rooms.
3. `get_platform_chat_messages` returns the just-posted message
   (round-trip with sender attribution + metadata preservation).
4. A synthetic `LOG_ERROR` event reaches the private room within 5s,
   proving the MonitoringEventBus → chat bridge is live.

Per project policy, run this against the main checkout (not a worktree)
since worktrees can't run the test stack — see
[CLAUDE.md memory note](../../CLAUDE.md#docker-first-development).

## Operational notes

### Re-seeding after a `lf` reset

The seeder is idempotent and runs on three triggers:

- API startup (in `_runner()`)
- Each Celery prefork worker init (`worker_process_init` signal)
- Hourly Celery beat: `platform-chat-self-heal-hourly`

After `lf` reset, the local coding agent's stored token may still point
at the *previous* registered agent — re-bootstrap it as documented in
[CLAUDE.md](../../CLAUDE.md#re-bootstrap-the-external-agent-after-every-reset)
before running the smoke test.

If you ever need to manually re-seed (e.g., after deleting a room
during debugging):

```bash
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.conversations.platform_chat_rooms_seeder import seed_platform_chat_rooms
db = SessionLocal()
try:
    print(seed_platform_chat_rooms(db))
finally:
    db.close()
"
```

### Adding a new routed event type

1. Add the event type to `MonitoringEventType` (in
   [`modules/monitoring/event_bus.py`](../../modules/monitoring/event_bus.py))
   if it doesn't exist yet.
2. Edit `_ROUTES` in
   [`modules/services/platform_chat/bridge.py`](../../modules/services/platform_chat/bridge.py),
   adding a `(target, formatter)` tuple. Targets are `"public"`,
   `"private"`, or `"both"`.
3. The hourly self-heal task re-subscribes; the new route is live next
   time the bridge runs (or immediately after restarting the API).

### Suppressing noisy events

If a real event class is too chatty for either room, two options:

- Lower the per-class burst by adjusting `_MAX_BURST` /
  `_WINDOW_SECONDS` constants in `bridge.py` (affects all event
  classes — preferred for global tuning).
- Drop the event from `_ROUTES` and emit it elsewhere (e.g., to
  `LogEntry` only).

### Failure modes

| Symptom | Likely cause | Fix |
|---|---|---|
| Smoke test reports "no rooms" | Admin ecosystem not seeded | Run normal seed flow; rooms get created on next bootstrap pass |
| Posts work but reads empty | Stale `local_agent_access.json` | Re-bootstrap local coding agent after `lf` reset |
| Bridge running but no events arriving | Worker process didn't subscribe | Restart Celery worker; check logs for `worker_process_init` errors |
| Same event posts twice in close succession | Multiple processes (API + workers) each posting | Expected — different events from different processes; rate limiter dedupes within process |

## Design choices worth knowing

**Why no schema change?** The existing `Conversation` model already
supports everything this needs: `is_social_room`, `access_level`,
`conversation_type=multi-agent`, `orchestration_mode=broadcast`,
`supervisor_agent_id`, `social_room_config` JSONB, deterministic slugs.
A migration-free integration was a hard requirement so this could ship
from a worktree without merge-blocking on Alembic head conflicts (per
the project's no-Alembic-from-worktree policy in repo memory).

**Why two rooms instead of one with filtering?** Different access
levels (`public` vs `private`) have meaningfully different audiences and
WebSocket fan-out paths. Doing it in one room with metadata-based
filtering would couple the public-readability of the high-signal feed
to the secrecy requirements of the operator-only feed. Two rooms keeps
the access policy enforcement boring and correct.

**Why a separate bridge subscriber, not direct posts from each emitter?**
The emitters (`emit_workflow_event`, `emit_agent_event`, etc.) already
exist and many are deep in hot paths. Adding posting logic into each
would scatter routing/formatting/rate-limit code across the codebase
and couple the chat surface to every emitter. The bridge sits at the
choke point — one place to evolve routing, one place to add summaries,
one place to rate-limit.

**Why mount the MCP tools on both `platform-debug` and `admin`?**
External integrations (the local coding agent in particular) have
`platform-debug` in their default allowlist; internal admin agents
discover tools via the admin server. Mounting on both gets both
audiences without changing access policy.
