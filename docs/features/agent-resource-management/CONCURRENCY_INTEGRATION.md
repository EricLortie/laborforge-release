# Concurrency Control - Integration Guide

**Version**: 1.1.0  
**Date**: 2025-01-07  
**Status**: Implementation Guide

---

## Overview

This guide shows how to integrate the concurrency control system with existing LaborForge components. The concurrency system prevents agents from spamming actions before assessments complete.

### The Problem

Without concurrency control, an agent could fire 100 actions instantly, all passing the pre-check (since assessments haven't completed yet), bypassing quota enforcement.

### The Solution

**Slot-based concurrency**: Each agent has a limited number of "action slots" (default: 1). An action reserves a slot, executes, gets assessed, then releases the slot for the next action.

---

## Integration Points

### 1. UnifiedAgent Integration

The `UnifiedAgent` is the primary place where tool calls happen. Here's how to integrate:

```python
# modules/agents/unified_agent.py

from modules.resource_management import QuotaManager, CostEstimator

class UnifiedAgent:
    def __init__(self, agent_config: Dict[str, Any]):
        self.agent_id = agent_config["agent_id"]
        # ... existing init ...
    
    async def _execute_tool_call(self, tool_call: ToolCall):
        """
        Execute tool call with concurrency control.
        
        Flow:
        1. Estimate cost (optional but recommended)
        2. Pre-check quota (includes concurrency check)
        3. Reserve action slot
        4. Execute tool
        5. Trigger assessment (which will release slot)
        """
        from modules.database import SessionLocal
        
        db = SessionLocal()
        quota_manager = QuotaManager(db)
        cost_estimator = CostEstimator(db)
        
        try:
            # STEP 1: Estimate cost
            estimated_cost = cost_estimator.estimate_action_cost(
                agent_id=self.agent_id,
                action_type="tool_call",
                context={"tool_name": tool_call.name}
            )
            logger.debug(f"Estimated cost for {tool_call.name}: {estimated_cost} points")
            
            # STEP 2: Pre-check (includes concurrency check)
            quota_result = await quota_manager.check_action_allowed(
                agent_id=self.agent_id,
                action_type="tool_call",
                context={"tool_name": tool_call.name},
                estimated_cost=estimated_cost
            )
            
            if not quota_result.allowed:
                logger.warning(f"Action blocked for agent {self.agent_id}: {quota_result.reason}")
                raise QuotaExhaustedError(
                    f"Cannot execute tool: {quota_result.reason}. "
                    f"Retry in {quota_result.retry_after} seconds."
                )
            
            # STEP 3: Create assessment record & reserve slot
            assessment_record = quota_manager.create_assessment_record(
                agent_id=self.agent_id,
                ecosystem_id=self.agent_config["ecosystem_id"],
                action_type="tool_call",
                action_details={
                    "tool_name": tool_call.name,
                    "arguments": tool_call.args,
                    "estimated_cost": estimated_cost
                },
                duration_ms=0,  # Will be updated
                success=False,  # Will be updated
                conversation_id=self.current_conversation_id
            )
            
            reservation = quota_manager.reserve_action_slot(
                agent_id=self.agent_id,
                assessment_id=assessment_record["id"],
                estimated_cost=estimated_cost
            )
            
            logger.info(
                f"Reserved action slot for agent {self.agent_id}: "
                f"{reservation['actions_in_progress']}/{reservation['max_concurrent']} in progress"
            )
            
            # STEP 4: Execute tool
            start_time = time.time()
            try:
                result = await self.tool_registry.execute_tool(tool_call)
                success = True
            except Exception as tool_error:
                logger.error(f"Tool execution failed: {tool_error}")
                result = {"error": str(tool_error)}
                success = False
            
            duration_ms = int((time.time() - start_time) * 1000)
            
            # STEP 5: Trigger assessment workflow (will release slot)
            # This happens automatically via ActionEventDispatcher or can be called directly
            await self._trigger_assessment_workflow(
                assessment_id=assessment_record["id"],
                agent_id=self.agent_id,
                action_type="tool_call",
                action_details={
                    "tool_name": tool_call.name,
                    "arguments": tool_call.args,
                    "result": result if success else None,
                    "error": result.get("error") if not success else None
                },
                duration_ms=duration_ms,
                success=success,
                estimated_cost=estimated_cost
            )
            
            return result
            
        except QuotaExhaustedError:
            # Quota exhausted, don't release slot (wasn't reserved)
            raise
        
        except Exception as e:
            # IMPORTANT: Release slot on unexpected error
            if 'assessment_record' in locals():
                logger.error(f"Unexpected error, releasing slot: {e}")
                quota_manager.release_action_slot(
                    agent_id=self.agent_id,
                    assessment_id=assessment_record["id"],
                    final_cost=estimated_cost or 0,
                    reserved_cost=estimated_cost
                )
            raise
        
        finally:
            db.close()
    
    async def _trigger_assessment_workflow(
        self,
        assessment_id: int,
        agent_id: int,
        action_type: str,
        action_details: Dict[str, Any],
        duration_ms: int,
        success: bool,
        estimated_cost: Optional[int] = None
    ):
        """
        Trigger the assessment workflow.
        This can be done via:
        1. WorkflowExecutor (immediate)
        2. ActionEventDispatcher (queued)
        3. Background task (async)
        """
        from modules.workflows.executor import WorkflowExecutor
        from modules.database import SessionLocal
        
        db = SessionLocal()
        try:
            # Get the assessment workflow
            workflow = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.slug == "agent-self-assessment",
                LangGraphWorkflow.is_active == True
            ).first()
            
            if not workflow:
                logger.error("agent-self-assessment workflow not found!")
                # Fallback: manually release slot
                quota_manager = QuotaManager(db)
                quota_manager.release_action_slot(
                    agent_id=agent_id,
                    assessment_id=assessment_id,
                    final_cost=estimated_cost or 5,  # Use estimate or default
                    reserved_cost=estimated_cost
                )
                return
            
            # Execute assessment workflow
            executor = WorkflowExecutor(db)
            await executor.execute_workflow(
                workflow_id=workflow.id,
                input_state={
                    "agent_id": agent_id,
                    "action_type": action_type,
                    "action_details": action_details,
                    "duration_ms": duration_ms,
                    "success": success,
                    "estimated_cost": estimated_cost
                },
                triggered_by="system",
                background=True  # Non-blocking
            )
            
            logger.info(f"Triggered assessment workflow for assessment {assessment_id}")
            
        finally:
            db.close()
```

---

### 2. MCP Client Integration

For MCP server calls:

```python
# modules/mcp/client.py

class MCPClient:
    async def call_tool(
        self,
        server_id: int,
        tool_name: str,
        arguments: Dict[str, Any]
    ):
        """Call MCP server tool with concurrency control."""
        from modules.database import SessionLocal
        from modules.resource_management import QuotaManager, CostEstimator
        
        db = SessionLocal()
        quota_manager = QuotaManager(db)
        cost_estimator = CostEstimator(db)
        
        try:
            # Estimate cost (MCP-specific)
            estimated_cost = cost_estimator.estimate_action_cost(
                agent_id=self.agent_id,
                action_type="mcp_call",
                context={
                    "mcp_server_id": server_id,
                    "tool_name": tool_name
                }
            )
            
            # Pre-check
            quota_result = await quota_manager.check_action_allowed(
                agent_id=self.agent_id,
                action_type="mcp_call",
                context={"mcp_server_id": server_id, "tool_name": tool_name},
                estimated_cost=estimated_cost
            )
            
            if not quota_result.allowed:
                raise QuotaExhaustedError(quota_result.reason)
            
            # Reserve slot
            assessment_record = quota_manager.create_assessment_record(
                agent_id=self.agent_id,
                ecosystem_id=self.ecosystem_id,
                action_type="mcp_call",
                action_details={
                    "mcp_server_id": server_id,
                    "tool_name": tool_name,
                    "arguments": arguments
                },
                duration_ms=0,
                success=False
            )
            
            quota_manager.reserve_action_slot(
                agent_id=self.agent_id,
                assessment_id=assessment_record["id"],
                estimated_cost=estimated_cost
            )
            
            # Call MCP server
            start_time = time.time()
            result = await self._call_mcp_server(server_id, tool_name, arguments)
            duration_ms = int((time.time() - start_time) * 1000)
            
            # Trigger assessment
            await self._trigger_mcp_assessment(
                assessment_record["id"],
                duration_ms,
                result,
                estimated_cost
            )
            
            return result
            
        finally:
            db.close()
```

---

### 3. Workflow Node Integration

For workflow nodes that execute tools:

```python
# modules/workflows/nodes/tool_call.py

class ToolCallNode(WorkflowNode):
    async def execute(self, state: Dict[str, Any], config: Dict[str, Any]) -> Dict[str, Any]:
        """Execute tool call with concurrency control."""
        from modules.resource_management import QuotaManager, CostEstimator
        
        agent_id = state.get("agent_id")
        if not agent_id:
            return {"error": "No agent_id in state"}
        
        quota_manager = QuotaManager(self.db)
        cost_estimator = CostEstimator(self.db)
        
        tool_name = config.get("tool_name")
        estimated_cost = cost_estimator.estimate_tool_cost(tool_name, agent_id)
        
        # Pre-check
        quota_result = await quota_manager.check_action_allowed(
            agent_id=agent_id,
            action_type="workflow_node",
            context={"tool_name": tool_name},
            estimated_cost=estimated_cost
        )
        
        if not quota_result.allowed:
            return {
                "error": quota_result.reason,
                "retry_after": quota_result.retry_after
            }
        
        # Reserve, execute, assess (same pattern as UnifiedAgent)
        # ...
```

---

### 4. Error Handling

**Critical**: Always release slots on errors!

```python
try:
    # Reserve slot
    reservation = quota_manager.reserve_action_slot(...)
    
    # Execute action
    result = await perform_action()
    
    # Trigger assessment (will release slot)
    await trigger_assessment()
    
except Exception as e:
    # MUST release slot on error
    quota_manager.release_action_slot(
        agent_id=agent_id,
        assessment_id=assessment_id,
        final_cost=estimated_cost or 0,
        reserved_cost=estimated_cost
    )
    raise
```

---

## Configuration Examples

### Per-Agent Override

```python
# Give a trusted agent more concurrent slots
agent_quota = db.query(AgentQuota).filter(
    AgentQuota.agent_id == trusted_agent_id
).first()

agent_quota.max_concurrent_actions = 3  # Allow 3 concurrent
agent_quota.assessment_required = False  # Trust this agent
db.commit()
```

### Per-Ecosystem Override

```python
# All agents in ecosystem get 2 concurrent slots
ecosystem_quota = db.query(EcosystemQuota).filter(
    EcosystemQuota.ecosystem_id == ecosystem_id
).first()

ecosystem_quota.default_max_concurrent_actions = 2
db.commit()
```

### Development Mode

```python
# Disable concurrency control for testing
agent_quota.operational_mode = "development"
agent_quota.max_concurrent_actions = 100
agent_quota.assessment_required = False
db.commit()
```

---

## Monitoring

### Check Agent Status

```python
quota = db.query(AgentQuota).filter(
    AgentQuota.agent_id == agent_id
).first()

print(f"Actions in progress: {quota.actions_in_progress}/{quota.max_concurrent_actions}")
print(f"Assessment required: {quota.assessment_required}")
print(f"Remaining quota: {quota.current_action_points}")
```

### Dashboard Query

```sql
-- Show all agents with in-progress actions
SELECT 
    a.name as agent_name,
    aq.actions_in_progress,
    aq.max_concurrent_actions,
    aq.current_action_points,
    aq.operational_mode
FROM agent_quotas aq
JOIN agents a ON aq.agent_id = a.id
WHERE aq.actions_in_progress > 0
ORDER BY aq.actions_in_progress DESC;
```

---

## Testing

### Test Scenario 1: Single Concurrency

```python
# Agent with max_concurrent=1 tries to execute 2 actions
agent_quota.max_concurrent_actions = 1

# Action 1
result1 = await agent._execute_tool_call(tool_call_1)  # SUCCESS (slot 1/1)

# Action 2 (before assessment 1 completes)
result2 = await agent._execute_tool_call(tool_call_2)  # BLOCKED!
# Error: "Concurrency limit reached: 1/1 actions in progress"

# After assessment 1 completes
result2 = await agent._execute_tool_call(tool_call_2)  # SUCCESS (slot 1/1)
```

### Test Scenario 2: Cost Reservation

```python
# Agent has 100 points, tool estimated at 80 points
quota.current_action_points = 100
estimated_cost = 80

# Reserve slot
quota_manager.reserve_action_slot(agent_id, assessment_id, estimated_cost)
# Quota now: 100 - 80 = 20 points remaining (reserved)

# Assessment completes with actual cost of 70
quota_manager.record_self_assessed_cost(
    agent_id=agent_id,
    assessment_id=assessment_id,
    self_assessed_cost=70,
    # ...
)
# Quota now: 20 + (80 - 70) = 30 points remaining
# Slot released
```

---

## Troubleshooting

### Problem: Actions blocked even after assessment completes

**Check**: Are slots being released?

```python
# Verify release is happening
quota = db.query(AgentQuota).filter(AgentQuota.agent_id == agent_id).first()
print(f"In progress: {quota.actions_in_progress}")  # Should be 0 after assessment
```

**Fix**: Ensure `auto_release_slot=True` in `record_self_assessed_cost()`.

### Problem: Slots leak (never released)

**Check**: Error handling

```python
# Add try/finally to ensure release
finally:
    if 'assessment_record' in locals():
        quota_manager.release_action_slot(...)
```

---

## Summary

**Integration Checklist**:
- [x] Extend `UnifiedAgent._execute_tool_call()` with concurrency control
- [x] Integrate `CostEstimator` for optimistic reservation
- [x] Reserve slots before actions execute
- [x] Trigger assessment workflows after actions complete
- [x] Release slots in assessment workflow
- [x] Handle errors with slot cleanup
- [x] Configure per agent/ecosystem
- [x] Monitor via dashboard

**Result**: Agents can no longer spam actions. Each action waits for its assessment to complete before the next action can proceed, preventing runaway costs.


