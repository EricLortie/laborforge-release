# Concurrency Control System

**Version**: 1.1.0  
**Date**: 2025-01-07  
**Status**: ✅ Implemented

---

## Overview

The Concurrency Control System prevents agents from spamming actions before assessments complete, ensuring quota enforcement is effective.

### The Problem

**Without Concurrency Control**:
```
Agent fires Action 1 → Pre-check (1000 pts) → ALLOWED
Agent fires Action 2 → Pre-check (1000 pts) → ALLOWED
Agent fires Action 3 → Pre-check (1000 pts) → ALLOWED
...
Agent fires Action 100 → Pre-check (1000 pts) → ALLOWED

[All 100 execute before any assessment completes]
[All 100 assessments deduct costs]
❌ Agent consumed 100x resources!
```

**With Concurrency Control**:
```
Agent fires Action 1 → Pre-check → Reserve slot (1/1) → ALLOWED
Agent fires Action 2 → Pre-check → BLOCKED (1/1 in use)

[Action 1 completes]
[Assessment runs, releases slot]

Agent fires Action 2 → Pre-check → Reserve slot (1/1) → ALLOWED
✅ Actions are queued properly
```

---

## How It Works

### 1. Action Slots

Each agent has a configurable number of "action slots" (default: 1).

- **Reserve**: Before action executes, increment `actions_in_progress`
- **Execute**: Action runs while slot is reserved
- **Assess**: Honor system assessment determines actual cost
- **Release**: Decrement `actions_in_progress`, allowing next action

### 2. Optimistic Cost Reservation

To prevent overspending, estimated costs can be reserved upfront:

```
Agent has 100 points
Estimated cost: 80 points

[Reserve] → 100 - 80 = 20 points remaining (reserved)
[Execute] → Action completes
[Assess] → Actual cost: 70 points
[Release] → 20 + (80 - 70) = 30 points final
```

### 3. Assessment Status Tracking

Assessments track their lifecycle:

- **pending**: Created, not yet being assessed
- **assessing**: Slot reserved, action executing
- **complete**: Assessment finished, slot released
- **failed**: Assessment failed, slot released with cleanup

---

## Database Schema

### ActionCostAssessment

```python
assessment_status = Column(String(20), default='pending', index=True)
cost_reserved = Column(Integer, nullable=True)  # Estimated cost reserved
```

### AgentQuota

```python
actions_in_progress = Column(Integer, default=0)  # Current in-flight actions
max_concurrent_actions = Column(Integer, default=1)  # Configurable limit
assessment_required = Column(Boolean, default=True)  # Enforce concurrency
```

### EcosystemQuota

```python
default_max_concurrent_actions = Column(Integer, default=1)  # Default for new agents
```

---

## Configuration

### System Defaults

```yaml
# imports/system/resource_management/honor_system_config.yaml

concurrency:
  enabled: true
  default_max_concurrent_actions: 1  # Conservative
  assessment_required: true
  optimistic_reservation: true
  
  mode_overrides:
    development:
      max_concurrent_actions: 10
      assessment_required: false
    
    production_controlled:
      max_concurrent_actions: 1
      assessment_required: true
    
    production_unrestricted:
      max_concurrent_actions: 100
      assessment_required: false
```

### Per-Agent Override

```python
agent_quota.max_concurrent_actions = 3  # Allow 3 concurrent
agent_quota.assessment_required = False  # Trust this agent
```

### Per-Ecosystem Override

```python
ecosystem_quota.default_max_concurrent_actions = 2  # All new agents get 2
```

---

## QuotaManager API

### check_action_allowed()

```python
quota_result = await quota_manager.check_action_allowed(
    agent_id=agent_id,
    action_type="tool_call",
    context={"tool_name": "web_search"},
    estimated_cost=5  # Optional
)

if not quota_result.allowed:
    raise QuotaExhaustedError(quota_result.reason)
```

**Returns**: `ActionResult` with:
- `allowed`: bool
- `reason`: str (if blocked)
- `remaining_quota`: int
- `retry_after`: int (seconds)

**Blocks on**:
- Concurrency limit reached (`actions_in_progress >= max_concurrent_actions`)
- Insufficient action points
- Rate limit exceeded
- Agent suspended

### reserve_action_slot()

```python
reservation = quota_manager.reserve_action_slot(
    agent_id=agent_id,
    assessment_id=assessment_id,
    estimated_cost=5  # Optional optimistic reservation
)

# Returns:
# {
#     "assessment_id": int,
#     "actions_in_progress": int,
#     "max_concurrent": int,
#     "reserved_points": int,
#     "remaining_quota": int
# }
```

**Effects**:
- Increments `actions_in_progress`
- Deducts `estimated_cost` from quota (if provided)
- Updates assessment status to `'assessing'`

### release_action_slot()

```python
quota_manager.release_action_slot(
    agent_id=agent_id,
    assessment_id=assessment_id,
    final_cost=7,  # Actual assessed cost
    reserved_cost=5  # What was reserved
)
```

**Effects**:
- Decrements `actions_in_progress`
- Adjusts quota for difference between reserved and actual cost
- Called automatically by `record_self_assessed_cost()`

### record_self_assessed_cost()

```python
result = quota_manager.record_self_assessed_cost(
    agent_id=agent_id,
    assessment_id=assessment_id,
    self_assessed_cost=7,
    self_assessment_reasoning="Web API call (5) + processing (2)",
    self_assessment_breakdown={"api": 5, "processing": 2},
    auto_release_slot=True  # Automatically releases slot
)

# Returns:
# {
#     "assessment_id": int,
#     "final_cost": int,
#     "points_deducted": int,
#     "remaining_quota": int,
#     "actions_in_progress": int,  # After release
#     "quota_exhausted": bool,
#     "flagged": bool
# }
```

---

## CostEstimator API

### estimate_action_cost()

```python
from modules.resource_management import CostEstimator

cost_estimator = CostEstimator(db)

estimated_cost = cost_estimator.estimate_action_cost(
    agent_id=agent_id,
    action_type="tool_call",
    context={"tool_name": "web_search"}
)

# Uses (in order):
# 1. Tool-specific historical average (this agent)
# 2. Tool-specific historical average (all agents)
# 3. Action type historical average (this agent)
# 4. Action type historical average (all agents)
# 5. Pre-configured tool estimate
# 6. Default fallback
```

**Pre-configured estimates**:
```python
TOOL_ESTIMATES = {
    'get_current_time': 0,
    'web_search': 5,
    'generate_image': 15,
    'execute_code': 20,
    # ... etc
}

DEFAULT_ESTIMATES = {
    'tool_call': 5,
    'mcp_call': 5,
    'message': 1,
    'scheduled_task': 10,
}
```

---

## Integration Pattern

### Standard Flow

```python
# 1. Estimate cost
estimated_cost = cost_estimator.estimate_action_cost(...)

# 2. Pre-check (includes concurrency check)
quota_result = await quota_manager.check_action_allowed(
    estimated_cost=estimated_cost
)

if not quota_result.allowed:
    raise QuotaExhaustedError(quota_result.reason)

# 3. Create assessment & reserve slot
assessment = quota_manager.create_assessment_record(...)
reservation = quota_manager.reserve_action_slot(
    assessment_id=assessment["id"],
    estimated_cost=estimated_cost
)

try:
    # 4. Execute action
    result = await execute_action()
    
    # 5. Trigger assessment workflow (will release slot)
    await trigger_assessment_workflow(assessment["id"])
    
except Exception as e:
    # CRITICAL: Release slot on error
    quota_manager.release_action_slot(
        assessment_id=assessment["id"],
        final_cost=estimated_cost or 0,
        reserved_cost=estimated_cost
    )
    raise
```

---

## Monitoring

### Check Agent Status

```python
quota = db.query(AgentQuota).filter(AgentQuota.agent_id == agent_id).first()

print(f"In Progress: {quota.actions_in_progress}/{quota.max_concurrent_actions}")
print(f"Remaining Quota: {quota.current_action_points}")
print(f"Assessment Required: {quota.assessment_required}")
```

### Dashboard Queries

```sql
-- Agents with actions in-progress
SELECT 
    a.name,
    aq.actions_in_progress,
    aq.max_concurrent_actions,
    aq.current_action_points
FROM agent_quotas aq
JOIN agents a ON aq.agent_id = a.id
WHERE aq.actions_in_progress > 0;

-- Assessments currently assessing
SELECT 
    a.name as agent_name,
    aca.action_type,
    aca.cost_reserved,
    aca.assessment_status,
    aca.timestamp
FROM action_cost_assessments aca
JOIN agents a ON aca.agent_id = a.id
WHERE aca.assessment_status = 'assessing'
ORDER BY aca.timestamp DESC;
```

---

## Benefits

| Benefit | Description |
|---------|-------------|
| **Prevents Spam** | Agents can't fire 100 actions before assessment |
| **Cost Control** | Optimistic reservation prevents overspending |
| **Fair Queuing** | Actions wait their turn |
| **Observable** | Clear visibility into in-flight actions |
| **Configurable** | Adjust limits per agent/ecosystem/mode |
| **Graceful** | Blocked actions get clear retry guidance |

---

## Testing

### Test Concurrency Blocking

```python
# Set max_concurrent_actions = 1
agent_quota.max_concurrent_actions = 1

# Fire two actions rapidly
result1 = await agent.execute_tool_call(tool1)  # SUCCESS (1/1 in progress)
result2 = await agent.execute_tool_call(tool2)  # BLOCKED (1/1 in progress)

# Wait for assessment 1 to complete
await asyncio.sleep(5)

result2 = await agent.execute_tool_call(tool2)  # SUCCESS (0/1 → 1/1 in progress)
```

### Test Cost Reservation

```python
# Agent has 100 points
quota.current_action_points = 100

# Estimate: 80 points
estimated_cost = 80

# Reserve
quota_manager.reserve_action_slot(agent_id, assessment_id, estimated_cost)
assert quota.current_action_points == 20  # 100 - 80

# Actual cost: 70 points
quota_manager.record_self_assessed_cost(
    agent_id=agent_id,
    assessment_id=assessment_id,
    self_assessed_cost=70,
    # ...
)
assert quota.current_action_points == 30  # 20 + (80 - 70)
```

---

## Error Handling

### Critical: Always Release Slots

```python
try:
    reservation = quota_manager.reserve_action_slot(...)
    result = await execute_action()
    await trigger_assessment()
except Exception as e:
    # MUST release on error
    quota_manager.release_action_slot(
        assessment_id=assessment_id,
        final_cost=estimated_cost or 0,
        reserved_cost=estimated_cost
    )
    raise
```

### Handle Missing Assessment Workflow

```python
if not assessment_workflow_exists():
    # Fallback: manually release slot
    quota_manager.release_action_slot(
        assessment_id=assessment_id,
        final_cost=estimated_cost or default_cost,
        reserved_cost=estimated_cost
    )
```

---

## Files

```
+ alembic/versions/h9c3e74f5d1a_add_honor_system_resource_management.py (updated)
~ modules/models.py (ActionCostAssessment, AgentQuota, EcosystemQuota updated)
~ modules/resource_management/quota_manager.py (reserve/release methods added)
+ modules/resource_management/cost_estimator.py
~ imports/system/resource_management/honor_system_config.yaml (concurrency config added)
+ docs/features/agent-resource-management/CONCURRENCY_CONTROL.md
+ docs/features/agent-resource-management/CONCURRENCY_INTEGRATION.md
```

---

## Summary

Concurrency control adds a critical "queue" layer to the honor system, preventing agents from spamming actions. By limiting concurrent actions and using optimistic cost reservation, the system ensures:

1. **No action spam**: Agents wait for assessment before next action
2. **No overspending**: Costs reserved upfront, adjusted after assessment
3. **Full observability**: See exactly what each agent is doing
4. **Flexible configuration**: Adjust per agent/ecosystem/mode
5. **Graceful degradation**: Clear errors when blocked

**Integration is straightforward**: Wrap existing action execution with reserve/release calls. The assessment workflow handles release automatically.


