# RLS Extension Runbook — conversations / messages / content / files

**Status: prepared, NOT applied.** This is the prep deliverable from the launch
review ([PRODUCTION_ARCHITECTURE_REVIEW.md](PRODUCTION_ARCHITECTURE_REVIEW.md)
§2.3): tenant isolation for the platform's highest-sensitivity runtime data is
single-layer today (ORM filters only; measured live: 8 tables carry RLS — the
memory subsystem — while 25+ tenant-scoped tables don't). The policy SQL is
reviewed and ready at
[`scripts/maintenance/rls_extension_phase2.sql`](../../scripts/maintenance/rls_extension_phase2.sql);
this runbook is the gate between "ready" and "applied."

## Why this isn't just "run the SQL"

The memory subsystem was *designed* fail-closed from day one — every reader
knows a missing tenant context means zero rows. `conversations`, `messages`,
`content`, and `files` were not: they have years of consumers that assume the
app DB role can see everything. Flipping RLS on converts every such assumption
into **silent empty results** — the exact silent-degradation bug class the
platform has been eliminating (success-with-zero instead of an error).

The plumbing itself already exists and is installed everywhere:

- `modules/database_rls.py` — the `after_begin` listener emitting
  `SET LOCAL app.ecosystem_id = '<id>'` from the request/task ContextVar
- Installed by: API middleware (`modules/middleware.py`), the MCP entrypoint
  (`mcp_entrypoint.py::_install_rls_listener_for_mcp`), and celery
  (`modules/celery_app.py`)
- Role split: `laborforge_app` (policy-bound) vs `laborforge_admin`
  (BYPASSRLS, via `AdminSessionLocal`)

So the migration is mechanically trivial. The risk is entirely in **consumer
readiness**.

## Mandatory pre-flight: the consumer audit

Every code path that queries the four tables **cross-tenant under
`SessionLocal`** will silently see zero rows after the flip. Those paths must
either (a) move to `AdminSessionLocal`, or (b) bind a tenant ContextVar before
querying. Run this inventory and disposition every hit *before* authoring the
migration:

```bash
# Beat/background tasks touching the four tables (the highest-risk class —
# they often iterate ALL ecosystems under SessionLocal):
grep -rn "SessionLocal\(\)" modules/tasks/ modules/jobs/ modules/scheduler/ \
  | cut -d: -f1 | sort -u \
  | xargs grep -ln "Conversation\|Message\|Content\b\|File\b"

# Services invoked from beat tasks (follow the call chain for each task above):
grep -rln "query(Conversation)\|query(Message)\|query(Content)\|query(File)" modules/services/
```

Known consumers that MUST be checked first (from the launch review's beat
inventory — these iterate conversations/content across ecosystems):

- summary bootstrap tasks (`modules/tasks/summary_bootstrap_tasks.py`)
- conversation summarization + memory extraction drivers
- ontology extraction (`modules/tasks/ontology_tasks.py`) — reads content
- RAG/document processing tasks — read content cross-tenant at seed/backfill
- export tooling (`RuntimeDataExporter`) — **already documented** as requiring
  `AdminSessionLocal` (the agent_memories export RLS gap); the same rule now
  covers these tables

Disposition rule: a task that legitimately spans tenants → `AdminSessionLocal`
(it has BYPASSRLS for exactly this). A task doing per-tenant work in a loop →
bind the tenant ContextVar per iteration (the memory tasks show the pattern).

## Applying it (after the audit is green)

1. **Author the migration on a non-worktree checkout of main** — hard rule:
   `down_revision` resolved at authoring time, never hand-written from a
   worktree (multiple-heads failure class).

   ```bash
   docker exec laborforge-dev-api-1 alembic revision -m "rls phase2: conversations messages content files"
   # paste upgrade() body from scripts/maintenance/rls_extension_phase2.sql
   # paste downgrade() body from the commented section of the same file
   ```

2. Apply on dev (`alembic upgrade head`), then run the verification below
   **before** any prod application.

3. Roll forward to prod with the relaunch (fresh DB applies it as part of
   `upgrade head` — no special sequencing).

## Verification (dev, post-apply)

```sql
-- Policies present on all four:
SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN ('conversations','messages','content','files');
```

- **Fail-closed check**: as `laborforge_app` with no session var,
  `SELECT count(*) FROM conversations` must return **0** (and the same query
  as `laborforge_admin` must return the real count).
- **API smoke**: normal chat read/write through the API (which binds the
  tenant var per request) must be unaffected.
- **The real test — beat-cycle soak**: run a full beat cycle and compare task
  outcomes against pre-flip baselines. Watch specifically for the
  success-with-zero signature: summarization "found 0 eligible
  conversations", ontology "0 documents", RAG backfill "0 pending" when the
  pre-flip counts were non-zero. Any such drop = a missed consumer; fix its
  session, don't widen the policy.
- `lf tools call smoke` (the no-LLM agential suite) for the tool surface.

## Sequencing note

Do **not** bundle this with the prod relaunch cutover. Land it on dev, soak at
least a few full beat cycles, then let prod pick it up via `upgrade head`.
Combining "new region + fresh seed" with "new isolation enforcement" makes any
zero-rows symptom ambiguous between the two changes.

## Out of scope (deliberately)

The remaining ~20 tenant-scoped tables without RLS (tasks, summaries,
notifications, workflow_executions, agents, …) follow the same recipe in later
phases, ordered by data sensitivity. `agents` in particular needs care: it is
read cross-tenant by legitimate platform surfaces (discovery, admin cascade)
and should come last, if at all.
