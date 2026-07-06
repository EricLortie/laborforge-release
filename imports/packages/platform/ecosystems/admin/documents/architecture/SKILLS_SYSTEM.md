# Skills System
## Reusable Prompt Templates for Agent Capabilities

**Version**: 1.0.0
**Audience:** Operators + Admin Agent  
**Status:** Shipped reference  
**Last Updated:** June 2026


---

## Overview

Skills are reusable prompt templates that provide agents with specialized capabilities. They consist of a prompt template, input schema, and metadata that guide agent behavior for specific tasks.

**Key Principle**: Skills are skills - whether native or imported from external registries, all skills work the same way.

---

## How Skills Work

### Skill Structure

Every skill has:
- **Prompt template**: Instructions with `{{variable}}` placeholders
- **Input schema**: JSON Schema defining required inputs
- **Metadata**: Category, tags, required capabilities
- **Visibility**: Who can use the skill

### Agent Access

```python
# Get accessible skills (native + imported)
skills = skill_service.get_accessible_skills(
    search="browser",
    category="mcp-servers"
)

# All skills have the same interface
for skill in skills:
    rendered = skill.prompt_template.replace("{{request}}", user_input)
```

---

## Skill Visibility

| Visibility | Access |
|------------|--------|
| `ecosystem` | Only the owning ecosystem |
| `system` | All ecosystems (admin-owned) |
| `public` | All ecosystems (any owner) |

---

## External Skill Registries

Skills can be imported from external registries and used alongside native skills.

### Available Registries

| Registry | Description |
|----------|-------------|
| **ClawHub** | OpenClaw community skill repository |
| **MCP Registry** | Official MCP server registry |

### Unified Search

Search across local database and all external registries:

```
GET /api/skills/external/search?q=browser
```

Returns combined results with source attribution.

### Import Flow

1. **Search** - Find skills across registries
2. **Preview** - View full details before importing
3. **Import** - Copy to local database with source tracking
4. **Use** - Appears in `get_accessible_skills()` for agents
5. **Sync** - Optionally sync with source for updates

---

## API Endpoints

### Skills API

| Endpoint | Description |
|----------|-------------|
| `GET /api/skills/` | List ecosystem skills |
| `GET /api/skills/{id}` | Get skill details |
| `POST /api/skills/` | Create skill |

### External Skills API

| Endpoint | Description |
|----------|-------------|
| `GET /api/skills/external/search` | Unified search |
| `GET /api/skills/external/registries` | List registries |
| `POST /api/skills/external/registries/{slug}/import` | Import skill |
| `POST /api/skills/external/{id}/sync` | Sync with source |

---

## Sync Policies

When importing, choose a sync policy:

| Policy | Behavior |
|--------|----------|
| `manual` | Only sync when requested |
| `daily` | Auto-sync at 3:30 AM |
| `on_access` | Check on each access |

---

## Source Tracking

Imported skills track their origin:

| Field | Description |
|-------|-------------|
| `source_registry` | Registry slug |
| `source_slug` | Original identifier |
| `source_version` | Version at import |
| `source_checksum` | SHA-256 for drift detection |
| `sync_policy` | Sync behavior |
| `last_synced_at` | Last sync time |

---

## Documentation

Full technical documentation: `docs/architecture/SKILLS_SYSTEM.md`
