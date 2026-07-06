# Import Package Schemas

This directory contains comprehensive documentation for all importable component types in the LaborForge package system.

## Component Types

| Component | File | Description |
|-----------|------|-------------|
| [Agents](AGENTS.md) | `agents/index.json` + `*.yaml` | AI agents with personas and capabilities |
| [Skills](SKILLS.md) | `skills/index.json` + `*.yaml` | Reusable prompt templates |
| [Workflows](WORKFLOWS.md) | `workflows/index.json` + `*.yaml` | Multi-step DAG orchestrations |
| [Tools](TOOLS.md) | `tools/index.json` + `*.yaml` | MCP servers and their tools |
| [Documents](DOCUMENTS.md) | `documents/index.json` + `*.md` | Content for RAG |
| [Ecosystems](ECOSYSTEMS.md) | `ecosystem.yaml` | Environment configuration |

## Quick Reference

### File Structure

```
packages/{package-id}/
├── manifest.json                    # Package manifest
├── system/                          # System-wide components
│   ├── skills/
│   │   ├── index.json
│   │   └── {category}/{skill}.yaml
│   ├── workflows/
│   │   ├── index.json
│   │   └── {category}/{workflow}.yaml
│   └── tools/
│       ├── index.json
│       └── {category}/{server}.yaml
└── ecosystems/
    └── {ecosystem-slug}/
        ├── ecosystem.yaml
        ├── agents/
        │   ├── index.json
        │   └── {agent}.yaml
        ├── documents/
        │   ├── index.json
        │   └── {category}/{doc}.md
        ├── jobs.yaml
        └── users.yaml
```

### Index Pattern

All component types follow the index pattern:

```json
{
  "description": "Description of this collection",
  "items": [
    {
      "slug": "unique-id",
      "name": "Display Name",
      "config_file": "path/to/config.yaml",
      "enabled": true
    }
  ]
}
```

### Common Fields

These fields appear across most component types:

| Field | Type | Description |
|-------|------|-------------|
| `slug` | string | Unique identifier (lowercase, hyphens) |
| `name` | string | Display name |
| `description` | string | Brief description |
| `enabled` | boolean | Whether component is active |
| `tags` | array | Tags for discovery |
| `config_file` | string | Path to full configuration |

## Pydantic Models

All schemas are backed by Pydantic models in `modules/import_package/models.py`:

```python
from modules.import_package.models import (
    # Manifests
    PackageManifest,
    ContentPackageManifest,
    SkillPackageManifest,
    WorkflowPackageManifest,
    ToolPackageManifest,

    # Indexes
    AgentIndex, AgentEntry,
    DocumentIndex, DocumentEntry,
    SkillIndex, SkillEntry,
    WorkflowIndex, WorkflowEntry,
    ToolIndex, MCPServerEntry, ToolEntry,
    JobIndex, JobEntry,

    # Config
    EcosystemConfig,
)
```

## PackageReader

Use `PackageReader` to load and validate packages:

```python
from modules.import_package.reader import PackageReader

reader = PackageReader("imports/packages/platform")

# Get package info
print(reader.manifest.display_name)
print(reader.manifest.ecosystems)

# Load ecosystem components
agents = reader.get_agent_index("admin")
docs = reader.get_document_index("admin")

# Load system components
skills = reader.get_skill_index()
workflows = reader.get_workflow_index()
tools = reader.get_tool_index()

# Get individual configs
agent_config = reader.get_agent_config("admin", "admin.yaml")
skill_config = reader.get_skill_config("coding/commit-changes.yaml")

# Statistics
stats = reader.get_stats()
print(f"Agents: {stats['agents']}")
print(f"Skills: {stats['skills']}")
```

## Migration Scripts

Convert legacy formats to package format:

```bash
# Migrate agents
python scripts/migrate_agents_to_packages.py

# Migrate skills, workflows, tools
python scripts/migrate_system_to_packages.py --component all --mode category

# Preview changes
python scripts/migrate_system_to_packages.py --component skills --dry-run
```

## Validation

Validate a package structure:

```python
from modules.import_package.reader import PackageReader

reader = PackageReader("imports/packages/my-package")
errors = reader.validate()

if errors:
    for error in errors:
        print(f"Error: {error}")
else:
    print("Package is valid!")
```

## Testing

Run the import package tests:

```bash
docker exec laborforge-dev-api-1 pytest tests/unit/import_package/ -v
```

Test coverage includes:
- Model validation (38 tests)
- PackageReader operations (39 tests)
- YAMLImporter format detection (12 tests)
