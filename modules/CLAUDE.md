# Modules - CLAUDE.md

Python FastAPI backend with LangGraph agents, MCP servers, and Celery tasks.

## Quick Reference

```bash
# Run tests (via Docker - required)
docker exec laborforge-dev-api-1 pytest tests/unit/ -v --tb=short
docker exec laborforge-dev-api-1 pytest tests/integration/ -v --tb=short

# Run specific test
docker exec laborforge-dev-api-1 pytest tests/unit/agents/test_agent_model_unit.py -v

# Database migrations
docker exec laborforge-dev-api-1 alembic upgrade head
docker exec laborforge-dev-api-1 alembic revision --autogenerate -m "description"
```

## Architecture

**Core subsystems:**
- `api/` - 139+ FastAPI router files
- `providers/` - LLM/storage/voice provider implementations
- `conversations/` - LangGraph agent execution engine
- `mcp_servers/` - 50 MCP server implementations (count verified 2026-06-05; `ls modules/mcp_servers/ | grep -v ^_`)
- `mcp/` - MCP client manager and tool discovery
- `services/` - 100+ business logic services
- `tasks/` - 30+ Celery background tasks
- `workflows/` - Workflow compilation and execution

**Key patterns:**
- **Multi-tenancy**: Every request extracts `ecosystem_id` from header or URL
- **Surface boundary**: `/discover` is public discovery/read surface; `/ecosystem/*` and ecosystem subdomains are authenticated tenant management surfaces
- **Cascading config**: Ecosystem → Admin → Defaults (see `cascading_config.py`)
- **Provider factory**: Always use `get_llm_client()` for LLM access
- **Single models file**: All SQLAlchemy models in `models.py`

## Key Files

| File | Purpose |
|------|---------|
| `models.py` | All SQLAlchemy ORM models (5000+ lines) |
| `database.py` | Session management, connection pooling |
| `api/dependencies.py` | FastAPI dependency injection |
| `providers/factory.py` | LLM client creation with credential resolution |
| `conversations/graph_factory.py` | Build LangGraph instances |
| `conversations/unified_prompt_builder.py` | Assemble 20-section cache-first prompt per turn (see `docs/architecture/PROMPT_COMPOSITION.md`) |
| `conversations/instance_context.py` | Env-aware prompt section (reads `imports/packages/platform/system/instance_config.yaml`) |
| `conversations/prompt_contract.py` | Stable/dynamic segment contract + cache-hit metadata |
| `conversations/prompt_budget.py` | Per-section token budgets + provider-aware truncation |
| `import_package/analyzer.py` | Unified pre-seed package analyzer: structural + composition + security. Profiles: `seed` (trusted bundle) and `strict` (external uploads). Canonical entrypoint for CLI, HTTP, MCP, reset gate. |
| `import_package/security.py` | Hard-rule validators (wildcards, capability count, prompt injection) + risk scoring. Used by analyzer in `strict` profile. |
| `import_package/signature_verifier.py` | Ed25519 manifest signing + verification. Keys at `keys/manifest_{public,private}.pem`. |
| `import_package/reader.py` | Typed package readers (`AgentPackageReader`, `JobPackageReader`, etc.). Each exposes `.validate()` for analyzer layer 1. |
| `api/package_analysis.py` | Superuser HTTP endpoints `/api/admin/packages/analyze` + `/summary`. Thin wrapper over `analyzer.analyze_imports()`. |
| `mcp_servers/admin/tools/package_analyzer_tools.py` | MCP tools `analyze_package_imports` + `get_package_analysis_summary` on admin server. Used by Guard in scheduled check-ins. |
| `conversations/graph_executor.py` | Execute conversations with streaming |
| `custom_fields/service.py` | Custom fields + content types (field sets): cascade resolution, validation, `resolve_content_type` / `get_applicable_field_definitions`. Values live in `custom_field_values` (source of truth). See `docs/architecture/DYNAMIC_CUSTOM_FIELDS.md`. |
| `custom_fields/entity_registry.py` | Which entity types support custom fields + their metadata-mirror column (or `None` = table-only); `validate_entity_registry()`. |
| `cascading_config.py` | Hierarchical configuration (1200+ lines) |
| `celery_app.py` | Celery app and beat schedule |
| `services/version_service.py` | Universal entity versioning |
| `services/auto_versioning.py` | Auto-versioning hooks for API endpoints |
| `mcp_servers/versioning/server.py` | MCP server for version control |
| `services/external_skill_service.py` | External skill registry service |
| `api/external_skills.py` | External skills REST API |
| `registries/factory.py` | Registry adapter factory |

## API Router Pattern

```python
from fastapi import APIRouter, Depends
from modules.api.dependencies import get_current_ecosystem_id

router = APIRouter(prefix="/agents", tags=["agents"])

@router.get("/{agent_id}")
async def get_agent(
    agent_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
):
    # Always filter by ecosystem_id
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()
```

## Service Pattern

```python
class MyService:
    def __init__(self, db: Session, ecosystem_id: int = 1):
        self.db = db
        self.ecosystem_id = ecosystem_id

    def do_something(self):
        # Use self.db and self.ecosystem_id
        pass
```

## MCP Server Implementation

```python
# mcp_servers/{domain}/server.py
from modules.mcp_servers._framework.base_server import BaseMCPServer

class MyServer(BaseMCPServer):
    @mcp.tool()
    async def my_tool(self, param: str) -> str:
        """Tool description."""
        return result
```

Register in `mcp_servers/_framework/mcp_entrypoint.py`:
```python
server_map = {
    "my_domain": ("modules.mcp_servers.my_domain.server", "MyServer"),
}
```

## Entity Versioning

Universal versioning system for 7 entity types: `agent`, `ecosystem`, `skill`, `workflow`, `job`, `mcp_server_definition`, `system_prompt_template`.

**Version Service** (`services/version_service.py`):
```python
from modules.services.version_service import VersionService

service = VersionService(db, user_id=user.id)

# Create version snapshot
version = await service.create_version(
    entity_type="agent",  # or: ecosystem, skill, workflow, job, mcp_server_definition, system_prompt_template
    entity_id=123,
    change_summary="Updated persona",
)

# Deploy to production
await service.deploy_version("agent", 123, version.version_number, "production")

# Rollback if needed
await service.rollback("agent", 123, workspace="production", reason="Bug found")
```

**Auto-Versioning** (`services/auto_versioning.py`):
- Integrated into `api/agents.py` and `api/settings.py`
- Triggers automatically when significant fields change
- Significant fields: `persona`, `instructions`, `model`, `provider`, `capabilities`, `tools`, etc.
- Ignored fields: `updated_at`, `avatar_url`, `listed`, etc.
- Non-blocking: versioning errors are logged but don't fail updates

**MCP Server** (`mcp_servers/versioning/server.py`):
- 13 tools for AI agent self-service version control
- Tools: `get_version_history`, `create_version`, `compare_versions`, `deploy_version`, `rollback_entity`, `fork_entity`

## External Skill Registry

Discover, import, and sync skills from external registries. Imported skills work identically to native skills.

**Registries** (defined in `imports/packages/platform/system/skill_registries.yaml`):
- **ClawHub** - OpenClaw community repository
- **MCP Registry** - Official MCP server registry

**Architecture**:
```
registries/
├── base.py           # BaseSkillRegistry (ABC)
├── factory.py        # SkillRegistryFactory
├── types.py          # Data classes
├── errors.py         # Custom exceptions
└── adapters/
    ├── clawhub.py    # ClawHub adapter
    └── mcp_registry.py  # MCP Registry adapter
```

**Service Layer** (`services/external_skill_service.py`):
```python
from modules.services.external_skill_service import ExternalSkillService

service = ExternalSkillService(db, ecosystem_id, user_id)

# Search external registry
results = await service.search_registry("mcp-registry", "browser", limit=10)

# Preview before import
preview = await service.preview_skill("mcp-registry", "mcp-browserbase")

# Import to local DB
result = await service.import_skill(
    registry_slug="mcp-registry",
    skill_slug="mcp-browserbase",
    visibility="ecosystem",
    sync_policy="manual"  # or "daily", "on_access"
)

# Sync with source
await service.sync_skill(skill_id)
```

**API Endpoints** (`api/external_skills.py`):
| Endpoint | Description |
|----------|-------------|
| `GET /skills/external/search` | Unified search (local + registries) |
| `GET /skills/external/registries` | List registries |
| `GET /skills/external/registries/{slug}/search` | Search registry |
| `POST /skills/external/registries/{slug}/import` | Import skill |
| `POST /skills/external/{id}/sync` | Sync imported skill |

**Agent Access**: Imported skills appear in `SkillService.get_accessible_skills()` alongside native skills with full prompt templates and input schemas.

**Database Fields** (Skill model):
- `source_registry` - Registry slug (e.g., "mcp-registry")
- `source_slug` - Original identifier
- `source_version` - Version at import
- `source_checksum` - SHA-256 for drift detection
- `sync_policy` - "manual", "daily", "on_access"
- `last_synced_at` - Last sync timestamp

See: `docs/architecture/SKILLS_SYSTEM.md` for full documentation.

## Critical Rules

1. **Never hardcode model names** - Check `config/api_keys.yaml` for configured providers
2. **Always use `--autogenerate`** for Alembic migrations
3. **Never use `Base.metadata.create_all()`** - Bypasses migrations
4. **Always filter by `ecosystem_id`** - Multi-tenant isolation
5. **Use `UnifiedCredentialService`** for credential lookups
6. **Use `get_llm_client()`** from factory, not direct API calls
7. **Platform entity writes go through `entity_management` services** - direct ORM
   writes (`db.add(Ecosystem(...))`, `db.add(Agent(...))`, etc.) are forbidden
   in `api/`, `mcp_servers/`, and new code paths. Use `EcosystemService`,
   `AgentService`, `JobService`, `SkillService`, `WorkflowService` instead.
   The four doors (Import / Seed / REST API / MCP) all converge here so a
   row created via one door is bit-identical to a row created via another.

   - Authoring a service for a new entity? Follow the reusable recipe in
     [`docs/architecture/ENTITY_SERVICE_PATTERN.md`](../docs/architecture/ENTITY_SERVICE_PATTERN.md)
     (ROW_FIELDS / IGNORE_FIELDS, `fields=` blob, `EntityResult`).
   - History + migration audit:
     [`docs/architecture/WRITE_SPINE_CONVERGENCE.md`](../docs/architecture/WRITE_SPINE_CONVERGENCE.md).
   - CI guardrail: `python scripts/maintenance/check_direct_orm_writes.py`
     blocks new direct-ORM writes for watched entities. Extend
     `WATCHED_ENTITIES` when adding a new entity service.

## Inactive Ecosystems/Agents

If `ecosystem.is_active=False` or `agent.enabled=False`:
1. System detected a failure (integrity check, provider error)
2. Check `DegradationState` and `DegradationEvent` tables for why
3. Fix root cause before re-enabling
4. See root `CLAUDE.md` for investigation commands

## Directory Structure

```
modules/
├── api/              # FastAPI routers (139+ files)
├── providers/        # LLM/storage/voice providers
│   ├── llm/          # LLM implementations
│   └── factory.py    # Provider creation
├── conversations/    # Agent execution
│   ├── graph_factory.py
│   └── graph_executor.py
├── mcp_servers/      # MCP implementations (50 servers as of 2026-06-05)
│   └── _framework/   # Base classes
├── mcp/              # MCP client/discovery
├── registries/       # External skill registry adapters
│   ├── factory.py    # Adapter factory
│   └── adapters/     # ClawHub, MCP Registry
├── export/           # Data export utilities
│   ├── ecosystem_export.py  # Ecosystem backup/migration
│   └── package_export.py    # Skills/workflows/jobs export
├── services/         # Business logic (100+ files)
├── tasks/            # Celery tasks (30+ files)
├── workflows/        # Workflow engine
├── models.py         # All SQLAlchemy models
├── database.py       # DB session management
└── celery_app.py     # Celery configuration
```

## MCP Environment Profiles

MCP server instances are seeded based on environment profile (`LABORFORGE_ENV`):

| Environment | Servers | Use Case |
|-------------|---------|----------|
| `local` | 40 | Developer workstation - full capabilities |
| `dev` | 34 | Dev/staging - core + testing |
| `prod` | 35 | Production - stable public-facing |
| `minimal` | 29 | Bare minimum for basic operation |

**Key Differences:**
- `local` includes: browser, vision, coding_agent, vm_provisioning, computer_control, federation
- `dev` excludes: browser, vision, federation, local software integrations
- `prod` includes: vision, federation (for public features) but excludes simulation

**Resolution is fail-closed.** `get_current_environment()` honors an explicit
`LABORFORGE_ENV`; when it is unset it derives from the canonical
`modules.security.environment` classifier, where an unset/unknown `ENVIRONMENT`
is **production**. So a deployment that sets `ENVIRONMENT=production` (as the
prod compose does) but never sets `LABORFORGE_ENV` resolves to the **`prod`**
profile — not `dev`. The same fail-closed rule governs the seed contract
(`seed_contracts.resolve_active_seed_profile` → `prod_launch`). Dev/local stay
explicit (dev compose sets `LABORFORGE_ENV=local`; the CLI reset sets it per
profile). Do not reintroduce a bare `'dev'`/`'local_launch_dev'` default —
that footgun seeded dev-only MCP servers on the prod launch (2026-06-13).

**Usage:**
```bash
# Override the profile explicitly (prod is the fail-closed default)
export LABORFORGE_ENV=local

# Seed with cleanup of non-profile instances
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.seed_mcp_instances import seed_mcp_instances
db = SessionLocal()
seed_mcp_instances(db, cleanup=True)
"
```

**Profile Files:**
- `modules/mcp_environment_profiles.py` - Profile definitions
- `modules/seed_mcp_instances.py` - Environment-aware seeding

## Gotchas

1. **Session management**: Inject in `__init__`, close in `try/finally`
2. **Async/sync mixing**: Use `asyncio.run()` in Celery workers
3. **Graph execution**: 3000+ lines each in factory and executor - complex state machines
4. **MCP discovery**: Tool availability can change if servers restart
5. **Token budgets**: `PromptBudgetManager` may drop context silently if exceeded
6. **MCP environment mismatch**: If `LABORFORGE_ENV` differs from compose profile, some instances may fail

## Testing

```bash
# Unit tests (no external deps)
docker exec laborforge-dev-api-1 pytest tests/unit/ -v

# Integration tests (with DB)
docker exec laborforge-dev-api-1 pytest tests/integration/ -v

# With coverage
docker exec laborforge-dev-api-1 pytest tests/ --cov=modules --cov-report=html
```

Test results saved to `logs/test_results/` when run via launcher.
