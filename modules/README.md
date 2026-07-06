# Backend: `modules/`

This folder contains the **backend application code** (FastAPI, SQLAlchemy models, services, schedulers, agent runtime).

## Start here

- **FastAPI app entrypoint**: `runtime/api.py` (routers + middleware + startup)
- **ORM models**: `modules/models.py`
- **API routers**: `modules/api/`
- **Agent runtime / chat graphs**: `modules/conversations/`
- **Business services**: `modules/services/`

## High-level layout

- **`api/`**: FastAPI routers (REST + websocket endpoints)
- **`models.py`**: SQLAlchemy ORM models (single source of truth for schema)
- **`database.py`**: SQLAlchemy engine/session helpers used by the runtime
- **`services/`**: service layer (notification service, integrity, dashboard snapshots, etc.)
- **`scheduler/`**: scheduling/execution infrastructure
- **`tasks/`** and **`tasks.py`**: task definitions + helpers (including scheduled agent tasks)
- **`conversations/`**: conversation execution (LangGraph), checkpointer, tool orchestration
- **`providers/`**: provider implementations and factories (LLM, storage, vector, email, voice, etc.)
- **`timeline/`**: timeline event aggregation and emitters
- **`mcp/`**: MCP integration from the backend perspective (client management, sync, tool discovery)
- **`seed_*.py` / `yaml_seeder.py`**: seeding logic (typically driven by `imports/`)

## Conventions

- **No hardcoded models/providers**: model/provider selection is dynamic and ecosystem-scoped.
- **Database migrations**: keep schema changes in `modules/models.py` + Alembic migrations (see `alembic/`).
- **Multi-tenancy**: most APIs and queries are ecosystem-scoped.

