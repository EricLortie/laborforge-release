# ReflectionNode - Technical Guide & Use Cases

**Created**: 2025-11-04  
**Version**: 1.0.0  
**Status**: ✅ Production Ready

---

## Table of Contents

1. [Overview](#overview)
2. [Technical Implementation](#technical-implementation)
3. [Configuration Options](#configuration-options)
4. [How It Works](#how-it-works)
5. [Use Cases](#use-cases)
6. [Integration Patterns](#integration-patterns)
7. [Examples](#examples)

---

## Overview

**ReflectionNode** is a workflow node that enables **systematic reflection** in any LangGraph workflow.

**Key Concept**: It prepares a reflection prompt and context, allowing an agent to:
- Analyze workflow results
- Compare to historical data (via memory)
- Identify patterns, trends, or anomalies
- Decide on follow-up actions
- Optionally persist insights to memory

**Philosophy**: Reflection should be **opt-in**, not mandatory. Workflows can include it when introspection adds value.

---

## Technical Implementation

### Class Definition

**File**: `modules/workflows/nodes/system.py`

```python
class ReflectionNode(WorkflowNode):
    """
    Enable systematic reflection in any workflow.
    
    This node prepares a reflection prompt and context for an agent to analyze
    workflow outcomes and optionally save insights to memory.
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "reflection", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # 1. Get configuration
        # 2. Build reflection context based on scope
        # 3. Optionally auto-save to memory
        # 4. Return state updates with reflection data
```

### Node Type Registration

**Registered in**:
- `modules/workflows/nodes/__init__.py` - Exported as `ReflectionNode`
- `modules/workflows/compiler.py` - Registered as `"reflection"` node type

**Usage in YAML**:
```yaml
nodes:
  - id: reflection_1
    type: reflection  # ← Node type
    data:
      config:
        reflection_prompt: "..."
        reflection_scope: "all"
```

---

## Configuration Options

### Required Parameters

#### `reflection_prompt` (string, required)

**Purpose**: Guides what the agent should reflect on

**Supports State Interpolation**:
```yaml
reflection_prompt: |
  Review the analytics collected:
  - Platform metrics: {{state.platform_metrics}}
  - Cost today: ${{state.total_cost}}
  
  Reflect on:
  1. What patterns do you see?
  2. Are there anomalies?
  3. What actions should be taken?
```

**Best Practices**:
- Be specific about what to analyze
- Ask concrete questions
- Guide towards actionable insights
- Include relevant state variables

---

### Optional Parameters

#### `reflection_scope` (string, default: "all")

**Purpose**: Controls what context is included in reflection

**Options**:
- `"all"` - Include everything (data, errors, workflow metadata)
- `"data"` - Include only workflow data (`state.data`)
- `"errors"` - Include only errors (`state.errors`)
- `"workflow_result"` - Include workflow execution metadata only

**Example**:
```yaml
reflection_scope: "data"  # Only reflect on data, ignore errors
```

---

#### `auto_memory_save` (boolean, default: false)

**Purpose**: Automatically save reflection context to agent memory

**When Enabled**:
- Reflection context is saved to memory **before** agent analyzes it
- Creates a "breadcrumb" of workflow execution
- Useful for audit trails or debugging

**When Disabled** (recommended):
- Agent decides what to save via `save_agent_memory` tool
- More flexible - agent saves insights, not raw context
- Reduces memory clutter

**Example**:
```yaml
auto_memory_save: true
memory_category: "workflow_reflection"
memory_importance: 0.75
```

---

#### `memory_category` (string, default: "workflow_reflection")

**Purpose**: Categorizes saved memories for easy retrieval

**Common Categories**:
- `"analytics_reflection"` - Platform analytics insights
- `"workflow_reflection"` - General workflow outcomes
- `"error_analysis"` - Post-mortem reflections
- `"performance_review"` - Agent performance assessments

---

#### `memory_importance` (float, default: 0.75)

**Purpose**: Sets importance score for saved memories (0.0 - 1.0)

**Guidelines**:
- `0.9-1.0` - Critical insights (security issues, major patterns)
- `0.75-0.89` - Important insights (cost spikes, performance trends)
- `0.5-0.74` - Moderate insights (minor observations)
- `0.0-0.49` - Low priority (routine checks)

---

#### `output_key` (string, default: "reflection_result")

**Purpose**: State key where reflection results are stored

**Example**:
```yaml
output_key: "analytics_reflection"
```

**State After Execution**:
```python
state["data"]["analytics_reflection"] = {
    "reflection_prepared": True,
    "memory_saved": False,
    "reflection_prompt": "...",
    "reflection_scope": "all",
    "agent_id": 1
}
```

---

#### `agent_id_key` (string, default: "agent_id")

**Purpose**: State key containing the agent ID for memory operations

**Example**:
```yaml
agent_id_key: "executing_agent_id"  # If agent ID is stored elsewhere
```

---

## How It Works

### Execution Flow

```
1. ReflectionNode.execute() is called
   ↓
2. Interpolate reflection_prompt with state values
   ↓
3. Build reflection context based on scope
   ↓
4. (Optional) Auto-save context to memory
   ↓
5. Return state updates with reflection data
   ↓
6. Next node receives state with reflection_enabled=true
   ↓
7. If next node is AgentNode, agent uses reflection prompt
```

### State Updates Returned

```python
{
    "data": {
        "reflection_result": {
            "reflection_prepared": True,
            "memory_saved": False,  # True if auto_memory_save enabled
            "reflection_prompt": "Full prompt text...",
            "reflection_scope": "all",
            "agent_id": 1
        },
        "reflection_enabled": True,
        "reflection_data": {
            "reflection_prompt": "...",
            "reflection_context": {...},
            "reflection_scope": "all",
            "agent_id": 1,
            "timestamp": "2025-11-04T12:00:00",
            "workflow_id": 16,
            "execution_id": 3
        }
    },
    "logs": [
        "[reflection_1] Reflection phase initiated",
        "Scope: all, Memory save: False"
    ]
}
```

---

### Reflection Context Structure

The `reflection_context` built by `_build_reflection_context()`:

```python
# scope="all"
{
    "data": {
        "platform_metrics": {...},
        "ecosystem_metrics": {...},
        "total_cost": 123.45
    },
    "errors": [
        {"node_id": "agent_1", "error": "..."}
    ],
    "workflow_execution": {
        "workflow_id": 16,
        "execution_id": 3,
        "ecosystem_id": 1,
        "conversation_id": 42,
        "logs": [...]
    }
}

# scope="data"
{
    "data": {
        "platform_metrics": {...},
        "ecosystem_metrics": {...}
    }
}

# scope="errors"
{
    "errors": [...]
}

# scope="workflow_result"
{
    "workflow_execution": {...}
}
```

---

## Use Cases

### 1. Analytics Collection & Analysis ✅ **IMPLEMENTED**

**Scenario**: Admin Agent collects analytics daily

**Workflow**:
```yaml
nodes:
  - id: trigger_1
    type: trigger
  
  - id: agent_1
    type: agent_call
    config:
      agent_id: 1
      message: "Collect platform analytics using your tools"
  
  - id: reflection_1
    type: reflection
    config:
      reflection_prompt: |
        Review analytics collected:
        {{state.agent_response}}
        
        Compare to yesterday (use recall_agent_memory category='analytics_reflection')
        
        Questions:
        1. What trends emerged?
        2. Any cost spikes or anomalies?
        3. What actions should be taken?
      reflection_scope: "data"
      auto_memory_save: false  # Agent decides what to save

edges:
  - {source: start, target: trigger_1}
  - {source: trigger_1, target: agent_1}
  - {source: agent_1, target: reflection_1}
  - {source: reflection_1, target: end}
```

**Agent Behavior**:
1. Calls `collect_platform_analytics()`
2. Receives reflection prompt
3. Calls `recall_agent_memory(category='analytics_reflection')` to get yesterday's data
4. Compares today vs yesterday
5. Calls `save_agent_memory()` with insights
6. Takes actions (tasks, alerts, reports) as needed

---

### 2. Error Recovery & Post-Mortem

**Scenario**: Workflow encounters errors, needs analysis

**Workflow**:
```yaml
nodes:
  - id: risky_operation
    type: http_request
    config:
      url: "https://api.example.com/data"
  
  - id: reflection_1
    type: reflection
    config:
      reflection_prompt: |
        An error occurred in the workflow:
        {{state.errors}}
        
        Analyze:
        1. What was the root cause?
        2. Is this a known issue?
        3. Should we retry, escalate, or skip?
      reflection_scope: "errors"
      auto_memory_save: true  # Save error for pattern detection
      memory_category: "error_analysis"
      memory_importance: 0.85
```

**Use Case**: Agent learns from errors, identifies patterns, suggests fixes

---

### 3. Multi-Agent Collaboration Review

**Scenario**: After multi-agent workflow, assess outcomes

**Workflow**:
```yaml
nodes:
  - id: orchestrator_1
    type: orchestrator
    # ... routes to multiple participant agents
  
  - id: participant_1
    type: participant
  
  - id: participant_2
    type: participant
  
  - id: reflection_1
    type: reflection
    config:
      reflection_prompt: |
        Multi-agent collaboration completed.
        
        Agents involved: {{state.agent_ids}}
        Messages: {{state.conversation_count}}
        
        Reflect on:
        1. Did agents collaborate effectively?
        2. Were there communication issues?
        3. What can be improved for next time?
      reflection_scope: "all"
      memory_category: "collaboration_review"
```

**Use Case**: Improve future multi-agent workflows based on past performance

---

### 4. Long-Running Task Checkpoints

**Scenario**: Periodic reflection during long operations

**Workflow**:
```yaml
nodes:
  - id: loop_1
    type: loop
    config:
      iterations: 100
      body:
        - id: process_batch
          type: agent_call
  
  - id: reflection_1
    type: reflection
    config:
      reflection_prompt: |
        Processed {{state.batches_completed}} / {{state.total_batches}}
        
        Progress check:
        1. Are we on track?
        2. Any performance issues?
        3. Should we adjust strategy?
      reflection_scope: "data"
```

**Use Case**: Agent monitors progress, adjusts strategy mid-execution

---

### 5. Agent Self-Assessment

**Scenario**: Agent reviews its own performance

**Workflow**:
```yaml
nodes:
  - id: agent_1
    type: agent_call
    config:
      agent_id: 5
      message: "Complete the user's task: {{state.user_request}}"
  
  - id: reflection_1
    type: reflection
    config:
      reflection_prompt: |
        Task completed: {{state.user_request}}
        Your response: {{state.agent_response}}
        
        Self-assessment:
        1. Did you fully address the request?
        2. Was your response clear and helpful?
        3. What could you improve?
        4. Should you save any learnings?
      reflection_scope: "all"
```

**Use Case**: Agent builds self-awareness, improves over time

---

## Integration Patterns

### Pattern 1: Reflection → Conditional → Action

**Most Common Pattern**

```yaml
nodes:
  - id: data_collection
    type: agent_call
  
  - id: reflection_1
    type: reflection
  
  - id: conditional_1
    type: conditional
    config:
      condition: "{{state.requires_action}}"
      routes:
        true: action_node
        false: end
  
  - id: action_node
    type: task_create
```

**Flow**: Collect data → Reflect → Decide if action needed → Take action or end

---

### Pattern 2: Reflection After Each Agent

**Multi-Agent Workflow**

```yaml
nodes:
  - id: agent_1
    type: agent_call
  
  - id: reflection_1
    type: reflection
  
  - id: agent_2
    type: agent_call
  
  - id: reflection_2
    type: reflection
```

**Flow**: Each agent's output is reflected upon before moving to the next

---

### Pattern 3: Error Handling with Reflection

```yaml
nodes:
  - id: risky_operation
    type: http_request
  
  - id: conditional_1
    type: conditional
    config:
      condition: "{{state.errors}}"
      routes:
        true: reflection_error
        false: reflection_success
  
  - id: reflection_error
    type: reflection
    config:
      reflection_scope: "errors"
  
  - id: reflection_success
    type: reflection
    config:
      reflection_scope: "data"
```

**Flow**: Different reflection prompts for success vs. error cases

---

### Pattern 4: Loop with Periodic Reflection

```yaml
nodes:
  - id: loop_1
    type: loop
    config:
      iterations: 10
      body:
        - id: process_item
          type: agent_call
        
        - id: conditional_1
          type: conditional
          config:
            condition: "{{state.iteration}} % 5 == 0"  # Every 5 iterations
            routes:
              true: reflection_1
              false: next_iteration
        
        - id: reflection_1
          type: reflection
```

**Flow**: Reflect periodically during loop execution

---

## Conditions for Use

### When to Use ReflectionNode

✅ **Use when**:
1. **Decision points**: Agent needs to decide next actions
2. **Data analysis**: Results need interpretation
3. **Historical comparison**: Need to compare to past data
4. **Error recovery**: Need to analyze failures
5. **Learning opportunities**: Want to capture insights
6. **Multi-step workflows**: Need checkpoints between phases
7. **Agent collaboration**: Review team performance

❌ **Don't use when**:
1. **Simple pass-through**: Data just flows to next node
2. **No decision needed**: Workflow is fully deterministic
3. **No agent involved**: Pure data transformations
4. **Performance-critical**: Reflection adds latency
5. **No memory system**: Can't leverage historical context

---

### Where Can It Be Used?

**ANY LangGraph Workflow** that uses `WorkflowState` can include ReflectionNode.

**Available in**:
- ✅ System default workflows (`imports/system/workflows.yaml`)
- ✅ Ecosystem-specific workflows
- ✅ Agent-specific workflows
- ✅ Custom workflows created via API
- ✅ One-off workflow executions

**Workflow Types**:
- ✅ Scheduled tasks (like analytics collection)
- ✅ User-triggered workflows
- ✅ Agent self-check-ins
- ✅ Multi-agent conversations
- ✅ RAG pipelines
- ✅ Data processing pipelines
- ✅ Error recovery workflows

---

## Technical Considerations

### Performance

**Overhead**: Minimal (~10-20ms)
- Reflection preparation is fast
- No LLM call in ReflectionNode itself
- LLM call happens in subsequent AgentNode (if present)

**When to Optimize**:
- High-frequency workflows (>1000/day): Consider batching reflections
- Real-time workflows (<100ms): Skip reflection, analyze async
- Low-value reflections: Disable if not providing insights

---

### Memory Integration

**Automatic Memory Save** (`auto_memory_save=true`):
- Saves reflection **context** (raw data)
- Happens **before** agent analysis
- Good for audit trails
- Can create memory clutter

**Agent-Driven Memory Save** (`auto_memory_save=false`, recommended):
- Agent calls `save_agent_memory` tool **after** analysis
- Saves **insights**, not raw data
- More selective and meaningful
- Better memory quality

**Best Practice**: Disable auto-save, let agent decide what to save

---

### State Management

**ReflectionNode is Non-Mutating**:
- Doesn't modify existing state data
- Only adds new keys: `reflection_result`, `reflection_enabled`, `reflection_data`
- Safe to use anywhere in workflow

**State Size Consideration**:
- `reflection_context` can be large if `scope="all"`
- Consider `scope="data"` or `scope="errors"` for large workflows
- Reflection context is not persisted to database (only in-memory during execution)

---

## Examples

### Example 1: Simple Analytics Reflection

```yaml
- id: reflection_1
  type: reflection
  data:
    config:
      reflection_prompt: |
        Analytics collected: {{state.analytics}}
        
        What do you observe?
      reflection_scope: "data"
```

---

### Example 2: Error Analysis with Auto-Save

```yaml
- id: reflection_error
  type: reflection
  data:
    config:
      reflection_prompt: |
        Errors encountered: {{state.errors}}
        
        Root cause analysis needed.
      reflection_scope: "errors"
      auto_memory_save: true
      memory_category: "error_postmortem"
      memory_importance: 0.90
```

---

### Example 3: Multi-Agent Review

```yaml
- id: reflection_collaboration
  type: reflection
  data:
    config:
      reflection_prompt: |
        Agents: {{state.participants}}
        Outcome: {{state.final_result}}
        
        Collaboration assessment:
        1. Effectiveness?
        2. Issues?
        3. Improvements?
      reflection_scope: "all"
      output_key: "collaboration_review"
```

---

### Example 4: Conditional Reflection (Only on Errors)

```yaml
- id: conditional_1
  type: conditional
  data:
    config:
      condition_field: "has_errors"
      routes:
        true: reflection_error
        false: end

- id: reflection_error
  type: reflection
  data:
    config:
      reflection_prompt: "Analyze errors: {{state.errors}}"
      reflection_scope: "errors"
```

---

## Summary

**ReflectionNode** enables systematic introspection in workflows:

- 🧠 **Purpose**: Prompt agents to analyze, compare, and decide
- ⚙️ **Implementation**: Prepares reflection prompt and context
- 🔧 **Configuration**: Flexible options for scope, memory, prompts
- 📍 **Location**: Available in any workflow, any node position
- 🎯 **Use Cases**: Analytics, errors, collaboration, learning, checkpoints
- ✅ **Recommended**: Opt-in when introspection adds value
- 🚫 **Not Required**: Skip for simple pass-through workflows

**Key Insight**: Reflection transforms workflows from **procedural** (do A then B) to **cognitive** (do A, think about it, decide on B).

---

**Status**: ✅ Production Ready  
**File**: `modules/workflows/nodes/system.py`  
**Node Type**: `"reflection"`  
**Available**: All workflows after v0.31.21

