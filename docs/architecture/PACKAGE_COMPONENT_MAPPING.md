# Package Component Mapping

This document maps current import locations to the target package structure.

## Legend

- ✅ Migrated
- 🔲 Planned
- ⏸️ Deferred (low priority or infrastructure config)

---

## 1. Platform Package (✅ Done)

**Current Location** → **Package Location**

```
imports/system/                  → packages/platform/system/
imports/ecosystems/admin/        → packages/platform/ecosystems/admin/
imports/ecosystems/laborforge/   → packages/platform/ecosystems/laborforge/
imports/ecosystems/the-lofts/    → packages/platform/ecosystems/the-lofts/
imports/mcp_servers/             → packages/platform/mcp_servers/
```

**Status**: ✅ Migrated (both exist, ready for cutover)

---

## 2. Integration Packages

External runtime integrations that connect LaborForge to other systems.

### 2.1 OpenClaw (✅ Done)

**Current Location** → **Package Location**

```
imports/openclaw/                           → packages/integrations/openclaw/
imports/system/external_agents.yaml         → packages/integrations/openclaw/provider.yaml
  (providers.openclaw section)                 packages/integrations/openclaw/agents/*.yaml
  (openclaw_agents section)
```

**Status**: ✅ Migrated

### 2.2 ElevenLabs (✅ Done)

Voice/conversational AI integration.

**Current Location**:
```
imports/system/external_agents.yaml (providers.elevenlabs section)
```

**Package Location**:
```
packages/integrations/elevenlabs/
├── manifest.json
├── provider.yaml           # ElevenLabs API config
└── voices/                  # Voice presets
    └── index.json
```

**Status**: ✅ Migrated (package created, enabled when API key configured)

### 2.3 Federation (✅ Done)

LaborForge-to-LaborForge A2A federation.

**Current Location**:
```
imports/system/external_agents.yaml (providers.federation section)
imports/system/federation_settings.yaml
```

**Package Location**:
```
packages/integrations/federation/
├── manifest.json
├── provider.yaml           # Federation A2A config
├── peers/                   # Known peer instances
│   └── index.json
└── policies/                # Trust/access policies
    └── default.yaml
```

**Status**: ✅ Migrated (full federation policy from federation_settings.yaml)

### 2.4 Cloud Providers (⏸️ Deferred)

Vertex AI, Bedrock, Azure AI - these are mainly credential configs.

**Recommendation**: Keep as provider configs in platform package, not separate packages.

---

## 3. Skill Packages (🔲 Planned)

Reusable skills that can be added to agents.

**Current Location**:
```
imports/system/skills.yaml                  # System-wide skills
imports/ecosystems/admin/skills.yaml        # Admin-specific skills
```

**Target Structure**:
```
packages/skills/
├── deep-research/
│   ├── manifest.json
│   ├── skill.yaml
│   └── examples/
├── document-authoring/
│   ├── manifest.json
│   └── skill.yaml
├── code-review/
│   ├── manifest.json
│   └── skill.yaml
└── _template/
```

**Migration Approach**:
1. Extract each skill from skills.yaml into its own package
2. Skills can declare required tools, capabilities
3. Agents reference skill packages instead of inline definitions

---

## 4. Tool Packages (🔲 Planned)

MCP server definitions and configurations.

**Current Location**:
```
imports/system/mcp_server_definitions.yaml  # Server definitions
imports/system/tool_profiles.yaml           # Tool configs
imports/system/capability_taxonomy.yaml     # Capability mappings
imports/mcp_servers/official/github.yaml    # Third-party configs
imports/mcp_servers/platform/admin.yaml     # Platform configs
```

**Target Structure**:
```
packages/tools/
├── admin-mcp/              # Platform admin tools
│   ├── manifest.json
│   ├── server.yaml
│   └── tools/
│       └── index.json
├── github-mcp/             # GitHub integration
│   ├── manifest.json
│   ├── server.yaml
│   └── setup/
│       └── oauth-guide.md
├── filesystem-mcp/         # File operations
│   ├── manifest.json
│   └── server.yaml
└── _template/
```

**Note**: This is a significant refactor. May want to defer or do incrementally.

---

## 5. Workflow Packages (🔲 Planned)

Reusable workflow definitions.

**Current Location**:
```
imports/system/workflows.yaml
imports/system/workflows/
├── document-summarization.yaml
├── hierarchical-document-summarization.yaml
└── conversation-analysis.yaml
```

**Target Structure**:
```
packages/workflows/
├── document-summarization/
│   ├── manifest.json
│   └── workflow.yaml
├── conversation-analysis/
│   ├── manifest.json
│   └── workflow.yaml
└── multi-pass-authoring/
    ├── manifest.json
    └── workflow.yaml
```

---

## 6. Agent Packages (✅ Done for Ecosystem Agents)

Agents can be packaged in two ways:

### 6.1 Ecosystem Agents (✅ Migrated)

Agents within ecosystem packages now use the index + individual file pattern:

**Current Structure** (migrated):
```
packages/platform/ecosystems/{slug}/agents/
├── index.json              # Agent manifest with metadata
├── admin.yaml              # Individual agent configs
├── summarizer.yaml
├── researcher.yaml
└── ...
```

**index.json example**:
```json
{
  "description": "Agents for admin ecosystem",
  "source_file": "agents.yaml",
  "agents": [
    {
      "slug": "admin",
      "config_file": "admin.yaml",
      "name": "Admin",
      "provider": "openrouter",
      "model": "google/gemini-3-flash-preview",
      "enabled": true,
      "is_platform_agent": true
    }
  ]
}
```

**Status**: ✅ All 3 ecosystems migrated (34 agents total)

### 6.2 Standalone Agent Packages (🔲 Planned)

For agents that can be installed into any ecosystem:

**Target Structure**:
```
packages/agents/
├── researcher/
│   ├── manifest.json
│   ├── agent.yaml
│   ├── documents/
│   │   ├── index.json
│   │   └── methodology/
│   └── skills/
│       └── requirements.json
└── _template/
```

**Installation**: When installed to an ecosystem:
1. Creates Agent record in target ecosystem
2. Copies agent-specific documents
3. Verifies required skills are available
4. Sets up agent-specific jobs

---

## 7. Content Packages (✅ Foundation Done)

Content packages map to vector collections for RAG search.

### 7.1 Ecosystem Content (✅ Collection Support Added)

Documents within ecosystem packages now include collection configuration:

**document/index.json example**:
```json
{
  "default_category": "documentation",
  "default_rag_enabled": true,
  "collection_name": "admin",
  "collection_description": "Admin ecosystem documentation - platform architecture and operations",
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

**Collection fields added**:
- `collection_name` - Vector collection name (defaults to ecosystem slug)
- `collection_description` - Description for display
- `embedding_model` - Optional override for embedding model
- `chunk_size` / `chunk_overlap` - Optional chunking configuration

**Status**: ✅ All 3 ecosystem document indexes updated with collection config

### 7.2 Standalone Content Packages (🔲 Planned)

For newsletter archives, knowledge bases, etc:

**Target Structure**:
```
packages/content/
├── sonder-archive/
│   ├── manifest.json          # ContentPackageManifest
│   ├── documents/
│   │   ├── index.json
│   │   └── articles/
│   └── agent/                 # Optional author persona
│       └── sonder.yaml
└── hipster-energy/
    ├── manifest.json
    └── documents/
```

**ContentPackageManifest** model added to `modules/import_package/models.py` supporting:
- Vector collection configuration
- Target ecosystem selection
- Optional author agent persona
- Content type classification (newsletter, documentation, knowledge_base, archive)

---

## 8. Provider Configs (⏸️ Keep as System Config)

These are infrastructure settings, not packageable components.

**Keep in platform/system/**:
- `provider_configs.yaml` - LLM provider settings
- `database_providers.yaml` - Database connections
- `file_storage_providers.yaml` - Storage backends
- `vector_providers.yaml` - Vector DB settings
- `email_providers.yaml` - Email service settings
- `secrets_providers.yaml` - Secrets management
- `sso_providers.yaml` - SSO/OAuth settings

**Rationale**: These configure infrastructure, not add features.

---

## Migration Priority

### Phase 1: Foundation (✅ Done)
- [x] Platform package
- [x] OpenClaw integration

### Phase 2: Integrations (✅ Done)
- [x] ElevenLabs integration package
- [x] Federation integration package

### Phase 3: Agents & Content (✅ Done)
- [x] Migrate ecosystem agents to index.json + individual files format
- [x] Update YAMLImporter to support agent package format
- [x] Add collection configuration to document indexes
- [x] Add ContentPackageManifest model for standalone content packages

### Phase 4: Skills
- [ ] Extract skills from skills.yaml to packages
- [ ] Update agent skill references

### Phase 5: Workflows
- [ ] Extract workflows to packages

### Phase 6: Tools (Significant)
- [ ] Refactor MCP server definitions to packages
- [ ] Update tool discovery to use packages

### Phase 7: Standalone Packages
- [ ] Standalone agent packages (for cross-ecosystem agents)
- [ ] Content packages for newsletter archives

---

## Questions Resolved

1. **Agents**: ✅ Ecosystem agents stay in ecosystem packages using index.json + individual files. Standalone agent packages are for cross-ecosystem or shareable agents.

2. **Content**: ✅ Ecosystem content uses collection config in documents/index.json. Standalone content packages (newsletters, archives) use ContentPackageManifest.

## Questions Remaining

1. **Skills**: Should skills be packages, or stay as config files referenced by agents?

2. **Tools**: Is the MCP refactor worth the effort, or should tools stay as system config?

3. **Dependencies**: How do we handle circular dependencies (e.g., agent needs skill, skill needs tool)?

---

## Recommended Next Steps

1. **Skills** - High value, agents already reference them
2. **Defer Tools/Workflows** - Lower priority, more complex
3. **Standalone content packages** - When newsletter archives need migration
