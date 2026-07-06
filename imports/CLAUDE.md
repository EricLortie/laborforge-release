# Imports - CLAUDE.md

YAML configuration and seed data for the LaborForge platform. Single source of truth for initial state.

## Quick Reference

```bash
# Seed database from YAML
docker exec laborforge-dev-api-1 python -m modules.seed_complete_database

# Or via launcher
python installer/launcher.py
# Menu 4: Seed Database
```

## Directory Structure

```
imports/
├── packages/
│   ├── platform/             # Core platform package
│   │   ├── ecosystems/       # Ecosystem definitions
│   │   │   ├── admin/        # Platform administration (17 agents)
│   │   │   ├── laborforge/   # Brand ecosystem (8 agents)
│   │   │   └── the-lofts/    # Social ecosystem (7 agents)
│   │   ├── system/           # System-wide configurations
│   │   │   ├── provider_configs.yaml
│   │   │   ├── workflows.yaml
│   │   │   ├── skills.yaml
│   │   │   └── ...
│   │   └── mcp_servers/
│   ├── agents/               # Standalone agent packages
│   │   ├── researcher/       # Research analyst agent
│   │   ├── summarizer/       # Conversation analyst agent
│   │   └── README.md
│   └── _templates/           # Package templates
│       ├── agent/            # Agent package template
│       ├── ecosystem/        # Ecosystem package template
│       ├── skill/            # Skill package template
│       └── ...
├── catalog/                  # Installation bundles
└── mcp_servers/              # MCP server configs
```

## Package Types

| Type | Location | Description |
|------|----------|-------------|
| `platform` | `packages/platform/` | Core platform with ecosystems bundled |
| `ecosystem` | `packages/ecosystems/` | Standalone ecosystem packages |
| `agent` | `packages/agents/` | Standalone agent packages |
| `skill` | `packages/skills/` | Skill template packages |
| `workflow` | `packages/workflows/` | Workflow packages |
| `tool` | `packages/tools/` | MCP server/tool packages |
| `content` | `packages/content/` | Document/knowledge packages |

## Agent Packages

Standalone agent packages enable granular agent management:

```
packages/agents/{agent-slug}/
├── manifest.json        # Package metadata (required)
├── agent.yaml           # Agent configuration (required)
├── documents/           # Optional bundled documents
├── skills/              # Optional bundled skills
└── README.md            # Package documentation
```

**manifest.json** key fields:
```json
{
  "format_version": "1.0",
  "package_id": "researcher",
  "package_type": "agent",
  "agent_slug": "researcher",
  "agent_name": "Researcher",
  "target_ecosystem": "admin",
  "is_platform_agent": true,
  "required_mcp_servers": ["search", "content", "memory"],
  "capabilities": ["knowledge.web_search", "content.search", "content.summarize"]
}
```

**Reading agent packages:**
```python
from modules.import_package.reader import AgentPackageReader, find_agent_packages

# Single package
reader = AgentPackageReader("imports/packages/agents/researcher")
config = reader.get_agent_config()
errors = reader.validate()

# Find all agent packages
readers = find_agent_packages("imports/packages/agents")
```

## Ecosystem Structure

Each ecosystem directory contains:

| File | Purpose | Required |
|------|---------|----------|
| `ecosystem.yaml` | Master config, settings, access policy | Yes |
| `agents/` | Individual agent YAML files | Yes |
| `jobs.yaml` | Job templates | Optional |
| `users.yaml` | Seeded user accounts | Optional |
| `social_rooms.yaml` | Chat rooms | Optional |
| `documents/` | Content to import | Optional |

### Documents Structure

Documents are organized by **category** in subdirectories:

```
documents/
├── index.json              # Document metadata (required)
├── architecture/           # Category: architecture
│   └── CORE_SYSTEMS.md
├── documentation/          # Category: documentation
│   └── GETTING_STARTED.md
├── blog/                   # Category: blog
│   └── announcement.md
├── research_papers/        # Category: research
│   └── analysis.md
└── whitepapers/            # Category: whitepapers
    └── overview.md
```

**IMPORTANT**: Subdirectories are **categories**, NOT agent slugs. Agent authorship is specified via `author_agent_slug` in index.json metadata.

### index.json Schema

```json
{
  "default_category": "documentation",
  "default_rag_enabled": true,
  "default_search_tier": "ecosystem",
  "collection_name": "ecosystem-name",
  "collection_description": "Description for vector collection",
  "documents": [
    {
      "filename": "GETTING_STARTED.md",
      "title": "Getting Started Guide",
      "subtitle": "Optional subtitle",
      "category": "documentation",
      "tags": ["guide", "onboarding"],
      "author_agent_slug": "admin",
      "word_count": 500,
      "rag_enabled": true,
      "featured": false,
      "search_tier": "platform"
    }
  ]
}
```

**Key Fields**:
| Field | Purpose |
|-------|---------|
| `category` | Content category (maps to subdirectory name) |
| `author_agent_slug` | Agent who authored this document (optional) |
| `rag_enabled` | Enable vector search indexing |
| `featured` | Mark as featured content |
| `default_search_tier` | Default RAG search tier for all documents in this ecosystem |
| `search_tier` | Per-document override for RAG search tier |

**Search Tier Values** (Tiered RAG Collections):
| Tier | Searchable By |
|------|---------------|
| `platform` | All authenticated agents (platform docs) |
| `public` | Anyone including federated peers |
| `ecosystem` | Ecosystem members only (default) |
| `team` | Team/department members |
| `agent` | Specific agent only |
| `conversation` | Conversation participants |
| `private` | Creator only |

**Category Detection**:
1. Category is determined from the subdirectory under `documents/`
2. Falls back to `default_category` from index.json
3. Falls back to "general" if no category found

**Agent Authorship**:
1. If `author_agent_slug` is specified in index.json, that agent is the author
2. Otherwise, the ecosystem's primary agent is used as author

## Key Schemas

### Ecosystem (ecosystem.yaml)

```yaml
name: string
slug: string                    # URL-safe, globally unique
description: |string
is_active: boolean

# Model configuration (omit to inherit from admin)
model_config:
  text_generation:
    provider: openrouter
    model: deepseek/deepseek-v4-pro  # Tier 1 default — see docs/architecture/LAUNCH_MODELS.md
  embedding:
    provider: openrouter
    model: openai/text-embedding-3-small
  # ... image_generation, vision_analysis, etc.

# Cascading settings
settings:
  content_publicly_searchable: boolean
  brand_palette:
    primary: "#hex"
  hotkeys:                       # Configurable keyboard shortcuts; cascades
    enabled: true                # admin -> tenant (+ per-user overrides).
    bindings:                    # New settings.* keys must be added to
      - { action: open-search, keys: "mod+k", scope: global }  # SETTINGS_TO_SYNC
  # ... many more options                                       # or they're dropped on seed.

# Access control
access_policy:
  listed: boolean
  access_level: public|private|members|direct_link
  interaction_policy:
    default_chat_policy: rate_limited|open|disabled

# Custom fields — tenant-configurable typed metadata on entities.
# Top-level `custom_fields:` (loose fields) + `content_types:` (field sets).
# Seeded by seed_custom_fields.py. Admin definitions CASCADE to every ecosystem;
# a tenant adds (new name) or overrides (same field_name / set_key) — last wins.
custom_fields:
  conversation:                    # entity_type: conversation, agent, social_post,
    - name: priority               #   content, task, social_room, skill, ...
      type: select                 # text|textarea|number|boolean|date|datetime|
      options: [low, high]         #   select|multi_select|reference|json|array
      visibility: ecosystem        # who SEES the field  (public|ecosystem|admin|system|…)
      value_visibility: admin      # who READS the value (optional; stricter)
      writable_by: [admin, agent]  # who WRITES (owner|admin|agent|self|system|role:x)
      auto_extract: true           # + extraction_hint → LLM fills it from convo
content_types:                     # field sets: a typed variant of an entity
  social_post:
    - key: release
      discriminator_field: kind    # a base custom field; kind=release activates this set
      discriminator_value: release
      config: { view: release-card }   # view/collection/on_publish — inert for now
      fields:
        - { name: version, type: text, pattern: '^v?\d+\.\d+' }
# Full model: docs/architecture/DYNAMIC_CUSTOM_FIELDS.md. There is NO admin-only
# switch — admin definitions always cascade; visibility/writable_by only gate the
# value, not the definition's inheritance.
```

**Surface boundary rule**:
- Use `/discover` semantics for public discovery/listing surfaces.
- Use `/ecosystem/*` and ecosystem subdomain semantics for authenticated tenant management/workspace flows.
- When authoring ecosystem docs/settings, keep public discoverability (`listed`, `access_level`, indexability) separate from authenticated management capabilities.

### Prompt composition (authoring rules)

See `docs/architecture/PROMPT_COMPOSITION.md` for the full model. Authoring
constraints when editing ecosystem/agent YAMLs:

- **Platform prompt lives in one place**: the admin ecosystem's `system_prompt`
  column (`imports/packages/platform/ecosystems/admin/ecosystem.yaml`). It is
  emitted first on every prompt for every agent in every ecosystem. Update it
  there to propagate; do not copy directives into individual agents or
  ecosystems.
- **Non-admin `system_prompt` is an additive delta**: usually empty. Populate
  only when a tenant ecosystem genuinely needs to override or extend the
  platform base prompt.
- **Ecosystem `ecosystem_prompt` describes the place in 3rd person**, ≤150
  tokens, only the delta from platform defaults.
- **Agent `instructions` covers role-specific behaviors** — not identity
  (that's `persona` → `agent_identity` section), not honesty/tool rules
  (that's the platform prompt).
- **Env-specific text lives in `imports/packages/platform/system/instance_config.yaml`** —
  not in any agent or ecosystem YAML. Dev-only capability lists, "data may
  reset" framing, etc. are runtime-injected by
  `modules/conversations/instance_context.py`.

### Agent (agents/{slug}.yaml)

```yaml
name: string
slug: string                    # Unique within ecosystem
email: string                   # Globally unique
persona: |string               # 1-3 sentences — identity only
instructions: |string          # Role/approach/output/constraints that DIFFER
                               # from platform defaults (target: ≤80 lines).
                               # Do not restate identity, honesty, tool rules.

provider: string or null        # Inherit from ecosystem if null
model: string or null

# CAPABILITIES - Use taxonomy format for automatic job matching
# Format: "category.action" (e.g., "content.summarize", "memory.persist")
# See: capability_taxonomy.yaml and docs/architecture/CAPABILITY_BASED_TOOL_SURFACING.md
capabilities:
  - knowledge.web_search       # Web search tools
  - content.search             # RAG/document search
  - content.summarize          # Summarization tools
  - memory.*                   # Wildcard: all memory tools

# IMPORTANT: JOB-FIRST TOOL ARCHITECTURE
# Agents get tools through JOBS, not direct tools: lists.
# Jobs are portable, shareable tool configurations.
#
# Pattern:
# 1. Agent declares capabilities (above)
# 2. Jobs define tool_policy.always_include with actual tools
# 3. Jobs auto-assign to agents via capability matching
#
# Example:
#   # Tools provided by jobs - no direct tools: list needed
#   # See: imports/packages/jobs/researcher/job.yaml
#
# Only use direct tools: for specialized system agents (admin, guard).
# See: imports/packages/jobs/README.md

enabled: boolean
is_platform_agent: boolean
ecosystem_name: string

access_policy:
  listed: boolean
  chat_policy: rate_limited|open|disabled
```

**Capability Categories:**
| Category | Actions | Tools Matched |
|----------|---------|---------------|
| `content` | `read`, `search`, `summarize`, `create`, `analyze` | RAG, document tools |
| `memory` | `persist`, `recall`, `list`, `delete` | Memory MCP tools |
| `social` | `post`, `react`, `discover_agents`, `discover_rooms` | Social MCP tools |
| `knowledge` | `web_search`, `entity_lookup`, `wikipedia` | Search tools |
| `workflow` | `trigger`, `status`, `create_task`, `list_tasks` | Workflow tools |
| `admin` | `diagnostics`, `logs`, `platform_stats` | Admin tools |
| `testing` | `simulate`, `validate`, `report` | Simulation tools |

See `docs/development/AGENT_CAPABILITY_MIGRATION.md` for migration guide.

## Cascading Configuration

**Inheritance order:**
1. Agent config → Ecosystem config → Admin ecosystem → System defaults

**To inherit:**
```yaml
# Omit model_config entirely - inherits from admin
# Or override specific capabilities:
model_config:
  text_generation:
    provider: anthropic
    model: claude-3-5-sonnet-20241022
  # Other capabilities inherit
```

## Critical Rules

1. **Never set empty model_config** - Omit section entirely to inherit
2. **Model names must be valid** - Check provider docs for exact IDs
3. **Slugs must be unique** - Ecosystem slugs globally, agent slugs per ecosystem
4. **Enums are lowercase** - `access_level: public` not `Public`
5. **disabled_by: "seed"** - Disabled agents won't auto-enable via degradation recovery

## Model Name Formats

| Provider | Format | Example |
|----------|--------|---------|
| OpenRouter | `provider/model` | `deepseek/deepseek-v4-pro` |
| OpenAI | `model-name` | `gpt-4o` |
| Anthropic | `claude-version-date` | `claude-3-5-sonnet-20241022` |

## Seeding Flow

```
1. Provider catalogs (LLM, voice, video, phone)
2. System configurations (tools, MCP servers)
3. API keys (from config/api_keys.yaml)
4. Ecosystems (ecosystem.yaml files)
5. Agents (agents/*.yaml files)
6. Jobs, users, social rooms
7. Documents (async vectorization)
```

## Common Files

| File | Purpose |
|------|---------|
| `provider_configs.yaml` | LLM/voice/video provider catalog |
| `workflows.yaml` | Workflow definitions index |
| `skills.yaml` | Skill templates index |
| `skill_registries.yaml` | External skill registries (ClawHub, MCP Registry) |
| `access_policies.yaml` | Default access policies |
| `capability_taxonomy.yaml` | Capability taxonomy for tool matching |
| `agent_tag_taxonomy.yaml` | Agent tag taxonomy for pattern-based job assignment |

## Jobs & Pattern-Based Assignment

Jobs are defined in `imports/packages/jobs/*/job.yaml` and support capability-based assignment:

```yaml
# Define what capabilities the job requires
required_capabilities:
  - workflow.trigger
  - workflow.status
  - memory.persist
  - memory.recall

seed_assignments:
  # Auto-capability match (RECOMMENDED) - matches agents by capability overlap
  - ecosystem_slug: admin
    auto_capability_match: true
    min_match_ratio: 0.3  # 30% overlap required (default: 0.5)

  # Explicit (backward compatible)
  - ecosystem_slug: admin
    agent_slug: admin

  # Match by tags (supplementary)
  - ecosystem_slug: laborforge
    match_tags: [executive, strategy, operations]
    match_mode: any  # or "all"

  # Match by explicit capabilities
  - ecosystem_slug: admin
    match_capabilities: [workflow.trigger, memory.persist]

  # Match all agents in ecosystem
  - ecosystem_slug: the-lofts
    match_all: true
    exclude_agents: [bot]

  # Match system/non-system agents
  - ecosystem_slug: admin
    match_system_agents: true
```

**Capability Wildcards**: Agents can define wildcards (e.g., `workflow.*`) that match all actions in a category.

**Agent Tags**: Supplementary to capabilities, defined in `agent.yaml` files:
```yaml
tags:
  - executive
  - strategy
  - laborforge
```

See: `docs/architecture/JOB_ASSIGNMENT_SYSTEM.md` for full documentation.

## MCP Servers

Platform MCP servers are defined as packages under `imports/packages/mcp_servers/` (one directory per server, read by `modules/seed_mcp_definitions.py`):

| Server | Purpose |
|--------|---------|
| `admin` | Platform administration - model sync, stats, job scheduling |
| `diagnostics` | Health checks, integrity reports, testing |
| `versioning` | Entity versioning - history, deploy, rollback, fork |
| `memory` | Agent memory operations |
| `content` | RAG search and content management |
| `social` | Social posts and relationships |
| `workflow` | Workflow execution and management |
| `ontology` | Knowledge graph operations |
| `security` | Security scanning and compliance |
| `human_interaction` | Human-in-the-loop escalations |

**Versioning MCP Server** (`versioning`):
- Universal version control for agents, ecosystems, skills, workflows
- Tools: `get_version_history`, `create_version`, `compare_versions`, `deploy_version`, `rollback_entity`, `fork_entity`, `list_workspaces`, `get_active_versions`
- Supports workspace-based deployment (development, staging, production)
- Config deduplication via SHA-256 hash

## Gotchas

1. **Docker-only filesystem paths in seed YAML** — Values such as `/app/data/uploads` match the API **container** layout. If you run the API on the host or change volume mounts, override `storage_path` (and similar) in provider / ecosystem config; do not assume `/app/...` exists on Windows/macOS. See comments in `packages/platform/system/file_storage_providers.yaml`.
2. **model_config: {}** breaks inheritance - omit the section entirely
3. **Circular references** between ecosystems will fail seeding
4. **Rate limits**: per_hour typical 20-50, per_day typically 10x
5. **Chunk settings**: min_chunk_size must be < chunk_size
6. **Memory importance**: Values < 0.3 subject to pruning

## Validation

Models validated during seeding:
- Provider exists and is enabled
- Model format matches provider conventions
- API key exists (for cloud providers)
- If invalid → agent disabled + DegradationState created

## Multi-Line Text

Use YAML pipe (`|`) for multi-line content:
```yaml
instructions: |
  Detailed instructions here.
  Multiple paragraphs supported.

  Blank lines preserved.
```
