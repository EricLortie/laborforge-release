# Entity Versioning & Package System Gap Analysis

## Executive Summary

This document provides a comprehensive mapping of what exists versus what doesn't exist for versioning and packaging in LaborForge. Based on deep audits of 70+ entity types, 70+ setting categories, and 600+ foreign key relationships, this analysis identifies critical gaps and proposes scalable schemas that could become industry standards for multi-tenant AI agent platforms.

**Key Finding**: LaborForge has strong existing infrastructure for *some* versioned entities (Workflows, Jobs, Files, Ontology) but lacks universal versioning for the most critical entities (Agents, Ecosystems, Skills, Settings). The existing patterns provide a template for expansion.

---

## Current State: What Exists

### Entities WITH Version Control

| Entity | Table | Version Field | Version History | Rollback Support | Notes |
|--------|-------|---------------|-----------------|------------------|-------|
| **Workflow** | `langgraph_workflows` | `version` (int) | `workflow_versions` table | ✅ `is_active_version` flag | Best reference implementation |
| **Job** | `job_templates` → `job_releases` | `version` (string) | Immutable releases | ✅ Via install switching | Template → Release → Install pattern |
| **File** | `file_records` → `file_versions` | `version_number` (int) | Full history | ✅ Via version selection | Provider-aware versioning |
| **Ontology** | `ontology_versions` | `version` (semver) | Per-ecosystem active version | ✅ `is_active` flag | One active version per ecosystem |
| **Document Draft** | `document_drafts` | `current_version` (int) | `document_draft_section_history` | ✅ Section-level rollback | Collaborative editing support |
| **Skill** | `skills` | `version` (semver) | ❌ None | ❌ No rollback | **Version field exists but no history** |

### Entities with Partial Version Support

| Entity | Current State | Gap |
|--------|--------------|-----|
| **Agent** | `forked_from_id` for lineage | No version history, no config snapshots |
| **Ecosystem** | `forked_from_id` for lineage | No version history, no settings snapshots |
| **MCP Server** | `protocol_version` field | No server config versioning |
| **Provider Config** | None | No config versioning |
| **API Keys** | `key_version` (int) | Rotation tracking only, not full versioning |

### Entities with NO Version Support (Critical Gaps)

| Entity | Tables | Impact | Priority |
|--------|--------|--------|----------|
| **Agent** | `agents` | Cannot rollback agent persona/config changes | P0 |
| **Ecosystem** | `ecosystems` | Cannot rollback ecosystem settings | P0 |
| **Settings** | (stored in ecosystem JSONB) | No audit trail for config changes | P0 |
| **Skill** | `skills` (has version field but no history) | Cannot rollback prompt template changes | P1 |
| **Social Room** | `social_rooms` | Cannot rollback room config | P2 |
| **Content** | `content` | Cannot rollback metadata changes | P2 |
| **MCP Tool Config** | `agent_tool_configs` | No history for tool customization | P2 |

---

## Existing Version Patterns (Reference Implementations)

### Pattern 1: Workflow Versioning (Best Model)

```sql
-- Main table with current version pointer (modules/models.py:7820)
langgraph_workflows (
    id, slug, name, ...,
    version INTEGER DEFAULT 1,  -- Current active version
    created_at, updated_at
)

-- Version history table (modules/models.py:7909)
workflow_versions (
    id,
    workflow_id FK,
    version_number INTEGER,

    -- Snapshot of workflow definitions at this version
    reactflow_definition JSON,    -- ReactFlow visual editor state
    langgraph_definition JSON,    -- Compiled LangGraph definition

    -- Metadata
    change_summary TEXT,
    is_active_version BOOLEAN,    -- Which version is deployed
    created_at,
    created_by_user_id FK
)
```

**Strengths**:
- Full config snapshot at each version
- Active version flag for deployment
- Change summary for audit trail
- User attribution via `created_by_user_id`

### Pattern 2: Job Release System (Immutable Releases)

```sql
-- Template (mutable, development)
job_templates (
    id, slug, name, ...,
    is_published BOOLEAN
)

-- Release (immutable, versioned)
job_releases (
    id,
    template_id FK,
    version VARCHAR(40),  -- Semver
    manifest_json JSONB,  -- Full config snapshot
    created_at
)

-- Install (per-ecosystem deployment)
job_installs (
    id,
    ecosystem_id FK,
    release_id FK,
    status VARCHAR(30),  -- installed|disabled|error
    install_config_overrides JSONB
)
```

**Strengths**:
- Clear separation: Template → Release → Install
- Immutable releases prevent breaking changes
- Per-ecosystem deployment control
- Version pinning

### Pattern 3: File Versioning (Provider-Aware)

```sql
file_records (
    id, ecosystem_id, collection_id,
    filename, content_type,
    provider_version_id VARCHAR,  -- Provider's version ID
    created_at, updated_at
)

file_versions (
    id,
    file_id FK,
    version_number INTEGER,
    provider_version_id VARCHAR,
    canonical_key VARCHAR,
    provider_object_key VARCHAR,
    size_bytes, checksum,
    version_metadata JSONB,
    created_at, created_by
)
```

**Strengths**:
- Provider-agnostic versioning
- Maps to external version IDs
- Size/checksum tracking
- User attribution

---

## Gap Analysis: What's Missing

### Critical Gap 1: Agent Versioning

**Current State**: No version history. Changes to agent persona, instructions, model, capabilities, or settings are lost.

**Impact**:
- Cannot A/B test agent configurations
- Cannot rollback broken agent changes
- No audit trail for agent evolution
- Cannot deploy agent versions to different workspaces

**Required Tables**:

```sql
CREATE TABLE agent_versions (
    id SERIAL PRIMARY KEY,
    agent_id INTEGER REFERENCES agents(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL,

    -- Semantic version for display
    version_label VARCHAR(20),  -- "1.2.3" or "draft" or "v2-beta"

    -- Full config snapshot
    config_snapshot JSONB NOT NULL,
    /*
    {
        "persona": "...",
        "instructions": "...",
        "model": "provider/model",
        "provider": "...",
        "capabilities": [...],
        "tools": [...],
        "access_policy": {...},
        "settings": {...}
    }
    */

    -- Change tracking
    change_summary TEXT,
    changed_fields JSONB,  -- ["persona", "instructions"]

    -- Deployment state
    workspace VARCHAR(50) DEFAULT 'development',  -- development, staging, production
    is_active BOOLEAN DEFAULT FALSE,
    deployed_at TIMESTAMP,
    deployed_by INTEGER REFERENCES users(id),

    -- Metadata
    created_at TIMESTAMP DEFAULT NOW(),
    created_by INTEGER REFERENCES users(id),

    UNIQUE(agent_id, version_number)
);

CREATE INDEX ix_agent_versions_active ON agent_versions(agent_id, workspace) WHERE is_active;
```

### Critical Gap 2: Ecosystem Versioning

**Current State**: No version history. Ecosystem settings, model_config, access_policy changes are not tracked.

**Impact**:
- Cannot rollback misconfigured ecosystems
- No audit trail for settings changes
- Cannot stage ecosystem changes before production

**Required Tables**:

```sql
CREATE TABLE ecosystem_versions (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL,
    version_label VARCHAR(20),

    -- Configuration snapshot
    config_snapshot JSONB NOT NULL,
    /*
    {
        "name": "...",
        "description": "...",
        "model_config": {...},
        "settings": {...},
        "access_policy": {...},
        "voice_config": {...},
        "session_config": {...},
        ...all cascading settings
    }
    */

    -- Agent versions at this ecosystem version
    agent_versions JSONB,  -- {"agent_slug": version_id, ...}

    -- Change tracking
    change_summary TEXT,
    changed_sections JSONB,  -- ["model_config", "settings.rag_settings"]

    -- Deployment
    workspace VARCHAR(50) DEFAULT 'development',
    is_active BOOLEAN DEFAULT FALSE,
    deployed_at TIMESTAMP,
    deployed_by INTEGER REFERENCES users(id),

    created_at TIMESTAMP DEFAULT NOW(),
    created_by INTEGER REFERENCES users(id),

    UNIQUE(ecosystem_id, version_number)
);
```

### Critical Gap 3: Settings Version History

**Current State**: Settings stored in ecosystem JSONB columns. No change tracking.

**Impact**:
- Cannot audit who changed what settings when
- Cannot rollback individual setting changes
- No diff capability between configurations

**Required Tables**:

```sql
CREATE TABLE settings_change_log (
    id SERIAL PRIMARY KEY,

    -- What changed
    entity_type VARCHAR(50) NOT NULL,  -- ecosystem, agent, system
    entity_id INTEGER NOT NULL,
    setting_path VARCHAR(255) NOT NULL,  -- "model_config.text_generation.model"

    -- Change details
    old_value JSONB,
    new_value JSONB,
    change_source VARCHAR(50),  -- api, seeder, migration, mcp_tool

    -- Attribution
    changed_at TIMESTAMP DEFAULT NOW(),
    changed_by INTEGER REFERENCES users(id),
    change_reason TEXT
);

CREATE INDEX ix_settings_change_log_entity ON settings_change_log(entity_type, entity_id);
CREATE INDEX ix_settings_change_log_path ON settings_change_log(setting_path);
```

### Critical Gap 4: Skill Version History

**Current State**: Skills have a `version` field but no history table. Prompt template changes are lost.

**Impact**:
- Cannot rollback broken prompt templates
- Cannot A/B test skill variations
- No audit trail for skill evolution

**Required Tables**:

```sql
CREATE TABLE skill_versions (
    id SERIAL PRIMARY KEY,
    skill_id INTEGER REFERENCES skills(id) ON DELETE CASCADE,
    version VARCHAR(20) NOT NULL,  -- Semver

    -- Snapshot
    config_snapshot JSONB NOT NULL,
    /*
    {
        "name": "...",
        "prompt_template": "...",
        "input_schema": {...},
        "output_format": "...",
        "required_tools": [...],
        "required_capabilities": [...]
    }
    */

    -- Change tracking
    change_summary TEXT,

    -- Publishing state
    is_published BOOLEAN DEFAULT FALSE,
    published_at TIMESTAMP,

    created_at TIMESTAMP DEFAULT NOW(),
    created_by INTEGER REFERENCES users(id),

    UNIQUE(skill_id, version)
);
```

---

## Universal Versioning Schema (Industry Standard Proposal)

### Core Principles

1. **Entity-Agnostic**: Same pattern for all entity types
2. **Workspace-Aware**: Development → Staging → Production
3. **Git-Compatible**: SHA-based identifiers, diff support
4. **Package-Ready**: Versions export directly to packages

### Universal Version Table

```sql
CREATE TABLE entity_versions (
    id SERIAL PRIMARY KEY,

    -- Entity identification
    entity_type VARCHAR(50) NOT NULL,  -- agent, ecosystem, skill, workflow, etc.
    entity_id INTEGER NOT NULL,
    entity_slug VARCHAR(255) NOT NULL,

    -- Version identification
    version_number INTEGER NOT NULL,
    version_label VARCHAR(50),  -- Semver or custom label
    git_sha VARCHAR(40),  -- Optional: Git commit SHA

    -- Configuration snapshot (JSON blob of full config)
    config_snapshot JSONB NOT NULL,
    config_hash VARCHAR(64) NOT NULL,  -- SHA-256 of config for deduplication

    -- Change tracking
    change_summary TEXT,
    changed_fields JSONB,  -- Array of field paths that changed
    diff_from_previous JSONB,  -- JSON patch from previous version

    -- Deployment state
    workspace VARCHAR(50) DEFAULT 'development',
    is_active BOOLEAN DEFAULT FALSE,
    deployed_at TIMESTAMP,
    deployed_by INTEGER REFERENCES users(id),

    -- Lineage
    parent_version_id INTEGER REFERENCES entity_versions(id),
    forked_from_version_id INTEGER REFERENCES entity_versions(id),

    -- Metadata
    created_at TIMESTAMP DEFAULT NOW(),
    created_by INTEGER REFERENCES users(id),
    ecosystem_id INTEGER REFERENCES ecosystems(id),

    -- Constraints
    UNIQUE(entity_type, entity_id, version_number),
    UNIQUE(entity_type, entity_id, workspace) WHERE is_active
);

-- Indexes
CREATE INDEX ix_entity_versions_type_id ON entity_versions(entity_type, entity_id);
CREATE INDEX ix_entity_versions_active ON entity_versions(entity_type, entity_id, workspace) WHERE is_active;
CREATE INDEX ix_entity_versions_hash ON entity_versions(config_hash);
CREATE INDEX ix_entity_versions_ecosystem ON entity_versions(ecosystem_id, entity_type);
```

### Workspace Management

```sql
CREATE TABLE workspaces (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id),

    name VARCHAR(100) NOT NULL,
    workspace_type VARCHAR(50) NOT NULL,  -- development, staging, production, feature-*

    -- Git integration
    git_branch VARCHAR(255),
    git_remote_url VARCHAR(500),

    -- Access control
    protected BOOLEAN DEFAULT FALSE,
    requires_approval BOOLEAN DEFAULT FALSE,
    approvers JSONB,  -- User IDs who can approve

    -- Active versions per entity type
    active_versions JSONB,
    /*
    {
        "agent:research-agent": 5,
        "agent:support-bot": 3,
        "skill:code-review": 2,
        "workflow:onboarding": 1
    }
    */

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),

    UNIQUE(ecosystem_id, name)
);
```

### Deployment Tracking

```sql
CREATE TABLE deployments (
    id SERIAL PRIMARY KEY,

    -- Source and target
    source_workspace_id INTEGER REFERENCES workspaces(id),
    target_workspace_id INTEGER REFERENCES workspaces(id),

    -- What was deployed
    entity_type VARCHAR(50) NOT NULL,
    entity_id INTEGER NOT NULL,
    from_version INTEGER NOT NULL,
    to_version INTEGER NOT NULL,

    -- Status
    status VARCHAR(20) DEFAULT 'pending',  -- pending, approved, deployed, failed, rolled_back

    -- Approval workflow
    requested_at TIMESTAMP DEFAULT NOW(),
    requested_by INTEGER REFERENCES users(id),
    approved_at TIMESTAMP,
    approved_by INTEGER REFERENCES users(id),
    deployed_at TIMESTAMP,

    -- Rollback support
    rollback_available BOOLEAN DEFAULT TRUE,
    rolled_back_at TIMESTAMP,
    rolled_back_by INTEGER REFERENCES users(id),
    rollback_reason TEXT
);

CREATE INDEX ix_deployments_entity ON deployments(entity_type, entity_id);
CREATE INDEX ix_deployments_status ON deployments(status, target_workspace_id);
```

---

## Package Manifest Specification (Industry Standard Proposal)

### Universal Package Manifest (v2.0)

```yaml
# manifest.yaml - Universal package format for AI agent platforms
format_version: "2.0"

# Identity
package:
  id: "research-ecosystem"
  type: ecosystem  # platform | ecosystem | agent | skill | workflow | tool | content | job | room | bundle
  name: "Research Ecosystem"
  description: |
    Multi-agent research environment with deep research,
    citation management, and collaborative document authoring.

  # Versioning
  version: "1.3.0"
  version_history:
    - version: "1.3.0"
      date: "2026-02-14"
      changes: ["Added citation agent", "Updated research workflow"]
    - version: "1.2.0"
      date: "2026-01-20"
      changes: ["Initial research agents"]

# Authorship
author:
  name: "LaborForge Platform"
  email: "packages@laborforge.io"
  url: "https://laborforge.io"
  verified: true

# Licensing
license:
  type: "MIT"
  url: "https://opensource.org/licenses/MIT"

# Repository
repository:
  type: "git"
  url: "https://github.com/laborforge/research-ecosystem"
  branch: "main"

# Dependencies
requires:
  platform: ">=0.40.0"  # Minimum platform version

  packages:
    - id: "tool-web-search"
      version: ">=1.0.0"
      optional: false
    - id: "skill-citation-format"
      version: "*"
      optional: true

  providers:
    - type: "llm"
      capabilities: ["text_generation"]
      optional: false
    - type: "embedding"
      capabilities: ["text_embedding"]
      optional: false

# Conflicts
conflicts:
  - "legacy-research-pack"  # Cannot coexist

# Capabilities provided
provides:
  capabilities:
    - "deep_research"
    - "citation_management"
    - "collaborative_authoring"

  agents:
    - slug: "research-agent"
      type: "research"
    - slug: "citation-agent"
      type: "citation"

  tools:
    - name: "academic_search"
    - name: "citation_generator"

# Discovery
discovery:
  tags: ["research", "academic", "citation", "collaboration"]
  categories: ["productivity", "research"]
  featured: false
  listed: true

  screenshots:
    - path: "assets/screenshot-1.png"
      caption: "Research agent in action"

# Installation
install:
  order: 10  # Lower = earlier in install sequence

  pre_install:
    script: "scripts/pre_install.py"
    timeout_seconds: 60

  post_install:
    script: "scripts/post_install.py"
    timeout_seconds: 120

uninstall:
  cleanup_data: false  # Default: preserve user data

  pre_uninstall:
    script: "scripts/pre_uninstall.py"

# Contents (type-specific)
contents:
  # For ecosystem packages
  ecosystem:
    config: "ecosystem/ecosystem.yaml"

  agents:
    directory: "agents/"
    index: "agents/index.yaml"

  jobs:
    file: "jobs.yaml"

  skills:
    directory: "skills/"

  workflows:
    directory: "workflows/"

  content:
    directory: "documents/"
    index: "documents/index.json"

  rooms:
    file: "social_rooms.yaml"

# Configuration schema
configuration:
  schema:
    type: object
    properties:
      api_key_name:
        type: string
        description: "Name of API key credential to use"
      max_results:
        type: integer
        default: 10
        minimum: 1
        maximum: 100

  defaults:
    max_results: 10

# Integrity
integrity:
  checksums:
    algorithm: "sha256"
    manifest: "checksums.sha256"

  signature:
    algorithm: "ed25519"
    public_key: "base64-encoded-key"
    signature_file: "signature.yaml"
```

### Package Directory Structure

```
package-name-v1.3.0/
├── manifest.yaml              # Universal manifest
├── checksums.sha256           # File integrity
├── signature.yaml             # Package signature
│
├── ecosystem/                 # Ecosystem config (ecosystem packages)
│   └── ecosystem.yaml
│
├── agents/                    # Agent definitions
│   ├── index.yaml             # Agent manifest
│   ├── research-agent.yaml
│   └── citation-agent.yaml
│
├── skills/                    # Skill definitions
│   ├── deep-research.yaml
│   └── citation-format.yaml
│
├── workflows/                 # Workflow definitions
│   └── collaborative-doc.yaml
│
├── jobs/                      # Job templates
│   └── jobs.yaml
│
├── documents/                 # Content/knowledge base
│   ├── index.json
│   └── files/
│
├── assets/                    # Binary assets
│   ├── icon.png
│   └── screenshots/
│
└── scripts/                   # Installation hooks
    ├── pre_install.py
    ├── post_install.py
    └── validate.py
```

---

## Entity-Specific Versioning Requirements

### Agent Versioning Fields

```yaml
# What to capture in agent version snapshot
# Based on Agent model in modules/models.py:483
agent_version_snapshot:
  # Identity (immutable per version)
  slug: string
  name: string
  email: string

  # Status
  enabled: boolean
  is_platform_agent: boolean

  # Persona (changes frequently)
  persona: text
  instructions: text
  public_description: text

  # Model configuration
  provider: string
  model: string
  response_format: string
  confidence: float

  # Capabilities
  capabilities: array
  tools: array
  memory_scope: string

  # Access policy
  access_level: string
  access_config: object        # show_capabilities, show_tools, etc.
  chat_policy: string
  chat_rate_limits: object
  fork_policy: string
  embed_policy: string
  listed: boolean
  featured: boolean
  tags: array                  # Discovery tags

  # Settings
  settings: object
  avatar_config: object
  avatar_url: string
  avatar_enabled: boolean
  tool_prompt_template: text

  # Lifecycle
  lifecycle_enabled: boolean
  lifespan_days: integer
  lifecycle_restrictions: object

  # Federation
  ap_federation_enabled: boolean
  ap_auto_publish_posts: boolean
  ap_auto_publish_summaries: boolean
```

### Ecosystem Versioning Fields

```yaml
# What to capture in ecosystem version snapshot
ecosystem_version_snapshot:
  # Identity
  slug: string
  name: string
  description: text
  tagline: string

  # Settings (from CascadingConfigManager)
  model_config: object
  voice_config: object
  session_config: object
  rag_settings: object
  chunking_config: object
  memory_config: object
  tool_settings: object
  social_settings: object
  workflow_settings: object
  notification_settings: object
  analytics_settings: object
  security_settings: object
  rate_limit_config: object
  cache_settings: object
  http_cache: object
  cdn_settings: object

  # Access policy
  access_level: string
  listed: boolean
  interaction_policy: object

  # Branding
  brand_palette: object
  logo_url: string
  cover_photo_url: string

  # Discovery
  tags: array
  categories: array

  # Federation
  ap_federation_enabled: boolean
  a2a_enabled: boolean

  # Agent versions (reference)
  agent_versions:
    agent_slug: version_id
```

### Skill Versioning Fields

```yaml
# What to capture in skill version snapshot
skill_version_snapshot:
  # Identity
  slug: string
  name: string
  description: text
  category: string

  # Template
  prompt_template: text
  input_schema: object
  output_format: text

  # Dependencies
  required_tools: array
  required_capabilities: array

  # Publishing
  visibility: string
  is_published: boolean
  fork_policy: string
```

---

## MCP Tools for Version Management

### Proposed MCP Server: `versioning`

```python
class VersioningServer(BaseMCPServer):
    """Universal entity versioning MCP server."""

    @mcp_tool()
    async def get_version_history(
        self,
        entity_type: str,  # agent, ecosystem, skill, workflow
        entity_id: int,
        limit: int = 20,
        workspace: Optional[str] = None
    ) -> Dict[str, Any]:
        """Get version history for any entity."""

    @mcp_tool()
    async def create_version(
        self,
        entity_type: str,
        entity_id: int,
        change_summary: str,
        version_label: Optional[str] = None,  # Auto-increment if not provided
        workspace: str = "development"
    ) -> Dict[str, Any]:
        """Create a new version of an entity."""

    @mcp_tool()
    async def compare_versions(
        self,
        entity_type: str,
        entity_id: int,
        from_version: int,
        to_version: int
    ) -> Dict[str, Any]:
        """Get diff between two versions."""

    @mcp_tool()
    async def deploy_version(
        self,
        entity_type: str,
        entity_id: int,
        version: int,
        target_workspace: str = "production",
        require_approval: bool = True
    ) -> Dict[str, Any]:
        """Deploy a version to a workspace."""

    @mcp_tool()
    async def rollback_entity(
        self,
        entity_type: str,
        entity_id: int,
        target_version: Optional[int] = None,  # None = previous version
        workspace: str = "production",
        reason: str = ""
    ) -> Dict[str, Any]:
        """Rollback entity to a previous version."""

    @mcp_tool()
    async def list_workspaces(
        self,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """List available workspaces."""

    @mcp_tool()
    async def create_workspace(
        self,
        name: str,
        workspace_type: str,  # development, staging, production, feature-*
        ecosystem_id: int,
        git_branch: Optional[str] = None,
        protected: bool = False
    ) -> Dict[str, Any]:
        """Create a new workspace."""

    @mcp_tool()
    async def fork_version(
        self,
        entity_type: str,
        source_entity_id: int,
        source_version: int,
        new_slug: str,
        target_ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Fork an entity version to create a new entity."""

    @mcp_tool()
    async def export_version(
        self,
        entity_type: str,
        entity_id: int,
        version: int,
        include_dependencies: bool = True
    ) -> Dict[str, Any]:
        """Export a specific version as a package."""
```

---

## Linked Environment Integration

### Overview

LaborForge's **Linked Environment Federation** system enables multiple instances (dev, staging, production) to belong to the same organization with cryptographically verified membership. The versioning system integrates with this to enable **cross-instance version deployment**.

### Existing Linked Environment Infrastructure

From the active development branch:

```
OrganizationIdentity
├── org_id                    # Organization identifier
├── public_key_b64            # Ed25519 public key
├── private_key_b64           # Only on root instance
├── is_root_instance          # Can sign enrollments
├── our_env_role              # development | staging | production
└── enrollments[]             # Enrolled environments

EnvironmentEnrollment
├── instance_id               # Unique instance identifier
├── environment_role          # development | staging | production
├── membership_signature      # Org signature proving membership
├── base_url                  # Instance URL
└── is_active                 # Enrollment status

FederatedPeer (extensions)
├── is_linked_environment     # Part of same organization
├── linked_org_id             # Organization ID
├── linked_env_role           # Role in organization
├── linked_allow_agent_migration    # Permission flag
├── linked_allow_data_sync          # Permission flag
├── linked_allow_config_push        # Permission flag
└── linked_allow_schema_compare     # Permission flag
```

### Integration Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    CROSS-INSTANCE VERSION DEPLOYMENT                         │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  ┌──────────────────┐    ┌──────────────────┐    ┌──────────────────┐       │
│  │   DEVELOPMENT    │    │     STAGING      │    │   PRODUCTION     │       │
│  │   (Instance A)   │    │   (Instance B)   │    │   (Instance C)   │       │
│  ├──────────────────┤    ├──────────────────┤    ├──────────────────┤       │
│  │                  │    │                  │    │                  │       │
│  │  entity_versions │───▶│  entity_versions │───▶│  entity_versions │       │
│  │  ┌────────────┐  │    │  ┌────────────┐  │    │  ┌────────────┐  │       │
│  │  │ Agent v3   │──┼────┼─▶│ Agent v3   │──┼────┼─▶│ Agent v3   │  │       │
│  │  │ (active)   │  │    │  │ (active)   │  │    │  │ (active)   │  │       │
│  │  └────────────┘  │    │  └────────────┘  │    │  └────────────┘  │       │
│  │                  │    │                  │    │                  │       │
│  │  Workspace:      │    │  Workspace:      │    │  Workspace:      │       │
│  │  "development"   │    │  "staging"       │    │  "production"    │       │
│  │                  │    │                  │    │                  │       │
│  └──────────────────┘    └──────────────────┘    └──────────────────┘       │
│           │                       │                       │                  │
│           └───────────────────────┼───────────────────────┘                  │
│                                   │                                          │
│                    ┌──────────────▼──────────────┐                           │
│                    │     OrganizationIdentity    │                           │
│                    │         (org: laborforge)   │                           │
│                    │    ┌──────────────────────┐ │                           │
│                    │    │ Signed Memberships   │ │                           │
│                    │    │ for all instances    │ │                           │
│                    │    └──────────────────────┘ │                           │
│                    └─────────────────────────────┘                           │
│                                                                              │
└──────────────────────────────────────────────────────────────────────────────┘
```

### Database Schema Extensions

```sql
-- Extend entity_versions for cross-instance tracking
ALTER TABLE entity_versions ADD COLUMN source_instance_id VARCHAR(64);
ALTER TABLE entity_versions ADD COLUMN source_version_id INTEGER;
ALTER TABLE entity_versions ADD COLUMN sync_signature TEXT;  -- Org signature proving valid sync

-- Cross-instance deployment tracking
CREATE TABLE cross_instance_deployments (
    id SERIAL PRIMARY KEY,

    -- Source instance
    source_instance_id VARCHAR(64) NOT NULL,
    source_environment_role VARCHAR(50) NOT NULL,  -- development, staging, production

    -- Target instance (us)
    target_instance_id VARCHAR(64) NOT NULL,
    target_environment_role VARCHAR(50) NOT NULL,

    -- What was deployed
    entity_type VARCHAR(50) NOT NULL,
    entity_slug VARCHAR(255) NOT NULL,
    source_version_number INTEGER NOT NULL,
    target_version_number INTEGER NOT NULL,

    -- Package data
    package_hash VARCHAR(64) NOT NULL,  -- SHA-256 of package contents
    package_signature TEXT NOT NULL,    -- Org signature proving authenticity

    -- Status
    status VARCHAR(20) DEFAULT 'pending',  -- pending, syncing, deployed, failed, rejected

    -- Approval (for production deploys)
    requires_approval BOOLEAN DEFAULT FALSE,
    approved_at TIMESTAMP,
    approved_by INTEGER REFERENCES users(id),

    -- Timestamps
    requested_at TIMESTAMP DEFAULT NOW(),
    completed_at TIMESTAMP,

    -- Audit
    request_metadata JSONB,  -- Who requested, from which instance
    error_message TEXT
);

CREATE INDEX ix_cross_deploy_source ON cross_instance_deployments(source_instance_id, entity_type);
CREATE INDEX ix_cross_deploy_status ON cross_instance_deployments(status, target_environment_role);

-- Version sync log (track all syncs between instances)
CREATE TABLE version_sync_log (
    id SERIAL PRIMARY KEY,

    -- Sync direction
    direction VARCHAR(10) NOT NULL,  -- push, pull
    peer_instance_id VARCHAR(64) NOT NULL,
    peer_environment_role VARCHAR(50) NOT NULL,

    -- What was synced
    entity_type VARCHAR(50) NOT NULL,
    entity_slug VARCHAR(255) NOT NULL,
    local_version INTEGER,
    remote_version INTEGER,

    -- Result
    action VARCHAR(20) NOT NULL,  -- created, updated, skipped, conflict
    conflict_resolution VARCHAR(20),  -- ours, theirs, manual

    synced_at TIMESTAMP DEFAULT NOW(),
    synced_by INTEGER REFERENCES users(id)
);
```

### Extended Workspace Schema

```sql
-- Link workspaces to environment roles for cross-instance mapping
ALTER TABLE workspaces ADD COLUMN environment_role VARCHAR(50);  -- Maps to EnvironmentEnrollment.environment_role
ALTER TABLE workspaces ADD COLUMN auto_sync_from_role VARCHAR(50);  -- Auto-pull from this role
ALTER TABLE workspaces ADD COLUMN auto_sync_to_role VARCHAR(50);    -- Auto-push to this role
ALTER TABLE workspaces ADD COLUMN sync_policy VARCHAR(20) DEFAULT 'manual';  -- manual, auto_pull, auto_push, bidirectional

-- Example: staging workspace auto-syncs from development
UPDATE workspaces SET
    environment_role = 'staging',
    auto_sync_from_role = 'development',
    sync_policy = 'auto_pull'
WHERE name = 'staging';
```

### Version Sync Protocol

#### Push Version to Linked Environment

```python
async def push_version_to_environment(
    entity_type: str,
    entity_id: int,
    version_number: int,
    target_environment_role: str,  # "staging" or "production"
) -> CrossInstanceDeployment:
    """
    Push a version to a linked environment.

    1. Verify we have permission (linked_allow_agent_migration or linked_allow_config_push)
    2. Package the version with all dependencies
    3. Sign the package with organization key
    4. Send to target instance via federation API
    5. Target instance verifies signature and imports
    """

    # Get linked peer for target environment
    peer = db.query(FederatedPeer).filter(
        FederatedPeer.is_linked_environment == True,
        FederatedPeer.linked_env_role == target_environment_role,
        FederatedPeer.linked_allow_agent_migration == True  # or config_push for settings
    ).first()

    if not peer:
        raise ValueError(f"No linked {target_environment_role} environment with migration permission")

    # Get version and create package
    version = await version_service.get_version(entity_type, entity_id, version_number)
    package = await package_service.export_version(version, include_dependencies=True)

    # Sign package with organization key
    org = db.query(OrganizationIdentity).first()
    signature = sign_package(package, org.private_key_b64)

    # Push to target instance
    response = await federation_client.post(
        f"{peer.base_url}/api/federation/v1/versions/import",
        json={
            "package": package,
            "signature": signature,
            "source_instance_id": our_instance_id,
            "source_version_id": version.id,
        }
    )

    # Track deployment
    deployment = CrossInstanceDeployment(
        source_instance_id=our_instance_id,
        source_environment_role=org.our_env_role,
        target_instance_id=peer.instance_id,
        target_environment_role=target_environment_role,
        entity_type=entity_type,
        entity_slug=version.entity_slug,
        source_version_number=version_number,
        target_version_number=response["target_version_number"],
        package_hash=compute_hash(package),
        package_signature=signature,
        status="deployed" if response["success"] else "failed",
    )

    db.add(deployment)
    return deployment
```

#### Pull Version from Linked Environment

```python
async def pull_version_from_environment(
    entity_type: str,
    entity_slug: str,
    source_environment_role: str,  # "development" or "staging"
    version_number: Optional[int] = None,  # None = latest
) -> EntityVersion:
    """
    Pull a version from a linked environment.

    1. Query source instance for version metadata
    2. Verify organization signature
    3. Import package into local entity_versions
    4. Track sync in version_sync_log
    """

    peer = db.query(FederatedPeer).filter(
        FederatedPeer.is_linked_environment == True,
        FederatedPeer.linked_env_role == source_environment_role,
    ).first()

    # Fetch version from source
    response = await federation_client.get(
        f"{peer.base_url}/api/federation/v1/versions/{entity_type}/{entity_slug}",
        params={"version": version_number or "latest"}
    )

    # Verify signature
    if not verify_signature(response["package"], response["signature"], peer.linked_org_signature):
        raise SecurityError("Invalid package signature")

    # Import version
    version = await version_service.import_version(
        package=response["package"],
        source_instance_id=peer.instance_id,
        source_version_id=response["version_id"],
        sync_signature=response["signature"],
    )

    # Log sync
    db.add(VersionSyncLog(
        direction="pull",
        peer_instance_id=peer.instance_id,
        peer_environment_role=source_environment_role,
        entity_type=entity_type,
        entity_slug=entity_slug,
        remote_version=response["version_number"],
        local_version=version.version_number,
        action="created" if version.version_number == 1 else "updated",
    ))

    return version
```

### MCP Tools for Cross-Instance Versioning

```python
class CrossInstanceVersioningServer(BaseMCPServer):
    """MCP tools for cross-instance version management."""

    @mcp_tool()
    async def list_linked_environments(self) -> Dict[str, Any]:
        """List all linked environments in the organization."""
        peers = db.query(FederatedPeer).filter(
            FederatedPeer.is_linked_environment == True,
            FederatedPeer.trust_level != "blocked"
        ).all()

        return {
            "environments": [
                {
                    "instance_id": p.instance_id,
                    "role": p.linked_env_role,
                    "name": p.linked_env_name,
                    "base_url": p.base_url,
                    "permissions": {
                        "agent_migration": p.linked_allow_agent_migration,
                        "data_sync": p.linked_allow_data_sync,
                        "config_push": p.linked_allow_config_push,
                    },
                    "last_seen": p.last_seen_at,
                }
                for p in peers
            ]
        }

    @mcp_tool()
    async def compare_versions_across_environments(
        self,
        entity_type: str,
        entity_slug: str,
    ) -> Dict[str, Any]:
        """Compare version status across all linked environments."""
        results = {"entity": f"{entity_type}:{entity_slug}", "environments": {}}

        # Get local version
        local_version = await version_service.get_active_version(
            entity_type, entity_slug, workspace="production"
        )
        results["environments"]["local"] = {
            "role": org.our_env_role,
            "version": local_version.version_number if local_version else None,
            "deployed_at": local_version.deployed_at if local_version else None,
        }

        # Query each linked environment
        for peer in linked_peers:
            try:
                response = await federation_client.get(
                    f"{peer.base_url}/api/federation/v1/versions/{entity_type}/{entity_slug}/active"
                )
                results["environments"][peer.linked_env_role] = {
                    "instance_id": peer.instance_id,
                    "version": response["version_number"],
                    "deployed_at": response["deployed_at"],
                }
            except Exception as e:
                results["environments"][peer.linked_env_role] = {
                    "error": str(e)
                }

        return results

    @mcp_tool()
    async def push_to_environment(
        self,
        entity_type: str,
        entity_id: int,
        version_number: int,
        target_role: str,  # staging, production
        require_approval: bool = True,
    ) -> Dict[str, Any]:
        """Push a version to a linked environment."""
        deployment = await push_version_to_environment(
            entity_type=entity_type,
            entity_id=entity_id,
            version_number=version_number,
            target_environment_role=target_role,
        )

        return {
            "success": deployment.status == "deployed",
            "deployment_id": deployment.id,
            "target_environment": target_role,
            "status": deployment.status,
        }

    @mcp_tool()
    async def pull_from_environment(
        self,
        entity_type: str,
        entity_slug: str,
        source_role: str,  # development, staging
        version_number: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Pull a version from a linked environment."""
        version = await pull_version_from_environment(
            entity_type=entity_type,
            entity_slug=entity_slug,
            source_environment_role=source_role,
            version_number=version_number,
        )

        return {
            "success": True,
            "local_version_number": version.version_number,
            "source_environment": source_role,
            "entity_slug": entity_slug,
        }

    @mcp_tool()
    async def sync_all_from_environment(
        self,
        source_role: str,
        entity_types: Optional[List[str]] = None,
        dry_run: bool = True,
    ) -> Dict[str, Any]:
        """
        Sync all versions from a linked environment.

        Useful for initializing staging from development, or
        keeping environments in sync.
        """
        if entity_types is None:
            entity_types = ["agent", "skill", "workflow"]

        results = {"synced": [], "skipped": [], "conflicts": []}

        for entity_type in entity_types:
            # Get all entities from source
            entities = await federation_client.get(
                f"{peer.base_url}/api/federation/v1/versions/{entity_type}/list"
            )

            for entity in entities:
                local = await version_service.get_active_version(
                    entity_type, entity["slug"], "production"
                )

                if local and local.version_number >= entity["version_number"]:
                    results["skipped"].append({
                        "entity": f"{entity_type}:{entity['slug']}",
                        "reason": "local_newer_or_equal"
                    })
                    continue

                if dry_run:
                    results["synced"].append({
                        "entity": f"{entity_type}:{entity['slug']}",
                        "action": "would_sync",
                        "from_version": entity["version_number"],
                    })
                else:
                    await pull_version_from_environment(
                        entity_type, entity["slug"], source_role
                    )
                    results["synced"].append({
                        "entity": f"{entity_type}:{entity['slug']}",
                        "action": "synced",
                    })

        return results
```

### Federation API Endpoints

```python
# modules/api/federation.py (additions)

@router.get("/v1/versions/{entity_type}/{entity_slug}")
async def get_version_for_sync(
    entity_type: str,
    entity_slug: str,
    version: Optional[int] = Query(None, description="Version number or 'latest'"),
    db: Session = Depends(get_db),
    peer: FederatedPeer = Depends(verify_linked_peer),  # Verify org signature
):
    """
    Get a version package for sync to linked environment.

    Only accessible to verified linked environments with appropriate permissions.
    """
    if not peer.linked_allow_agent_migration and entity_type == "agent":
        raise HTTPException(403, "Agent migration not permitted")

    version_service = VersionService(db)
    entity = get_entity_by_slug(db, entity_type, entity_slug)

    if version is None:
        ver = await version_service.get_active_version(entity_type, entity.id, "production")
    else:
        ver = await version_service.get_version(entity_type, entity.id, version)

    if not ver:
        raise HTTPException(404, "Version not found")

    # Create signed package
    package = await package_service.export_version(ver, include_dependencies=True)
    org = db.query(OrganizationIdentity).first()
    signature = sign_package(package, org.private_key_b64)

    return {
        "version_id": ver.id,
        "version_number": ver.version_number,
        "package": package,
        "signature": signature,
        "deployed_at": ver.deployed_at,
    }


@router.post("/v1/versions/import")
async def import_version_from_sync(
    request: VersionImportRequest,
    db: Session = Depends(get_db),
    peer: FederatedPeer = Depends(verify_linked_peer),
):
    """
    Import a version pushed from a linked environment.

    Verifies organization signature before importing.
    """
    # Verify signature
    org = db.query(OrganizationIdentity).first()
    if not verify_signature(request.package, request.signature, org.public_key_b64):
        raise HTTPException(403, "Invalid package signature")

    # Import version
    version_service = VersionService(db)
    version = await version_service.import_version(
        package=request.package,
        source_instance_id=request.source_instance_id,
        source_version_id=request.source_version_id,
        sync_signature=request.signature,
    )

    return {
        "success": True,
        "target_version_number": version.version_number,
        "entity_type": version.entity_type,
        "entity_slug": version.entity_slug,
    }
```

### Workflow Integration

The versioning system integrates with linked environments to enable promotion workflows:

```
Developer makes changes on development instance
        │
        ▼
    ┌───────────────────────────────────────┐
    │  create_version("agent", 1, "Added    │
    │  multi-language support")             │
    │  → Creates Agent v4 on development    │
    └───────────────────────────────────────┘
        │
        ▼
    ┌───────────────────────────────────────┐
    │  push_to_environment("agent", 1, 4,   │
    │  "staging")                           │
    │  → Syncs v4 to staging instance       │
    └───────────────────────────────────────┘
        │
        ▼
    [Testing on staging instance]
        │
        ▼
    ┌───────────────────────────────────────┐
    │  push_to_environment("agent", 1, 4,   │
    │  "production", require_approval=True) │
    │  → Creates pending deployment         │
    └───────────────────────────────────────┘
        │
        ▼
    [Admin approves on production instance]
        │
        ▼
    ┌───────────────────────────────────────┐
    │  Agent v4 active on all environments  │
    └───────────────────────────────────────┘
```

### Permission Matrix

| Source Role | Target Role | Required Permission | Approval Required |
|-------------|-------------|---------------------|-------------------|
| development | staging | `linked_allow_data_sync` | No |
| development | production | `linked_allow_agent_migration` | Yes (default) |
| staging | production | `linked_allow_agent_migration` | Yes (default) |
| production | staging | `linked_allow_config_push` | No |
| production | development | `linked_allow_config_push` | No |

---

## Implementation Priority

### Phase 1: Foundation (P0)

1. **Create `entity_versions` table** - Universal version storage
2. **Create `workspaces` table** - Environment management
3. **Create `deployments` table** - Deployment tracking
4. **Implement VersionService** - Core version operations
5. **Add versioning hooks to Agent save** - Auto-version on change

### Phase 2: Agent Versioning (P0)

1. **Agent version snapshots** - Capture full config on change
2. **Agent version MCP tools** - history, create, rollback
3. **Agent workspace deployment** - dev → staging → production
4. **Agent A/B testing support** - Multiple active versions

### Phase 3: Ecosystem Versioning (P0)

1. **Ecosystem version snapshots** - All settings captured
2. **Cascade version tracking** - Agent versions within ecosystem version
3. **Settings change log** - Audit trail for all changes
4. **Ecosystem workspace deployment**

### Phase 4: Skill & Workflow (P1)

1. **Extend existing workflow versioning** - Add workspace support
2. **Complete skill versioning** - Add history table
3. **Version dependency tracking** - Which skills depend on which workflows

### Phase 5: Package Integration (P1)

1. **Version → Package export** - Export specific versions
2. **Package → Version import** - Import as specific version
3. **Version manifest embedding** - Package contains version metadata

### Phase 6: Git Integration (P2)

1. **Git-backed storage** - Store configs in git repos
2. **Git SHA tracking** - Link versions to commits
3. **Branch-workspace mapping** - Git branches = workspaces
4. **External repo sync** - Push/pull from GitHub/GitLab

---

## Success Metrics

| Metric | Target | Measurement |
|--------|--------|-------------|
| Version creation latency | < 100ms | P95 time to create version |
| Rollback success rate | 100% | Failed rollbacks / total rollbacks |
| Version storage overhead | < 20% | Additional storage vs base data |
| Diff generation time | < 500ms | P95 time to compute diff |
| Workspace deployment time | < 5s | P95 time to switch active version |

---

## Related Documents

- `PACKAGE_SYSTEM_VISION.md` - Full package system architecture
- `ECOSYSTEM_EXPORT_ARCHIVE.md` - Current export format
- `imports/CLAUDE.md` - YAML seeding documentation
- `modules/cascading_config.py` - Settings cascade implementation

---

## Appendix: Entity Dependency Graph

### Primary Versioning Dependencies

```
Ecosystem Version
├── Agent Versions (all agents in ecosystem)
│   ├── Skill References
│   ├── Tool Configurations
│   └── Job Assignments
├── Settings Snapshot (all cascading config)
├── Workflow Versions (ecosystem-scoped)
├── Social Room Configs
└── Content Collection References
```

### Cross-Entity Version References

```
When versioning Agent:
  - Must reference: Ecosystem (parent)
  - May reference: Skills (used), Workflows (triggered), Tools (enabled)
  - Creates: Memory scope, Conversation context

When versioning Ecosystem:
  - Must reference: All Agent versions
  - May reference: Workflow versions, Skill versions
  - Creates: Settings snapshot, Access policy snapshot

When versioning Skill:
  - Must reference: Ecosystem (scope)
  - May reference: Required tools, Required capabilities
  - Creates: Template snapshot

When versioning Workflow:
  - Must reference: Ecosystem (scope)
  - May reference: Agent capabilities (node requirements)
  - Creates: Node config snapshot, Edge config snapshot
```

---

*Document Version: 1.0.0*
*Last Updated: 2026-02-14*
*Author: Claude Code via deep codebase audit*
