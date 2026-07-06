# Job Assignment System

## Overview

The Job Assignment System enables scalable, dynamic assignment of jobs to agents using pattern-based matching. Instead of explicitly listing every agent-job pair, jobs can specify matching criteria (tags, capabilities, agent types) to automatically assign to qualifying agents.

## Architecture

### Data Model

```
JobTemplate (the "app" definition)
    ↓ versioned
JobRelease (immutable snapshot)
    ↓ installed in
JobInstall (per-ecosystem installation)
    ↓ assigned to
AgentJobAssignment (agent + stack_order)
```

| Table | Purpose |
|-------|---------|
| `job_templates` | Reusable job definitions with MCP requirements, tool policies |
| `job_releases` | Immutable versioned snapshots (prevents breaking changes) |
| `job_installs` | Per-ecosystem installations with optional overrides |
| `agent_job_assignments` | Links agents to installs with stack ordering |

### Key Concepts

**Owner Scope**: Who "owns" the job template
- `system`: Platform-wide job, `owner_ecosystem_id = NULL`
- `ecosystem`: Ecosystem-specific job, owned by specific ecosystem

**Seed Installs**: Where the job gets installed
- List of ecosystem slugs that receive the job during seeding

**Seed Assignments**: Which agents get the job
- Supports explicit references or pattern-based matching

## Assignment Strategies

### 1. Auto-Capability Match (Recommended)

**The most powerful strategy.** Automatically matches agents based on overlap between their `capabilities` field and the job's `required_capabilities`. This eliminates the need to maintain separate tags or explicit lists.

```yaml
# In the job YAML, define required capabilities
required_capabilities:
  - workflow.trigger
  - workflow.status
  - memory.persist
  - memory.recall

seed_assignments:
  # Agents with ≥30% capability overlap automatically get this job
  - ecosystem_slug: admin
    auto_capability_match: true
    min_match_ratio: 0.3  # 30% overlap required (default: 0.5)

  # Require ALL capabilities (strict)
  - ecosystem_slug: laborforge
    auto_capability_match: true
    require_all: true  # Agent must have 100% of required capabilities
```

**How it works:**
1. Job defines `required_capabilities` (e.g., `workflow.trigger`, `memory.persist`)
2. Each agent's `capabilities` are compared against the requirements
3. Supports wildcard matching:
   - Agent `workflow.*` matches `workflow.trigger`
   - Required `memory.*` matches agent's `memory.persist`
   - Category `content` matches `content.read`, `content.analyze`, etc.
4. Agents meeting the threshold are assigned the job

**Parameters:**
- `min_match_ratio`: Fraction of required capabilities agent must have (0.0-1.0, default 0.5)
- `require_all`: If true, agent must have ALL required capabilities (overrides min_match_ratio)

### 2. Explicit Agent Assignment (Backward Compatible)

Direct reference to a specific agent:

```yaml
seed_assignments:
  - ecosystem_slug: admin
    agent_slug: admin
  - ecosystem_slug: laborforge
    agent_slug: the-manager
```

### 3. Match by Tags

Assign to agents with matching tags (supplementary to capabilities):

```yaml
seed_assignments:
  # Match agents with ANY of these tags (OR)
  - ecosystem_slug: admin
    match_tags: [operations, governance, coordination]
    match_mode: any  # default

  # Match agents with ALL of these tags (AND)
  - ecosystem_slug: laborforge
    match_tags: [executive, strategy]
    match_mode: all
```

### 4. Match by Explicit Capabilities

Assign to agents with specific capabilities (when you need fine-grained control):

```yaml
seed_assignments:
  - ecosystem_slug: admin
    match_capabilities: [workflow.trigger, workflow.status]
    match_mode: any
```

### 5. Match All Agents in Ecosystem

Assign to all enabled agents in an ecosystem:

```yaml
seed_assignments:
  - ecosystem_slug: the-lofts
    match_all: true
    exclude_agents: [curator, bot]  # Optional exclusion list
```

### 6. Match System Agents Only

Assign only to agents with `is_platform_agent = true`:

```yaml
seed_assignments:
  - ecosystem_slug: admin
    match_system_agents: true
```

### 7. Match Non-System Agents Only

Assign only to agents with `is_platform_agent = false`:

```yaml
seed_assignments:
  - ecosystem_slug: laborforge
    match_non_system_agents: true
```

## Capability-Based Matching (Recommended)

The `auto_capability_match` strategy is the most powerful and scalable approach. It leverages the existing capability taxonomy to automatically match agents to jobs based on what they can do.

### How Capability Matching Works

```
Job: coordinator
  required_capabilities:
    - workflow.trigger
    - workflow.status
    - memory.persist
    - memory.recall

Agent: orchestrator
  capabilities:
    - workflow.*        ← Wildcard: matches workflow.trigger AND workflow.status
    - memory.persist    ← Exact match
    - memory.recall     ← Exact match

Match Result: 4/4 = 100% → ASSIGNED (exceeds min_match_ratio)
```

### Wildcard Support

The capability matcher supports four types of matching:

| Pattern | Example | Matches |
|---------|---------|---------|
| **Exact** | `workflow.trigger` == `workflow.trigger` | Single capability |
| **Agent wildcard** | Agent has `workflow.*` | All `workflow.{action}` capabilities |
| **Required wildcard** | Job requires `memory.*` | Any agent with `memory.{action}` |
| **Category** | Job requires `content` | Any agent with `content.{action}` |

### Best Practices for Auto-Capability Match

1. **Define meaningful `required_capabilities`** on jobs:
   ```yaml
   required_capabilities:
     - content.create
     - content.search
     - memory.persist
   ```

2. **Use wildcards on agents** for broad capabilities:
   ```yaml
   capabilities:
     - workflow.*      # Can use all workflow tools
     - content.read    # Can only read content
     - content.search  # Can search content
   ```

3. **Set appropriate `min_match_ratio`**:
   - `0.25` - Loose: agents with ¼ of capabilities qualify
   - `0.5` - Default: agents with ½ of capabilities qualify
   - `0.75` - Strict: agents with ¾ of capabilities qualify
   - `require_all: true` - Strictest: all capabilities required

4. **Prefer auto_capability_match over tags** when:
   - Job functionality aligns with capability taxonomy
   - You want automatic assignment as capabilities evolve
   - Agents are defined by what they can do, not organizational labels

## Agent Tags (Supplementary)

Tags provide organizational/semantic grouping supplementary to capabilities. Use tags when:
- Capabilities don't capture the nuance (e.g., "executive" vs "specialist")
- You need ecosystem affiliation labels
- You want human-readable categorization

### Tag Taxonomy

Tags are defined in `imports/packages/platform/system/agent_tag_taxonomy.yaml`.

**Functional Categories** (what the agent does):
| Tag | Description | Examples |
|-----|-------------|----------|
| `operations` | Platform operations, health monitoring | admin, resilience-engineer |
| `governance` | Policy, compliance, oversight | guard, ethicist, auditor |
| `coordination` | Task orchestration, delegation | orchestrator, the-manager |
| `analysis` | Data analysis, pattern recognition | the-analyst, summarizer |
| `research` | Information gathering, discovery | researcher, curator |
| `content` | Content creation, documentation | archivist, the-editor |
| `social` | Community, relationship building | the-host, the-connector |
| `creative` | Art, design, creative expression | the-designer, the-gallerist |
| `strategy` | Planning, business development | the-strategist, the-dealmaker |
| `technical` | Implementation, debugging | the-technician |

**Ecosystem Affiliation**:
- `admin` - Admin ecosystem agents
- `laborforge` - LaborForge ecosystem agents
- `the-lofts` - The Lofts ecosystem agents
- `platform` - Cross-ecosystem system agents

**Role Types**:
- `executive` - Leadership and decision-making
- `specialist` - Domain expertise
- `facilitator` - Enables other agents/users
- `guardian` - Security, compliance
- `creator` - Produces content/artifacts

### Adding Tags to Agents

In agent YAML files (`imports/packages/agents/*/agent.yaml`):

```yaml
name: The Manager
slug: the-manager
# ... other fields ...

tags:
  - executive
  - strategy
  - governance
  - laborforge
```

## Example: Converting Explicit to Capability-Based

**Before (explicit enumeration - 18 assignments):**
```yaml
seed_assignments:
  - ecosystem_slug: admin
    agent_slug: admin
  - ecosystem_slug: admin
    agent_slug: orchestrator
  - ecosystem_slug: admin
    agent_slug: moderator
  # ... 15 more explicit assignments
```

**After (auto-capability - 3 rules, dynamic):**
```yaml
# Define what capabilities this job requires
required_capabilities:
  - workflow.trigger
  - workflow.status
  - memory.persist
  - memory.recall

seed_assignments:
  # Agents with ≥30% capability overlap qualify
  - ecosystem_slug: admin
    auto_capability_match: true
    min_match_ratio: 0.3

  - ecosystem_slug: laborforge
    auto_capability_match: true
    min_match_ratio: 0.3

  - ecosystem_slug: the-lofts
    auto_capability_match: true
    min_match_ratio: 0.3
```

**Why this is better:**
- No maintenance burden when adding new agents
- Agents automatically qualify based on their capabilities
- Capability definitions are already maintained in the capability taxonomy
- Self-documenting: job requirements are explicit

## Job YAML Structure

Complete example with pattern-based assignment:

```yaml
# Job metadata
slug: coordinator
display_name: "Coordinator"
description: >
  Manage tasks, workflows, and collaboration between agents.
category: operations
version: "2.1.0"
owner_scope: system
visibility: system
assignability: any_agent
is_published: true

# Capabilities this job provides (for documentation/matching)
required_capabilities:
  - workflow.trigger
  - workflow.status
  - memory.persist

# MCP server requirements
mcp_requirements:
  requirements:
    - selectorType: mcp_definition
      definitionName: workflow
      scope: ecosystem
      required: true
      permissionLevel: write

# Tool policy
tool_policy:
  fallback_to_all: false
  always_include:
    - create_agent_task
    - trigger_workflow
  always_exclude: []

# Which ecosystems get this job
seed_installs:
  - admin
  - laborforge
  - the-lofts

# Auto-capability based assignment (recommended)
seed_assignments:
  # Agents matching ≥50% of required_capabilities qualify
  - ecosystem_slug: admin
    auto_capability_match: true
    min_match_ratio: 0.5

  - ecosystem_slug: laborforge
    auto_capability_match: true
    min_match_ratio: 0.5

  - ecosystem_slug: the-lofts
    auto_capability_match: true
    min_match_ratio: 0.5
```

## Resolution Order

When multiple assignment rules match the same agent, the first match wins:

1. Assignments are processed in order from the YAML
2. Each agent is assigned only once (deduplicated)
3. Explicit `agent_slug` matches are processed before pattern matches

## Exclusions

Use `exclude_agents` to prevent specific agents from matching:

```yaml
seed_assignments:
  - ecosystem_slug: admin
    match_all: true
    exclude_agents:
      - curator      # Internal-only agent
      - bot          # Utility agent
      - guard        # Security agent - different job stack
```

## Debugging

### Check Assigned Agents

```sql
SELECT
  a.slug as agent_slug,
  e.slug as ecosystem_slug,
  jt.slug as job_slug,
  aja.stack_order
FROM agent_job_assignments aja
JOIN agents a ON aja.agent_id = a.id
JOIN ecosystems e ON a.ecosystem_id = e.id
JOIN job_installs ji ON aja.job_install_id = ji.id
JOIN job_releases jr ON ji.release_id = jr.id
JOIN job_templates jt ON jr.template_id = jt.id
WHERE jt.slug = 'coordinator'
ORDER BY e.slug, aja.stack_order;
```

### View Agent Tags

```sql
SELECT slug, name, tags
FROM agents
WHERE ecosystem_id = 1
ORDER BY slug;
```

### Seeding Logs

Pattern-based resolution is logged at DEBUG level:

```
Job 'coordinator': match_tags=['operations', 'governance'] (mode=any) in admin -> 8 agents
Job 'coordinator': match_all in the-lofts -> 7 agents
```

## Best Practices

### 1. Prefer Auto-Capability Match

For most jobs, auto_capability_match is the most maintainable approach:

```yaml
# Job defines what capabilities it requires
required_capabilities:
  - workflow.trigger
  - content.create
  - memory.persist

# Agents automatically qualify based on their capabilities
seed_assignments:
  - ecosystem_slug: admin
    auto_capability_match: true
    min_match_ratio: 0.3
```

### 2. Use Tags for Organizational Context

Tags complement capabilities when you need semantic/organizational grouping:

```yaml
seed_assignments:
  # First, capability-based for functional match
  - ecosystem_slug: laborforge
    auto_capability_match: true
    min_match_ratio: 0.5

  # Then, tag-based for specific roles
  - ecosystem_slug: laborforge
    match_tags: [executive]
    match_mode: any
```

### 3. Combine Strategies Thoughtfully

Mix strategies when needed, but avoid over-complication:

```yaml
seed_assignments:
  # Always include the lead agent (explicit)
  - ecosystem_slug: admin
    agent_slug: admin

  # Capability-based for the rest
  - ecosystem_slug: admin
    auto_capability_match: true
    min_match_ratio: 0.3
    exclude_agents: [admin]  # Already explicitly assigned
```

### 4. Use Exclusions Sparingly

Only exclude agents that truly shouldn't have the job:

```yaml
# Good: exclude security-focused agent from social jobs
exclude_agents: [guard]

# Bad: excluding half the ecosystem defeats the purpose
exclude_agents: [agent1, agent2, agent3, agent4, agent5]
```

### 4. Document Tag Usage

Keep `agent_tag_taxonomy.yaml` updated as new tags are added.

## Migration Guide

To convert existing explicit assignments to capability-based:

1. **Define required_capabilities**: Add capabilities that align with the job's purpose
2. **Check agent capabilities**: Ensure agents have appropriate capabilities defined
3. **Use auto_capability_match**: Replace explicit lists with capability-based matching
4. **Set min_match_ratio**: Start with 0.3 (loose) and tighten if too many agents match
5. **Test**: Run seeding and verify correct assignments
6. **Validate**: Check assignment count matches expectations

```bash
# Count assignments per job before/after
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from sqlalchemy import text

db = SessionLocal()
result = db.execute(text('''
  SELECT jt.slug, COUNT(aja.id) as assignments
  FROM job_templates jt
  LEFT JOIN job_releases jr ON jr.template_id = jt.id
  LEFT JOIN job_installs ji ON ji.release_id = jr.id
  LEFT JOIN agent_job_assignments aja ON aja.job_install_id = ji.id
  GROUP BY jt.slug
  ORDER BY assignments DESC
'''))
for row in result:
  print(f'{row[0]}: {row[1]} assignments')
db.close()
"
```

## Related Files

| File | Purpose |
|------|---------|
| `modules/yaml_seeder.py` | Pattern resolution in `_resolve_job_assignments()`, `_match_capability()` |
| `modules/models.py` | Job tables: `JobTemplate`, `JobInstall`, `AgentJobAssignment` |
| `imports/packages/jobs/*/job.yaml` | Job definitions with `required_capabilities` |
| `imports/packages/agents/*/agent.yaml` | Agent `capabilities` and `tags` |
| `imports/packages/platform/system/capability_taxonomy.yaml` | Capability taxonomy (13 categories, 50+ actions) |
| `imports/packages/platform/system/agent_tag_taxonomy.yaml` | Tag taxonomy (supplementary) |
