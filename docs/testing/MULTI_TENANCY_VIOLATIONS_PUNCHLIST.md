# Multi-Tenancy Static-Check Violations Punchlist

**Generated:** 2026-05-28 by replicating the static check in [tests/security/test_multi_tenancy_isolation.py:131-178](../../tests/security/test_multi_tenancy_isolation.py#L131).

**Status:** Pre-triage. None of these are yet confirmed real bugs.

## Purpose

Phase 2 of [TESTING_LAUNCH_PLAN.md](TESTING_LAUNCH_PLAN.md) called for uncommenting the static multi-tenancy guard at [test_multi_tenancy_isolation.py:178](../../tests/security/test_multi_tenancy_isolation.py#L178). Before flipping that assertion, this doc enumerates every query the current check flags so the fix can be sized properly.

The check itself is conservative — it scans `modules/api/*.py` for `.query(<ScopedModel>)` calls and looks at the next 10 lines for an `ecosystem_id` reference or one of the "safe pattern" markers (`.get(`, `.first()`, `.count()`, `superuser`). If neither is found, the query is flagged. False positives are expected, especially for queries scoped transitively through a parent (e.g. `Message` filtered by `conversation_id`).

## Triage Categories

Each violation will fall into one of:

- **REAL** — the query genuinely lacks `ecosystem_id` scoping and could leak cross-tenant data. Must be fixed before uncommenting.
- **TRANSITIVE** — the query is scoped indirectly (e.g. `Message` filtered by `conversation_id`, where `Conversation` is ecosystem-scoped). The static check is too conservative; the right fix is to teach the check about transitive scoping or add a per-line exemption comment.
- **ADMIN-INTENTIONAL** — the query is intentionally cross-ecosystem (e.g. admin endpoints, integrity checks, system-agent cascades). Needs an explicit `# multi-tenancy: cross-ecosystem ok — <reason>` comment that the check can whitelist.
- **AUTH-SAFE** — query filtered by `user_id` rather than `ecosystem_id` because the user owns the resource across ecosystems (e.g. their memberships). Same treatment as ADMIN-INTENTIONAL.
- **FALSE POSITIVE** — the check missed an `ecosystem_id` filter that is in fact present (e.g. via a join, a subquery, or a function call). Check needs refinement.

## Plan

1. Walk this list and assign each violation a category. Many `Message` queries are likely TRANSITIVE (parent `Conversation` is scoped).
2. For REAL violations: fix the query and remove from the list.
3. For TRANSITIVE / ADMIN-INTENTIONAL / AUTH-SAFE: either refine the static check (preferred) or add per-line exemption comments.
4. For FALSE POSITIVES: fix the static check.
5. Once the list is empty (or the check is smart enough to exclude legitimate cases), uncomment [test_multi_tenancy_isolation.py:178](../../tests/security/test_multi_tenancy_isolation.py#L178).

## Summary

- Total flagged sites: **46**
- Files affected: **13**
- Most-flagged model: `Message` (21 sites — likely largely TRANSITIVE via `conversation_id`)
- Most-flagged file: [modules/api/conversations.py](../../modules/api/conversations.py) (20 sites)

## Violations

### modules/api/conversations.py (20 violations)

- L536 `Agent` — `agents_map = {a.id: a for a in db.query(Agent).filter(Agent.id.in_(agent_ids)).all()}` — *(unknown)*
- L633 `Message` — `query = db.query(Message).filter(Message.conversation_id == conversation_id)` — *(likely TRANSITIVE)*
- L930 `Message` — `db.query(Message)` — *(unknown)*
- L1446 `Message` — `recent_msgs = db.query(Message).filter(` — *(unknown — see next line)*
- L1578 `Message` — `db.query(Message)` — *(unknown)*
- L2425 `Message` — `messages = db.query(Message).filter(` — *(unknown)*
- L2762 `Message` — `db.query(Message)` — *(unknown)*
- L2972 `Message` — `messages = db.query(Message).filter(` — *(unknown)*
- L4433 `Message` — `deleted_msgs = db.query(Message).filter(` — *(unknown)*
- L4657 `Message` — `db.query(Message)` — *(unknown)*
- L4875 `Message` — `db.query(Message)` — *(unknown)*
- L4891 `Message` — `db.query(Message)` — *(unknown)*
- L4909 `Message` — `db.query(Message)` — *(unknown)*
- L4926 `Message` — `db.query(Message)` — *(unknown)*
- L4938 `Message` — `db.query(Message)` — *(unknown)*
- L5400 `Message` — `messages = db.query(Message).filter(` — *(unknown)*
- L5504 `Message` — `db.query(Message)` — *(unknown)*
- L5702 `Message` — `original_messages = db.query(Message).filter(` — *(unknown)*
- L5930 `Message` — `messages = db.query(Message).filter(` — *(unknown)*
- L6284 `Task` — `db.query(Task)` — *(unknown)*

### modules/api/ops.py (10 violations)

- L515 `Task` — `recent_tasks = db.query(Task).order_by(` — *(likely ADMIN-INTENTIONAL — ops endpoints)*
- L1161 `Task` — `queued_tasks = db.query(Task).filter(` — *(likely ADMIN-INTENTIONAL)*
- L1181 `Task` — `running_tasks = db.query(Task).filter(` — *(likely ADMIN-INTENTIONAL)*
- L1196 `Task` — `scheduled_tasks = db.query(Task).filter(` — *(likely ADMIN-INTENTIONAL)*
- L1221 `Task` — `recent_failed = db.query(Task).filter(` — *(likely ADMIN-INTENTIONAL)*
- L1523 `WorkflowExecution` — `recent_wf_execs = db.query(WorkflowExecution).join(` — *(likely ADMIN-INTENTIONAL)*
- L1629 `Task` — `task_rows = db.query(Task).filter(Task.updated_at >= cutoff_datetime).all()` — *(likely ADMIN-INTENTIONAL)*
- L1755 `Task` — `db.query(Task)` — *(likely ADMIN-INTENTIONAL)*
- L1780 `Task` — `db.query(Task)` — *(likely ADMIN-INTENTIONAL)*
- L2093 `Task` — `db.query(Task)` — *(likely ADMIN-INTENTIONAL)*

### modules/api/social.py (5 violations)

- L1718 `SocialPost` — `comments = db.query(SocialPost).filter(` — *(unknown)*
- L2460 `SocialPost` — `db.query(SocialPost)` — *(unknown)*
- L2507 `SocialPost` — `db.query(SocialPost)` — *(unknown)*
- L2574 `Reaction` — `q = db.query(Reaction).filter(` — *(likely TRANSITIVE — Reactions scoped via parent post)*
- L2655 `SocialPost` — `query = db.query(SocialPost).filter(` — *(unknown)*

### modules/api/settings.py (2 violations)

- L3001 `Agent` — `query = db.query(Agent)` — *(unknown — settings endpoint)*
- L3217 `Agent` — `agents = db.query(Agent).filter(Agent.is_platform_agent == True).all()` — *(likely ADMIN-INTENTIONAL — system agents cascade across ecosystems)*

### modules/api/analytics.py (1 violation)

- L488 `Message` — `messages = db.query(Message).filter(` — *(unknown)*

### modules/api/auth.py (1 violation)

- L423 `UserEcosystemMembership` — `memberships = db.query(UserEcosystemMembership).filter_by(user_id=user.id).all()` — *(AUTH-SAFE — user's memberships across ecosystems)*

### modules/api/avatars.py (1 violation)

- L481 `Agent` — `db.query(Agent).filter(Agent.id == agent_id).update({"avatar_enabled": True})` — *(unknown — needs ecosystem_id check on update)*

### modules/api/collections.py (1 violation)

- L229 `Content` — `db.query(Content)` — *(unknown)*

### modules/api/evals.py (1 violation)

- L368 `Message` — `db.query(Message)` — *(unknown)*

### modules/api/integrity.py (1 violation)

- L699 `Agent` — `agents = db.query(Agent).filter(Agent.enabled == True).all()` — *(likely ADMIN-INTENTIONAL — integrity scans all agents)*

### modules/api/mcp_servers.py (1 violation)

- L574 `Agent` — `for a in db.query(Agent).filter(Agent.id.in_(agent_ids)).all():` — *(unknown — needs ecosystem context if scoped)*

### modules/api/memories.py (1 violation)

- L634 `Message` — `messages = db.query(Message).filter(` — *(unknown)*

### modules/api/workflows.py (1 violation)

- L? `WorkflowExecution` — *(scan flagged 1 site; line not surfaced in this iteration — re-run the check to locate)*

## Suggested First Fixes

If a smaller scope is wanted before tackling the long tail:

1. **L481 in avatars.py** — `Agent.id == agent_id).update({"avatar_enabled": True})` is a write without ecosystem scoping. Even if the ID can only be guessed, the update should still be ecosystem-scoped defense-in-depth.
2. **L3001 in settings.py** — `query = db.query(Agent)` with no visible filter near the call. Either real or refined further down — needs a code read.
3. **L423 in auth.py** — `UserEcosystemMembership.filter_by(user_id=user.id)` is intentionally cross-ecosystem (it's how a user enumerates their memberships). Add the exemption comment and refine the check to recognize `user_id`-scoped queries as a separate safe pattern.

## Refining the Static Check

A smarter check would reduce noise:

- Recognize `Message.conversation_id == X` as TRANSITIVE-safe when `Conversation` is also in `ECOSYSTEM_SCOPED_MODELS`.
- Recognize `.filter_by(user_id=...)` and `.filter(<Model>.user_id == ...)` as a separate AUTH-SAFE pattern.
- Recognize an explicit `# multi-tenancy: cross-ecosystem ok — <reason>` comment on the line above as an opt-out.
- Recognize `.is_platform_agent == True` filters as ADMIN-INTENTIONAL.

These four refinements would likely cut the false-positive surface from ~46 to <10, making the eventual uncomment a manageable fix.
