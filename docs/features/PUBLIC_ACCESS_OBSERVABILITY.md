# Public access observability

Operator runbook for diagnosing public discover chat rate limits, correlating events with conversations, and interpreting forensic signals.

## Problem this solves

Public chat rate limits (`PublicInteractionLimit` for `resource_type=agent_chat`) previously incremented on **read** paths (discover permission checks, session HUD polls) as well as actual message sends. That made it impossible to answer *"why is this user blocked?"* from counter totals alone.

The observability stack adds:

- **Peek vs consume** — permission checks and HUD use `peek_limit` (read-only); middleware consumes quota only on explicit public interactions.
- **Event ledger** — `public_rate_limit_events` records each consume/denial with a `trigger` label.
- **Operator surfaces** — Monitoring **Public Access** tab, superuser/ecosystem-admin APIs, and MCP admin tools.

## Where to look (UI)

1. Open **Monitoring → Public Access** (superuser: platform-wide or per-ecosystem scope).
2. Review **Rate limit windows** for depleted buckets (`StatusPill: Depleted`).
3. Open **Recent rate-limit events** and inspect `trigger` chips (`discover_agent_view`, `session_hud`, `public_message_send`, etc.).
4. Select an agent in **Correlate agent** to compare:
   - `chat_start` rows in `public_interactions`
   - limit counter on the `agent_chat` window
   - event breakdown by trigger
   - linked conversations
5. Use **Open public chats in Conversations** to jump to `ConversationsPage?source=public_chat_page&agent={id}`.

## API endpoints

Superuser (`/api/admin/public-access/*`):

| Endpoint | Purpose |
|----------|---------|
| `GET /rate-limits` | Active windows, utilization, depleted flag |
| `GET /rate-limit-events` | Paginated forensic events (`agent_id`, `trigger`, `hours`) |
| `GET /public-interactions` | `public_interactions` view/chat_start rows |
| `GET /correlation` | Combined window + events + conversations for one agent |

Ecosystem admin (`/api/ecosystems/{id}/public-access/*`): same shapes, scoped to ecosystem agents; IP identifiers partially redacted.

## MCP tools

See `ACCESSING_PLATFORM_INFO.md` for:

- `list_public_rate_limit_windows`
- `list_public_rate_limit_events`
- `get_public_access_correlation`
- Enhanced `list_recent_conversations` (`agent_id`, `hours`, `conversation_source`, `public_only`)

### Diagnosing "why is Admin blocked?"

```
1. get_public_access_correlation(agent_id=<id>, hours=24)
2. Compare recent_events_by_trigger vs recent_chat_starts
3. If session_hud or discover_agent_view dominate → historical burn before peek fix; wait for window reset or purge stale windows
4. list_recent_conversations(agent_id=<id>, conversation_source=public_chat_page)
```

## SQL fallback

```sql
-- Active agent_chat windows
SELECT identifier, identifier_type, interaction_count, window_end
FROM public_interaction_limits
WHERE resource_type = 'agent_chat' AND window_end > now()
ORDER BY interaction_count DESC;

-- Recent forensic events
SELECT created_at, identifier, trigger, count_after, conversation_id, event_metadata
FROM public_rate_limit_events
WHERE resource_type = 'agent_chat'
ORDER BY created_at DESC
LIMIT 50;
```

## Privacy contract

| Audience | Sees |
|----------|------|
| Public `/api/public/*` | Policy state only (`can_chat`, `rate_limit_remaining`, `rate_limit_resets_at`) — never event log or other users' identifiers |
| Ecosystem admin | Scoped to their agents; redacted IP identifiers |
| Superuser | Full forensics + conversation deep links |

Rate-limit forensics are **operator-only** and are not exposed on public transcript or discover payloads.

## Retention

Celery beat task `public-access-retention-weekly` purges:

- `public_rate_limit_events` older than 30 days
- expired `public_interaction_limits` windows older than 7 days

## Related docs

- `docs/features/PUBLIC_TRANSCRIPTS.md` — public transcript privacy boundaries
- `imports/packages/platform/ecosystems/admin/documents/documentation/ACCESSING_PLATFORM_INFO.md` — MCP tool reference
