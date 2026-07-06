# LaborForge Package System Vision

## Executive Summary

This document outlines the evolution from the current import/export system to a comprehensive, agent-managed package ecosystem that positions LaborForge as the gold standard for multitenant autonomous AI platforms.

**Vision**: Every entity in the platform—from entire ecosystems down to individual skills—can be packaged, versioned, shared, and installed through both programmatic APIs and conversational agent interactions.

---

## Current State Assessment

### What Exists Today

| Component | Status | Location | Notes |
|-----------|--------|----------|-------|
| **Package Manifest Schema** | ✅ Complete | `modules/import_package/models.py` | Pydantic models for all package types |
| **Package Reader** | ✅ Complete | `modules/import_package/reader.py` | Filesystem access, validation |
| **Platform Package** | ✅ Complete | `imports/packages/platform/` | 3 ecosystems, 34 agents, full structure |
| **Installation Catalog** | 🟡 Documented | `imports/catalog/` | Index + manifests, not wired to code |
| **JSON Export** | ✅ Complete | `modules/export/ecosystem_export.py` | Multi-profile backup export |
| **YAML Export** | ✅ Complete | `modules/export/yaml_ecosystem_export.py` | Round-trip seed format |
| **Migration System** | ✅ Complete | `modules/migration/` | Full export/import orchestration |
| **API Endpoints** | ✅ Complete | `modules/api/import_api.py` | ZIP import/validate |
| **Launcher Integration** | ✅ Present | `installer/launcher_app/` | Menu options exist |
| **MCP Tools** | ❌ Missing | — | No import/export/package MCP tools |
| **Package Registry** | ❌ Missing | — | No tracking of installed packages |
| **Dependency Resolution** | ❌ Missing | — | No automated dep management |
| **Agent-Driven Install** | ❌ Missing | — | Catalog references chat-based install |

### What's Partially Complete

1. **Catalog System** (`imports/catalog/`)
   - Index and bundle definitions exist
   - Ecosystem manifests defined
   - Integration manifests defined
   - **Gap**: Not connected to seeder or API

2. **Integration Packages** (`imports/packages/integrations/`)
   - OpenClaw, ElevenLabs, Federation directories exist
   - **Gap**: Incomplete migration from legacy structure

3. **Standalone Components**
   - Skill, Workflow, Tool package schemas defined in models.py
   - **Gap**: No actual standalone packages exist yet

---

## Target Architecture

### Package Hierarchy

```
┌─────────────────────────────────────────────────────────────────────┐
│                         PACKAGE REGISTRY                            │
│  (Database table tracking installed packages, versions, deps)       │
└─────────────────────────────────────────────────────────────────────┘
                                  │
          ┌───────────────────────┼───────────────────────┐
          ▼                       ▼                       ▼
    ┌──────────┐           ┌──────────┐           ┌──────────┐
    │ BUNDLES  │           │ECOSYSTEMS│           │COMPONENTS│
    │          │           │          │           │          │
    │ minimal  │           │ my-eco   │           │ agents   │
    │ standard │           │ client-x │           │ skills   │
    │ full     │           │ demo-env │           │ workflows│
    │ custom   │           │          │           │ tools    │
    └──────────┘           └──────────┘           │ content  │
          │                       │               │ jobs     │
          │                       │               │ rooms    │
          ▼                       ▼               └──────────┘
    ┌─────────────────────────────────────────────────────────┐
    │                    PACKAGE SOURCES                       │
    │                                                          │
    │  📁 Local Filesystem     imports/packages/               │
    │  📦 ZIP Upload           /api/packages/upload            │
    │  🌐 Remote Registry      registry.laborforge.io          │
    │  🔗 Git Repository       github.com/org/package          │
    └─────────────────────────────────────────────────────────┘
```

### Package Types

| Type | Scope | Contains | Use Case |
|------|-------|----------|----------|
| **platform** | System-wide | System config, provider catalogs | Core platform installation |
| **bundle** | Installation set | References to other packages | Quick deployment profiles |
| **ecosystem** | Tenant | Agents, jobs, content, rooms, settings | Complete tenant environment |
| **agent** | Single entity | Agent config, persona, capabilities | Portable agent sharing |
| **skill** | Reusable prompt | Prompt template, parameters | Cross-agent skill sharing |
| **workflow** | Process | Node graph, triggers, integrations | Automation templates |
| **tool** | Capability | MCP server config, permissions | Tool package distribution |
| **content** | Documents | Files, metadata, RAG config | Knowledge base packages |
| **job** | Task template | Job config, schedule, assignments | Portable task definitions |
| **room** | Social space | Room config, policies, seed messages | Social environment setup |
| **integration** | External service | Provider config, credentials schema | Third-party connections |

### Package Manifest (Universal)

```yaml
# manifest.yaml - Universal package format
format_version: "2.0"
package_id: "my-package"
package_type: ecosystem | agent | skill | workflow | tool | content | job | room | bundle | integration

# Metadata
display_name: "Human Readable Name"
description: |
  Multi-line description of what this package provides.
version: "1.2.3"
author: "Author Name"
author_url: "https://author.example.com"
license: "MIT"
repository: "https://github.com/org/repo"
homepage: "https://package-docs.example.com"
icon: "icon.png"  # Package icon for UI

# Timestamps
created_at: "2026-02-14"
updated_at: "2026-02-14"

# Dependencies
requires:
  - package_id: "other-package"
    version: ">=1.0.0"
    optional: false
  - package_id: "optional-feature"
    version: "*"
    optional: true

# Conflicts (cannot be installed alongside)
conflicts:
  - "incompatible-package"

# What this package provides (for dependency resolution)
provides:
  - "capability:voice-synthesis"
  - "tool:web-search"
  - "agent-type:research"

# Tags for discovery
tags:
  - business
  - productivity
  - automation

# Compatibility
platform_version: ">=0.40.0"
ecosystems: ["*"]  # Or specific slugs

# Installation hooks
install:
  pre_install: "scripts/pre_install.py"
  post_install: "scripts/post_install.py"
  order: 10  # Installation priority (lower = earlier)

uninstall:
  pre_uninstall: "scripts/pre_uninstall.py"
  post_uninstall: "scripts/post_uninstall.py"

# Package contents (type-specific)
contents:
  # ... type-specific content definitions
```

---

## Implementation Phases

### Phase 1: Foundation (Package Registry + MCP Tools)

**Goal**: Enable agent-driven package operations with tracking

#### 1.1 Package Registry Table

```sql
CREATE TABLE package_registry (
    id SERIAL PRIMARY KEY,
    package_id VARCHAR(255) UNIQUE NOT NULL,
    package_type VARCHAR(50) NOT NULL,
    display_name VARCHAR(255) NOT NULL,
    description TEXT,
    version VARCHAR(50) NOT NULL,

    -- Installation metadata
    installed_at TIMESTAMP DEFAULT NOW(),
    installed_by INTEGER REFERENCES users(id),
    source_type VARCHAR(50),  -- local, upload, registry, git
    source_uri TEXT,

    -- Package metadata
    author VARCHAR(255),
    license VARCHAR(100),
    homepage TEXT,
    repository TEXT,

    -- Status
    status VARCHAR(50) DEFAULT 'installed',  -- installed, disabled, failed
    enabled BOOLEAN DEFAULT TRUE,

    -- Dependencies
    requires JSONB DEFAULT '[]',
    provides JSONB DEFAULT '[]',
    conflicts JSONB DEFAULT '[]',

    -- Contents tracking
    components JSONB,  -- { ecosystems: [...], agents: [...], etc. }
    manifest JSONB,    -- Full manifest for reference

    -- Timestamps
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE TABLE package_dependencies (
    id SERIAL PRIMARY KEY,
    package_id INTEGER REFERENCES package_registry(id),
    depends_on_package_id INTEGER REFERENCES package_registry(id),
    dependency_type VARCHAR(50),  -- required, optional
    version_constraint VARCHAR(100)
);

CREATE TABLE package_installed_entities (
    id SERIAL PRIMARY KEY,
    package_id INTEGER REFERENCES package_registry(id),
    entity_type VARCHAR(50),  -- ecosystem, agent, skill, workflow, etc.
    entity_id INTEGER,
    entity_slug VARCHAR(255),
    installed_at TIMESTAMP DEFAULT NOW()
);
```

#### 1.2 Package MCP Server

New MCP server: `modules/mcp_servers/packages/server.py`

```python
class PackagesServer(BaseMCPServer):
    """Package management MCP server for agent-driven installation."""

    @mcp_tool()
    async def list_available_packages(
        self,
        package_type: Optional[str] = None,
        category: Optional[str] = None,
        search: Optional[str] = None,
    ) -> Dict[str, Any]:
        """List packages available for installation from catalog."""

    @mcp_tool()
    async def list_installed_packages(
        self,
        package_type: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List currently installed packages."""

    @mcp_tool()
    async def get_package_details(
        self,
        package_id: str,
    ) -> Dict[str, Any]:
        """Get detailed information about a package."""

    @mcp_tool()
    async def install_package(
        self,
        package_id: str,
        ecosystem_id: Optional[int] = None,
        options: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        """Install a package with dependency resolution."""

    @mcp_tool()
    async def uninstall_package(
        self,
        package_id: str,
        remove_data: bool = False,
    ) -> Dict[str, Any]:
        """Uninstall a package and optionally remove its data."""

    @mcp_tool()
    async def update_package(
        self,
        package_id: str,
        target_version: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Update a package to a newer version."""

    @mcp_tool()
    async def export_package(
        self,
        entity_type: str,  # ecosystem, agent, skill, etc.
        entity_id: int,
        include_runtime_data: bool = False,
    ) -> Dict[str, Any]:
        """Export an entity as a shareable package."""

    @mcp_tool()
    async def validate_package(
        self,
        package_path: str,
    ) -> Dict[str, Any]:
        """Validate a package structure and dependencies."""

    @mcp_tool()
    async def get_installation_bundles(self) -> Dict[str, Any]:
        """List available installation bundles."""

    @mcp_tool()
    async def install_bundle(
        self,
        bundle_id: str,
        options: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        """Install a pre-configured bundle of packages."""
```

#### 1.3 Package Service

New service: `modules/services/package_service.py`

- Dependency resolution algorithm
- Version constraint checking
- Installation orchestration
- Conflict detection
- Rollback on failure
- Progress tracking

#### 1.4 Package API Endpoints

```
POST   /api/packages/install          # Install package
DELETE /api/packages/{id}             # Uninstall package
GET    /api/packages                  # List installed
GET    /api/packages/{id}             # Get package details
POST   /api/packages/validate         # Validate package
POST   /api/packages/export           # Export entity as package
GET    /api/packages/catalog          # Get available packages
GET    /api/packages/bundles          # Get installation bundles
POST   /api/packages/bundles/{id}     # Install bundle
```

---

### Phase 2: Granular Package Types

**Goal**: Enable standalone component packages

#### 2.1 Agent Packages

```yaml
# packages/agents/research-specialist/manifest.yaml
format_version: "2.0"
package_id: "research-specialist"
package_type: agent
display_name: "Research Specialist Agent"
description: |
  An advanced research agent with web search, document analysis,
  and citation management capabilities.
version: "1.0.0"

requires:
  - package_id: "tool-web-search"
    version: ">=1.0.0"
  - package_id: "skill-citation-format"
    version: "*"

provides:
  - "agent-type:research"
  - "capability:deep-research"

contents:
  agent:
    config_file: "agent.yaml"
    persona: "A meticulous researcher..."
    capabilities:
      - research
      - analysis
      - citation
    tools:
      - rag_search_content
      - web_search
      - create_document_file
    seed_memories:
      - content: "Research methodology expertise..."
        category: expertise
```

#### 2.2 Skill Packages

```yaml
# packages/skills/code-review/manifest.yaml
format_version: "2.0"
package_id: "skill-code-review"
package_type: skill
display_name: "Code Review Skill"
version: "1.0.0"

contents:
  skills:
    - slug: "comprehensive-code-review"
      name: "Comprehensive Code Review"
      category: "development"
      template: |
        Review the following code for:
        1. Security vulnerabilities
        2. Performance issues
        3. Code style and best practices
        4. Potential bugs

        Code:
        ```{{language}}
        {{code}}
        ```
      parameters:
        - name: language
          type: string
          required: true
        - name: code
          type: string
          required: true
        - name: focus_areas
          type: array
          default: ["security", "performance"]
```

#### 2.3 Workflow Packages

```yaml
# packages/workflows/document-authoring/manifest.yaml
format_version: "2.0"
package_id: "workflow-document-authoring"
package_type: workflow
display_name: "Multi-Agent Document Authoring"
version: "1.0.0"

requires:
  - package_id: "agent-researcher"
    optional: true
  - package_id: "agent-editor"
    optional: true

contents:
  workflows:
    - slug: "collaborative-document"
      name: "Collaborative Document Creation"
      trigger: "manual"
      nodes:
        - id: research
          type: agent_task
          agent_capability: research
        - id: draft
          type: agent_task
          agent_capability: writing
        - id: review
          type: agent_task
          agent_capability: editing
```

#### 2.4 Content Packages

```yaml
# packages/content/product-docs/manifest.yaml
format_version: "2.0"
package_id: "content-product-docs"
package_type: content
display_name: "Product Documentation Pack"
version: "2.1.0"

contents:
  documents:
    collection_name: "product-docs"
    default_rag_enabled: true
    chunk_size: 512
    items:
      - filename: "getting-started.md"
        title: "Getting Started Guide"
        category: "tutorials"
      - filename: "api-reference.md"
        title: "API Reference"
        category: "reference"
```

---

### Phase 3: Package Sources

**Goal**: Multiple sources for package discovery and installation

#### 3.1 Local Filesystem Source

Already exists via `imports/packages/`. Enhance with:
- Hot-reload detection
- Package integrity validation
- Development mode symlinks

#### 3.2 Upload Source

Enhance existing ZIP upload:
- Support all package types (not just ecosystems)
- Streaming upload for large packages
- Progress tracking
- Automatic validation

#### 3.3 Remote Registry Source

New: `registry.laborforge.io`

```yaml
# Registry API
GET  /api/v1/packages                    # Search/list packages
GET  /api/v1/packages/{id}               # Package details
GET  /api/v1/packages/{id}/versions      # Version history
GET  /api/v1/packages/{id}/download      # Download package
POST /api/v1/packages                    # Publish package (authenticated)
```

Registry features:
- Package discovery and search
- Version management
- Dependency metadata
- Download counts and ratings
- Author verification
- Security scanning

#### 3.4 Git Repository Source

Install directly from git:
```
install_package("git:github.com/org/package@v1.2.3")
```

Features:
- Branch/tag/commit support
- Private repo authentication
- Sparse checkout (package subdirectory)
- Auto-update from repo

---

### Phase 4: Cross-Platform Exchange

**Goal**: Ecosystem and agent portability across LaborForge instances

#### 4.1 Export Format Standard

```
package-name-v1.2.3.lfpkg
├── manifest.yaml          # Universal manifest
├── signature.yaml         # Package signature for verification
├── checksums.sha256       # File integrity checksums
├── data/                  # Package-type-specific data
│   ├── config/           # Configuration files
│   ├── assets/           # Binary assets (images, etc.)
│   └── runtime/          # Optional runtime data
└── scripts/              # Installation hooks
    ├── pre_install.py
    └── post_install.py
```

#### 4.2 Federation Package Sync

```yaml
# Federation package sharing
federation:
  packages:
    share:
      - "ecosystem-my-brand"
      - "agent-specialist-*"
    subscribe:
      - instance: "partner.laborforge.io"
        packages:
          - "skill-*"
```

#### 4.3 Package Signing

- Ed25519 signatures
- Author key management
- Chain of trust
- Revocation support

---

### Phase 5: Agent-First Experience

**Goal**: Natural language package management through agents

#### 5.1 Conversational Install

```
User: I need to set up a customer support ecosystem
Agent: I can help with that. Let me check available packages...

Found several options:
1. **support-basic** - Basic support with FAQ agent (3 agents)
2. **support-pro** - Advanced support with escalation workflow (7 agents)
3. **support-enterprise** - Full suite with analytics (12 agents)

Which would you like to install?

User: Let's go with pro, but I also want to add the research agent

Agent: Installing support-pro (v2.1.0)...
- Resolving dependencies...
- Installing agent: support-coordinator (1/7)
- Installing agent: ticket-handler (2/7)
...
- Installing workflow: escalation-flow

Now installing research-specialist (v1.0.0)...
- This requires the web-search tool. Install it? (y/n)

User: Yes

Agent: Installing tool-web-search (v1.2.0)...
✓ All packages installed successfully!

Your support ecosystem is ready with 8 agents:
- Support Coordinator (support-coordinator)
- Ticket Handler (ticket-handler)
- ...
- Research Specialist (research-specialist)

Would you like me to configure any specific settings?
```

#### 5.2 Package Recommendations

```
User: What packages would help me with content marketing?

Agent: Based on your current setup (laborforge ecosystem), I recommend:

**High Priority:**
- content-calendar (v1.3.0) - Editorial calendar with scheduling
- social-media-pack (v2.0.0) - Social post generation and scheduling

**Good Additions:**
- seo-optimizer (v1.1.0) - SEO analysis and recommendations
- analytics-dashboard (v1.0.0) - Content performance metrics

**Your ecosystem already has:**
- content-creator agent
- editor agent

Install any of these?
```

#### 5.3 Ecosystem Templates

```
User: Create a new ecosystem for my consulting business

Agent: I'll create a consulting ecosystem. A few questions:

1. What's your consulting focus?
   - Strategy
   - Technology
   - Operations
   - Creative

User: Technology consulting

Agent: Great! For tech consulting, I recommend starting with:

**Base: consulting-tech template** (includes)
- Tech Strategist agent
- Solution Architect agent
- Project Manager agent
- Client Success agent

**Add-ons available:**
- security-specialist agent (+1 agent)
- cloud-architect agent (+1 agent)
- data-analyst agent (+1 agent)

Create with these settings?
- Ecosystem name: [your-company]-consulting
- Primary color: #2563EB (tech blue)
- Chat policy: rate_limited (50/hour)
```

---

### Phase 6: Marketplace & Discovery

**Goal**: Public package ecosystem

#### 6.1 Package Marketplace UI

```
┌─────────────────────────────────────────────────────────────────┐
│ LaborForge Package Marketplace                           🔍     │
├─────────────────────────────────────────────────────────────────┤
│ Categories: [All] [Ecosystems] [Agents] [Skills] [Workflows]    │
│ Sort by: [Popular] [Recent] [Rating]                            │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│ ┌─────────────────────┐ ┌─────────────────────┐                │
│ │ 🏢 Enterprise Suite │ │ 🎨 Creative Studio  │                │
│ │ ★★★★★ (234)        │ │ ★★★★☆ (89)         │                │
│ │ 12 agents, 5 flows  │ │ 6 agents, 8 skills  │                │
│ │ by LaborForge       │ │ by DesignCo         │                │
│ │ [Install] [Details] │ │ [Install] [Details] │                │
│ └─────────────────────┘ └─────────────────────┘                │
│                                                                 │
│ ┌─────────────────────┐ ┌─────────────────────┐                │
│ │ 🔬 Research Pack    │ │ 📊 Analytics Pro    │                │
│ │ ★★★★☆ (156)        │ │ ★★★★★ (312)        │                │
│ │ 4 agents, 3 skills  │ │ 2 agents, 5 flows   │                │
│ │ by AcademicAI       │ │ by DataViz Inc      │                │
│ │ [Install] [Details] │ │ [Install] [Details] │                │
│ └─────────────────────┘ └─────────────────────┘                │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

#### 6.2 Publisher Portal

- Package submission workflow
- Version management
- Analytics dashboard
- Revenue sharing (premium packages)
- Verification badges

#### 6.3 Discovery Features

- Semantic search
- "Similar packages"
- Compatibility checking
- Usage statistics
- Community reviews

---

## Migration Path

### From Current State

```
Current:
imports/
├── packages/platform/        # Monolithic platform package
├── catalog/                  # Unused catalog metadata
└── [legacy files]

Target:
imports/
├── registry/                 # Package registry index
│   └── index.yaml           # Local package catalog
├── packages/
│   ├── platform/            # Core platform (unchanged)
│   ├── ecosystems/          # Standalone ecosystems
│   ├── agents/              # Standalone agents
│   ├── skills/              # Skill packages
│   ├── workflows/           # Workflow packages
│   ├── tools/               # Tool packages
│   ├── content/             # Content packages
│   └── integrations/        # Integration packages
└── bundles/                 # Installation bundles
```

### Migration Steps

1. **Phase 1**: Add package_registry table, create MCP tools
2. **Phase 2**: Register existing platform package in registry
3. **Phase 3**: Extract standalone agents from platform into agent packages
4. **Phase 4**: Create skill packages from existing skills.yaml
5. **Phase 5**: Create workflow packages from existing workflows.yaml
6. **Phase 6**: Wire catalog to package service
7. **Phase 7**: Enable upload-based installation
8. **Phase 8**: Add remote registry support

---

## Technical Requirements

### Database Schema Additions

```sql
-- Package registry (Phase 1)
CREATE TABLE package_registry (...);
CREATE TABLE package_dependencies (...);
CREATE TABLE package_installed_entities (...);

-- Package versions (Phase 3)
CREATE TABLE package_versions (
    id SERIAL PRIMARY KEY,
    package_id INTEGER REFERENCES package_registry(id),
    version VARCHAR(50),
    manifest JSONB,
    changelog TEXT,
    published_at TIMESTAMP,
    deprecated BOOLEAN DEFAULT FALSE
);

-- Package ratings (Phase 6)
CREATE TABLE package_ratings (
    id SERIAL PRIMARY KEY,
    package_id INTEGER REFERENCES package_registry(id),
    user_id INTEGER REFERENCES users(id),
    rating INTEGER CHECK (rating BETWEEN 1 AND 5),
    review TEXT,
    created_at TIMESTAMP DEFAULT NOW()
);
```

### New Services

| Service | Purpose |
|---------|---------|
| `PackageService` | Core package operations |
| `DependencyResolver` | Dependency graph resolution |
| `PackageValidator` | Manifest and structure validation |
| `PackageInstaller` | Installation orchestration |
| `PackageExporter` | Entity → Package conversion |
| `RegistryClient` | Remote registry communication |

### New MCP Server

| Server | Tools |
|--------|-------|
| `packages` | install, uninstall, update, list, export, validate, search |

### API Endpoints

| Endpoint | Purpose |
|----------|---------|
| `/api/packages/*` | Package CRUD operations |
| `/api/packages/catalog` | Browse available packages |
| `/api/packages/bundles/*` | Bundle operations |
| `/api/registry/*` | Remote registry proxy |

### CLI Integration

```bash
# Launcher menu additions
8. Advanced Tools
   → 20. Package Management
       → 1. List installed packages
       → 2. Install package
       → 3. Update packages
       → 4. Export entity as package
       → 5. Validate package
       → 6. Browse catalog
```

---

## Success Metrics

| Metric | Target |
|--------|--------|
| Package installation time | < 30s for ecosystem packages |
| Dependency resolution | < 2s for 100 packages |
| Export generation | < 60s for full ecosystem |
| Agent install success rate | > 99% |
| Rollback success rate | 100% |
| Cross-platform compatibility | 100% manifest portability |

---

## Timeline Estimate

| Phase | Scope | Estimate |
|-------|-------|----------|
| **Phase 1** | Registry + MCP Tools | 2-3 weeks |
| **Phase 2** | Granular Package Types | 2-3 weeks |
| **Phase 3** | Package Sources | 2 weeks |
| **Phase 4** | Cross-Platform Exchange | 2-3 weeks |
| **Phase 5** | Agent-First Experience | 1-2 weeks |
| **Phase 6** | Marketplace | 3-4 weeks |

**Total**: 12-17 weeks for full implementation

---

## Appendix: Package Type Specifications

### Ecosystem Package Contents

```yaml
contents:
  ecosystem:
    config_file: "ecosystem.yaml"

  agents:
    index_file: "agents/index.yaml"  # Or individual files

  jobs:
    index_file: "jobs.yaml"

  content:
    index_file: "documents/index.json"
    documents_dir: "documents/"

  social_rooms:
    index_file: "social_rooms.yaml"

  users:
    index_file: "users.yaml"

  settings:
    include_all: true  # Or specific keys
```

### Agent Package Contents

```yaml
contents:
  agent:
    config_file: "agent.yaml"

  dependencies:
    tools: ["tool-1", "tool-2"]
    skills: ["skill-1"]

  seed_data:
    memories: "memories.yaml"
    documents: "knowledge/"
```

### Skill Package Contents

```yaml
contents:
  skills:
    - slug: "skill-1"
      template_file: "skills/skill-1.yaml"
    - slug: "skill-2"
      template_file: "skills/skill-2.yaml"

  categories:
    - coding
    - research
```

---

---

## Phase 7: Git-Native Version Control

**Goal**: Full version control for all platform entities with Git-backed storage

### Research Context

As of February 2026, the industry has standardized on:
- **MCP** (Model Context Protocol) for agent-tool communication
- **AGENTS.md** for coding agent guidance
- **A2A** (Agent2Agent) for inter-agent communication (emerging)

However, **no universal standard exists** for:
- Agent configuration versioning
- Ecosystem lifecycle management
- Cross-platform agent portability with version history

Reference implementations:
- [Decagon Agent Versioning](https://decagon.ai/resources/decagon-agent-versioning) - Git-integrated, workspace-based
- [MLflow 3.0](https://mlflow.org/) - Model/prompt versioning with registry
- [GitOps pattern](https://about.gitlab.com/topics/gitops/) - Declarative, Git-as-source-of-truth

### Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                    GIT-BACKED VERSION STORE                          │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  data/versions/                                                      │
│  ├── ecosystems/                                                     │
│  │   └── {slug}/                                                     │
│  │       ├── .git/              ◄── Embedded git repo               │
│  │       ├── ecosystem.yaml     ◄── Core config                     │
│  │       ├── agents/            ◄── Agent configs                   │
│  │       │   └── {agent}.yaml                                       │
│  │       ├── settings/          ◄── All settings                    │
│  │       ├── workflows/         ◄── Workflow definitions            │
│  │       └── CHANGELOG.md       ◄── Auto-generated                  │
│  │                                                                   │
│  └── system/                    ◄── Platform-wide configs           │
│      ├── .git/                                                       │
│      ├── providers.yaml                                              │
│      └── tools.yaml                                                  │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

### Database Schema

```sql
-- Version history
CREATE TABLE entity_versions (
    id SERIAL PRIMARY KEY,
    entity_type VARCHAR(50),        -- ecosystem, agent, skill, workflow
    entity_id INTEGER,
    entity_slug VARCHAR(255),
    version VARCHAR(50),            -- semver: 1.2.3
    git_commit_sha VARCHAR(40),
    git_branch VARCHAR(255),
    created_at TIMESTAMP DEFAULT NOW(),
    created_by INTEGER REFERENCES users(id),
    message TEXT,
    state VARCHAR(20) DEFAULT 'draft',  -- draft, staging, production
    config_snapshot JSONB,
    diff_summary JSONB
);

-- Workspaces (environments)
CREATE TABLE version_workspaces (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    name VARCHAR(100),              -- production, staging, dev-feature-x
    workspace_type VARCHAR(50),
    active_versions JSONB,
    protected BOOLEAN DEFAULT FALSE,
    requires_approval BOOLEAN DEFAULT FALSE,
    git_branch VARCHAR(255)
);

-- Deployment tracking
CREATE TABLE version_deployments (
    id SERIAL PRIMARY KEY,
    workspace_id INTEGER REFERENCES version_workspaces(id),
    entity_type VARCHAR(50),
    entity_id INTEGER,
    from_version VARCHAR(50),
    to_version VARCHAR(50),
    deployed_at TIMESTAMP DEFAULT NOW(),
    deployed_by INTEGER REFERENCES users(id),
    status VARCHAR(20)              -- pending, deployed, failed, rolled_back
);
```

### Version Service API

```python
class VersionService:
    async def create_version(entity_type, entity_id, message, auto_increment="patch")
    async def deploy_version(entity_type, entity_id, version, workspace="production")
    async def rollback(deployment_id, target_version=None)
    async def diff(entity_type, entity_id, from_version, to_version)
    async def history(entity_type, entity_id, limit=50)
    async def fork(entity_type, entity_id, new_slug, target_ecosystem_id=None)
    async def merge(source_type, source_id, target_id, strategy="ours")
```

### MCP Tools

| Tool | Description |
|------|-------------|
| `get_entity_history` | Version history for any entity |
| `create_version` | Create new version with message |
| `compare_versions` | Diff between two versions |
| `deploy_version` | Deploy to workspace |
| `rollback_entity` | Instant rollback |
| `list_workspaces` | Show available environments |
| `fork_entity` | Create versioned copy |
| `export_version` | Export specific version as package |

### Workflow Example

```
User: Update the research-agent's persona and deploy to staging

Agent: I'll update the persona and create a new version.

[Makes changes to agent config]

Creating version v2.1.0 of research-agent...
✓ Changes committed: "Updated persona for academic focus"
✓ Deployed to staging workspace

The agent is now running v2.1.0 in staging.
Production is still on v2.0.0.

Run tests and promote to production?

User: Yes, promote it

Agent: Promoting research-agent v2.1.0 to production...

✓ Version v2.1.0 deployed to production
✓ Previous version v2.0.0 archived (available for rollback)

research-agent is now live with the new persona.
```

### Implementation Approach

**Option A: Embedded Git (dulwich/pygit2)**
- Pure Python git implementation
- No external git binary needed
- Full programmatic control
- Pros: Self-contained, portable
- Cons: Performance at scale

**Option B: Git Binary Integration**
- Shell out to git commands
- Leverage existing git infrastructure
- Pros: Battle-tested, performant
- Cons: External dependency

**Option C: Git Server Integration (Gitea/GitLab)**
- External git server for storage
- Web UI for version browsing
- CI/CD integration ready
- Pros: Full git ecosystem
- Cons: Additional infrastructure

**Recommendation**: Start with **Option A** (dulwich) for MVP, with architecture that allows migration to Option C for enterprise deployments.

---

## Related Documents

### Implementation Documentation
- **`ENTITY_VERSIONING_GAP_ANALYSIS.md`** - Comprehensive analysis of what exists vs what's missing for versioning
- **`VERSIONING_IMPLEMENTATION_ROADMAP.md`** - Concrete implementation plan with migrations and service code

### Reference Documentation
- `docs/architecture/ECOSYSTEM_EXPORT_ARCHIVE.md` - Current export format
- `imports/catalog/README.md` - Catalog system documentation
- `modules/import_package/models.py` - Pydantic schemas
- `CLAUDE.md` - Platform overview and conventions

### Audit Findings (Incorporated Into Gap Analysis)
- **70+ Entity Types** identified across 17 categories
- **70+ Setting Categories** across 8 domains in CascadingConfigManager
- **600+ Foreign Key Relationships** mapped for dependency resolution
- **Existing versioning patterns** documented (Workflow, Job, File, Ontology)
