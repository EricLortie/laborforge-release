# Local Coding Agent Integration

## Overview

LaborForge bootstraps a trusted external coding profile named `Local Coding Agent`.
This profile is intended to work for local coding runtimes such as Claude Code,
Cursor, or other agentic IDE/tooling sessions that need broad platform access for
diagnostics, smoke tests, and maintenance.

The primary management surface is `/api/local-coding-agent/*`.
The historical `/api/claude-code/*` endpoints remain in place as compatibility
aliases, but they now provision and inspect this generic `Local Coding Agent`
profile.

## Behavior

- Registered in the `admin` ecosystem.
- Uses `mcp_direct` interaction mode.
- Receives all tool permission categories:
  - `read`
  - `write`
  - `agent`
  - `workflow`
  - `admin`
- Receives full MCP server visibility via `allowed_mcp_servers=["*"]`.
- Stores its token in `config/local_agent_access.json` by default.

## Why This Changed

The previous Claude Code bootstrap path claimed full admin access, but still
restricted the external tool surface to `search`, `memory`, and `content`.
That made the external-agent API materially narrower than the real admin/tool
discovery surface and blocked full-platform smoke testing.

The generic `Local Coding Agent` profile fixes that mismatch by aligning the
bootstrapped external agent with the platform-maintenance use case.

## Operational Notes

- Startup now uses the generic `modules/tasks/local_coding_agent_tasks.py`
  bootstrap path.
- The legacy `claude_code` service/task/API modules remain as compatibility
  aliases during the transition.
- Existing legacy code paths and token lookup remain compatible.
- On a fresh reset, the new local coding agent should come up with full MCP
  visibility and be suitable for external-agent smoke tests across platform
  tools, workflows, memory, discovery, and admin operations.

## Post-Reset Recovery

A `lf` reset wipes the agents table — including the runtime-registered Local
Coding Agent row that backs the external-agent integration. The cached token
in `config/local_agent_access.json` then points at whatever fresh agent
happened to land on the same numeric `id` from the seed (almost certainly a
different agent in a different ecosystem, with the wrong scopes). External
tool calls fail with `Invalid authentication token` until re-bootstrapped.

The `lf reset` CLI now triggers this bootstrap synchronously with retries as
its final step (see `cli/internal/tools/lifecycle/reset.go`), so a CLI reset
should leave the integration ready by the time the prompt returns. The startup
Celery task at
`modules/tasks/local_coding_agent_tasks.py:bootstrap_local_coding_agent_on_startup`
is a separate best-effort fallback (~60s after API boot) that doesn't always
fire in dev. If you reset some other way, or still see `Invalid authentication
token`, trigger the bootstrap manually:

```bash
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.services.local_coding_agent_registration_service import bootstrap_local_coding_agent
db = SessionLocal()
try:
    print(bootstrap_local_coding_agent(db, force=True).get('success'))
finally:
    db.close()
"
```

What this does:

1. Looks up the `admin` ecosystem (must already exist from seed — fails clean
   if not).
2. Creates a fresh `Local Coding Agent` row with `provider="external"`,
   `is_platform_agent=True`, full permission categories, and
   `allowed_mcp_servers=["*"]`.
3. Issues a new `lf_ext_…` token bound to that agent.
4. Overwrites `config/local_agent_access.json` with the new
   token/agent_id/agent_slug. (Existing token is invalidated.)

`force=True` is required after a reset to bypass the idempotent fast-path
that otherwise short-circuits when *any* agent matches the slug pattern —
post-reset, the matching agent is the wrong one (re-seeded into a different
ecosystem with a different role).

Verify the new token is live:

```bash
TOKEN=$(cat config/local_agent_access.json | python -c "import sys,json; print(json.load(sys.stdin)['access_token'])")
curl -s -X POST "http://localhost:17000/api/external/tools/execute" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"tool": "health_quick", "params": {}}'
```

A successful `health_quick` confirms the token is bound to a Local Coding
Agent with the right permission set. If you still get
`{"detail":"Invalid authentication token"}`, the token cache wasn't rewritten
— re-run the bootstrap with `force=True`.

### Why the async task isn't the only path

The startup task is best-effort and silent on failure (so a dev container
that happens to boot before Postgres doesn't crash-loop). A reset followed
by an agent-needs-the-integration session is the one case where that silence
costs you — so the `lf reset` CLI runs the bootstrap synchronously as its
final step and now **retries it across the API-startup window** (5 attempts,
~6 s apart; the operation is idempotent under `force=True`). A CLI reset
should therefore leave the integration ready without manual intervention. The
manual incantation above remains the fallback for non-CLI resets or the rare
case where the API isn't ready within the retry budget.

---

# Production Integration Agent

The Local Coding Agent above is **dev-only**: its bootstrap mints a
broad-access admin-tier credential (all categories, `allowed_mcp_servers=["*"]`)
and is **refused in production** at three layers (the service wrapper, the
parent service, and router registration). Its threat model assumes a controlled
dev box, not a public-facing control plane.

The **Production Integration Agent** is its prod-safe counterpart: a
*least-privilege* `ExternalAgentAccess` credential that lets an external
operator agent (e.g. Claude) call the platform's MCP tools and connect with
platform agents in production — without ever creating a wildcard-admin
credential.

## What makes it prod-safe

| Aspect | Dev Local Coding Agent | Prod Integration Agent |
|--------|------------------------|------------------------|
| Allowed in prod | No (refused) | Yes (this is the point) |
| Categories | `read,write,agent,workflow,admin` | `read,agent,workflow` (no `write`/`admin`) |
| MCP servers | `["*"]` (all) | curated integration-safe allowlist (never `*`) |
| Tool denylist | `platform_recovery_execute` | recovery + integrity-run + test-run |
| Token expiry | none | mandatory (90 days default) |
| Source-IP allowlist | none | optional, recommended |
| Provisioning | auto on reset / startup | explicit `lf agent provision` |

It is consumed by the **same** gateway, `/api/external/tools/*`, which is now
mounted in prod (it has no broad behaviour of its own — every request is
authorized per row: hashed token, expiry, IP allowlist, Redis rate limits,
interaction-mode gating, server allowlist, category perms, `tool_policy`,
Osprey risk gate, full audit trail). The broad-access bootstrap routers
(`/api/local-coding-agent`, `/api/claude-code`, `/api/local-agents`) remain
dev-only and 404 in prod.

> **Agent connection without `write`:** the direct agent-collaboration
> primitives (`send_message_to_agent`, `invoke_agent`, `voice_chat_with_agent`)
> are classified as the `agent` category, so the default `read,agent,workflow`
> scope can message/invoke platform agents without granting the broad `write`
> category.

## Provisioning

Provision (or rotate) via the CLI — it runs
`modules/services/prod_integration_agent_service.provision_prod_integration_agent`
inside the api container and prints the one-time token:

```bash
# Production (gcloud SSH to the VM), bound to your current public IP:
lf agent provision --ip auto

# Explicit IP/CIDR allowlist (repeatable):
lf agent provision --ip 203.0.113.7 --ip 10.0.0.0/8

# Widen/narrow scopes or servers if needed (defaults are least-privilege):
lf agent provision --categories read,agent,workflow --ttl-days 60

# Rotate the token (new token, same row/scopes):
lf agent provision --force

# Against the local dev stack instead of prod:
lf agent provision --env dev
```

Flags: `--env dev|prod` (default `prod`), `--name`, `--slug`, `--categories`,
`--servers`, `--deny`, `--ip` (repeatable; `auto` = detected public IP),
`--ttl-days`, `--force`, and `--project/--zone/--instance` prod target
overrides (default: the active deployment profile).

Hard guardrails reject a `*` server allowlist, the `admin` category, and a
non-positive TTL — this path **cannot** mint a broad-access credential.

## Storing & using the token

The raw `lf_ext_…` token is shown **once** (on a fresh mint or `--force`).
Store it in a gitignored file or env var:

```bash
# Option A: gitignored config (config/prod_agent_access.json is in .gitignore)
cat > config/prod_agent_access.json <<JSON
{"access_token": "lf_ext_…", "agent_slug": "prod-integration-agent", "base_url": "https://laborforge.io"}
JSON

# Option B: environment variable
export LABORFORGE_PROD_AGENT_TOKEN=lf_ext_…
```

Call the prod gateway directly (the credential's IP allowlist must include your
source IP):

```bash
TOKEN=$(python -c "import json;print(json.load(open('config/prod_agent_access.json'))['access_token'])")
BASE=https://laborforge.io

# Discover the scoped tool surface (no admin/secret tools):
curl -s "$BASE/api/external/tools/available" -H "Authorization: Bearer $TOKEN"

# Execute a tool:
curl -s -X POST "$BASE/api/external/tools/execute" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"tool": "health_quick", "params": {}}'
```

The `laborforge-platform` skill targets prod by pointing the platform client at
`https://laborforge.io` (it already honors `API_BASE_URL`) and using this token
instead of the dev `config/local_agent_access.json`.

## Rotation & revocation

- **Rotate:** `lf agent provision --force` mints a new token (old one stops
  working immediately). Do this before `token_expires_at`.
- **Revoke:** set `is_active=False` on the row (or delete it). The agent
  identity (`prod-integration-agent` in the admin ecosystem) can stay; without
  an active access row it cannot authenticate.
- **Audit:** every auth success/failure, IP denial, and tool execution is
  written to `ExternalAgentAuditLog`.
