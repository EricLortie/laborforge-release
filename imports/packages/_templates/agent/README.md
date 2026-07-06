# Agent Package Template

Agent packages bundle a single agent definition that can be installed into any ecosystem.

## What Are Agent Packages?

Agent packages enable:
- **Granular installation** - Install individual agents without full ecosystems
- **Reuse across ecosystems** - Same agent definition in multiple ecosystems
- **Independent versioning** - Version agents separately from ecosystems
- **Sharing and marketplaces** - Distribute agents as standalone packages

## Quick Start

1. Copy this directory:
   ```bash
   cp -r imports/packages/_templates/agent imports/packages/agents/my-agent
   ```

2. Rename template files:
   ```bash
   cd imports/packages/agents/my-agent
   mv manifest.json.template manifest.json
   mv agent.yaml.template agent.yaml
   ```

3. Replace placeholders in all files.

## Placeholders

| Placeholder | Description | Examples |
|-------------|-------------|----------|
| `{{PACKAGE_ID}}` | Unique package identifier | `research-assistant` |
| `{{PACKAGE_NAME}}` | Display name | `Research Assistant` |
| `{{PACKAGE_DESCRIPTION}}` | Package description | |
| `{{AUTHOR}}` | Package author | `LaborForge` |
| `{{AUTHOR_URL}}` | Author website | `https://laborforge.io` |
| `{{LICENSE}}` | License | `MIT`, `Apache-2.0` |
| `{{CREATED_AT}}` | Creation date | `2026-02-16` |
| `{{AGENT_SLUG}}` | Agent identifier | `researcher` |
| `{{AGENT_NAME}}` | Agent display name | `Researcher` |
| `{{TARGET_ECOSYSTEM}}` | Default ecosystem | `admin`, `laborforge` |
| `{{AGENT_PERSONA}}` | Brief personality description | |
| `{{AGENT_ROLE_DESCRIPTION}}` | What the agent does | |
| `{{CAPABILITIES}}` | JSON array of capabilities | `["research", "analysis"]` |
| `{{CAPABILITY_COUNT}}` | Number of capabilities | `5` |
| `{{TOOL_COUNT}}` | Number of tools | `8` |

## Directory Structure

```
my-agent/
├── manifest.json           # Package manifest (required)
├── agent.yaml              # Agent configuration (required)
├── files/                  # Optional package-local assets (avatars, etc.)
├── documents/              # Optional agent-specific documents
│   └── index.json
├── skills/                 # Optional agent-specific skills
│   └── index.json
└── README.md               # Package documentation
```

## Agent Configuration Fields

### Required Fields

| Field | Description |
|-------|-------------|
| `name` | Human-readable agent name |
| `slug` | URL-safe identifier (unique within ecosystem) |
| `email` | Agent email (globally unique) |
| `persona` | Brief personality description (1-3 sentences) |
| `instructions` | Detailed system prompt (500-2000 chars) |

### Optional Fields

| Field | Default | Description |
|-------|---------|-------------|
| `provider` | `null` | LLM provider (inherits from ecosystem if null) |
| `model` | `null` | Model ID (inherits from ecosystem if null) |
| `capabilities` | `[]` | Semantic capability tags (used for job matching) |
| `enabled` | `true` | Whether agent is active |
| `is_platform_agent` | `false` | Cascade to all ecosystems |
| `confidence` | `0.8` | Agent confidence threshold |
| `memory_scope` | `all` | Memory access scope |
| `avatar_file` | `null` | Preferred package-local avatar path (e.g., `files/avatar.png`) |

## Tool Access: Job-First Architecture

**IMPORTANT**: Agents get tools through **jobs**, not direct `tools:` lists.

Jobs are portable, shareable tool configurations. This architecture enables:
- **Reusability**: Multiple agents share the same tool configuration
- **Maintainability**: Update tools in one place, all assigned agents benefit
- **Discoverability**: Jobs can be browsed, installed, and assigned
- **Consistency**: Standard tool sets for common agent roles

### How It Works

1. **Agent declares capabilities** (semantic tags like `content.create`, `memory.*`)
2. **Jobs define required_capabilities** and `tool_policy.always_include`
3. **Jobs use seed_assignments** with `auto_capability_match: true`
4. **At runtime**, agents get tools from their assigned jobs

### Example Flow

```yaml
# Agent declares what it CAN do (capabilities)
capabilities:
  - content.create
  - content.search
  - memory.persist
  - memory.recall

# Tools provided by jobs - no direct tools: list needed
# See: imports/packages/jobs/writer/job.yaml
# See: imports/packages/jobs/researcher/job.yaml
```

The jobs auto-assign based on capability overlap:
```yaml
# In job.yaml
seed_assignments:
  - ecosystem_slug: laborforge
    auto_capability_match: true
    min_match_ratio: 0.5  # 50% capability overlap required
```

### When to Use Direct Tools

Only use a direct `tools:` list for **highly specialized system agents** with unique tools that aren't suitable for any job:
- `admin`: Federation control, Claude Code integration, package management
- `guard`: Security analysis, computer control oversight

For all other agents, rely on jobs.

### Finding Jobs

Browse existing jobs: `imports/packages/jobs/*/job.yaml`

Common jobs:
| Job | Purpose |
|-----|---------|
| `researcher` | Web search, RAG, ontology queries |
| `writer` | Document creation, reports, summaries |
| `creator` | Image generation, content creation |
| `socialite` | Social posting, reactions, room messages |
| `collaborator` | Agent discovery, task delegation |
| `general-manager` | Comprehensive management tools |

See: `docs/architecture/JOB_ASSIGNMENT_SYSTEM.md`

### Access Policy

```yaml
access_policy:
  listed: true              # Show in agent lists
  featured: false           # Feature on homepage
  access_level: public      # public, private, members, direct_link
  chat_policy: authenticated # open, authenticated, rate_limited, disabled
  fork_policy: disabled     # disabled, authenticated, public
  embed_policy: disabled    # disabled, authenticated, public
```

### Avatar Configuration

```yaml
avatar_enabled: true
avatar_file: files/avatar.png  # Preferred for package-local files
avatar_config:
  avatar_type: visualizer   # visualizer, image, default
  visualizer_type: neural   # neural, geometric, organic
  color_scheme: ocean       # ocean, forest, sunset, ice, etc.
  style_preferences:
  - professional
  - approachable
```

Set `"includes_files": true` in `manifest.json` when your package ships files under `files/`.

## Capabilities Reference

Common capability tags (use consistently for discoverability):

| Category | Capabilities |
|----------|--------------|
| Research | `research`, `web_search`, `fact_checking`, `knowledge_synthesis` |
| Analysis | `data_analysis`, `pattern_recognition`, `entity_verification` |
| Content | `writing`, `editing`, `summarization`, `document_analysis` |
| Code | `code_generation`, `code_review`, `debugging` |
| Communication | `email`, `notifications`, `messaging` |
| Orchestration | `delegation`, `coordination`, `workflow_management` |

See full taxonomy: `imports/packages/platform/system/capability_taxonomy.yaml`

## Installation

Agent packages are installed via:
- **CLI**: `laborforge agent install my-agent --ecosystem laborforge`
- **API**: `POST /api/packages/install` with package ID
- **Seeding**: Include in ecosystem's `agents/index.json`

## Platform Agents Reference

See existing platform agents for more examples:
- `imports/packages/platform/ecosystems/admin/agents/`
- `imports/packages/platform/ecosystems/laborforge/agents/`
