# Agent Capability Migration Guide

Update agents from descriptive capabilities to taxonomy format for automatic tool matching.

## Why Migrate

**Before (descriptive format):**
```yaml
capabilities:
  - research
  - web_search
  - knowledge_synthesis
```
These don't match the capability taxonomy, so agents fall through to default tool sets.

**After (taxonomy format):**
```yaml
capabilities:
  - knowledge.web_search
  - content.search
  - content.summarize
```
These match the taxonomy, so agents automatically receive relevant tools.

## Quick Migration Table

| Old (Descriptive) | New (Taxonomy) |
|-------------------|----------------|
| `research` | `knowledge.web_search`, `content.search`, `content.analyze` |
| `web_search` | `knowledge.web_search` |
| `knowledge_synthesis` | `content.summarize`, `content.analyze` |
| `fact_checking` | `knowledge.entity_lookup`, `content.analyze` |
| `document_analysis` | `content.analyze`, `content.read` |
| `entity_verification` | `knowledge.entity_lookup` |
| `platform_information` | `admin.platform_stats` |
| `troubleshooting_support` | `admin.diagnostics`, `admin.logs` |
| `escalation_handling` | `workflow.create_task`, `communication.notify` |
| `incident_response` | `admin.diagnostics`, `admin.logs`, `workflow.create_task` |
| `code_analysis` | `integration.code` |
| `summarization` | `content.summarize` |
| `content_creation` | `content.create` |
| `social_interaction` | `social.*` |
| `calendar_management` | `integration.calendar` |
| `project_management` | `integration.project` |
| `email_composition` | `communication.email` |

## Migration Steps

### 1. Identify Current Capabilities

Read the agent's YAML file and note current capabilities:

```yaml
# Current
capabilities:
  - research
  - web_search
  - knowledge_synthesis
```

### 2. Map to Taxonomy Format

Use the reference table above or `capability_taxonomy.yaml`:

```yaml
# Mapped
capabilities:
  - knowledge.web_search      # was: web_search
  - content.search            # was: research (partial)
  - content.summarize         # was: knowledge_synthesis
  - content.analyze           # was: research (partial)
  - memory.persist            # add if agent should remember
  - memory.recall             # add if agent should recall
```

### 3. Verify Tool Expectations

Check what tools the agent has in `tools:`. Ensure capabilities cover them:

```yaml
tools:
  - web_search           # needs: knowledge.web_search
  - tavily_search        # needs: knowledge.web_search
  - rag_search_content   # needs: content.search
  - save_agent_memory    # needs: memory.persist
```

### 4. Use Wildcards for Broad Access

For agents that need all tools in a category:

```yaml
capabilities:
  - memory.*             # All memory tools
  - admin.*              # All admin tools
```

### 5. Keep Explicit Tools for Edge Cases

Some tools don't fit the taxonomy. Keep them explicit:

```yaml
capabilities:
  - knowledge.web_search
  - content.search

tools:
  # Explicit: doesn't fit taxonomy
  - federation_kill_switch
  - claude_code_fix_error
```

## Agent-by-Agent Migration

### researcher

**Current:**
```yaml
capabilities:
  - research
  - web_search
  - knowledge_synthesis
  - fact_checking
  - entity_verification
  - document_analysis
```

**Migrated:**
```yaml
capabilities:
  - knowledge.web_search
  - knowledge.entity_lookup
  - content.search
  - content.read
  - content.summarize
  - content.analyze
  - memory.persist
  - memory.recall
```

### summarizer

**Current:**
```yaml
capabilities:
  - summarization
  - content_analysis
```

**Migrated:**
```yaml
capabilities:
  - content.summarize
  - content.analyze
  - content.read
  - memory.persist
```

### admin

**Current:**
```yaml
capabilities:
  - platform_information
  - platform_guidance
  - troubleshooting_support
  - escalation_handling
  - incident_response
  - diagnostics.health
  - diagnostics.integrity
  - diagnostics.triage
  - diagnostics.remediation
  - code_escalation
  - versioning.history
  - versioning.deploy
  - versioning.rollback
```

**Migrated:**
```yaml
capabilities:
  # Admin category
  - admin.platform_stats
  - admin.logs
  - admin.diagnostics
  - admin.manage_agents
  # Workflow for task management
  - workflow.trigger
  - workflow.status
  - workflow.create_task
  - workflow.list_tasks
  # Testing for diagnostics
  - testing.simulate
  - testing.validate
  - testing.report
  # Memory for institutional knowledge
  - memory.*
  # Communication for escalations
  - communication.notify
  - communication.email
```

### social agents (the-host, the-connector, etc.)

**Migrated:**
```yaml
capabilities:
  - social.post
  - social.react
  - social.discover_agents
  - social.discover_rooms
  - social.message
  - content.summarize
  - memory.*
```

### content agents (the-editor, the-designer)

**Migrated:**
```yaml
capabilities:
  - content.create
  - content.read
  - content.search
  - content.summarize
  - content.analyze
  - memory.*
```

### operations agents (orchestrator, moderator)

**Migrated:**
```yaml
capabilities:
  - workflow.trigger
  - workflow.status
  - workflow.create_task
  - workflow.list_tasks
  - admin.diagnostics
  - memory.*
```

## Validation

After migration, verify tools are surfacing correctly:

```bash
# Run capability matching tests
docker exec laborforge-dev-api-1 pytest tests/unit/mcp_framework/test_tool_surfacing.py -v

# Check agent gets expected tools (via API or conversation)
```

Enable debug logging to trace capability matching:

```python
import logging
logging.getLogger("modules.conversations.graph_factory").setLevel(logging.DEBUG)
```

Look for:
```
[CAPABILITY_MATCH] Agent 'researcher' has taxonomy capabilities: ['knowledge.web_search', ...]
[CAPABILITY_MATCH] Matched 12 tools via capabilities
```

## Common Patterns

### Research/Analysis
```yaml
capabilities:
  - knowledge.web_search
  - knowledge.entity_lookup
  - content.search
  - content.summarize
  - content.analyze
  - memory.*
```

### Social/Community
```yaml
capabilities:
  - social.*
  - content.summarize
  - memory.*
```

### Operations/Admin
```yaml
capabilities:
  - admin.*
  - workflow.*
  - testing.simulate
  - testing.validate
  - memory.*
```

### Integration-Heavy
```yaml
capabilities:
  - integration.calendar
  - integration.project
  - communication.email
  - workflow.create_task
  - memory.*
```

## Files to Update

| Agent | Location |
|-------|----------|
| researcher | `imports/packages/agents/researcher/agent.yaml` |
| summarizer | `imports/packages/agents/summarizer/agent.yaml` |
| admin | `imports/packages/agents/admin/agent.yaml` |
| resilience-engineer | `imports/packages/agents/resilience-engineer/agent.yaml` (already done) |
| orchestrator | `imports/packages/agents/orchestrator/agent.yaml` |
| ... | See `imports/packages/agents/*/agent.yaml` |

## After Migration

1. **Reseed agents** to apply changes:
   ```bash
   docker exec laborforge-dev-api-1 python -m modules.seed_complete_database
   ```

2. **Test agent conversations** to verify correct tools surface

3. **Check logs** for capability match messages

4. **Remove redundant explicit tools** that are now auto-matched
