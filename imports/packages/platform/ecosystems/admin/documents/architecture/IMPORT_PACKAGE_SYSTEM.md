# Import Package System

The Import Package System is LaborForge's standardized format for packaging, distributing, and seeding platform components. It replaces the legacy scattered YAML files with self-describing, portable packages.

## Overview

Import packages are directories containing a `manifest.json` and structured subdirectories for ecosystems, agents, documents, and other components. This format enables:

- **Portability**: Packages can be shared, versioned, and installed across instances
- **Self-Description**: Each package declares its contents and dependencies
- **Explicit Metadata**: Document titles, categories, and tags are declared, not inferred
- **Vector Collection Mapping**: Content packages map directly to RAG collections

## Package Types

### Platform Package

The core platform package (`imports/packages/platform/`) contains multiple ecosystems and system components:

```
packages/platform/
├── manifest.json
├── system/                    # System-wide configs
│   ├── skills/               # Skill packages by category
│   │   ├── index.json
│   │   ├── coding/
│   │   ├── research/
│   │   └── ...
│   ├── workflows/            # Workflow packages by category
│   │   ├── index.json
│   │   ├── content/
│   │   ├── research/
│   │   └── ...
│   ├── tools/                # MCP server packages
│   │   ├── index.json
│   │   └── internal/
│   └── ...
└── ecosystems/
    ├── admin/
    ├── laborforge/
    └── the-lofts/
```

Each ecosystem within the platform package has:
- `ecosystem.yaml` - Ecosystem configuration
- `agents/index.json` + individual YAML files - Agent definitions
- `documents/index.json` + category folders - Seeded documents

### Integration Packages

External system integrations (`imports/packages/integrations/`):

| Package | Type | Purpose |
|---------|------|---------|
| `openclaw` | local_runtime | Autonomous agent runtime with browser/file access |
| `elevenlabs` | managed_service | Voice and conversational AI |
| `federation` | a2a_native | Cross-instance A2A communication |

Integration packages contain:
- `manifest.json` - Package metadata and capabilities
- `provider.yaml` - Provider configuration
- Optional: `agents/`, `skills/`, `context/` directories

### Content Packages (Future)

Standalone document collections for newsletters, knowledge bases:

```
packages/content/sonder-archive/
├── manifest.json              # ContentPackageManifest
├── documents/
│   ├── index.json
│   └── articles/
└── agent/                     # Optional author persona
    └── sonder.yaml
```

## Key Files

### manifest.json

Every package requires a manifest declaring:

```json
{
  "format_version": "1.0",
  "package_id": "platform",
  "display_name": "LaborForge Platform",
  "description": "Core platform ecosystems",
  "version": "1.0.0",
  "package_type": "platform",
  "ecosystems": ["admin", "laborforge", "the-lofts"],
  "components": {
    "ecosystems": 3,
    "agents": 34,
    "documents": 45
  }
}
```

### agents/index.json

Agent indexes reference individual YAML files:

```json
{
  "description": "Agents for admin ecosystem",
  "agents": [
    {
      "slug": "admin",
      "config_file": "admin.yaml",
      "name": "Admin",
      "provider": "openrouter",
      "enabled": true,
      "is_platform_agent": true
    }
  ]
}
```

### documents/index.json

Document indexes provide explicit metadata and collection configuration:

```json
{
  "default_category": "documentation",
  "default_rag_enabled": true,
  "collection_name": "admin",
  "collection_description": "Admin ecosystem documentation",
  "documents": [
    {
      "filename": "CORE_SYSTEMS_GUIDE.md",
      "title": "Core Systems Guide",
      "category": "architecture",
      "tags": ["platform", "guide"],
      "word_count": 557
    }
  ]
}
```

### skills/index.json

Skill indexes organize reusable prompt templates by category:

```json
{
  "description": "Platform-wide reusable prompt templates",
  "default_visibility": "system",
  "categories": ["coding", "research", "content"],
  "skills": [
    {
      "slug": "commit-changes",
      "name": "Commit Changes",
      "description": "Create a git commit with conventional format",
      "category": "coding",
      "visibility": "system",
      "config_file": "coding/commit-changes.yaml",
      "tags": ["git", "version-control"]
    }
  ]
}
```

### workflows/index.json

Workflow indexes catalog multi-step DAG orchestrations:

```json
{
  "description": "Platform workflow definitions",
  "workflows": [
    {
      "slug": "document-processing-pipeline",
      "name": "Document Processing Pipeline",
      "description": "Read, chunk, embed, and store documents",
      "is_active": true,
      "is_public": false,
      "config_file": "content/document-processing-pipeline.yaml"
    }
  ]
}
```

### tools/index.json

Tool indexes catalog MCP servers and their available tools:

```json
{
  "description": "MCP server definitions",
  "server_count": 22,
  "tool_count": 85,
  "servers": [
    {
      "slug": "admin",
      "display_name": "Admin MCP Server",
      "description": "Platform administration tools",
      "transport_type": "sse",
      "scope": "platform",
      "is_internal": true,
      "config_file": "internal/admin.yaml",
      "tools": [
        {"name": "get_platform_stats", "description": "Get platform statistics"},
        {"name": "sync_models", "required_params": ["provider"]}
      ]
    }
  ]
}
```

## Code Architecture

### Models (`modules/import_package/models.py`)

Pydantic models for validation:

**Package Manifests:**
- `PackageManifest` - Package metadata
- `ContentPackageManifest` - Standalone content packages
- `SkillPackageManifest` - Skill package manifests
- `WorkflowPackageManifest` - Workflow package manifests
- `ToolPackageManifest` - MCP server package manifests

**Index Models:**
- `DocumentIndex` / `DocumentEntry` - Document collections with collection config
- `AgentIndex` / `AgentEntry` - Agent manifests
- `SkillIndex` / `SkillEntry` - Skills with categories and visibility
- `WorkflowIndex` / `WorkflowEntry` - Workflows with scheduling support
- `ToolIndex` / `MCPServerEntry` / `ToolEntry` - MCP servers and their tools

### Reader (`modules/import_package/reader.py`)

`PackageReader` class provides:

**Ecosystem Operations:**
- `get_ecosystem_slugs()` - List ecosystems in package
- `get_document_index(slug)` - Load document index with collection config
- `get_agent_index(slug)` - Load agent index (package or legacy format)
- `get_agent_config(slug, file)` - Load individual agent YAML

**Skill Operations:**
- `get_skill_index()` - Load skill index
- `get_skill_config(file)` - Load individual skill YAML
- `get_skills_by_category(category)` - Filter skills by category
- `get_skill_categories()` - List all skill categories

**Workflow Operations:**
- `get_workflow_index()` - Load workflow index
- `get_workflow_config(file)` - Load individual workflow YAML

**Tool Operations:**
- `get_tool_index()` - Load MCP server index
- `get_tool_config(file)` - Load individual MCP server YAML

**Validation:**
- `validate()` - Validate package structure
- `get_stats()` - Get package statistics

### Importer (`modules/yaml_importer.py`)

`YAMLImporter` detects format and loads appropriately:
- `detect_import_format()` - Returns "package" or "legacy"
- `_import_agents_from_package()` - Load from index.json + individual files
- Falls back to legacy `agents.yaml` when no index exists

## Seeding Flow

1. **Format Detection**: Check for `packages/platform/manifest.json`
2. **Manifest Loading**: Parse and validate package manifest
3. **Ecosystem Iteration**: Process each declared ecosystem
4. **Agent Loading**: Read `agents/index.json`, load individual configs
5. **Document Loading**: Read `documents/index.json`, seed with metadata
6. **Collection Creation**: Create vector collections from document index config

## Completed Phases

### Phase 4: Skills (Completed)
- Skills extracted from `skills.yaml` to individual packages by category
- 54 skills across 14 categories: analysis, automation, calendar, coding, collaboration, communication, content, discovery, knowledge, media, projects, research, social, troubleshooting
- Skills declare required tools and capabilities
- `SkillIndex` and `SkillEntry` models for validation
- `get_skill_index()`, `get_skill_config()`, `get_skills_by_category()` reader methods

### Phase 5: Workflows (Completed)
- Workflows extracted from `workflows.yaml` to individual packages by category
- 26 workflows across 5 categories: content, general, generation, infrastructure, research
- `WorkflowIndex` and `WorkflowEntry` models for validation
- `get_workflow_index()`, `get_workflow_config()` reader methods

### Phase 6: Tools (Completed)
- MCP servers extracted from legacy `mcp_server_definitions.yaml` (now `imports/packages/mcp_servers/*` packages + `mcp_server_registry.yaml`)
- 22 MCP servers with tools documented in `ToolEntry` models
- `ToolIndex`, `MCPServerEntry`, and `ToolEntry` models for validation
- `get_tool_index()`, `get_tool_config()` reader methods

## Future Work

### Phase 7: Standalone Packages
- Agent packages installable to any ecosystem
- Content packages for newsletter archives
- Dependency resolution between packages

### Phase 8: Seeder Integration
- Update seeders to load from package indexes
- Support incremental seeding (add new skills without full reset)
- Package version tracking for upgrades

## Testing

The import package system has comprehensive tests in `tests/unit/import_package/`:

- `test_models.py` - Pydantic model validation (38 tests)
  - Package manifests, document indexes, agent indexes
  - Skill models: `SkillEntry`, `SkillIndex`, `SkillPackageManifest`
  - Workflow models: `WorkflowEntry`, `WorkflowIndex`, `WorkflowPackageManifest`
  - Tool models: `ToolEntry`, `MCPServerEntry`, `ToolIndex`, `ToolPackageManifest`
- `test_reader.py` - PackageReader operations (39 tests)
  - Ecosystem reading, agent/document loading
  - Skill reading: `get_skill_index()`, `get_skill_config()`, `get_skills_by_category()`
  - Workflow reading: `get_workflow_index()`, `get_workflow_config()`
  - Tool reading: `get_tool_index()`, `get_tool_config()`
  - Integration tests against real platform package
- `test_yaml_importer.py` - Format detection and import (12 tests)

Run tests:
```bash
docker exec laborforge-dev-api-1 pytest tests/unit/import_package/ -v
```

## Migration Scripts

- `scripts/migrate_agents_to_packages.py` - Migrate agents.yaml to agents/index.json + individual files
- `scripts/migrate_system_to_packages.py` - Unified migration framework for skills, workflows, and tools
  - Supports `--mode individual|category|bulk` for different organization strategies
  - Supports `--component skills|workflows|tools|all` for selective migration
  - Supports `--dry-run` to preview changes

Example usage:
```bash
# Migrate all system components by category
python scripts/migrate_system_to_packages.py --component all --mode category

# Migrate only skills as individual files
python scripts/migrate_system_to_packages.py --component skills --mode individual

# Preview what would be done
python scripts/migrate_system_to_packages.py --component all --dry-run
```

## Related Documentation

- `docs/architecture/PACKAGE_COMPONENT_MAPPING.md` - Component migration status
- `docs/architecture/IMPORT_PACKAGE_ROADMAP.md` - Full roadmap and taxonomy
