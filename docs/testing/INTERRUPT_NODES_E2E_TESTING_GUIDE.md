# Interrupt Nodes End-to-End Testing Guide

**Date**: 2025-11-24  
**Feature**: Tool Approval System (Interrupt Nodes)  
**Status**: Testing Guide

---

## Overview

This guide provides comprehensive end-to-end testing procedures for the interrupt nodes approval system. It covers human approvals, agent-to-agent approvals, configuration overrides, and edge cases.

---

## Prerequisites

### 1. Database Setup
```bash
# Reset database with test data
python scripts/reset/reset_database.py --reset-optimized --include-test-data
```

### 2. Docker Services Running
```bash
# Ensure all services are up
docker compose -f docker/docker-compose.dev.yml up -d

# Check logs
docker logs -f api-1
```

### 3. Test Data Requirements
- At least 2 ecosystems (admin + test ecosystem)
- At least 2 users (one admin, one regular user)
- At least 3 agents:
  - 1 system agent (ecosystem_id=1, is_platform_agent=True)
  - 1 regular agent in test ecosystem
  - 1 admin agent (for reviewer testing)
- At least 1 test file uploaded to storage

---

## Test Scenarios

### Scenario 1: Human Approval Flow (Basic)

**Objective**: Verify that a tool requiring approval creates a notification and waits for human approval.

#### Setup
1. Create a conversation with an agent that has access to `delete_file` tool
2. Ensure the agent is in an ecosystem where `delete_file` requires approval (default)

#### Steps
1. **Initiate Tool Call**:
   ```
   User: "Delete the file test-document.pdf"
   ```

2. **Verify Graph Interruption**:
   - Check Docker logs: `docker logs -f api-1 | grep -i "approval\|interrupt"`
   - Should see: `"Tools requiring approval detected: ['delete_file']"`
   - Should see: `"Created human approval notification"`

3. **Verify Notification Created**:
   - Check database:
     ```sql
     SELECT * FROM notifications 
     WHERE type = 'tool_approval_required' 
     ORDER BY created_at DESC LIMIT 1;
     ```
   - Should have:
     - `notification_type = 'tool_approval_required'`
     - `action_buttons` with "Approve" and "Deny" buttons
     - `data.tool_name = 'delete_file'`
     - `data.thread_id` and `data.conversation_id` present

4. **Verify Frontend Notification**:
   - Open notification center in UI
   - Should see approval request notification
   - Should see "Approve" and "Deny" buttons

5. **Test Approval**:
   - Click "Approve" button
   - Verify:
     - Toast notification: "Tool execution approved successfully!"
     - Graph execution resumes
     - File is deleted (if file exists)
     - Agent responds with confirmation

6. **Test Denial**:
   - Start new conversation
   - Request file deletion again
   - Click "Deny" button
   - Verify:
     - Toast notification: "Tool execution denied successfully!"
     - Graph execution resumes with denial message
     - File is NOT deleted
     - Agent responds with denial acknowledgment

#### Expected Results
- ✅ Notification created with correct data
- ✅ Graph pauses at interrupt
- ✅ Approval resumes execution and tool executes
- ✅ Denial resumes execution but tool does NOT execute
- ✅ Frontend UI updates correctly

---

### Scenario 2: Agent-to-Agent Approval Flow

**Objective**: Verify that agents can review and approve tool execution requests from other agents.

#### Setup
1. Configure `delete_file` to route to agents:
   ```python
   # In ecosystem.settings or tool config
   {
     "approval_routing": {
       "delete_file": {
         "route": "agent",
         "agent_reviewer_criteria": {
           "ecosystem_scope": "system_only",
           "role": "admin"
         }
       }
     }
   }
   ```

2. Ensure a system agent exists that can act as reviewer
3. Ensure the reviewer agent has access to `review_tool_approval` tool (from Admin MCP Server)

#### Steps
1. **Initiate Tool Call** (from requesting agent):
   ```
   User: "Delete the file test-document.pdf"
   ```

2. **Verify Agent Notification Created**:
   - Check database:
     ```sql
     SELECT * FROM notifications 
     WHERE type = 'tool_approval_required' 
     AND agent_id IS NOT NULL
     ORDER BY created_at DESC LIMIT 1;
     ```
   - Should have:
     - `agent_id` set to reviewer agent ID
     - `user_id` is NULL (agent notification)
     - `data.requesting_agent_id` set to requesting agent

3. **Reviewer Agent Processes Notification**:
   - Reviewer agent should receive notification
   - Agent uses `review_tool_approval` tool:
     ```python
     review_tool_approval(
       notification_id=123,
       action="approve",
       reason="File deletion approved after review"
     )
     ```

4. **Verify Graph Resumes**:
   - Check Docker logs for resume API call
   - Verify graph execution continues
   - Verify file is deleted (if approved)

#### Expected Results
- ✅ Agent notification created for reviewer
- ✅ Reviewer agent can access notification
- ✅ `review_tool_approval` tool works correctly
- ✅ Graph resumes after agent approval
- ✅ Tool executes after agent approval

---

### Scenario 3: "Both" Routing (Human + Agent)

**Objective**: Verify that when routing is "both", both human and agent receive notifications, and first approval wins.

#### Setup
1. Configure routing to "both":
   ```python
   {
     "approval_routing": {
       "delete_file": {
         "route": "both",
         "strategy": "first_approval"
       }
     }
   }
   ```

#### Steps
1. **Initiate Tool Call**
2. **Verify Both Notifications Created**:
   - Check database for 2 notifications:
     - One with `user_id` set (human)
     - One with `agent_id` set (agent)
   - Both should have same `data.notification_ids` array

3. **Test Human Approval First**:
   - Human clicks "Approve"
   - Verify:
     - Graph resumes immediately
     - Agent notification is marked as read/archived
     - Tool executes

4. **Test Agent Approval First**:
   - Start new conversation
   - Agent uses `review_tool_approval` first
   - Verify:
     - Graph resumes immediately
     - Human notification is marked as read/archived
     - Tool executes

#### Expected Results
- ✅ Both notifications created
- ✅ First approval wins (strategy: "first_approval")
- ✅ Other notification is updated/archived
- ✅ Graph resumes correctly

---

### Scenario 4: Ecosystem-Level Configuration Override

**Objective**: Verify that ecosystem settings can override tool-level configuration.

#### Setup
1. Set ecosystem settings:
   ```python
   # Update ecosystem.settings via API or database
   {
     "approval_routing": {
       "delete_file": {
         "route": "agent",
         "strategy": "all_approve",
         "agent_reviewer_criteria": {
           "ecosystem_scope": "same",
           "role": "admin"
         }
       }
     }
   }
   ```

2. Verify tool-level config has different values (e.g., `route: "human"`)

#### Steps
1. **Initiate Tool Call**
2. **Verify Ecosystem Override Applied**:
   - Check logs for routing decision
   - Should see: `"Ecosystem {id} override for delete_file: route=agent"`
   - Notification should be created for agent, not human

#### Expected Results
- ✅ Ecosystem override takes precedence over tool-level config
- ✅ Routing matches ecosystem settings, not tool defaults

---

### Scenario 5: Agent-Level Configuration Override

**Objective**: Verify that agent settings can override ecosystem and tool-level configuration.

#### Setup
1. Set agent settings:
   ```python
   # Update agent.settings via API or database
   {
     "approval_routing": {
       "delete_file": {
         "route": "both",
         "recipient_agent_id": 42  # Explicit agent
       }
     }
   }
   ```

#### Steps
1. **Initiate Tool Call** (with this specific agent)
2. **Verify Agent Override Applied**:
   - Check logs: `"Agent {id} override for delete_file: route=both"`
   - Notification should route to explicit agent ID 42

#### Expected Results
- ✅ Agent override takes highest priority
- ✅ Explicit `recipient_agent_id` is respected

---

### Scenario 6: Agent Reviewer Selection Criteria

**Objective**: Verify that agent reviewer selection works with different criteria.

#### Test Cases

##### 6a. Ecosystem Scope: "same"
```python
criteria = {"ecosystem_scope": "same"}
```
- Should only select agents from same ecosystem
- Should exclude requesting agent

##### 6b. Ecosystem Scope: "system_only"
```python
criteria = {"ecosystem_scope": "system_only"}
```
- Should only select system agents (ecosystem_id=1)
- Should exclude requesting agent

##### 6c. Role: "admin"
```python
criteria = {"role": "admin"}
```
- Should select system agents OR agents with "admin" in name
- Should exclude requesting agent

##### 6d. Capabilities Filter
```python
criteria = {"capabilities": ["reasoning", "review"]}
```
- Should only select agents with these capabilities in their `capabilities` JSON array
- Should exclude requesting agent

##### 6e. Explicit Agent ID
```python
criteria = {"agent_id": 42}
```
- Should select only agent ID 42
- Should verify agent is accessible for ecosystem
- Should exclude if agent is requesting agent

#### Steps for Each Test Case
1. Configure tool with specific criteria
2. Initiate tool call
3. Check logs for reviewer selection
4. Verify correct agents are selected
5. Verify notifications are created for selected agents

#### Expected Results
- ✅ Correct agents selected based on criteria
- ✅ Requesting agent is always excluded
- ✅ Ecosystem isolation is respected
- ✅ System agents can review across ecosystems

---

### Scenario 7: Approval Strategies

**Objective**: Verify different approval strategies work correctly.

#### 7a. "first_approval" Strategy
- First approval/denial wins
- Graph resumes immediately
- Other notifications are updated

#### 7b. "all_approve" Strategy
- All reviewers must approve
- Graph resumes only when all approve
- Any denial = immediate denial

#### 7c. "any_approve" Strategy
- Any approval is sufficient
- Graph resumes on first approval
- Denial only if all deny

#### Steps
1. Configure tool with specific strategy
2. Create multiple reviewers (if needed)
3. Initiate tool call
4. Test approval/denial combinations
5. Verify graph resumes at correct time

#### Expected Results
- ✅ Strategy logic works correctly
- ✅ Graph resumes at appropriate time
- ✅ Notification statuses updated correctly

---

### Scenario 8: Auto Route Determination

**Objective**: Verify automatic route selection based on agent availability.

#### Setup
1. Configure tool with `route: "auto"`

#### Steps
1. **With Agents Available**:
   - Ensure active agents exist in ecosystem
   - Initiate tool call
   - Verify routes to "agent"
   - Check logs: `"Auto route determined: agent"`

2. **Without Agents Available**:
   - Disable all agents in ecosystem
   - Initiate tool call
   - Verify routes to "human"
   - Check logs: `"Auto route determined: human"`

#### Expected Results
- ✅ Routes to "agent" when agents available
- ✅ Routes to "human" when no agents available
- ✅ System agents are considered in availability check

---

### Scenario 9: Edge Cases

#### 9a. Multiple Tools Requiring Approval
- Agent calls multiple tools, some requiring approval
- Verify only tools requiring approval are intercepted
- Verify other tools execute normally

#### 9b. No Reviewers Found
- Configure tool to route to agents
- Ensure no agents match criteria
- Verify:
  - Warning logged
  - Falls back to human (if configured)
  - Or proceeds without approval (if configured)

#### 9c. Reviewer Agent Unavailable
- Agent reviewer is disabled or deleted
- Verify:
  - System handles gracefully
  - Falls back to next reviewer or human

#### 9d. Thread ID Missing
- Simulate missing thread_id in config
- Verify:
  - Error logged
  - Graph does not proceed
  - User sees error message

#### 9e. Conversation ID Missing
- Simulate missing conversation_id in config
- Verify:
  - Error logged
  - Graph does not proceed
  - User sees error message

---

## Manual Testing Checklist

### Basic Flows
- [ ] Human approval works (approve)
- [ ] Human approval works (deny)
- [ ] Notification appears in UI
- [ ] Approval buttons work
- [ ] Toast notifications appear
- [ ] Graph resumes after approval
- [ ] Graph resumes after denial
- [ ] Tool executes after approval
- [ ] Tool does NOT execute after denial

### Agent-to-Agent
- [ ] Agent notification created
- [ ] Reviewer agent receives notification
- [ ] `review_tool_approval` tool works
- [ ] Agent can approve
- [ ] Agent can deny
- [ ] Graph resumes after agent approval

### Configuration
- [ ] Ecosystem override works
- [ ] Agent override works
- [ ] Configuration hierarchy respected
- [ ] Auto route works (with agents)
- [ ] Auto route works (without agents)

### Reviewer Selection
- [ ] Ecosystem scope filtering works
- [ ] Role filtering works
- [ ] Capability filtering works
- [ ] Explicit agent ID works
- [ ] Priority sorting works
- [ ] Max reviewers limit works

### Strategies
- [ ] "first_approval" works
- [ ] "all_approve" works
- [ ] "any_approve" works

### Edge Cases
- [ ] Multiple tools handled correctly
- [ ] No reviewers found handled gracefully
- [ ] Missing thread_id handled
- [ ] Missing conversation_id handled

---

## Automated Testing (Future)

### Unit Tests
```python
# tests/unit/test_interrupt_config.py
def test_tool_requires_approval():
    assert tool_requires_approval("delete_file") == True
    assert tool_requires_approval("send_email") == False

def test_get_approval_routing():
    routing = get_approval_routing("delete_file", ecosystem_id=1, agent_id=1, db=db)
    assert routing["route"] == "human"

def test_ecosystem_override():
    # Set ecosystem override
    # Verify override is applied
    pass

def test_agent_override():
    # Set agent override
    # Verify override is applied
    pass
```

### Integration Tests
```python
# tests/integration/test_interrupt_flow.py
async def test_human_approval_flow():
    # Create conversation
    # Trigger tool requiring approval
    # Verify notification created
    # Approve via API
    # Verify tool executed
    pass

async def test_agent_approval_flow():
    # Create conversation
    # Trigger tool requiring approval
    # Verify agent notification created
    # Agent approves via tool
    # Verify tool executed
    pass
```

---

## Debugging Tips

### Check Logs
```bash
# Watch for approval-related logs
docker logs -f api-1 | grep -i "approval\|interrupt\|tool.*approval"

# Watch for routing decisions
docker logs -f api-1 | grep -i "routing\|override"

# Watch for reviewer selection
docker logs -f api-1 | grep -i "reviewer\|agent.*review"
```

### Database Queries
```sql
-- Check recent notifications
SELECT id, type, agent_id, user_id, data->>'tool_name' as tool_name, 
       data->>'approval_status' as status, created_at
FROM notifications 
WHERE type = 'tool_approval_required'
ORDER BY created_at DESC LIMIT 10;

-- Check conversation state
SELECT id, agent_id, ecosystem_id, conversation_type, status
FROM conversations
ORDER BY created_at DESC LIMIT 5;

-- Check agent settings
SELECT id, name, settings->'approval_routing' as approval_routing
FROM agents
WHERE settings->'approval_routing' IS NOT NULL;
```

### Frontend Console
- Open browser DevTools
- Check Network tab for API calls:
  - `/api/conversations/{id}/resume` (approval/denial)
  - `/api/notifications` (notification list)
- Check Console for errors

---

## Common Issues

### Issue: Notification Not Created
**Check**:
- Tool is in `HIGH_RISK_TOOLS` with `requires_approval: True`
- `approval_check_node` is in graph (check `graph_factory.py`)
- Database session is available
- Ecosystem/agent IDs are correct

### Issue: Graph Doesn't Resume
**Check**:
- Thread ID is correct
- Conversation ID is correct
- Resume API endpoint is called
- Checkpoint exists in database
- LangGraph checkpointer is working

### Issue: Wrong Reviewer Selected
**Check**:
- Reviewer criteria configuration
- Agent capabilities match criteria
- Ecosystem scope is correct
- Agent is enabled and active

### Issue: Override Not Applied
**Check**:
- Configuration hierarchy (agent > ecosystem > tool)
- Settings are saved correctly in database
- Database session is passed to `get_approval_routing()`
- Logs show override being applied

---

## Success Criteria

All tests pass when:
- ✅ Human approvals work end-to-end
- ✅ Agent-to-agent approvals work end-to-end
- ✅ Configuration overrides work correctly
- ✅ Reviewer selection works with all criteria
- ✅ All approval strategies work
- ✅ Edge cases are handled gracefully
- ✅ No errors in logs
- ✅ Frontend UI updates correctly

---

## Related Documentation

- **Implementation Plan**: `docs/analysis/INTERRUPT_NODES_IMPLEMENTATION_PLAN.md`
- **Phase 2 Complete**: `docs/analysis/INTERRUPT_NODES_PHASE_2_COMPLETE.md`
- **Tool Approval Guide**: `docs/development/TOOL_APPROVAL_GUIDE.md`

---

**Next Steps**: Execute manual testing checklist, then proceed to automated test development.


