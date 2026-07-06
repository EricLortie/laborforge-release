# Entity Import & Install System

## Portable, Composable Platform Entities

**Version**: 2.1.0  
**Last Updated**: June 2026  
**Audience:** Contributors + Admin Agent  
**Status:** **Roadmap** — package system is shipped; marketplace and full cross-instance install flows are partial. For what works today, see [IMPORT_PACKAGE_SYSTEM.md](IMPORT_PACKAGE_SYSTEM.md).

> Live packaging: `imports/packages/{agents,jobs,mcp_servers,content,integrations}/` + `lf analyze` gate before seed.

---

## Vision

Every platform entity—agents, workflows, skills, documents—should be **portable** and **composable**. Export an ecosystem, share an agent, install a workflow from another instance. This is the foundation for marketplace distribution and agent-driven entity creation.

**Core Promise**: Package once, deploy anywhere.

---

## Entity Types

| Entity | Portable | Agent-Creatable | Notes |
|--------|----------|-----------------|-------|
| Ecosystem | Yes | Future | Full tenant container |
| Agent | Yes | Yes | Via admin MCP tools |
| Job | Yes | Yes | Capability template |
| Workflow | Yes | Yes | DAG orchestration |
| Skill | Yes | Yes | Prompt template |
| Document | Yes | Yes | RAG-indexed content |
| Social Room | Yes | Yes | Conversation space |
| MCP Server | Yes | Future | External capabilities |
| User | Partial | No | Identity + membership |

---

## Package Format

```
my-package/
├── manifest.json           # Package metadata (required)
├── system/                 # System-level configs
│   ├── skills/*.yaml
│   ├── workflows/*.yaml
│   └── tools/*.yaml
├── ecosystems/{slug}/      # Ecosystem definitions
│   ├── ecosystem.yaml
│   ├── agents/*.yaml
│   ├── documents/
│   └── jobs.yaml
└── README.md
```

**Manifest Schema** (key fields):

```json
{
  "format_version": "1.0",
  "package_type": "ecosystem|agent|skill|workflow|tool",
  "display_name": "Human Name",
  "version": "1.0.0",
  "requires": ["platform"],
  "capabilities": {
    "requires_llm": true,
    "requires_mcp": ["search", "content"]
  }
}
```

---

## Current Implementation

| Feature | Status | Location |
|---------|--------|----------|
| Package format | Complete | `modules/import_package/models.py` |
| Package reader | Complete | `modules/import_package/reader.py` |
| YAML seeding | Complete | `modules/yaml_seeder.py` |
| Ecosystem export | Complete | `modules/export/ecosystem_export.py` |
| Package templates | Complete | `imports/packages/_templates/` |
| Agent packages | Complete | `imports/packages/agents/` |
| Document indexing | Complete | `DocumentIndex` model |

### Available Templates

| Template | Purpose |
|----------|---------|
| `_templates/ecosystem/` | Standalone tenant |
| `_templates/agent/` | Single agent package |
| `_templates/skill/` | Prompt templates |
| `_templates/workflow/` | DAG orchestrations |
| `_templates/job/` | Job definitions |
| `_templates/content/` | Document collections |

---

## Entity Lifecycle

```
DEFINED → IMPORTED → ACTIVE → ARCHIVED
(YAML)    (Database)  (Running) (Cold storage)
```

| Operation | Description |
|-----------|-------------|
| Define | Create package specification |
| Import | Load into database |
| Activate | Enable for use |
| Update | Apply new version |
| Archive | Move to cold storage |
| Export | Serialize to package format |

---

## Agent-Driven Entity Creation

Agents with appropriate permissions can create other entities:

| Permission Level | Can Create |
|------------------|------------|
| Superuser | Ecosystems, system agents, provider config |
| Ecosystem Admin | Agents, workflows, skills, jobs, rooms |
| Delegated Agent | Sub-agents, workflows, skills, documents |
| Standard Agent | Documents, memories |

**Example MCP Tools** (future):

- `create_agent` - Create new agent in ecosystem
- `create_workflow` - Define new workflow DAG
- `create_skill` - Create reusable prompt template
- `clone_agent` - Copy agent with modifications

---

## Federation

Instances can discover and exchange entities via A2A protocol:

```
Instance A ←→ [A2A Protocol] ←→ Instance B
     ↓                              ↓
 Ecosystem                     Ecosystem
```

**Trust Levels**:

| Level | Allowed Actions |
|-------|-----------------|
| `unknown` | View metadata only |
| `discovered` | View, request details |
| `verified` | Install public entities |
| `trusted` | Full entity exchange |

**Adaptation**: When importing from another instance, the system maps providers, resolves tools, and ensures unique slugs.

---

## Roadmap

| Phase | Status | Target |
|-------|--------|--------|
| **1. Foundation** | Complete | - |
| **2. Entity APIs** | In Progress | Q1 2026 |
| **3. Agent Creation** | Planned | Q2 2026 |
| **4. Federation** | Planned | Q3 2026 |
| **5. Marketplace** | Future | Q4 2026 |

### Phase 2: Entity APIs (Current)

- REST API for entity CRUD
- Entity versioning support
- Dependency resolution
- Import/export endpoints

### Phase 3: Agent Entity Creation

- MCP tools for creating agents, workflows, skills
- Permission model enforcement
- Entity sandboxing for untrusted imports
- Audit logging

### Phase 4: Federation

- A2A entity discovery protocol
- Cross-instance entity transfer
- Trust-based access control
- Provider adaptation

---

## Key APIs

**Package Import**:

```python
from modules.import_package.reader import PackageReader

reader = PackageReader("imports/packages/my-package")
manifest = reader.manifest
ecosystems = reader.get_ecosystem_slugs()
```

**Ecosystem Export**:

```python
from modules.export.ecosystem_export import export_ecosystem, ExportProfile

result = export_ecosystem(
    db=session,
    ecosystem_id=1,
    profile=ExportProfile.FULL
)
```

---

## Key Files

| File | Purpose |
|------|---------|
| `modules/import_package/reader.py` | Package reading |
| `modules/import_package/models.py` | Package format models |
| `modules/yaml_seeder.py` | YAML to database |
| `modules/export/ecosystem_export.py` | Ecosystem export |
| `imports/packages/_templates/` | Package templates |

---

**Full package format documentation**: `imports/CLAUDE.md`
