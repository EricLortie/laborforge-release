# Task Execution Routing in UnifiedTaskScheduler

## Overview

The `UnifiedTaskScheduler` routes tasks to different execution methods based on `task.function_name`. This document explains the routing logic and what each executor does.

**File**: `modules/scheduler/__init__.py`

---

## Routing Logic

There are **two** nearly identical routing blocks in the scheduler (lines ~490-525 and ~585-625). Both follow this pattern:

```python
async def _execute_task_by_id(self, task_id: str):
    # ... load task ...
    
    if task.function_name == "agent_task":
        result = await self._execute_agent_task(task, db)
    elif task.function_name == "execute_deferred_conversation_response":
        result = await self._execute_deferred_conversation_response(task, db)
    elif task.function_name == "calculate_platform_metrics":
        result = await self._execute_system_metric_calculation(task)
    # ... many more elif branches ...
    elif task.function_name == "conversation_analysis":
        result = await self._execute_agent_task(task, db)  # ← NEW: Added for monitoring
    else:
        result = await self._execute_custom_task(task)  # ← FALLBACK
```

---

## Execution Methods

### 1. `_execute_agent_task()` - Agent Invocation
**Purpose**: Execute tasks that require an agent to perform work

**Used For**:
- `function_name="agent_task"` - Generic agent tasks (e.g., weekly model sync)
- `function_name="conversation_analysis"` - Conversation analysis by Summarizer agent

**What It Does**:
1. Loads the agent from `task.input_data['agent_id']`
2. Creates a dedicated conversation (`conversation_type="agent_task"`)
3. Creates a user message with task instructions
4. Invokes `_generate_agent_response()` to execute the agent
5. Returns conversation ID and agent response

**Monitoring Events Emitted**:
- ✅ `TASK_STARTED`
- ✅ `TASK_COMPLETED`
- ✅ `TASK_FAILED`

**Example Task**:
```python
Task(
    function_name="agent_task",
    input_data={
        "agent_id": 1,
        "message": "Sync models from OpenRouter"
    }
)
```

---

### 2. `_execute_custom_task()` - Catch-All for Special Tools
**Purpose**: Execute tasks that don't fit other categories (mostly debate tools)

**Used For**:
- `function_name="debate_start_tool"` - Start a debate
- `function_name="debate_close_tool"` - Close a debate
- `function_name="judge_debate_tool"` - Judge a debate
- `function_name="end_debate_tool"` - End a debate
- **Any unrecognized function_name** (fallback)

**What It Does**:
1. Checks if `function_name` matches a known debate tool
2. If yes: Invokes the corresponding LangChain tool directly
3. If no: Returns a generic success message (placeholder)
4. Persists result to database

**Monitoring Events Emitted**:
- ❌ None (this is a gap)

**Example Task**:
```python
Task(
    function_name="debate_start_tool",
    function_params={
        "ecosystem_id": 1,
        "topic": "Should AI have rights?",
        "agent_ids": [1, 2, 3],
        "max_rounds": 5
    }
)
```

**Fallback Behavior**:
If `function_name` is not recognized, returns:
```python
{
    "custom_task_executed": True,
    "task_id": task.task_id,
    "executed_at": "2025-10-27T..."
}
```

---

### 3. Other Specialized Executors

#### System Metrics
- `_execute_system_metric_calculation()` - Platform-wide metrics
- `_execute_system_health_check()` - System health
- `_execute_system_cost_calculation()` - Platform costs
- `_execute_system_data_cleanup()` - Old data cleanup
- `_execute_system_pricing_data_fetch()` - Fetch pricing from providers

#### Analytics
- `_execute_system_analytics_collection()` - Platform analytics
- `_execute_ecosystem_analytics_collection()` - Per-ecosystem analytics
- `_execute_agent_analytics_collection()` - Per-agent analytics

#### RAG/Document Processing
- `_execute_rag_document_processing()` - Process documents for RAG
- `_execute_rag_collection_maintenance()` - Maintain vector collections
- `_execute_rag_index_rebuild()` - Rebuild vector indexes
- `_execute_rag_embedding_update()` - Update embeddings

#### File Processing
- `_execute_file_processing_task()` - Process uploaded files (function_name starts with `process_file_`)

#### Deferred Execution
- `_execute_deferred_conversation_response()` - Retry agent responses after quota block

---

## Why Two Routing Blocks?

There are two nearly identical routing blocks:

1. **`_execute_task_by_id()`** (lines ~490-525)
   - Called when executing a task by its ID
   - Used by API endpoints and scheduled jobs

2. **`_execute_task()`** (lines ~585-625)
   - Called when executing a task object directly
   - Used internally by the scheduler

**They should be kept in sync** when adding new routing rules.

---

## Current Issues & Gaps

### Issue 1: `_execute_custom_task` Has No Monitoring Events
**Problem**: Debate tools and unrecognized tasks don't emit monitoring events

**Impact**: 
- Can't see debate tasks in real-time monitoring
- No visibility into custom tool execution

**Fix**: Add monitoring events to `_execute_custom_task`:
```python
async def _execute_custom_task(self, task: Task) -> Dict[str, Any]:
    try:
        # Emit TASK_STARTED
        await emit_task_event(
            MonitoringEventType.TASK_STARTED,
            task_id=task.task_id,
            ecosystem_id=task.ecosystem_id,
            agent_id=None,
            task_type=task.task_type,
            function_name=task.function_name
        )
        
        # ... execute debate tools ...
        
        # Emit TASK_COMPLETED
        await emit_task_event(
            MonitoringEventType.TASK_COMPLETED,
            task_id=task.task_id,
            ecosystem_id=task.ecosystem_id,
            agent_id=None
        )
        
        return result
    except Exception as e:
        # Emit TASK_FAILED
        await emit_task_event(
            MonitoringEventType.TASK_FAILED,
            task_id=task.task_id,
            ecosystem_id=task.ecosystem_id,
            agent_id=None,
            error=str(e)
        )
        raise
```

---

### Issue 2: Unrecognized Tasks Return Generic Success
**Problem**: If a task has an unrecognized `function_name`, it returns success without doing anything

**Example**:
```python
Task(function_name="do_something_important")
# Returns: {"custom_task_executed": True, ...}
# But nothing actually happened!
```

**Impact**: Silent failures - tasks appear successful but didn't execute

**Fix Options**:
1. **Strict Mode**: Raise an error for unrecognized function names
2. **Logging**: Log a warning when falling back to generic success
3. **Status Field**: Add `"executed": false` to indicate no-op

**Recommended**: Option 1 (strict mode) for production

---

### Issue 3: Debate Tools Are Hardcoded
**Problem**: Debate tools are special-cased in `_execute_custom_task` instead of using the tool registry

**Impact**:
- Inconsistent with other tools
- Hard to extend with new debate features
- No tool versioning or configuration

**Better Approach**: Use the tool registry pattern like other tools

---

## Routing Decision Tree

```
Task arrives
    │
    ├─ function_name == "agent_task"
    │   └─> _execute_agent_task() [HAS MONITORING]
    │
    ├─ function_name == "conversation_analysis"
    │   └─> _execute_agent_task() [HAS MONITORING]
    │
    ├─ function_name == "execute_deferred_conversation_response"
    │   └─> _execute_deferred_conversation_response()
    │
    ├─ function_name starts with "calculate_" or "collect_"
    │   └─> System/Analytics executors
    │
    ├─ function_name starts with "rag_"
    │   └─> RAG executors
    │
    ├─ function_name starts with "process_file_"
    │   └─> _execute_file_processing_task()
    │
    └─ else (unrecognized)
        └─> _execute_custom_task() [NO MONITORING]
            │
            ├─ function_name == "debate_start_tool"
            │   └─> debate_start_tool.invoke()
            │
            ├─ function_name in ("debate_close_tool", "judge_debate_tool", "end_debate_tool")
            │   └─> Corresponding debate tool
            │
            └─ else (truly unrecognized)
                └─> Return generic success (NO-OP!)
```

---

## Recommendations

### Short-Term (MVP)
1. ✅ **DONE**: Route `conversation_analysis` to `_execute_agent_task`
2. ⚠️ **TODO**: Add monitoring events to `_execute_custom_task`
3. ⚠️ **TODO**: Log warnings for unrecognized function names

### Long-Term (Production)
1. Consolidate the two routing blocks into a single method
2. Use a registry pattern instead of giant if/elif chains
3. Make debate tools use the standard tool registry
4. Add strict mode that rejects unrecognized function names
5. Create a task execution plugin system for extensibility

---

## Example: Adding a New Task Type

To add a new task type with monitoring:

1. **If it requires agent invocation**: Use `function_name="agent_task"` with `input_data`
2. **If it's a specialized operation**: Add a new `elif` branch and executor method
3. **If it's a tool call**: Add to tool registry instead of hardcoding

**Example** (specialized operation):
```python
# In routing block
elif task.function_name == "my_new_operation":
    result = await self._execute_my_new_operation(task, db)

# New method
async def _execute_my_new_operation(self, task: Task, db: Session):
    try:
        # Emit TASK_STARTED
        await emit_task_event(...)
        
        # Do the work
        result = do_something()
        
        # Emit TASK_COMPLETED
        await emit_task_event(...)
        
        return result
    except Exception as e:
        # Emit TASK_FAILED
        await emit_task_event(...)
        raise
```

---

## Summary

- **`_execute_agent_task()`**: For tasks that need an agent to do work (HAS monitoring)
- **`_execute_custom_task()`**: Catch-all for debate tools and unrecognized tasks (NO monitoring)
- **Specialized executors**: For system metrics, analytics, RAG, etc.
- **Current gap**: `_execute_custom_task` needs monitoring events
- **Current risk**: Unrecognized tasks silently succeed without doing anything

The recent fix routes `conversation_analysis` to `_execute_agent_task`, which is why monitoring events now work for analysis tasks.

