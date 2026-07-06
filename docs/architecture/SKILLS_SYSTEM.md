# Skills System

## Overview

Skills are reusable prompt templates that provide agents with specialized capabilities. They consist of a prompt template, input schema, and metadata that guide agent behavior for specific tasks.

**Key Principle**: Skills are skills - whether native or imported from external registries, all skills work the same way.

## Skill Structure

```python
class Skill:
    slug: str                    # Unique identifier
    name: str                    # Display name
    description: str             # What the skill does
    category: str                # Grouping (e.g., "mcp-servers", "research")
    prompt_template: str         # Template with {{variable}} placeholders
    input_schema: dict           # JSON Schema for inputs
    required_capabilities: list  # Required agent capabilities
    required_tools: list         # Required MCP tools
    tags: list                   # Searchable tags
    visibility: str              # "ecosystem", "system", "public"
    is_active: bool              # Whether skill is usable
```

## Skill Types

### Native Skills

Defined in YAML and seeded to specific ecosystems:

```yaml
# imports/packages/platform/system/skills.yaml
skills:
  - slug: research-topic
    name: "Research Topic"
    category: research
    prompt_template: |
      Research the following topic thoroughly:
      {{topic}}

      Provide a comprehensive summary with sources.
    input_schema:
      type: object
      properties:
        topic:
          type: string
          description: "Topic to research"
      required: ["topic"]
```

### Imported Skills

Skills imported from external registries. Have additional tracking fields:

| Field | Description |
|-------|-------------|
| `source_registry` | Registry slug (e.g., "mcp-registry") |
| `source_slug` | Original identifier |
| `source_version` | Version at import time |
| `source_checksum` | SHA-256 for drift detection |
| `sync_policy` | "manual", "daily", "on_access" |
| `last_synced_at` | Last sync timestamp |

## Agent Access

Agents access skills through `SkillService`:

```python
from modules.services.skill_service import SkillService

service = SkillService(db, ecosystem_id)

# Get all accessible skills (native + imported)
skills = service.get_accessible_skills(
    search="browser",      # Text search
    category="mcp-servers", # Filter by category
    limit=20
)

# Skills from all sources returned uniformly
for skill in skills:
    print(f"{skill.slug}: {skill.prompt_template}")
```

## Visibility & Access Control

| Visibility | Access |
|------------|--------|
| `ecosystem` | Only the owning ecosystem |
| `system` | All ecosystems (admin-owned) |
| `public` | All ecosystems (any owner) |

Resolution order:
1. Ecosystem's own skills
2. System skills (from admin ecosystem)
3. Public skills from other ecosystems

---

# External Skill Registries

## Available Registries

| Registry | URL | Description |
|----------|-----|-------------|
| **ClawHub** | clawhub.ai | OpenClaw community skill repository |
| **MCP Registry** | registry.modelcontextprotocol.io | Official MCP server registry |

Configured in `imports/packages/platform/system/skill_registries.yaml`.

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                     Unified Skill Search                         │
│                  /api/skills/external/search                     │
└─────────────────────────────┬───────────────────────────────────┘
                              │
            ┌─────────────────┼─────────────────┐
            │                 │                 │
            ▼                 ▼                 ▼
┌───────────────────┐ ┌───────────────┐ ┌───────────────────┐
│   Local Skills    │ │   ClawHub     │ │   MCP Registry    │
│   (PostgreSQL)    │ │   Adapter     │ │     Adapter       │
└───────────────────┘ └───────────────┘ └───────────────────┘
```

## Service Layer

```python
from modules.services.external_skill_service import ExternalSkillService

service = ExternalSkillService(db, ecosystem_id, user_id)

# List registries
registries = service.list_registries()

# Search external registry
results = await service.search_registry("mcp-registry", "browser", limit=10)

# Preview before import
preview = await service.preview_skill("mcp-registry", "mcp-browserbase")

# Import to local database
result = await service.import_skill(
    registry_slug="mcp-registry",
    skill_slug="mcp-browserbase",
    visibility="ecosystem",
    sync_policy="manual"
)

# Sync imported skill with source
await service.sync_skill(skill_id)
```

## API Endpoints

### Skills API (`/api/skills/`)

| Endpoint | Description |
|----------|-------------|
| `GET /api/skills/` | List skills for ecosystem |
| `GET /api/skills/{id}` | Get skill details |
| `POST /api/skills/` | Create skill |
| `PATCH /api/skills/{id}` | Update skill |

### External Skills API (`/api/skills/external/`)

| Endpoint | Description |
|----------|-------------|
| `GET /search` | Unified search (local + all registries) |
| `GET /registries` | List available registries |
| `GET /registries/{slug}/search` | Search specific registry |
| `GET /registries/{slug}/skill/{id}` | Preview skill |
| `POST /registries/{slug}/import` | Import skill |
| `POST /{id}/sync` | Sync with source |
| `GET /{id}/source-diff` | Compare local vs source |
| `GET /imported` | List imported skills |

### Registry Management

| Endpoint | Description |
|----------|-------------|
| `POST /registries` | Create registry (superuser for system) |
| `PATCH /registries/{slug}` | Update registry |
| `DELETE /registries/{slug}` | Delete registry |
| `GET /registries/{slug}/health` | Check health |

## Sync Policies

| Policy | Behavior |
|--------|----------|
| `manual` | Only sync when explicitly requested |
| `daily` | Automatically sync at 3:30 AM |
| `on_access` | Check for updates on access |

## Background Tasks

| Task | Schedule | Description |
|------|----------|-------------|
| `sync_daily_skills` | 3:30 AM | Sync skills with `sync_policy='daily'` |
| `check_registry_health` | :45 hourly | Health check all registries |

---

## Key Files

| File | Purpose |
|------|---------|
| `modules/services/skill_service.py` | Core skill access service |
| `modules/services/external_skill_service.py` | External registry operations |
| `modules/api/skills.py` | Skills REST API |
| `modules/api/external_skills.py` | External skills REST API |
| `modules/registries/factory.py` | Registry adapter factory |
| `modules/registries/adapters/` | ClawHub, MCP Registry adapters |
| `modules/schemas/skill.py` | Skill Pydantic schemas |
| `modules/schemas/external_skill.py` | External skill schemas |
| `imports/packages/platform/system/skills.yaml` | Native skill definitions |
| `imports/packages/platform/system/skill_registries.yaml` | Registry config |

## Adding New Registries

1. Create adapter in `modules/registries/adapters/`
2. Extend `BaseSkillRegistry` class
3. Implement: `search()`, `get_skill()`, `health_check()`, `list_categories()`
4. Register in factory
5. Add configuration to `skill_registries.yaml`
