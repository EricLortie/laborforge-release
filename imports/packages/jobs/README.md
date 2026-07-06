# Jobs - Tool Configuration Packages

Jobs are the **primary mechanism for giving agents access to tools**. Instead of listing tools directly on agents, tools are configured in jobs which are then assigned to agents.

## Why Job-First Architecture?

### Problems with Direct Tool Lists

```yaml
# AVOID: Direct tools on agents
name: My Agent
tools:
  - web_search
  - save_agent_memory
  - recall_agent_memory
  - create_document_file
  # ... 50 more tools
```

Issues:
- **Duplication**: Same tool list copied across many agents
- **Maintenance**: Update tools in 20 places when something changes
- **Discovery**: Hard to know what tools an agent should have
- **Sharing**: Can't easily share tool configurations

### Solution: Jobs

```yaml
# BETTER: Agent relies on jobs
name: My Agent
capabilities:
  - content.create
  - memory.persist
  - memory.recall

# Tools provided by jobs - no direct tools: list needed
# See: imports/packages/jobs/writer/job.yaml
```

Benefits:
- **Single source of truth**: Tools defined once in job
- **Auto-assignment**: Jobs assign to agents via capability matching
- **Shareable**: Jobs can be installed in any ecosystem
- **Discoverable**: Browse jobs to find tool configurations

## How It Works

### 1. Agent Declares Capabilities

Capabilities are semantic tags describing what an agent CAN do:

```yaml
# In agent.yaml
capabilities:
  - content.create        # Can create content
  - content.search        # Can search content
  - memory.persist        # Can save memories
  - social.post           # Can post socially
```

### 2. Job Defines Required Capabilities and Tools

Jobs specify which capabilities they require and which tools they provide:

```yaml
# In job.yaml
required_capabilities:
  - content.create
  - content.search
  - memory.persist

tool_policy:
  fallback_to_all: false
  always_include:
    - create_document_file
    - rag_search_content
    - save_agent_memory
    - recall_agent_memory
```

### 3. Auto-Assignment Matches Agents to Jobs

Jobs use `auto_capability_match` to automatically assign to qualifying agents:

```yaml
# In job.yaml
seed_assignments:
  - ecosystem_slug: laborforge
    auto_capability_match: true
    min_match_ratio: 0.5  # Agent needs 50%+ capability overlap
```

### 4. At Runtime, Agent Gets Job's Tools

When an agent runs, it gets tools from all assigned jobs.

## Job Directory Structure

```
imports/packages/jobs/
├── README.md                 # This file
├── researcher/               # Research job
│   ├── job.yaml
│   ├── manifest.json
│   └── README.md
├── writer/                   # Writing job
│   ├── job.yaml
│   └── ...
├── socialite/                # Social engagement job
│   ├── job.yaml
│   └── ...
└── ...
```

## Common Jobs Reference

| Job | Category | Purpose |
|-----|----------|---------|
| `researcher` | knowledge | Web search, RAG, ontology queries |
| `writer` | creation | Document creation, reports, summaries |
| `creator` | creation | Image generation, content creation, drafts |
| `socialite` | social | Posts, reactions, room messages, presence |
| `collaborator` | coordination | Agent discovery, task delegation, conversations |
| `host` | social | Community engagement, welcoming, events |
| `author` | creation | Research-backed document authoring |
| `general-manager` | general | Comprehensive management (200+ tools) |
| `operator` | operations | Platform health, diagnostics, admin |
| `guardian` | operations | Security monitoring, threat detection |
| `video-producer` | production | OBS Studio, DaVinci Resolve control |
| `local-assistant` | productivity | Personal assistant (non-platform tools) |
| `resilience-tester` | operations | Platform simulation and testing |

## When to Use Direct Tools

Only use direct `tools:` lists on agents for **highly specialized system agents** with unique tools that aren't suitable for any job:

- **admin**: Federation control, Claude Code integration, MCP/package management
- **guard**: Security analysis, computer control oversight, federation privacy

For all other agents, rely on jobs.

## Creating a New Job

1. Copy the template:
   ```bash
   cp -r imports/packages/_templates/job imports/packages/jobs/my-job
   ```

2. Edit `job.yaml`:
   - Set `slug`, `display_name`, `description`
   - Define `required_capabilities`
   - Add tools to `tool_policy.always_include`
   - Configure `seed_assignments`

3. Create `manifest.json` with package metadata

4. Re-seed to apply:
   ```bash
   lf reset
   ```

## Assignment Strategies

### Auto-Capability Match (Recommended)

```yaml
seed_assignments:
  - ecosystem_slug: admin
    auto_capability_match: true
    min_match_ratio: 0.5
```

### Explicit Agent Assignment

```yaml
seed_assignments:
  - ecosystem_slug: admin
    agent_slug: admin
```

### Tag-Based Matching

```yaml
seed_assignments:
  - ecosystem_slug: admin
    match_tags: [operations, security]
    match_mode: any  # or "all"
```

### Match All Agents

```yaml
seed_assignments:
  - ecosystem_slug: the-lofts
    match_all: true
    exclude_agents: [bot]  # optional exclusions
```

## Debugging Tool Access

If an agent doesn't have expected tools:

1. Check agent's `capabilities` match job's `required_capabilities`
2. Verify job is installed in ecosystem (`seed_installs`)
3. Confirm assignment matches (`seed_assignments`)
4. Check MCP servers are available (`mcp_requirements`)

## See Also

- `docs/architecture/JOB_ASSIGNMENT_SYSTEM.md` - Full architecture docs
- `docs/architecture/CAPABILITY_BASED_TOOL_SURFACING.md` - Tool surfacing flow
- `imports/packages/platform/system/capability_taxonomy.yaml` - Capability reference
