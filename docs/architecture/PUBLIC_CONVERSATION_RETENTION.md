# Public conversation retention

> **Status:** living contract, written 2026-06-07. Update before changing GC behavior.

## The current contract

**Public conversations have no automatic time-based expiry.** A `Conversation` row created via `POST /api/public/agents/{agent_id}/chat` lives until explicitly deleted by a superuser action, an account closure cascade, or an ecosystem teardown.

Specifically:

- No Celery beat job sweeps the `conversations` table for age-out.
- No database-level TTL or row-level retention policy.
- No `share_link_token_hash` expiry (the share-link itself can carry a `share_link_expires_at`, but the underlying conversation persists).
- Rate-limit buckets (`PublicInteractionLimit`) DO age out per their own policy; conversation rows do not.

If you delete a conversation manually (admin action) or via a future GC, the consequence is:

1. Future requests to `/api/public/conversations/{id}` / `/messages` / `/stream` return 404 (not 410 — by design, to avoid leaking existence of deleted rows to anyone with the ID).
2. Client-side persistence in `localStorage` continues to hold the stale ID.

## Why the frontend tolerates this

`PublicContentChatSidebar` persists `{conversationId, conversationEcosystemId}` in `localStorage` under a key shaped like:

```
lf_public_content_sidebar_chat:{viewerKey}:{ecosystemSlug}:{contentId}:{agentId}
```

…and on each mount, attempts to restore. When restoration hits a 404 (the conversation was deleted), the chat container's `handleConversationIdChange(null)` callback fires, which:

1. Clears the persisted localStorage entry,
2. Resets state to `conversationId === null`,
3. Renders the "Start chat" CTA in its place.

This is opportunistic self-healing — the user sees a fresh "Start chat" affordance instead of a broken page. **It works today** because deletes are rare and happen on explicit operator intent.

## The conditions under which we'd add a TTL

We'd add an automatic retention sweep IF any of the following becomes a forcing function:

1. **Storage cost.** When `conversations` + `messages` materially impact backup size or query latency on hot tables. Today they're cheap; if growth changes that, the trade-off shifts.
2. **Privacy commitment.** If we commit publicly (e.g. in a TOS or privacy notice) that guest chats are retained for at most N days, the GC becomes a compliance obligation.
3. **Regulatory pressure.** Right to erasure obligations under GDPR/CCPA/PIPEDA apply to *identifiable* data. Guest conversations are pseudonymous (cookie + IP); authenticated conversations need treatment if we ever sign a contract requiring a specific retention max.
4. **Bug-report intake hygiene.** Bug-report conversations (mode=`bug_report`) accumulate sensitive context. If volume becomes meaningful, age-out makes sense for cost AND for reducing the disclosure radius if the row is ever exposed.

## How to add a TTL without breaking bookmarks

If a future maintainer adds a GC sweep, the frontend self-heal path must keep working. Concretely:

1. **Don't change the 404 behavior on deleted conversations.** Returning 410 Gone or any other code breaks the frontend's `handleConversationIdChange(null)` path.
2. **Set a Celery beat job** (`modules/celery_app.py`) that runs once per day with a sensible default TTL (suggest 90 days idle, configurable per-ecosystem via `cascading_config`).
3. **Soft-delete first**, hard-delete after a grace period (suggest 30 days post-soft-delete, so an operator can restore if needed).
4. **Test path**: add an integration test that creates a conversation, force-deletes it, then hits each of the 4 endpoints to confirm they all 404 cleanly (NOT 500). The frontend's recovery depends on this.
5. **Update this doc** with the chosen TTL + the rationale.

## Adjacent retention policies

- **Memory rows** (`agent_memories`): tenant-isolated via RLS, no platform-wide TTL today. See `docs/architecture/MEMORY.md`.
- **Logs** (`logs.log_entries`): rotated by Celery (`modules/tasks/log_rotation.py`).
- **Share-link tokens** (`Conversation.share_link_expires_at`): per-conversation explicit expiry — separate from the conversation row itself.
- **Rate-limit windows** (`PublicInteractionLimit`): per-bucket window, ages out automatically.
- **Audit state** (`conversation_metadata.audit`): seeded at conversation creation, retained with the conversation row.

## File-level pointers for future-you

- Conversation creation: `modules/api/public/chat.py::initiate_public_chat`
- Conversation deletion (admin-only today): `modules/api/conversations.py` — search for `DELETE`
- Frontend self-heal: `frontend/src/components/discovery/PublicContentChatSidebar.tsx::handleConversationIdChange`
- localStorage key shape: same file, `storageKey = useMemo(...)`
- Celery beat: `modules/celery_app.py::beat_schedule`
