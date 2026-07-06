# Tool Approval System - Developer Guide

**Date**: 2025-11-24  
**Purpose**: Guide for adding approval requirements to new tools in LaborForge

---

## Philosophy

**LaborForge is an autonomous AI ecosystem.** Agents are expected to operate with minimal human oversight and perform basic business functions independently.

**Approval should only be required for:**
- ✅ **Destructive operations** - Actions that permanently delete or irreversibly modify critical data
- ✅ **Regulatory/compliance critical** - Operations that could violate laws or regulations
- ✅ **Extremely high-cost operations** - Operations that could incur significant unexpected costs (threshold should be very high)

**Approval should NOT be required for:**
- ❌ Normal communication (emails, notifications)
- ❌ Standard content generation (images, videos)
- ❌ File creation or reading
- ❌ Database queries
- ❌ Standard workflow operations

---

## Current Approval Requirements

As of 2025-11-24, only the following tool requires approval:

### `delete_file`
- **Why**: Permanently deletes files - irreversible operation
- **Route**: Human only
- **Strategy**: First approval wins

---

## How to Add Approval Requirements

### Step 1: Add Tool to Configuration

Edit `modules/conversations/interrupt_config.py`:

```python
HIGH_RISK_TOOLS = {
    # ... existing tools ...
    
    "your_tool_name": {
        "requires_approval": True,
        "reason": "Clear explanation why approval is needed",
        "approval_category": "destructive" | "compliance" | "cost",
        "approval_route": "human" | "agent" | "both" | "auto",
        "approval_strategy": "first_approval" | "all_approve" | "any_approve",
        "agent_reviewer_criteria": {
            "role": "admin",  # Optional: required role for agent reviewers
            "capabilities": [],  # Optional: required capabilities
            "ecosystem_scope": "same" | "any" | "system_only",
            "auto_select": True  # Auto-select available agent
        },
        "ecosystem_configurable": False  # Can ecosystem admins override this?
    },
}
```

### Step 2: Configuration Fields Explained

#### `requires_approval` (Required)
- `True`: Tool requires approval before execution
- `False`: Tool executes immediately (default)

#### `reason` (Required if `requires_approval: True`)
- Clear explanation of why approval is needed
- Shown to users in notification
- Should be non-technical and user-friendly

#### `approval_category` (Required)
- `"destructive"`: Permanently deletes/modifies data
- `"compliance"`: Regulatory or legal compliance requirement
- `"cost"`: Extremely high-cost operation (use sparingly)

#### `approval_route` (Required)
- `"human"`: Only human users can approve
- `"agent"`: Only agent reviewers can approve
- `"both"`: Both human and agent approval required (use sparingly)
- `"auto"`: Automatically determines route based on availability

#### `approval_strategy` (Required)
- `"first_approval"`: First approval/denial wins (graph resumes immediately)
- `"all_approve"`: All reviewers must approve (for `route: "both"`)
- `"any_approve"`: Any approval is sufficient (multiple reviewers)

#### `agent_reviewer_criteria` (Optional)
- Criteria for selecting agent reviewers
- Only used if `approval_route` includes `"agent"` or `"both"`
- Leave empty dict `{}` if not using agent reviewers

#### `ecosystem_configurable` (Optional)
- `True`: Ecosystem admins can override this setting
- `False`: System-wide requirement (cannot be disabled)

### Step 3: Verify Tool Name Matches

**Critical**: The tool name in `HIGH_RISK_TOOLS` must **exactly match** the tool name that agents call.

For MCP tools, this is the function name:
```python
@mcp.tool()
async def your_tool_name(...):  # ← This name must match the key in HIGH_RISK_TOOLS
    pass
```

For native LangChain tools, check the tool registry or tool name.

### Step 4: Test the Approval Flow

1. **Create a test conversation** with an agent that has access to the tool
2. **Trigger the tool call** - Agent should attempt to use the tool
3. **Verify interrupt occurs** - Graph execution should pause
4. **Check notification** - Approval notification should appear
5. **Test approval** - Click "Approve" and verify tool executes
6. **Test denial** - Click "Deny" and verify tool does not execute

---

## Approval Flow Architecture

### Backend Flow

```
Agent calls tool
  ↓
Graph execution reaches "approval_check" node
  ↓
Approval check node detects tool requires approval
  ↓
Creates notification(s) via NotificationService
  ↓
Calls interrupt() - graph execution pauses
  ↓
[User/Agent reviews notification and clicks Approve/Deny]
  ↓
Resume API endpoint called (/api/conversations/{id}/resume)
  ↓
Graph execution resumes with approval/denial status
  ↓
Tool executes (if approved) or error message added (if denied)
```

### Frontend Flow

```
Notification appears in UI
  ↓
User sees tool details and action buttons
  ↓
User clicks "Approve" or "Deny"
  ↓
Frontend calls POST /api/conversations/{id}/resume
  ↓
Toast notification shows success/error
  ↓
If action_url present, navigate to conversation
```

See `docs/analysis/INTERRUPT_NODES_FRONTEND_INTEGRATION.md` for complete frontend integration details.

---

## Examples

### Example 1: Destructive Operation (delete_file)

```python
"delete_file": {
    "requires_approval": True,
    "reason": "Permanently deletes files from storage - irreversible operation",
    "approval_category": "destructive",
    "approval_route": "human",
    "approval_strategy": "first_approval",
    "agent_reviewer_criteria": {},
    "ecosystem_configurable": False
}
```

### Example 2: High-Cost Operation (hypothetical)

```python
"run_expensive_data_processing": {
    "requires_approval": True,
    "reason": "This operation may cost over $1000 in compute resources",
    "approval_category": "cost",
    "approval_route": "human",
    "approval_strategy": "first_approval",
    "agent_reviewer_criteria": {},
    "ecosystem_configurable": True  # Allow ecosystems to disable if they have budget
}
```

### Example 3: Compliance-Critical (hypothetical)

```python
"export_pii_data": {
    "requires_approval": True,
    "reason": "Exports personally identifiable information - requires compliance review",
    "approval_category": "compliance",
    "approval_route": "both",  # Both human and compliance agent must approve
    "approval_strategy": "all_approve",
    "agent_reviewer_criteria": {
        "role": "compliance_officer",
        "ecosystem_scope": "system_only",
        "auto_select": True
    },
    "ecosystem_configurable": False
}
```

---

## Integration Points

### Files to Modify

1. **Configuration**: `modules/conversations/interrupt_config.py`
   - Add tool to `HIGH_RISK_TOOLS` dictionary

2. **Graph Factory**: `modules/conversations/graph_factory.py`
   - Already integrated - no changes needed unless modifying approval check node logic

3. **Interrupt Handler**: `modules/conversations/interrupt_handler.py`
   - Already implemented - handles approval checks and notifications

4. **Resume API**: `modules/api/conversations.py`
   - Already implemented - handles resume after approval/denial

5. **Frontend**: `frontend/src/components/notifications/NotificationItem.tsx`
   - Already integrated - handles approval buttons and resume API calls

### Files to Review (No Changes Needed)

- `modules/services/notification_service.py` - Creates notifications
- `modules/models.py` - Notification model with action_buttons
- `docs/analysis/INTERRUPT_NODES_IMPLEMENTATION_PLAN.md` - Complete implementation details

---

## Decision Guidelines

### Should This Tool Require Approval?

Ask these questions:

1. **Is it destructive?**
   - ✅ Permanently deletes data → Approval required
   - ✅ Irreversibly modifies critical data → Approval required
   - ❌ Creates new data → No approval needed
   - ❌ Reads data → No approval needed

2. **Is it compliance-critical?**
   - ✅ Violates GDPR/privacy → Approval required
   - ✅ Exports sensitive data → Approval required
   - ❌ Standard operations → No approval needed

3. **Is it extremely high-cost?**
   - ✅ Costs over $X (set high threshold) → Approval required
   - ❌ Standard API costs → No approval needed
   - ❌ Costs already within budget → No approval needed

4. **Is it a normal business function?**
   - ✅ Sending emails → No approval needed (agents communicate autonomously)
   - ✅ Generating content → No approval needed (normal business function)
   - ✅ Creating documents → No approval needed (normal operation)
   - ❌ Permanently deleting files → Approval required

**When in doubt, default to NO approval.** This is an autonomous ecosystem.

---

## Troubleshooting

### Tool Not Triggering Approval

1. **Check tool name**: Must exactly match key in `HIGH_RISK_TOOLS`
2. **Check `requires_approval`**: Must be `True`
3. **Check approval check node**: Verify it's in the graph (already integrated)
4. **Check logs**: Look for `[TOOL_USAGE] Tool execution started` and approval check logs

### Notification Not Appearing

1. **Check notification service**: Verify `NotificationService.create_notification()` is called
2. **Check recipients**: Verify user_id or agent_id is correctly set
3. **Check ecosystem_id**: Must match current ecosystem context
4. **Check WebSocket**: Real-time notifications require WebSocket connection

### Approval Not Resuming Execution

1. **Check resume API**: Verify `/api/conversations/{id}/resume` is called
2. **Check thread_id**: Must match the interrupt thread_id
3. **Check notification_id**: Must match the created notification
4. **Check logs**: Look for resume API logs and graph execution resumption

---

## Future Enhancements

Potential improvements (not yet implemented):

1. **Ecosystem-level overrides**: Allow ecosystem admins to configure approval requirements
2. **Agent-level routing**: Allow agent-specific approval routing configuration
3. **Approval workflows**: Multi-step approval processes with escalation
4. **Approval analytics**: Track approval rates and response times
5. **Conditional approval**: Approve based on tool parameters (e.g., amount thresholds)

---

## Related Documentation

- `docs/analysis/INTERRUPT_NODES_IMPLEMENTATION_PLAN.md` - Complete implementation plan
- `docs/analysis/INTERRUPT_NODES_FRONTEND_INTEGRATION.md` - Frontend integration details
- `docs/examples/TOOL_APPROVAL_EXAMPLES.md` - Example scenarios (needs updating)
- `modules/conversations/interrupt_config.py` - Configuration file (source of truth)
- `modules/conversations/interrupt_handler.py` - Approval check logic

---

## Questions?

When deciding if a tool needs approval, remember:

> **"Is this operation so risky that an autonomous AI agent should not perform it without human confirmation?"**

If the answer is "probably not" or "only in edge cases", default to NO approval.


