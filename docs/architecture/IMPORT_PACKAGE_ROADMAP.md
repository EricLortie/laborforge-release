# Import Package System Roadmap

## Vision

Transform the scattered YAML import system into a unified, composable package ecosystem where:
- Everything seeded is a package (or part of one)
- Packages can depend on other packages
- Components are reusable across ecosystems
- Same functionality after reset/seed as a fresh install

## Package Taxonomy

### 1. Platform Package (✅ Done)

**Purpose**: Core platform infrastructure that ships with the app.

**Contains**:
- Core ecosystems (admin, laborforge, the-lofts)
- System configurations (workflows, providers, MCP definitions)
- Platform-level documents

**Example**: `packages/platform/`
```
platform/
├── manifest.json
├── system/
│   ├── workflows.yaml
│   ├── provider_configs.yaml
│   └── mcp_server_definitions.yaml
└── ecosystems/
    ├── admin/
    ├── laborforge/
    └── the-lofts/
```

**Status**: ✅ Implemented

---

### 2. Integration Packages

**Purpose**: External system integrations (OpenClaw, ElevenLabs, federation peers).

**Contains**:
- External provider configuration
- Agent definitions that run elsewhere but are exposed to LaborForge
- Skills/context to install on external systems
- Connection settings

**Example**: `packages/integrations/openclaw/`
```
openclaw/
├── manifest.json
├── provider.yaml           # Provider config (from external_agents.yaml)
├── agents/
│   ├── index.json
│   └── molty.yaml          # Agent definitions
├── skills/                  # Skills to install on OpenClaw
│   └── laborforge/
│       └── SKILL.md
└── context/                 # Context files for agents
    └── LABORFORGE.md
```

**Manifest**:
```json
{
  "package_id": "openclaw",
  "package_type": "integration",
  "display_name": "OpenClaw Integration",
  "integration_type": "local_runtime",
  "requires": ["platform"],
  "provides": {
    "external_agents": ["molty", "researcher", "coder"],
    "skills": ["laborforge"]
  }
}
```

**Status**: 🔲 Planned

---

### 3. Agent Packages

**Purpose**: Reusable agents that can be installed into any ecosystem.

**Contains**:
- Agent definition (persona, instructions, settings)
- Agent-specific documents
- Required capabilities/tools
- Optional: agent-specific jobs

**Example**: `packages/agents/researcher/`
```
researcher/
├── manifest.json
├── agent.yaml              # Full agent definition
├── documents/
│   ├── index.json
│   └── research/
│       └── RESEARCH_METHODOLOGY.md
└── jobs/
    └── research-tasks.yaml
```

**Manifest**:
```json
{
  "package_id": "researcher-agent",
  "package_type": "agent",
  "display_name": "Research Agent",
  "requires": ["platform"],
  "required_tools": [
    "web_search",
    "rag_search_content",
    "save_agent_memory"
  ],
  "compatible_ecosystems": ["*"]  // or specific slugs
}
```

**Installation**: When installed to an ecosystem:
1. Agent is created in that ecosystem
2. Documents are copied to ecosystem's document store
3. Jobs are registered for the agent
4. Tools are verified available

**Status**: 🔲 Planned

---

### 4. Content Packages

**Purpose**: Document collections, knowledge bases, archives.

**Contains**:
- Documents with full metadata
- Category definitions
- Optional: associated agents (e.g., newsletter author persona)

**Example**: `packages/content/sonder-archive/`
```
sonder-archive/
├── manifest.json
├── documents/
│   ├── index.json          # Full metadata for each article
│   └── articles/
│       ├── 2024-01-15-first-article.md
│       └── ...
└── agents/                  # Optional author agent
    └── sonder-author.yaml
```

**Manifest**:
```json
{
  "package_id": "sonder-archive",
  "package_type": "content",
  "display_name": "Sonder & Uncertainly Archive",
  "content_type": "newsletter",
  "document_count": 52,
  "date_range": ["2024-01-15", "2025-01-01"],
  "requires": ["platform"],
  "target_ecosystem": "laborforge"  // or create new
}
```

**Status**: 🔲 Planned (will migrate from articles/sources/)

---

### 5. Skill Packages

**Purpose**: Reusable skills that can be added to agents.

**Contains**:
- Skill definition (prompt, tools, triggers)
- Skill-specific documents/examples

**Example**: `packages/skills/deep-research/`
```
deep-research/
├── manifest.json
├── skill.yaml              # Skill definition
└── examples/
    └── research-output-example.md
```

**Status**: 🔲 Planned (skills.yaml already exists, needs packaging)

---

### 6. Tool Packages

**Purpose**: MCP server definitions and tool configurations.

**Contains**:
- MCP server definition
- Tool configurations
- Required environment/credentials

**Example**: `packages/tools/github-mcp/`
```
github-mcp/
├── manifest.json
├── server.yaml             # MCP server definition
├── tools/
│   └── tool-configs.yaml
└── setup/
    └── oauth-guide.md
```

**Status**: 🔲 Planned (mcp_server_definitions.yaml exists)

---

## Dependency Resolution

Packages declare dependencies via `requires`:

```json
{
  "requires": ["platform"],           // Must have platform
  "requires": ["platform", "openclaw"], // Multiple deps
  "requires": []                       // No dependencies (platform itself)
}
```

**Resolution Order**:
1. Platform package (always first, no deps)
2. Integration packages (depend on platform)
3. Tool packages (may depend on integrations)
4. Agent packages (depend on platform, may need tools)
5. Content packages (depend on platform, may need agents)
6. Skill packages (may depend on agents)

---

## Package Registry

A `packages/registry.json` tracks installed packages:

```json
{
  "installed": [
    {
      "package_id": "platform",
      "version": "1.0.0",
      "installed_at": "2026-02-08T10:00:00Z"
    },
    {
      "package_id": "openclaw",
      "version": "1.0.0",
      "installed_at": "2026-02-08T10:01:00Z"
    }
  ]
}
```

---

## Implementation Phases

### Phase 1: Foundation (✅ Done)
- [x] Package models (manifest, indexes)
- [x] PackageReader class
- [x] Platform package migration
- [x] YAMLImporter integration
- [x] Package template

### Phase 2: Integration Packages
- [ ] Migrate OpenClaw to package format
- [ ] Update external_agents.yaml seeding to use package
- [ ] Integration package manifest schema
- [ ] Launcher integration for installing integrations

### Phase 3: Agent Packages
- [ ] Agent package manifest schema
- [ ] Agent installation into ecosystems
- [ ] Agent package template
- [ ] Extract sample agents into packages

### Phase 4: Content Packages
- [ ] Content package manifest schema
- [ ] Newsletter archive migration
- [ ] Content installation workflow
- [ ] RAG integration for content packages

### Phase 5: Skills & Tools
- [ ] Skill package extraction from skills.yaml
- [ ] Tool package extraction from MCP definitions
- [ ] Skill/tool installation workflow

### Phase 6: Package Management
- [ ] Package registry
- [ ] Dependency resolution
- [ ] Package updates/versioning
- [ ] Launcher package management menu

---

## Directory Structure (Target)

```
imports/
├── packages/
│   ├── registry.json           # Installed packages
│   │
│   ├── platform/               # Core platform (Phase 1 ✅)
│   │   ├── manifest.json
│   │   ├── system/
│   │   └── ecosystems/
│   │
│   ├── integrations/           # Phase 2
│   │   ├── openclaw/
│   │   ├── elevenlabs/
│   │   └── federation/
│   │
│   ├── agents/                 # Phase 3
│   │   ├── researcher/
│   │   ├── ethicist/
│   │   └── _template/
│   │
│   ├── content/                # Phase 4
│   │   ├── sonder-archive/
│   │   └── hipster-energy/
│   │
│   ├── skills/                 # Phase 5
│   │   ├── deep-research/
│   │   └── document-authoring/
│   │
│   ├── tools/                  # Phase 5
│   │   ├── github-mcp/
│   │   └── filesystem-mcp/
│   │
│   └── _template/              # Package template ✅
│
└── (legacy directories removed after full migration)
```

---

## Migration Strategy

### For Each Component Type:

1. **Define package schema** for that type
2. **Create migration script** that extracts from current location
3. **Update seeder** to read from package
4. **Test reset/seed cycle**
5. **Remove legacy files**

### OpenClaw Migration (Next):

Current:
```
imports/openclaw/              # OpenClaw-specific files
imports/system/external_agents.yaml  # Provider + agent definitions
```

Target:
```
imports/packages/integrations/openclaw/
├── manifest.json
├── provider.yaml              # Extracted from external_agents.yaml
├── agents/
│   ├── index.json
│   └── molty.yaml
├── skills/
│   └── laborforge/SKILL.md
└── context/
    └── LABORFORGE.md
```

---

## Success Criteria

1. **Composability**: Any package can be installed/removed independently
2. **Reproducibility**: Reset + seed produces identical state
3. **Portability**: Packages can be shared between instances
4. **Discoverability**: Clear what's installed and available
5. **Maintainability**: Changes to one component don't break others
