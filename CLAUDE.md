# CLAUDE.md

## First-Run Reality (read before setup — humans and agents)

The one-click story is the **goal, not yet the guarantee**. Every fresh-clone
bring-up so far has hit a wall that wasn't surfaced at the entry point — and a
*different* wall each time, because the previous one got fixed and the lesson
stayed buried in `docs/plans/`. Expect to be hands-on, or to drive this with an
agent. The living log of what actually breaks is
[docs/plans/FRESH_INSTALL_TEST_ROADMAP.md](docs/plans/FRESH_INSTALL_TEST_ROADMAP.md).
**If you hit a new wall, add it there — that is how this list stops resetting.**

Walls hit on real fresh clones (most-recent first):

- **Windows clone → CRLF breaks the database** (2026-06-30). With no
  `.gitattributes`, `.sh` files checked out CRLF; `docker/initdb/01-rls-roles.sh`
  then never executed (`#!/usr/bin/env bash\r` is an invalid interpreter), so the
  `laborforge_app` / `laborforge_admin` RLS roles were never created and
  migrations failed with `password authentication failed for user
  "laborforge_admin"`. Fixed: committed `.gitattributes` (`*.sh eol=lf`) +
  normalized all `.sh` to LF. **If you see that auth error, your scripts are
  CRLF** — normalize them and `docker compose -f docker/docker-compose.dev.yml
  down -v` so initdb re-runs on a clean volume.
- **env-bootstrap / `docker compose config` interpolation** — the *prior*
  fresh-clone blocker (`INTERNAL_SERVICE_JWT_SECRET` had no dev default). Its fix
  landed; a fresh clone now gets a generated `docker/.env`. See the roadmap §1.

Local models — what runs where (verified end-to-end 2026-06-30, $0 cloud):

- **Text** → host **Ollama** via `lf reset --profile local_ollama`. Default is a
  **tiered qwen3 family** (text `qwen3:8b`, background `qwen3:4b`, reasoning
  `qwen3:8b`, vision `gemma3:4b`, embed `bge-m3`) — all VRAM-resident on 8 GB, and
  `<think>` is forced off via `think=false`. **Do not override to `qwen2.5:14b` on
  an 8 GB GPU** — it ~73% CPU-offloads → single-digit tok/s (the cause of the
  slow-queue symptom diagnosed 2026-06-30). Per *Never Hardcode Model Names*
  below, confirm any model change with the user.
- **Image** → **GPU LocalAI** (`docker-compose.localai.yml` + `-gpu`),
  NVIDIA auto-detected, CUDA image. Fast.
- **Audio** → a **separate CPU LocalAI** (`docker-compose.voice-localai.yml`,
  Piper TTS + Whisper STT). Deliberately not the GPU engine: the CUDA voice
  backend (`cuda12-sherpa-onnx`) crashes on load; voice is CPU-class work.

Desktop app (**LaborForge Console**) — the intended "double-click" front door —
is a **functional beta**: `wails build` produces `LaborForge.exe`, and it can
drive the install end-to-end (Docker bootstrap, Setup tab with intent-based
reset, smoke verification, stack lifecycle, disk cleanup) and hands off to the
running stack. Not yet CI-built or validated on a clean Windows VM; the Console
binary itself has no auto-update. See [cli/desktop/README.md](cli/desktop/README.md).

## Critical Rules

### Never Hardcode Model Names
Models change weekly. Before suggesting any LLM model:
1. Check `config/api_keys.yaml` for which providers have real keys (not "placeholder")
2. Ask the user which model to use
3. Never update database agent models without user approval

### Docker-First Development
All commands run through Docker containers. Never run commands directly on host.

### Database Migrations — Always Use `--autogenerate`
```bash
# CORRECT
docker exec laborforge-dev-api-1 alembic revision --autogenerate -m "description"

# WRONG — causes "multiple heads" error
docker exec laborforge-dev-api-1 alembic revision -m "description"
```
Never use `Base.metadata.create_all()` in production code.

### Inactive Ecosystems/Agents = Failed Integrity Checks
When an ecosystem (`is_active=False`) or agent (`enabled=False`) is inactive, the integrity/degradation system disabled it for a reason. **Do NOT re-enable without investigating.** Check `DegradationState`, `DegradationEvent`, and `LogEntry` tables first. Common causes: invalid model IDs, provider API errors, high error rates, workflow failures.

### Memory system
The memory system is tenant-isolated at two layers: ORM `ecosystem_id` filters AND Postgres RLS policies (enabled in migration `7a1e9c0b2d4f`). A request carrying no tenant context sees **zero** memory rows — fail-closed by design.

- **Never** run ad-hoc memory queries as the Postgres superuser in code paths that reach users. Use `laborforge_app` (no `BYPASSRLS`) for the API and `laborforge_admin` (with `BYPASSRLS`) for Celery workers that need cross-tenant access. See [docs/architecture/MEMORY_LAUNCH_CHECKLIST.md](docs/architecture/MEMORY_LAUNCH_CHECKLIST.md).
- **Never** write directly to `agent_memories` outside `LaborForgeMemoryStore` — it bypasses the write classifier (duplicate/supersedes/contradicts), cache invalidation, and embedding generation.
- **Never** use `Base.metadata.create_all()` — pgvector columns, generated tsvector, and RLS policies all require migration-level SQL.
- Full architecture: [docs/architecture/MEMORY.md](docs/architecture/MEMORY.md)

### Credentials & secrets
The platform has a four-layer credential model (file → DB → cache → env-fallback) with a hybrid platform/tenant routing rule and a least-privilege contract: only the `api` container (and workers) hold `APP_SECRET`, the master encryption-at-rest KDF input. Every MCP server and sidecar uses `SECRETS_PROVIDER=http` and proxies credential reads through `/api/internal/credentials/secret` — they never hold the master key. Trust domains are distinct: `APP_SECRET` (encryption), `AUTH_SECRET` (user JWT), and `INTERNAL_SERVICE_JWT_SECRET` (service-to-service) should each have independently-generated values in production.

- **Full architecture**: [docs/architecture/CREDENTIAL_ARCHITECTURE.md](docs/architecture/CREDENTIAL_ARCHITECTURE.md) — storage layers, resolution path, trust-domain table for every env var, container responsibilities, how-to recipes, troubleshooting.
- **Threat model and dev-vs-prod contract**: [SECURITY.md](SECURITY.md).
- **Operator env-var reference**: [docker/env.template](docker/env.template).
- **Never** add `APP_SECRET` to an MCP server — use the shared `x-mcp-base` / `x-mcp-env` compose anchors which set `SECRETS_PROVIDER=http` automatically.
- `config/api_keys.yaml` is **seed-time only**. Editing it does nothing until the next reset/seed. The canonical runtime store is the `ecosystem_secrets` Postgres table; runtime mutations go through `UnifiedCredentialService`. What survives a reset (all credentials re-seed from this yaml; memories/eval need `snapshot_first`; conversations are lost) and how to preserve it: [docs/operations/RESET_AND_DATA_PRESERVATION.md](docs/operations/RESET_AND_DATA_PRESERVATION.md).

### Build, Restart, and Test After Code Changes
```bash
# Most common: rebuild API + workers
docker compose -f docker/docker-compose.dev.yml build api && \
docker compose -f docker/docker-compose.dev.yml up -d api worker worker-low celery-beat

# Frontend changes
docker compose -f docker/docker-compose.dev.yml build frontend && \
docker compose -f docker/docker-compose.dev.yml up -d frontend

# Run tests
docker exec laborforge-dev-api-1 pytest tests/unit/ -v --tb=short
docker exec laborforge-dev-api-1 pytest tests/integration/ -v --tb=short
```

### Pre-Credit Smoke Gate
Before adding LLM provider credits or running any expensive test, verify the
platform's tool surface is healthy with the agential smoke suite. It exercises
tools the way an external agent would (round-trip workflows, not just endpoint
pokes) and **never triggers LLM inference**.

```bash
# Recommended: agential tool integration smoke (broadest no-LLM coverage)
lf tools run smoke

# Run a different suite or all of them
lf tools run smoke suite=mcp
lf tools run smoke suite=all

# Direct (when CLI is unavailable)
docker exec laborforge-dev-api-1 python tests/smoke_test_tool_integration.py
```

Detailed catalogue: `.claude/skills/laborforge-smoke-test/SKILL.md`.

### Commit & Merge Granularity — One Logical Change Per Commit

Multiple independent fixes must **never** be bundled into a single commit
(no "tranche" commits). One commit = one logical change that can be
reverted or cherry-picked on its own.

This protects against squash-merge collapse — when a multi-fix branch
gets one commit and is squash-merged, the entire set becomes inseparable
on `main`. Reverting one fix means reverting them all. Observed multiple
times in May 2026; the cause was always commit bundling, not the merge
strategy itself.

**Authoring rule (Claude, contributors):**
- Each behaviour change, helper, doc update, and test addition is its
  own commit on the branch. A branch with 5 logical changes has 5 commits.
- Acceptable to fold related test + code into one commit when they are
  inseparable (a test that only makes sense with the new code).
- Commit subjects are what shows up on `main` after merge — write them
  for that audience: `fix(area): what changed`, `feat(area): new thing`.

**Merge rule (anyone hitting the green button):**
- Multi-commit branch → **Rebase and merge** (preserves each commit on
  `main` as a separately revertable entry).
- Single-commit branch → **Squash and merge** is fine (equivalent result).
- **Create a merge commit** is acceptable when you want the branch shape
  visible in the graph; not the default.

The repo allows all three methods. The GitHub UI default is set in
Settings → General → Pull Requests (not exposed via REST API). Operators
should set the **default merge method** there to "Rebase and merge" so
the green button preserves granularity by default.

The PR template (`.github/pull_request_template.md`) carries a
"Merge strategy" callout so the choice is conscious every time.

### Re-bootstrapping the External Agent After a Reset
A `lf` reset wipes the runtime-registered Local Coding Agent that backs the
`config/local_agent_access.json` token. The cached token then points at a
re-seeded agent in the wrong ecosystem with the wrong scopes; calls to
`/api/external/tools/execute` fail with `Invalid authentication token`. The
`lf reset` CLI now re-bootstraps it synchronously **with retries** across the
API-startup window (`reset.go`), so a CLI reset should leave the integration
ready by the time the prompt returns. The async startup auto-bootstrap is still
best-effort. If you reset some other way, or still hit `Invalid authentication
token`, run:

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

Full recipe + verification + why-it-isn't-automatic: [docs/features/LOCAL_CODING_AGENT_INTEGRATION.md](docs/features/LOCAL_CODING_AGENT_INTEGRATION.md#post-reset-recovery).

### Production Integration Agent (prod analog of the local coding agent)
The local coding agent is dev-only (broad admin-tier, refused in prod). For an
authenticated external agent **in production**, provision a least-privilege
`ExternalAgentAccess` row with `lf agent provision` (default scopes
`read,agent,workflow` — never `admin`/`*`; curated server allowlist; tool
denylist; mandatory expiry; optional `--ip` allowlist). It is consumed by the
same `/api/external/tools/*` gateway, which IS mounted in prod (per-row
secured). The token is shown once — store it in gitignored
`config/prod_agent_access.json` or `LABORFORGE_PROD_AGENT_TOKEN`. Full guide:
[docs/features/LOCAL_CODING_AGENT_INTEGRATION.md](docs/features/LOCAL_CODING_AGENT_INTEGRATION.md#production-integration-agent).

## Container Names & Compose Files

| Service    | Container Name               |
|------------|------------------------------|
| API        | `laborforge-dev-api-1`       |
| Frontend   | `laborforge-dev-frontend-1`  |
| PostgreSQL | `laborforge-dev-postgres-1`  |
| ChromaDB   | `laborforge-dev-chroma-1`    |
| Redis      | `laborforge-dev-redis-1`     |

- **Dev compose:** `docker/docker-compose.dev.yml`
- **Prod compose:** `docker/docker-compose.yml`

## CLI Tool

The Go CLI (`lf`) is the primary entry point for development and deployment operations (Docker management, resets, seeding, health checks, GCP deployment, tests). Use it instead of running operations manually when possible.

## Key Architectural Context

### Multi-Tenancy
All API requests require an `X-Ecosystem-ID` header. Users must be ecosystem members to access resources. Superusers bypass membership checks. System agents from the "admin" ecosystem cascade to all ecosystems (except "Admin Agent").

### Public Discovery vs Authenticated Workspaces
Treat `/discover` and related public surfaces as the read-first entryway into public ecosystem data (catalog/discovery context). Treat `/ecosystem/*` paths and ecosystem subdomains as authenticated tenant workspaces for management and scoped operations. Do not merge management-only behavior into `/discover`; keep tenant mutation/actions behind authenticated ecosystem context.

### Agent Execution Flow
```
HTTP /api/chat → Lookup Agent → Create LLM Client (provider factory)
→ Build LangGraph (graph_factory.py) → Execute with streaming (graph_executor.py)
→ Save to DB + Return SSE Response
```

### Resource References
Always use `buildResourceUrl()` (frontend) and `create_resource_reference()` (backend) — never build resource URLs manually.

### Background Jobs
All scheduling is Celery Beat (`modules/celery_app.py:beat_schedule`). APScheduler is **not used**.

## Non-Obvious Gotchas

### MCP Container Staleness
Platform MCP servers run as separate containers (`mcp-content`, `mcp-social`, `mcp-admin`, etc.). When you modify Python modules they import, you must rebuild the affected MCP containers:

```bash
# Rebuild specific MCP server
docker compose -f docker/docker-compose.dev.yml build mcp-content && \
docker compose -f docker/docker-compose.dev.yml up -d mcp-content
```

**Symptoms of stale MCP containers:** direct Python calls work but MCP tool calls fail, "subject not found" errors despite data existing, old behavior persists after code changes.