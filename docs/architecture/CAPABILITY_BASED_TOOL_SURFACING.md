# Capability-Based Tool Surfacing

How tools are selected and surfaced to agents based on capabilities and configuration status.

## Overview

Agents receive tools through a filtered pipeline:

1. **Configuration Filter** - Only tools from properly configured MCP servers (with required API keys/secrets)
2. **Capability Filter** - Only tools matching the agent's declared capabilities
3. **Explicit Tools** - Tools explicitly listed in the agent's `tools` array bypass capability matching

This ensures agents never see tools they can't use and only receive tools relevant to their role.

## How It Works

### Tool Flow

```
Agent Request
    │
    ▼
┌───────────────────────────────────────┐
│   1. Load all MCP tools               │
│      (from server instances)          │
└───────────────────────────────────────┘
    │
    ▼
┌───────────────────────────────────────┐
│   2. Filter by server configuration   │
│      - Check required_secrets         │
│      - Verify credentials exist       │
│      - Remove tools from              │
│        unconfigured servers           │
└───────────────────────────────────────┘
    │
    ▼
┌───────────────────────────────────────┐
│   3. Filter by agent capabilities     │
│      - Match agent.capabilities to    │
│        tool capabilities              │
│      - Support wildcard matching      │
│      - Include explicit tools[]       │
└───────────────────────────────────────┘
    │
    ▼
┌───────────────────────────────────────┐
│   4. Final tool set delivered         │
│      to agent                         │
└───────────────────────────────────────┘
```

### Configuration Checking

MCP servers can declare `required_secrets` in their definition. The system checks:

```yaml
# imports/packages/platform/system/mcp_server_definitions.yaml
- name: search
  required_secrets:
    - TAVILY_API_KEY
```

Before surfacing tools from this server, the system verifies:
1. The secret exists in the ecosystem's credential store
2. Or in the admin ecosystem (fallback)
3. Or as a system secret

If any required secret is missing, all tools from that server are hidden from the agent.

### Capability Matching

Agents declare capabilities using taxonomy format (`category.action`):

```yaml
# Agent YAML
capabilities:
  - knowledge.web_search    # Can use web search tools
  - content.summarize       # Can use summarization tools
  - memory.*                # Can use ALL memory tools (wildcard)
```

Tools expose their capabilities:

```yaml
# Tool definition or inference
capabilities:
  - knowledge.web_search
```

**Matching rules:**
- **Exact**: `content.summarize` matches `content.summarize`
- **Wildcard**: `content.*` matches `content.summarize`, `content.read`
- **Category**: `content` matches any `content.*`

## Capability Taxonomy

Standard capabilities are defined in `imports/packages/platform/system/capability_taxonomy.yaml`.

| Category | Actions | Description |
|----------|---------|-------------|
| `content` | `summarize`, `read`, `search`, `create`, `analyze` | Document operations |
| `memory` | `persist`, `recall`, `list`, `delete` | Agent long-term memory |
| `social` | `post`, `react`, `discover_agents`, `discover_rooms`, `message` | Platform social |
| `workflow` | `trigger`, `status`, `create_task`, `list_tasks` | Task management |
| `communication` | `notify`, `email`, `sms`, `call` | External comms |
| `knowledge` | `web_search`, `wikipedia`, `entity_lookup` | Information retrieval |
| `integration` | `calendar`, `project`, `crm`, `code` | External services |
| `admin` | `platform_stats`, `logs`, `diagnostics`, `manage_agents` | Administration |
| `testing` | `simulate`, `validate`, `report` | Simulation & testing |
| `presentation` | `direct`, `broker`, `broadcast` | Live agent view: viewport + activity stream, curated per audience (v1 producer; v0 substrate shipped) |

## Agent Configuration

### Recommended Pattern

Use taxonomy-format capabilities for automatic tool matching:

```yaml
name: Research Analyst
capabilities:
  - knowledge.web_search      # Gets Tavily/web search tools
  - content.search            # Gets RAG search tools
  - content.summarize         # Gets summarization tools
  - memory.persist            # Gets save_agent_memory
  - memory.recall             # Gets recall_agent_memory

# No tools[] needed - automatically matched from capabilities
```

### Explicit Tools Override

For precise control, add explicit tools. These always surface (if configured):

```yaml
name: Research Analyst
capabilities:
  - knowledge.web_search
  - content.search

# Explicit tools are always included
tools:
  - custom_internal_tool
  - special_workflow_trigger
```

### Hybrid Approach

Combine capability matching with explicit tools for special cases:

```yaml
name: Admin Agent
capabilities:
  - admin.diagnostics         # Auto-matches health tools
  - testing.simulate          # Auto-matches simulation tools
  - memory.*                  # All memory tools

# Plus explicit tools for edge cases
tools:
  - federation_kill_switch    # Explicit: critical tool
  - claude_code_fix_error     # Explicit: special integration
```

## Common Capability Patterns

### Research Agent
```yaml
capabilities:
  - knowledge.web_search
  - knowledge.entity_lookup
  - content.search
  - content.summarize
  - content.analyze
  - memory.persist
  - memory.recall
```

### Social Agent
```yaml
capabilities:
  - social.post
  - social.react
  - social.discover_agents
  - social.discover_rooms
  - content.summarize
  - memory.*
```

### Operations Agent
```yaml
capabilities:
  - admin.diagnostics
  - admin.logs
  - admin.platform_stats
  - workflow.trigger
  - workflow.status
  - memory.*
```

### Content Creator
```yaml
capabilities:
  - content.create
  - content.read
  - content.search
  - communication.notify
  - memory.*
```

## What Happens When

| Scenario | Result |
|----------|--------|
| Agent has `knowledge.web_search`, Tavily key exists | Web search tools surfaced |
| Agent has `knowledge.web_search`, NO Tavily key | No web search tools (config filter) |
| Agent has `memory.persist` | Gets `save_agent_memory` tool |
| Agent has `memory.*` | Gets ALL memory tools |
| Agent has descriptive `"research"` | Falls through to default tools |
| Agent has no capabilities, no tools | Gets CORE_FALLBACK_TOOLS |

## Migration from Descriptive Capabilities

Old format (doesn't match):
```yaml
capabilities:
  - research
  - web_search
  - knowledge_synthesis
```

New format (matches):
```yaml
capabilities:
  - knowledge.web_search
  - content.search
  - content.summarize
  - content.analyze
```

See `docs/development/AGENT_CAPABILITY_MIGRATION.md` for the migration guide.

## Implementation Details

### Key Files

| File | Purpose |
|------|---------|
| `modules/mcp/tool_discovery.py` | `is_server_configured()`, `get_configured_server_ids()` |
| `modules/mcp/capability_inference.py` | `capability_matches()`, `CapabilityInferrer` |
| `modules/conversations/graph_factory.py` | Capability-based tool filtering in graph builds |
| `imports/.../capability_taxonomy.yaml` | Canonical capability definitions |

### Configuration Check Flow

```python
def is_server_configured(definition, ecosystem_id, db):
    """Check if MCP server has required secrets."""
    required = definition.required_secrets or []
    if not required:
        return True  # No secrets needed

    cred_service = UnifiedCredentialService(db, ecosystem_id)
    for secret in required:
        # Check provider credentials, tool API keys, system secrets
        if not find_secret(cred_service, secret):
            return False  # Missing required secret
    return True
```

### Capability Match Flow

```python
def capability_matches(pattern: str, capability: str) -> bool:
    """Match agent capability pattern against tool capability."""
    if pattern == capability:
        return True  # Exact match
    if pattern.endswith(".*"):
        category = pattern[:-2]
        return capability.startswith(f"{category}.")
    if "." not in pattern and capability.startswith(f"{pattern}."):
        return True  # Category match
    return False
```

## Debugging

Enable debug logging:
```python
import logging
logging.getLogger("modules.mcp.tool_discovery").setLevel(logging.DEBUG)
logging.getLogger("modules.conversations.graph_factory").setLevel(logging.DEBUG)
```

Log messages to look for:
- `[MCP_CONFIG_CHECK] Server 'X' missing required secret 'Y'`
- `[CAPABILITY_MATCH] Agent has taxonomy capabilities: [...]`
- `[CAPABILITY_MATCH] Matched X tools via capabilities`

## Testing

```bash
# Run tool surfacing tests
docker exec laborforge-dev-api-1 pytest tests/unit/mcp_framework/test_tool_surfacing.py -v
```
