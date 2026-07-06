# Tool Registration Issue Analysis - MCP Migration Context

## Problem
The following tools are not available for the admin agent in ecosystem 1:
- `save_agent_memory`
- `recall_agent_memory`
- `list_agent_memories`
- `create_document_file`
- `save_report`
- `get_system_stats`
- `notify_ecosystem_admin`
- `create_agent_task`
- `get_task_status`
- `list_agent_tasks`

## Root Cause (Updated for MCP Migration)

**Location**: `modules/tools/langchain_adapter.py:34`

```python
if not tool_def or not ecosystem_config or not ecosystem_config.get('is_enabled'):
    logger.warning(f"Tool {tool_id} not available or not enabled for ecosystem {self.ecosystem_id}")
    continue
```

The check requires:
1. `tool_def` - Tool definition from `ToolRegistry` table (via `get_tool_definition()`)
2. `ecosystem_config` - Configuration from `EcosystemToolConfig` table (via `get_ecosystem_tool_config()`)
3. `is_enabled` - Must be `True` in the ecosystem config

**The Issue**: These tools are defined as **legacy LangChain tools** (using `@tool` decorator) but are **NOT registered in the ToolRegistry table**. However, **MCP equivalents exist**:

### MCP Tools Available (via MCP Servers)

**Memory MCP Server** (server_id=10, per-ecosystem):
- ✅ `mcp_10_save_agent_memory` (replaces `save_agent_memory`)
- ✅ `mcp_10_recall_agent_memory` (replaces `recall_agent_memory`)
- ✅ `mcp_10_list_agent_memories` (replaces `list_agent_memories`)
- ✅ `mcp_10_delete_agent_memory` (new)

**Admin MCP Server** (server_id=1, platform-wide):
- ✅ `mcp_1_get_system_stats` (replaces `get_system_stats`)
- ✅ `mcp_1_sync_models_from_provider` (replaces `sync_models_from_provider`)
- ✅ `mcp_1_create_summary`, `mcp_1_get_summary`, etc. (summary tools)

**Collaboration MCP Server** (server_id=15, per-ecosystem):
- ✅ `mcp_15_discover_agents_by_capability`
- ✅ `mcp_15_discover_agents_by_role`
- ✅ `mcp_15_list_ecosystem_agents`
- ✅ `mcp_15_get_agent_details`

**Search MCP Server** (server_id=5, per-ecosystem):
- ✅ `mcp_5_tavily_search` (replaces `tavily_search_tool`)
- ✅ `mcp_5_wikipedia_search`
- ✅ `mcp_5_web_search`

### Missing MCP Tools (No MCP Server Yet)

**Agential Workflow Tools** (NOT migrated to MCP):
- ❌ `create_agent_task` - No MCP equivalent
- ❌ `get_task_status` - No MCP equivalent
- ❌ `list_agent_tasks` - No MCP equivalent

**File Management Tools** (NOT migrated to MCP):
- ❌ `create_document_file` - No MCP equivalent
- ❌ `save_report` - No MCP equivalent

**Notification Tools** (NOT migrated to MCP):
- ❌ `notify_ecosystem_admin` - No MCP equivalent

## Tools That Work vs Don't Work

**Working Tools** (registered in ToolRegistry):
- `tavily_search_tool` - Registered in `seed_tool_registry()`
- `browser_tool` - Registered in `seed_tool_registry()`
- `wikipedia_tool` - Registered in `seed_tool_registry()`
- `vector_search_documents_tool` - Registered via `register_vector_tools()`
- `vector_list_documents_tool` - Registered via `register_vector_tools()`
- `vector_upload_document_tool` - Registered via `register_vector_tools()`
- etc.

**Non-Working Tools** (NOT registered in ToolRegistry):
- `save_agent_memory` - Defined in `modules/tools/agent_memory_tools.py` but no registration function
- `recall_agent_memory` - Defined in `modules/tools/agent_memory_tools.py` but no registration function
- `list_agent_memories` - Defined in `modules/tools/agent_memory_tools.py` but no registration function
- `create_agent_task` - Defined in `modules/tools/agential_workflow_tools.py` but no registration function
- `get_task_status` - Defined in `modules/tools/agential_workflow_tools.py` but no registration function
- `list_agent_tasks` - Defined in `modules/tools/agential_workflow_tools.py` but no registration function
- `get_system_stats` - Defined in `modules/tools/mcp_admin_tools.py` (MCP tool, but also needs ToolRegistry entry?)
- `notify_ecosystem_admin` - Defined in `modules/tools/notification_tools.py` but no registration function
- `create_document_file` - Defined in `modules/tools/file_management_tools.py` but no registration function
- `save_report` - Defined in `modules/tools/file_management_tools.py` but no registration function

## Registration Pattern

Looking at `modules/tools/vector_tools.py:900`, the pattern is:

```python
def register_vector_tools(ecosystem_id: int):
    """Register vector DB tools with the tool registry."""
    tool_registry = get_tool_registry_manager(SessionLocal())
    
    vector_tools = [
        {
            "tool_id": "vector_upload_document",
            "name": "Upload Document to Vector DB",
            "description": "...",
            "category": "vector_db",
            "provider": "system",
            "permission_level": "ecosystem",
            "ecosystem_restricted": True,
            "implemented": True,
            "system_level_enabled": True,
            "ecosystem_level_enabled": True,
            "agent_level_enabled": True,
            # ... more fields
        },
        # ... more tools
    ]
    
    for tool_config in vector_tools:
        tool_registry.register_tool(tool_config)
```

## Solution Required (MCP Migration Strategy)

### Option 1: Migrate to MCP Tools (RECOMMENDED)

**For tools that have MCP equivalents:**
1. **Update agent configurations** to use MCP tool names:
   - `save_agent_memory` → `mcp_10_save_agent_memory`
   - `recall_agent_memory` → `mcp_10_recall_agent_memory`
   - `list_agent_memories` → `mcp_10_list_agent_memories`
   - `get_system_stats` → `mcp_1_get_system_stats`

2. **Ensure MCP tools are auto-loaded** (already implemented in `UnifiedAgent._load_mcp_tools()`)

3. **Verify MCP server instances exist** for ecosystem 1:
   - Memory MCP Server instance (server_id=10)
   - Admin MCP Server instance (server_id=1)
   - Collaboration MCP Server instance (server_id=15)

**For tools without MCP equivalents:**
1. **Create MCP servers** for:
   - Task Management MCP Server (`create_agent_task`, `get_task_status`, `list_agent_tasks`)
   - File Management MCP Server (`create_document_file`, `save_report`)
   - Notification MCP Server (`notify_ecosystem_admin`)

   OR

2. **Register legacy tools in ToolRegistry** (temporary bridge during migration):
   - `register_agential_workflow_tools()`
   - `register_file_management_tools()`
   - `register_notification_tools()`

### Option 2: Register Legacy Tools (TEMPORARY BRIDGE)

**Only for tools without MCP equivalents** (during migration period):

1. **Create registration functions** for:
   - Agential workflow tools (`register_agential_workflow_tools()`)
   - File management tools (`register_file_management_tools()`)
   - Notification tools (`register_notification_tools()`)

2. **Call registration functions** in `modules/seed_complete_database.py::seed_tool_registry()`

3. **Ensure EcosystemToolConfig entries** are created for all ecosystems

**Note**: This is a temporary solution. Long-term, all tools should migrate to MCP.

## Files to Check/Modify

1. `modules/tools/agent_memory_tools.py` - Add `register_agent_memory_tools()` function
2. `modules/tools/agential_workflow_tools.py` - Add `register_agential_workflow_tools()` function
3. `modules/tools/file_management_tools.py` - Add `register_file_management_tools()` function
4. `modules/tools/notification_tools.py` - Add `register_notification_tools()` function
5. `modules/seed_complete_database.py` - Call registration functions in `seed_tool_registry()`
6. `modules/tools/mcp_admin_tools.py` - Check if `get_system_stats` needs ToolRegistry entry (MCP tools might be handled differently)

## Next Steps

### Immediate Actions

1. **Verify MCP server instances exist** for ecosystem 1:
   ```bash
   # Check if Memory MCP Server instance exists for ecosystem 1
   # Check if Admin MCP Server instance exists (platform-wide)
   # Check if Collaboration MCP Server instance exists for ecosystem 1
   ```

2. **Check if MCP tools are being loaded** for the admin agent:
   - Review logs for `Loading {N} MCP tools for agent {id}`
   - Verify `UnifiedAgent._load_mcp_tools()` is being called
   - Check if MCP tool discovery is working

3. **Update agent configuration** (if MCP tools exist):
   - Update `imports/ecosystems/admin/agents.yaml` to use MCP tool names
   - Or ensure MCP tools are auto-loaded regardless of agent tool list

### For Tools Without MCP Equivalents

4. **Decide migration strategy**:
   - **Option A**: Create new MCP servers for task/file/notification tools
   - **Option B**: Register legacy tools in ToolRegistry (temporary bridge)

5. **If Option B (temporary bridge)**:
   - Create registration functions following the pattern from `vector_tools.py`
   - Add registration calls to `seed_tool_registry()`
   - Verify EcosystemToolConfig entries are created

### Long-term

6. **Complete MCP migration**:
   - Migrate all remaining legacy tools to MCP servers
   - Remove legacy tool registration code
   - Update all agent configurations to use MCP tool names
   - Deprecate ToolRegistry for native tools (keep only for MCP tool metadata)

