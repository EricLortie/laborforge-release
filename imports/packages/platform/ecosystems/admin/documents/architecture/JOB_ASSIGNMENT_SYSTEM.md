# Job Assignment System
## Capability-Based Dynamic Job Assignment

**Version**: 2.0.0
**Audience:** Operators + Admin Agent  
**Status:** Shipped reference  
**Last Updated:** June 2026


---

## Overview

Jobs define what agents can do - their tools, workflows, and scheduled tasks. The Job Assignment System automatically matches agents to jobs based on their **capabilities**, eliminating manual assignment maintenance.

**Key Principle**: Define what the job requires, let the system find agents who can do it.

---

## How It Works

### Capability-Based Matching

```yaml
# Job defines required capabilities
required_capabilities:
  - workflow.trigger
  - workflow.status
  - memory.persist
  - memory.recall

# Assignment uses auto-capability matching
seed_assignments:
  - ecosystem_slug: admin
    auto_capability_match: true
    min_match_ratio: 0.3  # 30% overlap required
```

An agent with `capabilities: [workflow.*, memory.*]` would match 100% and be assigned.

### Wildcard Support

| Pattern | Example | Matches |
|---------|---------|---------|
| **Exact** | `workflow.trigger` == `workflow.trigger` | Single capability |
| **Agent wildcard** | Agent has `workflow.*` | All `workflow.{action}` |
| **Required wildcard** | Job requires `memory.*` | Any agent with `memory.{action}` |
| **Category** | Job requires `content` | Any agent with `content.{action}` |

---

## Assignment Strategies

### 1. Auto-Capability Match (Recommended)

```yaml
seed_assignments:
  - ecosystem_slug: admin
    auto_capability_match: true
    min_match_ratio: 0.5  # Default

  # Strict mode: require ALL capabilities
  - ecosystem_slug: laborforge
    auto_capability_match: true
    require_all: true
```

### 2. Explicit Agent

```yaml
seed_assignments:
  - ecosystem_slug: admin
    agent_slug: admin
```

### 3. Tag-Based (Supplementary)

```yaml
seed_assignments:
  - ecosystem_slug: admin
    match_tags: [operations, governance]
    match_mode: any  # or "all"
```

### 4. Match All Agents

```yaml
seed_assignments:
  - ecosystem_slug: the-lofts
    match_all: true
    exclude_agents: [bot]
```

---

## Job Structure

```yaml
slug: coordinator
display_name: "Coordinator"
category: operations
version: "2.1.0"

# What capabilities this job requires
required_capabilities:
  - workflow.trigger
  - workflow.status
  - memory.persist

# MCP servers needed
mcp_requirements:
  requirements:
    - selectorType: mcp_definition
      definitionName: workflow
      scope: ecosystem
      required: true

# Tools always available with this job
tool_policy:
  always_include:
    - create_agent_task
    - trigger_workflow

# Where to install
seed_installs:
  - admin
  - laborforge

# Who gets it (auto-matched)
seed_assignments:
  - ecosystem_slug: admin
    auto_capability_match: true
    min_match_ratio: 0.3
```

---

## min_match_ratio Guidelines

| Ratio | Use Case |
|-------|----------|
| `0.25` | Loose matching - agents with basic overlap |
| `0.5` | Default - balanced matching |
| `0.75` | Strict - agents with most capabilities |
| `require_all: true` | Strictest - all capabilities required |

---

## Data Model

```
JobTemplate (the "app" definition)
    ↓ versioned
JobRelease (immutable snapshot)
    ↓ installed in
JobInstall (per-ecosystem installation)
    ↓ assigned to
AgentJobAssignment (agent + stack_order)
```

---

## Debugging

### Check Agent Capabilities

```python
from modules.models import Agent
agents = db.query(Agent).filter(
    Agent.ecosystem_id == 1,
    Agent.enabled == True
).all()
for a in agents:
    print(f"{a.slug}: {a.capabilities}")
```

### Check Job Assignments

```sql
SELECT a.slug, jt.slug as job, aja.stack_order
FROM agent_job_assignments aja
JOIN agents a ON aja.agent_id = a.id
JOIN job_installs ji ON aja.job_install_id = ji.id
JOIN job_releases jr ON ji.release_id = jr.id
JOIN job_templates jt ON jr.template_id = jt.id
WHERE a.ecosystem_id = 1
ORDER BY a.slug, aja.stack_order;
```

---

## Best Practices

1. **Prefer auto_capability_match** for most jobs
2. **Define meaningful required_capabilities** aligned with capability taxonomy
3. **Use tags for organizational context** (executive, specialist) when capabilities don't capture nuance
4. **Start with lower min_match_ratio** (0.3) and tighten if too many agents match
5. **Use exclude_agents sparingly** - prefer capability filtering

---

## Documentation

Full technical documentation: `docs/architecture/JOB_ASSIGNMENT_SYSTEM.md`
Capability taxonomy: `imports/packages/platform/system/capability_taxonomy.yaml`
