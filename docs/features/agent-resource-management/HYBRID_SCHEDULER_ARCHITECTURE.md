# Hybrid Synchronous + APScheduler Architecture

## Overview

The Agent Resource Management system now implements a **hybrid execution model** that combines LangGraph's synchronous agent orchestration with APScheduler's asynchronous task execution. This allows agents to respond immediately when quota is available, or defer work gracefully when blocked by resource constraints.

## Architecture

### High-Level Flow

```
User Message → Supervisor → Agent Node
                              ↓
                      [Quota Pre-Check]
                              ↓
                  ┌───────────┴───────────┐
                  ↓                       ↓
            [ALLOWED]                [BLOCKED]
                  ↓                       ↓
        Immediate Response         Deferred Execution
        (Synchronous)              (APScheduler)
                  ↓                       ↓
        Response in chat         Acknowledgment + Task ID
                                          ↓
                                   [Background Processing]
                                          ↓
                                   Re-check quota (10s intervals)
                                          ↓
                                   Execute when available
                                          ↓
                                   Post response to conversation
```

### Components

#### 1. **QuotaAwareAgentNode** (`graph_factory.py`)

A LangGraph-compatible wrapper that intercepts agent calls and enforces quota checks.

**Location**: `modules/conversations/graph_factory.py:265-351`

**Key Features**:
- ✅ Pre-checks quota before agent execution
- ✅ Synchronous immediate response when quota available
- ✅ Deferred scheduling when quota blocked
- ✅ Returns acknowledgment messages for user feedback
- ✅ Full LangGraph compatibility

**Code Structure**:
```python
class QuotaAwareAgentNode:
    async def __call__(self, state, config=None):
        check = await quota_manager.check_action_allowed(...)
        
        if check.allowed:
            # Immediate execution
            return await self.base_agent.ainvoke(state, config)
        else:
            # Schedule for later
            task_id = await scheduler.schedule_agent_conversation_response(...)
            return {"messages": [acknowledgment_message]}
```

#### 2. **Deferred Conversation Response** (`scheduler.py`)

APScheduler task management for delayed agent responses.

**Location**: `modules/scheduler.py:1135-1339`

**Key Methods**:

##### `schedule_agent_conversation_response()`
Creates a scheduled task for deferred agent execution.

**Parameters**:
- `agent_id`: ID of agent that should respond
- `conversation_id`: ID of conversation
- `messages`: Serialized message history for context
- `execute_after`: Seconds to wait before attempting execution

**Returns**: `task_id` for tracking

##### `_execute_deferred_conversation_response()`
Executes the deferred task when scheduled.

**Flow**:
1. Re-check quota (may have changed since scheduling)
2. If available: Execute agent turn
3. If still blocked: Reschedule with exponential backoff
4. If max retries reached: Give up and log error

**Backoff Strategy**: `[10s, 30s, 60s, 120s, 300s]`

#### 3. **Agent Turn Execution** (`graph_executor.py`)

Targeted execution method for deferred agent responses.

**Location**: `modules/conversations/graph_executor.py:121-244`

**Method**: `execute_agent_turn()`

**Key Features**:
- ✅ Resumes LangGraph from checkpoint state
- ✅ Executes specific agent's turn
- ✅ Saves message to database
- ✅ Triggers cost assessment workflow
- ✅ Handles errors gracefully

**Flow**:
```python
async def execute_agent_turn(conversation, agent_id, context_messages):
    # Get graph and current state
    graph = self._get_or_build_graph(conversation)
    state = await graph.aget_state(config)
    
    # Resume from checkpoint
    async for chunk in graph.astream(None, config):
        # Process agent response
        # Save to database
        # Trigger assessment
```

## User Experience

### Scenario 1: Agent Has Quota

```
User: "Research Agent, analyze this data"
  ↓
Supervisor assigns to Research Agent
  ↓
[Quota Check: ✅ Available]
  ↓
Research Agent responds immediately
  ↓
User sees response in real-time (SSE streaming)
```

**User sees**: Normal conversation flow, no indication of quota check.

### Scenario 2: Agent Is Blocked

```
User: "Research Agent, analyze this data"
  ↓
Supervisor assigns to Research Agent
  ↓
[Quota Check: ❌ Blocked - 1/1 concurrent actions]
  ↓
Task scheduled via APScheduler (retry in 30s)
  ↓
Immediate acknowledgment returned
  ↓
User sees: "[Research Agent is currently at capacity. 
            Response scheduled and will be delivered in 
            approximately 30 seconds.]"
  ↓
[Background] APScheduler polls every 10s
  ↓
Quota becomes available
  ↓
Agent responds to conversation
  ↓
User sees new message appear in conversation
```

**User sees**: 
1. Acknowledgment that work is scheduled
2. Later: Agent's actual response appears in conversation

### Scenario 3: Multiple Retries

```
Agent blocked → Retry in 10s
Still blocked → Retry in 30s
Still blocked → Retry in 60s
Still blocked → Retry in 120s
Still blocked → Retry in 300s
Still blocked → Give up (log error)
```

**Max retries**: 5 (configurable in task creation)

## Integration with Existing Systems

### LangGraph Integration

The hybrid approach is fully compatible with LangGraph's architecture:

✅ **Checkpointing**: Deferred responses resume from saved checkpoints
✅ **Supervisor Pattern**: Supervisor continues with other agents while one is deferred
✅ **State Management**: Graph state is preserved and continues correctly
✅ **Streaming**: Both immediate and deferred responses use same streaming mechanism

### Resource Management Integration

Deferred execution integrates with the full quota system:

✅ **Concurrency Control**: `actions_in_progress` respected
✅ **Action Points**: Quota checked before execution
✅ **Cost Assessment**: Honor system workflow triggered after deferred responses
✅ **Rate Limiting**: Time-based restrictions enforced

### APScheduler Integration

Leverages existing scheduler infrastructure:

✅ **Database Persistence**: Tasks survive app restarts
✅ **Priority Management**: Agent responses use "normal" priority
✅ **Ecosystem Tracking**: Tasks associated with correct ecosystem
✅ **Background Processing**: 10-second polling loop handles execution

## Configuration

### Quota Settings

Control when agents are blocked via cascading configuration:

```yaml
# System defaults
resource_management:
  quota_system:
    enabled: true
  concurrency:
    default_max_concurrent_actions: 1  # Block after 1 concurrent action
    assessment_required: true
```

### Scheduler Settings

APScheduler configuration in `modules/scheduler.py`:

```python
job_defaults = {
    'coalesce': False,
    'max_instances': 3,
    'misfire_grace_time': 30
}
```

### Retry Configuration

Backoff delays in `_execute_deferred_conversation_response`:

```python
backoff_delays = [10, 30, 60, 120, 300]  # Exponential backoff
max_retries = 5  # Task input_data
```

## Database Schema

### Task Table Fields

Deferred conversation responses use these fields:

```python
Task(
    task_id="agent_response_{agent_id}_{conversation_id}_{uuid}",
    task_type="agent",
    task_category="conversation_response",
    function_name="execute_deferred_conversation_response",
    input_data={
        "agent_id": int,
        "conversation_id": int,
        "messages": List[Dict],
        "retry_count": int,
        "max_retries": int
    },
    status="scheduled",
    priority="normal",
    target_agent_id=int,
    ecosystem_id=int,
    scheduled_for=datetime
)
```

## Error Handling

### Quota Still Blocked After Max Retries

```python
if retry_count >= max_retries:
    logger.warning(
        f"Max retries ({max_retries}) reached for agent {agent_id}. "
        f"Giving up. Reason: {check.reason}"
    )
    return {
        "success": False,
        "error": f"Max retries reached. Reason: {check.reason}"
    }
```

**Result**: Task fails, error logged, no response posted to conversation.

### Conversation Deleted

```python
if not conversation:
    return {
        "success": False,
        "error": "Conversation not found"
    }
```

**Result**: Task fails gracefully, no crash.

### Agent Deleted

```python
if not agent:
    return {
        "success": False,
        "error": "Agent not found"
    }
```

**Result**: Task fails gracefully, no crash.

### Graph Execution Error

```python
except Exception as e:
    logger.error(f"Failed to execute deferred agent response: {e}")
    return {
        "success": False,
        "error": str(e),
        "traceback": traceback.format_exc()
    }
```

**Result**: Error logged with full traceback, task marked failed.

## Testing

### Test Scenarios

1. **Immediate Response (Quota Available)**
   - Create multi-agent conversation
   - Send message
   - Verify agent responds immediately
   - Verify no task created

2. **Deferred Response (Quota Blocked)**
   - Set `max_concurrent_actions: 1` for agent
   - Block agent with one action
   - Send message
   - Verify acknowledgment message
   - Verify task created in database
   - Wait for task execution
   - Verify deferred response appears

3. **Exponential Backoff**
   - Keep agent blocked for extended period
   - Monitor task retry_count
   - Verify backoff delays: 10s, 30s, 60s, 120s, 300s

4. **Max Retries Exceeded**
   - Keep agent blocked indefinitely
   - Verify task gives up after 5 retries
   - Verify error logged

5. **Multiple Agents, Mixed Availability**
   - Supervisor conversation with 3 agents
   - Block agent 1, keep agents 2 and 3 available
   - Send message requiring all 3
   - Verify agents 2 and 3 respond immediately
   - Verify agent 1 defers
   - Verify conversation continues

## Performance Considerations

### Immediate Responses

**Latency**: No additional overhead (standard LangGraph execution)

**Throughput**: Limited by agent quota settings

### Deferred Responses

**Latency**: Depends on quota availability and retry delay
- Best case: 10s (first retry)
- Worst case: ~520s (10 + 30 + 60 + 120 + 300)

**Throughput**: APScheduler polls every 10s, processes all pending tasks

### Scalability

**Database Load**: One task per deferred response
- Task creation: 1 write
- Task polling: Background query every 10s
- Task execution: 1 read + status updates

**Memory**: Minimal (task data serialized to database)

## Future Enhancements

### Potential Improvements

1. **Dynamic Backoff**
   - Adjust delays based on quota regeneration rates
   - Use `next_regeneration` from quota check

2. **Priority Queuing**
   - Allow "urgent" deferred tasks to jump queue
   - Useful for admin commands or critical agents

3. **User Notifications**
   - WebSocket notification when deferred response arrives
   - Email notification for long-running deferred tasks

4. **Quota Prediction**
   - Estimate when agent will have quota
   - Show more accurate ETA in acknowledgment

5. **Supervisor Intelligence**
   - Supervisor could pick different agent if one is blocked
   - Fallback to alternative specialists

## Related Documentation

- [Agent Resource Management Design Spec](./DESIGN_SPEC.md)
- [Concurrency Control](./CONCURRENCY_CONTROL.md)
- [Honor System Architecture](./DESIGN_SPEC.md#honor-system-architecture)
- [Living Test Bed](./LIVING_TESTBED.md)

## Summary

The hybrid synchronous + APScheduler architecture provides:

✅ **Immediate responses** when agents have quota
✅ **Graceful degradation** when agents are blocked
✅ **User feedback** via acknowledgment messages
✅ **Automatic retry** with exponential backoff
✅ **Full LangGraph compatibility** with no breaking changes
✅ **Robust error handling** for production readiness
✅ **Seamless integration** with existing quota and scheduler systems

This design ensures that quota enforcement never breaks conversation flow, while maintaining strict resource limits and providing excellent user experience.


