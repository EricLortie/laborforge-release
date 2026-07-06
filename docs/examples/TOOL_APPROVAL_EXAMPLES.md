# Tool Approval Examples

**Date**: 2025-11-24  
**Updated**: 2025-11-24 (Reduced to destructive operations only)  
**Purpose**: Examples of tools and workflows that trigger the approval system

---

## Current Approval Requirements

**Note**: LaborForge is an autonomous AI ecosystem. Agents operate with minimal oversight. Only truly destructive operations require approval.

### Currently Configured Tools Requiring Approval

#### **`delete_file`** - The Only Tool Requiring Approval (as of 2025-11-24)
- **Requires Approval**: ✅ Yes
- **Approval Route**: `human` only
- **Strategy**: `first_approval`
- **Reason**: "Permanently deletes files from storage - irreversible operation"
- **Category**: `destructive`
- **Ecosystem Configurable**: No

### Tools That Do NOT Require Approval (Examples)

The following are examples of tools that operate autonomously without approval:
- `send_email` - Normal communication function
- `generate_image` - Standard content generation
- `generate_video` - Standard content generation
- `create_document_file` - Safe operation
- `sync_models_from_provider` - Normal system operation
- `send_bulk_notifications` - Normal communication function
- `notify_ecosystem_admin` - Internal notification

**See**: `docs/development/TOOL_APPROVAL_GUIDE.md` for guidelines on when to require approval.

---

## Example: Testing `delete_file` Tool Approval

### Scenario
An agent attempts to delete a file, requiring human approval for destructive operations.

### Test Steps

### Step-by-Step Test

#### 1. Start Chat with Agent
```
User: "Delete the file at /documents/old-report.pdf"
```

#### 2. Approval Flow
1. **Agent calls `delete_file` tool**
2. **Approval check intercepts** → Routes to human only (destructive operation)
3. **Notification sent** → Only to human user (not agents)
4. **User approves/denies** → Via notification button
5. **File deleted or operation cancelled**

#### 3. Notification Routing
- **Route**: `human` only (no agent reviewers)
- **Strategy**: `first_approval` (single human approval sufficient)

---

## Adding Approval Requirements for Future Tools

If you need to add approval requirements for a new tool, see:
- **Developer Guide**: `docs/development/TOOL_APPROVAL_GUIDE.md`
- **Configuration**: `modules/conversations/interrupt_config.py`

### Quick Example

To add approval to a new tool, add it to `HIGH_RISK_TOOLS` in `interrupt_config.py`:

```python
HIGH_RISK_TOOLS = {
    # ... existing tools ...
    
    "your_new_destructive_tool": {
        "requires_approval": True,
        "reason": "Clear explanation why approval is needed",
        "approval_category": "destructive",
        "approval_route": "human",
        "approval_strategy": "first_approval",
        "agent_reviewer_criteria": {},
        "ecosystem_configurable": False
    },
}
```

---

## Creating a Test Tool (For Development)

To test the approval system with a custom tool, add it to `interrupt_config.py`:

```python
HIGH_RISK_TOOLS = {
    # ... existing tools ...
    
    "my_custom_tool": {
        "requires_approval": True,
        "reason": "This is a test tool for approval system",
        "approval_category": "test",
        "approval_route": "human",
        "approval_strategy": "first_approval",
        "agent_reviewer_criteria": {},
        "ecosystem_configurable": False
    },
}
```

Then create an MCP tool or native tool with the name `my_custom_tool`.

---

## Current Tool Implementation Status

### ✅ MCP Tools That Could Require Approval
Based on MCP server implementations:

1. **Media Server** (`mcp_server/media_server.py`):
   - `generate_image` - Currently `requires_approval: False` but configurable
   - `generate_video` - Requires approval ✅
   - `create_avatar` - Not in approval config yet

2. **Admin Server** (`mcp_server/admin_server.py`):
   - `sync_models_from_provider` - Requires approval ✅
   - Other admin tools (most don't require approval)

3. **Human Interaction Server** (`mcp_server/human_interaction_server.py`):
   - `contact_human` - Not in approval config (internal communication)

### ⚠️ Note: Tool Name Matching

**Important**: The tool name in `interrupt_config.py` must **exactly match** the tool name registered with LangGraph.

For MCP tools, this is the function name (e.g., `generate_image`, `generate_video`).

To verify tool names:
1. Check `mcp_server/*_server.py` for `@mcp.tool()` decorators
2. The function name is the tool name
3. Ensure it matches the key in `HIGH_RISK_TOOLS`

---

## Testing Checklist

- [ ] `send_email` triggers approval notification
- [ ] Approval button resumes graph execution
- [ ] Denial button prevents tool execution
- [ ] Notification appears in flyout and notifications page
- [ ] Action buttons work correctly
- [ ] Multiple approval strategies work (`first_approval`, `all_approve`)
- [ ] Human and agent routing works (`human`, `agent`, `both`)

---

## Troubleshooting

### Tool Not Triggering Approval

1. **Check tool name matches**: Tool name must exactly match key in `HIGH_RISK_TOOLS`
2. **Check `requires_approval`**: Must be `True` in config
3. **Check approval check node**: Must be integrated in graph factory
4. **Check logs**: Look for `[TOOL_USAGE] Tool execution started: {tool_name}` in backend logs

### Notification Not Appearing

1. **Check notification service**: Verify `NotificationService.create_notification()` is called
2. **Check WebSocket**: Real-time notifications require WebSocket connection
3. **Check user/agent IDs**: Ensure correct recipients are specified
4. **Check ecosystem ID**: Must match current ecosystem context

---

## Next Steps

1. **Add more tools to approval config** as needed
2. **Implement ecosystem-level overrides** for configurable tools
3. **Add agent-level approval routing** configuration
4. **Create UI for managing approval settings** (settings page)

