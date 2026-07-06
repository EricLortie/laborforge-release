# 4. Adding Tools to Agents

**Audience:** Operator + contributor  
**Status:** Shipped reference (verify paths against IMPORT_PACKAGE_SYSTEM.md)  
**Part of:** [Platform Extension Guide](../PLATFORM_EXTENSION_GUIDE.md) hub  

## 4. Adding Tools to Agents

Tools give agents capabilities to interact with external systems. There are three ways to add tools:

### 4.1 Ecosystem Default Tools

Tools available to all agents in an ecosystem.

**Location**: `imports/packages/platform/ecosystems/{ecosystem}/ecosystem.yaml`

```yaml
# Ecosystem-wide default tools
default_tools:
  - save_agent_memory
  - recall_agent_memory
  - list_agent_memories
  - create_document_file
  - save_report

# System agent-only tools (for agents with is_platform_agent: true)
system_agent_default_tools:
  - create_agent_task
  - get_task_status
  - update_task_status
```

### 4.2 Agent-Specific Tools

Tools granted to specific agents via MCP permissions.

**Via YAML** (in agent definition):
```yaml
# imports/packages/platform/ecosystems/{ecosystem}/agents.yaml
- name: Specialist Agent
  slug: specialist

  mcp_permissions:
    - server: admin
      tools:
        - get_system_stats
        - get_log_analysis

    - server: search
      tools:
        - tavily_search
        - web_extract
```

**Via API**:
```http
POST /api/agents/{agent_id}/mcp-permissions
Content-Type: application/json

{
  "mcp_server_instance_id": 1,
  "tools": ["tool_name_1", "tool_name_2"],
  "permission_level": "full"
}
```

### 4.3 Legacy Tool Definitions

For tools not yet migrated to MCP (deprecated pattern).

**Location**: `imports/packages/platform/system/tools.yaml`

```yaml
- tool_name: "legacy_tool"
  display_name: "Legacy Tool"
  description: "A legacy tool (prefer MCP)"
  requires_api_key: false

  implementation:
    module_path: "tools.legacy"
    function_name: "execute_legacy"

  capabilities:
    parallel_safe: true
    rate_limit_per_minute: 60
```

---
