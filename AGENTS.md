# AGENTS.md — LaborForge

Guidance for AI coding agents (and the humans reviewing them). This file is the
cross-tool entry point (the `AGENTS.md` convention); **the canonical, detailed
rules live in [`CLAUDE.md`](CLAUDE.md) and the directory-scoped `CLAUDE.md`
files** listed below. Keep this file short and point to those — do not re-document
them here, or the two drift.

LaborForge is a Dockerized AI-agent platform: FastAPI backend (`modules/`), React
frontend (`frontend/`), a Go CLI (`cli/`, the `lf` binary), the **LaborForge Console**
(`cli/desktop/`, operator shell — functional beta), Celery workers, and ~40 MCP tool
servers. Everything runs in containers.

## Non-negotiables (you will break things otherwise)

1. **Never hardcode LLM model names.** Models change weekly. Check
   `config/api_keys.yaml` for which providers have real keys (not `"placeholder"`),
   and ask the user which model to use. Never change DB agent models without approval.
2. **Docker-first.** Run commands through the containers, never directly on the
   host. Container names are `laborforge-dev-<service>-1`.
3. **Migrations use `--autogenerate`.** `docker exec laborforge-dev-api-1 alembic
   revision --autogenerate -m "msg"`. A manual `revision` causes "multiple heads".
   Never use `Base.metadata.create_all()`.
4. **Multi-tenancy is enforced.** API requests carry `X-Ecosystem-ID`; the memory
   system is tenant-isolated by ORM filters **and** Postgres RLS (use
   `laborforge_app`, not the superuser, on user-facing paths).
5. **Inactive ecosystem/agent = the integrity system disabled it for a reason.**
   Investigate `DegradationState`/`DegradationEvent`/`LogEntry` before re-enabling.
6. **Resource URLs:** always `buildResourceUrl()` (frontend) /
   `create_resource_reference()` (backend) — never hand-built.
7. **Secrets:** only the `api` container holds `APP_SECRET`; never add it to an MCP
   server. `config/api_keys.yaml` is seed-time only; the runtime store is the
   `ecosystem_secrets` table.
8. **One logical change per commit** (see `CLAUDE.md` → "Commit & Merge Granularity").

## Quick commands

```bash
# Build CLI (one host build step; from cli/)            -> ./cli/laborforge[.exe]
cd cli && make local

# First run / reset+seed (brings the stack up itself — no `docker compose up` first)
./cli/laborforge                 # interactive menu → pick a reset profile
./cli/laborforge tools run reset --args '{"profile":"local_ollama","confirm":true}'

# LaborForge Console (operator shell — functional beta; supported bring-up is still `lf` today)
# cd cli/desktop && wails build   → LaborForge.exe — see cli/desktop/README.md

# Rebuild API + workers after backend changes
docker compose -f docker/docker-compose.dev.yml build api && \
  docker compose -f docker/docker-compose.dev.yml up -d api worker worker-low celery-beat

# No-LLM smoke gate before any expensive/seed step
./cli/laborforge tools run smoke

# Tests (in the api container)
docker exec laborforge-dev-api-1 pytest tests/unit/ -v
```

> Scheduling is **Celery Beat** (`modules/celery_app.py`), not APScheduler.
> `docker/.env` is auto-generated for local dev on first reset/launch and is
> operator-provided for production — see [`CLAUDE.md`](CLAUDE.md).

## Where the real rules live

| Scope | File |
|---|---|
| Platform-wide critical rules | [`CLAUDE.md`](CLAUDE.md) |
| Go CLI | [`cli/CLAUDE.md`](cli/CLAUDE.md) |
| Backend modules | [`modules/CLAUDE.md`](modules/CLAUDE.md) |
| Frontend (incl. UI/design philosophy) | [`frontend/CLAUDE.md`](frontend/CLAUDE.md) |
| Docker / compose | [`docker/CLAUDE.md`](docker/CLAUDE.md) |
| Package imports / seeding | [`imports/CLAUDE.md`](imports/CLAUDE.md) |
| MCP runtime gateway | [`mcp_runtime/CLAUDE.md`](mcp_runtime/CLAUDE.md) |
| Installer | [`installer/CLAUDE.md`](installer/CLAUDE.md) |
| Tests | [`tests/CLAUDE.md`](tests/CLAUDE.md) |
| Cursor users | [`.cursor/rules/`](.cursor/rules/) (topic-scoped `*.mdc`) |

Architecture deep-dives are under [`docs/architecture/`](docs/architecture/)
(memory, credentials, observability, …); setup is in the [README](README.md).
