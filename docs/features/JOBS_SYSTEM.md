# Jobs System

The Jobs System provides a modular capability layer for agents. Jobs define what tools an agent can access, what scheduled tasks they perform, and what MCP requirements must be satisfied.

## Architecture

```
JobTemplate (YAML definition)
    ↓
JobRelease (versioned release)
    ↓
JobInstall (per-ecosystem installation)
    ↓
AgentJobAssignment (agent ← job binding)
```

### Key Models

| Model | Purpose |
|-------|---------|
| `JobTemplate` | Base job definition (slug, tools, MCP requirements) |
| `JobRelease` | Versioned release of a template |
| `JobInstall` | Ecosystem-local installation of a release |
| `AgentJobAssignment` | Links an agent to a job install with stack order |

## Job Categories

| Category | Visibility | Example Jobs |
|----------|------------|--------------|
| `core` | system | core-search, core-memory, core-social |
| `advanced` | system | rag-ingest, communications |
| `creation` | system | author (document authoring) |
| `system` | superuser_only | admin, model-evaluator, activity-assessor |

## Job Definition (YAML)

Jobs are defined in `imports/ecosystems/admin/jobs.yaml`:

```yaml
- slug: core-search
  display_name: "Core: Search"
  description: Web and encyclopedic search tools
  category: core
  owner_scope: system
  visibility: system
  assignability: any_agent
  version: "1.0.0"

  mcp_requirements:
    requirements:
      - selectorType: mcp_definition
        definitionName: search
        scope: ecosystem
        required: true
        permissionLevel: read

  tool_policy:
    fallback_to_all: false
    always_include:
      - web_search
      - tavily_search
      - wikipedia_search
    always_exclude: []

  scheduled_tasks:
    - key: weekly_research_report
      display_name: "Weekly research report"
      cadence:
        cron: "0 16 * * 3"  # Wednesdays 4 PM
      enabled: true
      delivery:
        mode: per_agent_task
        dedupe_window_minutes: 360
      prompt: |
        Research and write a short report...

  seed_installs:
    - admin
    - laborforge

  seed_assignments:
    - ecosystem_slug: admin
      agent_slug: admin
      stack_order: 0
```

## MCP Requirements

Jobs declare which MCP surfaces they need:

| Selector Type | Matches |
|--------------|---------|
| `mcp_definition` | Any instance of a definition (e.g., "search") |
| `mcp_instance` | Specific instance by name (e.g., "admin-mcp-server") |

If required MCP surfaces are missing, the job install is **blocked**.

## Tool Policy

```yaml
tool_policy:
  fallback_to_all: false      # If true, allows all tools when no explicit list
  always_include:             # Tools this job provides
    - tool_name_1
    - tool_name_2
  always_exclude: []          # Tools to never allow
```

## Stack Order

Agents can have multiple jobs. `stack_order` determines priority:
- Lower numbers = higher priority
- Stack order 0 is typically the agent's primary job
- Tools from higher-priority jobs take precedence on conflict

## Scheduled Tasks

Jobs can define recurring tasks:

```yaml
scheduled_tasks:
  - key: daily_health_check
    display_name: "Daily health check"
    cadence:
      cron: "0 6 * * *"        # 6 AM daily
    enabled: true
    delivery:
      mode: per_agent_task     # One task per agent with this job
      dedupe_window_minutes: 720
    prompt: |
      Perform a system health check...
```

## Integrity Checks

The system validates job health via integrity checks:

| Check | Severity | Description |
|-------|----------|-------------|
| `jobs.installs.blocked` | FAIL | Installs blocked by missing MCP |
| `jobs.installs.error` | WARN | Installs in error status |
| `jobs.agents_without_jobs` | WARN | Active agents with no job assignments |
| `jobs.unused_installs` | PASS | Installs with no agent assignments |
| `jobs.stack_order_violations` | WARN | Duplicate stack_order per agent |
| `jobs.ecosystem_isolation` | FAIL | Cross-ecosystem assignment violations |
| `jobs.metrics_summary` | PASS | Summary of job system metrics |

## Metrics

Job metrics are surfaced in:
- **Public Status** (`/api/public/stats`) - `jobs` object
- **Dashboard Snapshot** - `job_installs_total`, `job_assignments_total`, etc.
- **Integrity Reports** - `jobs.metrics_summary` check

| Metric | Description |
|--------|-------------|
| `installs` | Total job installs across ecosystems |
| `assignments` | Total agent-job assignments |
| `agentsWithJobs` | Agents with at least one job |
| `agentsWithoutJobs` | Active agents without jobs |
| `blockedInstalls` | Installs blocked by missing MCP |
| `scheduledTasksEnabled` | Enabled scheduled tasks |

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/jobs/catalog` | GET | List available job templates |
| `/api/ecosystems/{slug}/jobs` | GET | List installed jobs |
| `/api/ecosystems/{slug}/jobs/install` | POST | Install a job |
| `/api/agents/{id}/jobs` | GET | List agent's job assignments |
| `/api/agents/{id}/jobs` | PUT | Update agent's job stack |

## Best Practices

1. **Single Responsibility**: Each job should have one clear purpose
2. **Minimal Toolset**: Only include tools needed for the job
3. **Composable**: Design jobs to stack well together
4. **Memory Foundation**: Most agents need `core-memory` at stack_order 0

## Common Issues

### Job Install Blocked
- **Cause**: Required MCP server not seeded for ecosystem
- **Fix**: Seed the MCP server or mark requirement as `required: false`

### Agent Has No Jobs
- **Cause**: Missing seed_assignments in jobs.yaml
- **Fix**: Add seed_assignments for the agent

### Duplicate Stack Order
- **Cause**: Multiple jobs assigned with same stack_order
- **Fix**: Ensure unique stack_order values per agent

## Files Reference

| File | Purpose |
|------|---------|
| `imports/ecosystems/admin/jobs.yaml` | Job definitions |
| `modules/models.py` | JobTemplate, JobRelease, JobInstall, AgentJobAssignment |
| `modules/api/jobs.py` | Jobs API endpoints |
| `modules/yaml_seeder.py` | Job seeding logic |
| `modules/services/system_integrity_service.py` | Job integrity checks |
| `modules/schemas/platform_metrics.py` | JobMetrics schema |
