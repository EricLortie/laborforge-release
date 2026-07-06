# MCP Roadmap Tracking

**Scope.** Items from the 2026 MCP ecosystem roadmap that LaborForge is
*watching* but not actively implementing this cycle. When an SEP lands or
we otherwise decide to pick one of these up, update the status here and
cross-reference the migration plan.

**Context.** Phases 1–6 of the MCP modernization work (see
`~/.claude/plans/dazzling-bouncing-manatee.md`) shipped in April 2026.
Phases below are the "track, don't build yet" list from the approved
plan.

---

## 1. Stateless Streamable HTTP transport

**Status.** SEP in design. Finalization targeted Q1 2026, release targeted
June 2026. Reference:
[Exploring the Future of MCP Transports](https://blog.modelcontextprotocol.io/posts/2025-12-19-mcp-transport-future/).

**What changes.** Removes the init handshake; capabilities flow per-request
via headers, sessions elevated to the application layer (cookie-style),
routing lives in headers instead of JSON-RPC bodies. Only two official
transports going forward: `stdio` and Streamable HTTP.

**Where LaborForge stands today.** We're already well-positioned:

- `MultiTenantContextMiddleware` in
  [mcp_entrypoint.py](../../modules/mcp_servers/_framework/mcp_entrypoint.py)
  extracts `X-Ecosystem-ID`, `X-Agent-ID`, `X-User-ID`, `X-Conversation-ID`
  from per-request headers — same mental model as the upcoming spec.
- Server Cards at `/.well-known/mcp.json` (Phase 5) already ship the
  `primitives_per_request: true` hint so future clients know we're
  stateless-friendly.
- FastMCP is initialized with `stateless_http=True`.

**Migration hints for when the SEP lands.**

- Remove any remaining session-keyed state from the streamable-http layer.
- Move the existing session manager (`modules/mcp/session_manager.py`) to
  app-layer cookies only.
- Document the header contract in the Server Card more formally.

**Owner / watcher.** Nobody assigned yet. Watch
[blog.modelcontextprotocol.io](https://blog.modelcontextprotocol.io/) for
the SEP merge.

---

## 2. Enterprise auth: DPoP (SEP-1932) and Workload Identity Federation (SEP-1933)

**Status.** Both in review. OAuth 2.1 remains the baseline — these SEPs
build on top of it.

**What changes.**

- **SEP-1932 (DPoP).** Demonstrating Proof-of-Possession tokens — binds
  a token to a client-held key so an intercepted token can't be replayed
  from another client.
- **SEP-1933 (Workload Identity Federation).** Lets workloads authenticate
  via their host identity (kubernetes SA, AWS IAM, etc.) instead of
  distributing long-lived client secrets.

**Where LaborForge stands today.** Internal JWTs + `X-Ecosystem-ID` for
tenancy; no OAuth 2.1 client flow yet. Phase 6 Server Card emits
`auth.schemes: ["bearer", "internal-jwt"]` to signal this truthfully.

**Migration hints for when SEPs land.**

- Add an `oauth2` scheme alongside `bearer` in the server card response
  (see [fastapi_app.py](../../modules/mcp_servers/_framework/fastapi_app.py)).
- Replace static `INTERNAL_SERVICE_JWT_SECRET` with DPoP-bound tokens
  for MCP-to-MCP calls.
- WIF can replace the per-container JWT secret once we run on a host
  that issues workload identities (GKE/EKS).

**Owner / watcher.** Nobody assigned. Track the two SEPs on the MCP
GitHub.

---

## 3. MCP Tasks primitive (SEP-1686) leaving experimental

**Status.** Shipped experimental in November 2025. Production hardening
(retry semantics, expiry policy) in progress.

**Where LaborForge stands today.** Phase 3 aligned `SubAgentExecution` to
the Tasks-primitive shape — `execution_id`, `status`, `progress_pct`,
`progress_message`, `progress_updated_at`, `cancel_requested`. The
`task_get` / `task_list` / `task_cancel` tools on the agent_control
server return SEP-1686-shaped payloads via
`SubAgentExecution.to_task_dict()`.

When the primitive leaves experimental, we may need to:

- Align status-value vocabulary (spec may narrow from our current
  `working|completed|failed|cancelled` set).
- Add formal retry semantics on transient failures.
- Add expiry-after-completion policy (Tasks spec proposes TTLs for
  keeping completed results around).

**Migration hints.** Field names already match; status vocabulary is the
most likely churn point. A narrow data migration to rename any new
transitional statuses should be enough.

**Owner / watcher.** Nobody. The agent_control server owner would
naturally inherit.

---

## 4. Triggers / event-driven updates

**Status.** On the horizon; no active SEP yet.

**What it means.** Instead of tools being purely model-driven, servers
could push event-driven updates ("new entity appeared", "job finished")
that clients subscribe to.

**Where LaborForge stands.** We already have pub/sub notifications
(Phase 4) on our own channels (`mcp:notifications:tools:list_changed`,
`mcp:notifications:resources:list_changed`). That plumbing is the
natural foundation for a future protocol-level triggers primitive.

**Migration hints.** When triggers become formal, lift our internal
Redis pub/sub to a protocol-level `notifications/triggers/*` namespace.

---

## 5. Remote-DOM rendering of UI resources

**Status.** Not a roadmap item — an existing MCP-UI content type we
haven't yet fully rendered client-side.

**What's missing.** The `UIResourceRenderer` component
([frontend/src/components/chat/UIResourceRenderer.tsx](../../frontend/src/components/chat/UIResourceRenderer.tsx))
handles the `text/html;profile=mcp-app` (iframe-srcdoc) and
`text/uri-list` (iframe-src) content types. Remote-DOM
(`application/vnd.mcp-ui.remote-dom`) falls back to an informational
placeholder.

**Why it matters.** Remote-DOM lets the server describe a component tree
as data, and the client renders it with the host's design system. Means
a UI resource from the analytics MCP server could render with our MUI
theme instead of looking like a foreign iframe.

**To enable.**

1. Add `@remote-dom/core` and `@remote-dom/react` to
   `frontend/package.json`.
2. Fill in the remote-DOM branch of `UIResourceRenderer.tsx` — use the
   Web-Worker-inside-iframe sandbox pattern from
   [Shopify's remote-dom repo](https://github.com/Shopify/remote-dom).
3. Map the server-described primitive element names to MUI components
   (e.g. `<Button>` → `@mui/material/Button`).

**Owner / watcher.** Frontend team; naturally surfaces next time a
tool author wants to ship a rich UI resource.

---

## 6. Webmcp_gateway → platform_gateway rename cleanup

**Status.** Phase 6 renamed the backend service and added a Docker
network alias to preserve the old hostname for one release cycle.

**To clean up after the grace period.**

1. Delete the shim files at
   `modules/mcp_servers/webmcp_gateway/__init__.py` and
   `modules/mcp_servers/webmcp_gateway/server.py` (currently re-export
   the new module's symbols).
2. Delete the old import package directory
   `imports/packages/mcp_servers/webmcp-gateway/`.
3. Remove the `mcp-webmcp-gateway` network alias from both
   [docker-compose.dev.yml](../../docker/docker-compose.dev.yml) and
   [docker-compose.yml](../../docker/docker-compose.yml).
4. Remove the `"webmcp_gateway"` legacy key in `server_map` in
   [mcp_entrypoint.py](../../modules/mcp_servers/_framework/mcp_entrypoint.py).
5. Remove the `mcp-webmcp-gateway` hostnames from the transport-security
   allowed-hosts list in the same file.
6. Rename the test file
   `tests/unit/mcp_servers/test_webmcp_gateway_server.py`
   to match the new server name.

**When.** Next release cycle (one tag after the Phase-6 tag).

---

## 7. Phase 1 compatibility watchlist

A few backward-compat shims were added in earlier phases that can be
deleted once consumers migrate:

- **`MCPDiscoveredTool.meta` column.** Populated from the MCP wire
  response. Clients that used to inline output_schema into the tool
  descriptor can read it from `meta.outputSchema` today; when FastMCP
  fully supports per-tool `output_schema` without fn_metadata hackery,
  drop the copy and rely on the native field.
- **LaborForge extension hints in `meta.laborforge`.** Fields like
  `progress` / `estimatedDuration` / `cacheable` live under
  `meta.laborforge` because the official MCP `ToolAnnotations` type
  only has 5 fields (title + 4 *Hint fields). If MCP extends the
  spec, migrate those extensions to their native location.

No action today — just keep the shims visible.

---

## 8. Postgres init-volume drift (RLS roles disappearing)

**Status.** Observed April 2026 during Phase 8 smoke-testing. The
`laborforge_app` and `laborforge_admin` roles were missing from the
dev postgres volume, causing API startup to 503 with
``FATAL: password authentication failed for user "laborforge_app"``.

**Root cause.** The init script [docker/initdb/01-rls-roles.sh](../../docker/initdb/01-rls-roles.sh)
ONLY runs on **first boot of an empty data directory**. If the
postgres volume pre-exists (e.g. after a `docker compose up -d`
with a persisted volume that was populated before RLS-role separation
landed, or after a manual `DROP ROLE`), the init hook never fires
and the roles never exist. The alembic migration
``a1c7r8e5f9d2_ensure_rls_roles_exist`` can create them, but alembic
can't run because the API can't connect.

There's also an embedded trap: the API container's ``DATABASE_URL``
points at ``laborforge_app``, while ``ADMIN_DATABASE_URL`` points at
``laborforge_admin``. Alembic runs under the admin URL, so you CAN
get into a state where admin exists but app doesn't (or vice versa)
— and the error surface is just ``password authentication failed``
with no hint that the role simply doesn't exist.

**Recovery (manual, today).** Recreate the roles as the postgres
superuser mirroring what ``01-rls-roles.sh`` does on first boot:

```sql
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'laborforge_app') THEN
    CREATE ROLE laborforge_app LOGIN PASSWORD 'laborforge_app_dev';
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'laborforge_admin') THEN
    CREATE ROLE laborforge_admin LOGIN BYPASSRLS PASSWORD 'laborforge_admin_dev';
  END IF;
END $$;

-- Full grant set — the app role deliberately LACKS CREATE on public.
GRANT CONNECT ON DATABASE app_db TO laborforge_app, laborforge_admin;
GRANT CREATE ON DATABASE app_db TO laborforge_admin;
GRANT USAGE ON SCHEMA public TO laborforge_app;
GRANT USAGE, CREATE ON SCHEMA public TO laborforge_admin;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO laborforge_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO laborforge_app;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO laborforge_admin;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO laborforge_admin;
-- plus the ALTER DEFAULT PRIVILEGES block from the init script.
```

**Hardening options (pick one for production).**

1. **Make init-script re-runnable on every postgres start.** Add a
   custom entrypoint wrapping the official postgres image that invokes
   ``01-rls-roles.sh`` after postmaster is up. The script is already
   idempotent (uses ``DO $$ IF NOT EXISTS ... $$``) so running it at
   every boot is safe. Trade-off: tiny startup overhead, but catches
   role drift proactively.
2. **Gate API startup on a roles-exist probe.** In
   [runtime/api.py:on_startup](../../runtime/api.py), before any DB
   access, run a short psycopg probe as the postgres superuser (via
   an env var like ``POSTGRES_SUPERUSER_URL`` only present in dev)
   to confirm ``laborforge_app`` and ``laborforge_admin`` exist. If
   missing, log a CLEAR error pointing at the recovery SQL above
   and exit 1. Beats silent 503 loops.
3. **Move role creation out of initdb into alembic entirely.** Run
   ``a1c7r8e5f9d2_ensure_rls_roles_exist`` under the superuser
   connection at every migration, not just on clean installs. Requires
   a superuser URL alongside the admin URL — probably too much plumbing
   for the benefit.

**Recommendation:** (1) for production, (2) for dev. Low cost, high
payoff — this class of outage is unnecessarily loud (no hint that
the cause is missing roles, not wrong passwords).

**Owner / watcher.** Nobody assigned. Platform infra natural owner.

---

## 9. LangGraph checkpointer → admin DB URL (fixed)

**Status.** Fixed in April 2026 as part of Phase 8 diagnostic work.

**What was broken.** The LangGraph checkpointer called ``saver.setup()``
under the app ``DATABASE_URL``, which uses the ``laborforge_app`` role.
That role deliberately lacks ``CREATE`` on ``public`` (see
[docker/initdb/01-rls-roles.sh](../../docker/initdb/01-rls-roles.sh) —
RLS isolation). Result: every first-call-after-wipe failed with
``permission denied for schema public at character 28`` and broke all
conversation turns.

**Fix.** [modules/conversations/checkpointer.py](../../modules/conversations/checkpointer.py)
now resolves the connection URL in preference order:
``LANGGRAPH_CHECKPOINTER_DATABASE_URL`` → ``ADMIN_DATABASE_URL`` →
``DATABASE_URL`` (last-resort with a warning). The admin role has
BYPASSRLS, which is correct for LangGraph state anyway (checkpoints
are keyed by ``thread_id``, not by RLS).

**Temporary mitigation to revert.** During triage we granted
``CREATE ON SCHEMA public`` to ``laborforge_app`` to unblock the
checkpointer. That grant has been **revoked** as part of the fix —
verify by running:

```sql
SELECT has_schema_privilege('laborforge_app', 'public', 'CREATE');  -- should be false
SELECT has_schema_privilege('laborforge_admin', 'public', 'CREATE'); -- should be true
```

**Watch for regression.** If a future change accidentally re-uses
``DATABASE_URL`` for checkpointer DDL (e.g. a new bootstrap path),
the error surface is the same: ``permission denied for schema public
at character 28``. Search for that string in logs when triaging
agent-execution failures.

---

## 10. RLS policy violation on ``retrieval_metrics`` (open, pre-existing)

**Status.** Observed April 2026 while smoke-testing Phase 8. Unrelated
to Phase 8 work. Also unrelated to the checkpointer fix above.

**Symptom.** Every conversation turn that runs memory retrieval emits:

```
ERROR:  new row violates row-level security policy for table "retrieval_metrics"
```

followed by cascading
``psycopg2.errors.InFailedSqlTransaction: current transaction is aborted``
on every subsequent query in the same session until rollback.
``graph_executor`` surfaces this as
``An unexpected error occurred: (psycopg2.errors.InFailedSqlTransaction)``
in the agent's reply.

**Suspected cause.** The INSERT into ``retrieval_metrics`` either
(a) missing ``ecosystem_id``, (b) wrong ``ecosystem_id``, or (c) running
in a session that never ran ``SET LOCAL app.current_ecosystem_id = ...``
for RLS-aware policy predicates.

**Where to look.**
- [modules/providers/memory/vector_index/pgvector_hnsw.py](../../modules/providers/memory/vector_index/pgvector_hnsw.py) and
- [modules/memory/retrieval.py](../../modules/memory/retrieval.py) (both
  surface as the first unusable operations after the aborted INSERT,
  so the originating INSERT is upstream of these).
- Grep for ``INSERT INTO retrieval_metrics`` / ``RetrievalMetric(`` —
  that's the line that's hitting the RLS policy.
- Check for a missing ``ecosystem_id=...`` argument or a session that
  hasn't set the tenant context variable.

**Impact.** High. Every retrieval-using agent turn fails. Without
retrieval-free agents there's no working chat.

**Owner / watcher.** Nobody assigned. This is a production blocker —
file a ticket.

**Unblock workaround (dev only, NOT for prod).** Temporarily set
``retrieval_metrics`` to ``FORCE ROW LEVEL SECURITY`` off or switch
the connection role to ``laborforge_admin`` (BYPASSRLS). Both defeat
the tenant isolation that RLS exists for — fix the real bug.

---

## 11. Tool discovery / job-based surfacing (fixed April 2026)

**Status.** Fixed this cycle. Four distinct bugs combined to cause
"admin agent cannot find newly-discovered MCP tools" — specifically
the Phase-8 ``remote_dom_demo`` tool was live, enabled, and in
``mcp_discovered_tools`` but invisible to the admin agent's LLM.
Tracked here because the architecture deserves a crib note.

### The model (as intended)

Tools reach agents through **jobs**. Each job's manifest carries a
``tool_policy`` with:
- ``always_include``: explicit allow-list of tool names.
- ``always_exclude``: denylist.
- ``fallback_to_all``: GRANT flag — when set, the agent sees every
  accessible MCP tool, regardless of any sibling job's allow-list.
- ``max_tools_per_agent``: hard cap.

The effective-policy resolver merges every assigned job's tool_policy
(ecosystem-default jobs → role-inherited jobs → team-inherited jobs →
direct agent assignments) into a final
``(tool_list, fallback_to_all)`` tuple.

**User's mental model, now aligned with code:** admin gets everything
via a `fallback_to_all: true` job (``system-full-access``); other agents
get "many things" via their scoped jobs' allow-lists; **the job is the
right lever**, not a direct ``Agent.tools`` list.

### Bugs fixed

1. **`OrgRoleInstall.agent_id` didn't exist** —
   [modules/tools/effective_tool_policy.py:get_effective_job_assignments](../../modules/tools/effective_tool_policy.py)
   queried the wrong model for agent↔role lookup. The correct model is
   ``OrgRoleAssignment`` (polymorphic agent_id/user_id → role_install_id).
   The AttributeError was swallowed by the outer try/except and dropped
   ALL role-inherited job assignments silently. Fixed.

2. **`fallback_to_all` merge was asymmetric** — jobs could only
   *disable* the flag; jobs with ``fallback_to_all: true`` were
   no-ops unless the ecosystem ALSO set it. That broke both our
   new ``system-full-access`` job AND the pre-existing
   ``game-tester`` job's intent. Fixed to **grant-wins** semantics:
   any ``fallback_to_all: true`` in the stack enables it; explicit
   ``false`` in a job is a no-op (scoped jobs emit it alongside
   their allow-list without intending to block sibling grants).
   Lockdown lever is ``ecosystem.settings.dynamic_tools.fallback_to_all = false``
   (the default) plus ``always_exclude`` / ``max_tools_per_agent``.
   Fixed in [effective_tool_policy.py](../../modules/tools/effective_tool_policy.py)
   and the duplicate copy in [graph_factory.py](../../modules/conversations/graph_factory.py).

3. **`fallback_to_all` was only honored when `tool_list` was empty** —
   [graph_factory.py:~2115](../../modules/conversations/graph_factory.py)
   checked fallback INSIDE the ``if tool_list:`` branch's ``else``.
   If any sibling job contributed even one entry to ``tool_list``,
   the fallback was silently discarded. Fixed with a top-level gate
   that now bypasses the allow-list when the grant is present, and
   logs ``[GRAPH_FACTORY_FALLBACK_ALL] Agent 'X' using ALL N tools``
   so operators can see it firing.

4. **Admin had no `fallback_to_all: true` job.** Before Phase 8,
   admin's tool surface was defined by 15 scoped jobs, each with
   finite allow-lists. Any new MCP tool had to be manually added to
   at least one admin-assigned job's ``always_include`` — otherwise
   it was invisible, even though the admin agent's
   [agent.yaml](../../imports/packages/agents/admin/agent.yaml) had
   a vestigial (and bypassed) 148-item ``tools:`` list. Fixed by
   creating [imports/packages/jobs/system-full-access/](../../imports/packages/jobs/system-full-access/job.yaml)
   with ``tool_policy.fallback_to_all: true`` and seed-assigning it
   to admin. Hot-install SQL at
   [scripts/one-off-install-system-full-access.sql](../../scripts/one-off-install-system-full-access.sql).

### Watch for regressions

- Search for ``fallback_to_all`` across the codebase periodically.
  If a new merge site is added, make sure it honors grant-wins
  semantics, not the old "most-restrictive-wins" pattern.
- Don't reintroduce a direct ``Agent.tools`` resolution path —
  admin's 148-item list in agent.yaml should eventually be removed
  once the jobs system is the sole surface (currently vestigial).
- `get_effective_job_assignments` should NOT re-introduce
  ``OrgRoleInstall.agent_id`` queries; the correct model is
  ``OrgRoleAssignment``.
- The ``[GRAPH_FACTORY_FALLBACK_ALL]`` log line firing for agents
  that shouldn't have it is a smell — audit which jobs have
  ``fallback_to_all: true`` and who's assigned them. Today: only
  ``system-full-access`` (admin) and ``game-tester`` (polygone agents).

### Secondary hygiene gaps (not blocking, but worth fixing)

- [modules/mcp/tool_discovery.py:~1268](../../modules/mcp/tool_discovery.py)
  `get_tools_for_agent` query doesn't filter
  ``MCPDiscoveredTool.enabled == True``. Disabled tools leak through
  with an ``enabled=False`` marker but the caller may not check it.
- [modules/mcp_servers/admin/tools/platform_tools.py:~102](../../modules/mcp_servers/admin/tools/platform_tools.py)
  `search_available_tools` lexical fallback also doesn't filter
  ``enabled==True``. Same pattern.
- Add a unit test that asserts `fallback_to_all` grant-wins across
  a multi-job stack, so the merge regression can't re-land unnoticed.

