# LaborForge Import Package Templates

This directory contains templates for creating all types of LaborForge import packages.

## Package Types Overview

| Type | Directory | Purpose | Example |
|------|-----------|---------|---------|
| **ecosystem** | `ecosystem/` | Standalone ecosystems with agents, documents, jobs | Custom tenant ecosystems |
| **integration** | `integration/` | External service connections | Slack, Discord, Twilio |
| **skill** | `skill/` | Reusable prompt templates | Data analysis skills |
| **workflow** | `workflow/` | Multi-step orchestrations | Research pipelines |
| **tool** | `tool/` | MCP server definitions | GitHub, Jira tools |
| **content** | `content/` | Document collections for RAG | Newsletter archives |

## Quick Start

### 1. Choose a Template

```bash
# List available templates
ls imports/packages/_templates/
```

### 2. Copy the Template

```bash
# Example: Create a new integration package
cp -r imports/packages/_templates/integration imports/packages/integrations/my-integration
```

### 3. Rename Template Files

Each template contains `.template` files that need to be renamed:

```bash
cd imports/packages/integrations/my-integration
mv manifest.json.template manifest.json
# ... rename other .template files
```

### 4. Replace Placeholders

All templates use `{{PLACEHOLDER}}` syntax. Replace these with your values:

```bash
# Find all placeholders in your package
grep -r "{{" imports/packages/integrations/my-integration/
```

### 5. Validate and Test

```bash
# Validate JSON files
python -c "import json; json.load(open('manifest.json'))"

# Test seeding (after Docker is running)
docker exec laborforge-dev-api-1 python -c "
from modules.import_package.reader import PackageReader
reader = PackageReader('imports/packages/integrations/my-integration')
print(reader.manifest)
"
```

## Template Details

### Ecosystem Package (`ecosystem/`)

For creating new tenant ecosystems with:
- Ecosystem configuration
- Agents (individual YAML files + index)
- Documents (with metadata index)
- Jobs, users, skills

**Target location**: `imports/packages/` (standalone) or within `platform/ecosystems/`

**See also**: Platform ecosystems at `imports/packages/platform/ecosystems/`

---

### Integration Package (`integration/`)

For connecting external services:

| Integration Type | Description | Example |
|------------------|-------------|---------|
| `local_runtime` | Self-hosted containers | OpenClaw |
| `managed_service` | Third-party APIs | ElevenLabs |
| `a2a_native` | Agent-to-agent protocol | Federation |

**Target location**: `imports/packages/integrations/`

**See also**: Existing integrations at `imports/packages/integrations/`

---

### Skill Package (`skill/`)

For bundling reusable prompt templates:
- Parameterized inputs
- Consistent output formats
- Shareable across ecosystems

**Target location**: `imports/packages/skills/`

**See also**: Platform skills at `imports/packages/platform/system/skills/`

---

### Workflow Package (`workflow/`)

For multi-step orchestrations:
- DAG-based execution
- Multiple node types (agent, tool, function, conditional)
- Scheduling support
- Error handling

**Target location**: `imports/packages/workflows/`

**See also**: Platform workflows at `imports/packages/platform/system/workflows/`

---

### Tool Package (`tool/`)

For MCP server definitions:
- Multiple transport types (SSE, stdio, WebSocket)
- Tool schemas and documentation
- Authentication configuration
- Rate limiting

**Target location**: `imports/packages/tools/`

**See also**: Platform tools at `imports/packages/platform/system/tools/`

---

### Content Package (`content/`)

For document collections:

| Content Type | Description | Example |
|--------------|-------------|---------|
| `newsletter` | Periodic publications | Blog archives |
| `documentation` | Technical docs | User guides |
| `knowledge_base` | Curated knowledge | FAQs, wikis |
| `archive` | Historical records | Project archives |

**Target location**: `imports/packages/content/`

---

## Common Placeholders

These placeholders appear across multiple templates:

| Placeholder | Description | Format |
|-------------|-------------|--------|
| `{{PACKAGE_ID}}` | Unique identifier | `lowercase-with-dashes` |
| `{{PACKAGE_NAME}}` | Display name | `Title Case Name` |
| `{{PACKAGE_DESCRIPTION}}` | Description | Free text |
| `{{AUTHOR}}` | Package author | Name or organization |
| `{{LICENSE}}` | License | `MIT`, `Apache-2.0`, `CC-BY-4.0` |
| `{{CREATED_AT}}` | Creation date | `YYYY-MM-DD` |

## Package Manifest Schema

All packages require a `manifest.json` with these common fields:

```json
{
  "format_version": "1.0",
  "package_id": "unique-id",
  "package_type": "ecosystem|integration|skill|workflow|tool|content",
  "display_name": "Human Readable Name",
  "description": "What this package provides",
  "author": "Author Name",
  "version": "1.0.0",
  "created_at": "2026-02-09",
  "requires": ["platform"],
  "components": {},
  "tags": []
}
```

## Validation

Validate your package against the Pydantic models:

```python
from modules.import_package.models import (
    PackageManifest,
    SkillPackageManifest,
    WorkflowPackageManifest,
    ToolPackageManifest,
    ContentPackageManifest,
)

# Validate a manifest
import json
with open("manifest.json") as f:
    data = json.load(f)

manifest = PackageManifest(**data)  # Raises ValidationError if invalid
```

## File Naming Conventions

| File Type | Convention | Example |
|-----------|------------|---------|
| Manifest | `manifest.json` | Required at package root |
| Index | `index.json` | In subdirectories (agents/, documents/, etc.) |
| YAML configs | `slug.yaml` | `admin.yaml`, `my-workflow.yaml` |
| Templates | `*.template` | `manifest.json.template` |

## Dependencies

Packages can declare dependencies on other packages:

```json
{
  "requires": ["platform"]
}
```

This ensures the platform package is installed first, providing:
- Core ecosystems (admin, laborforge, the-lofts)
- System tools, skills, and workflows
- Provider configurations

## Contributing New Templates

When adding new templates:

1. Create a new subdirectory in `_templates/`
2. Include:
   - `manifest.json.template` - Package manifest
   - `index.json.template` - Index files (if applicable)
   - `example-*.yaml.template` - Example configurations
   - `README.md` - Detailed documentation
3. Use consistent placeholder naming
4. Document all placeholders in the README
5. Reference existing implementations as examples
