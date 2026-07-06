# Conditional Logic & Control Flow in LangGraph Workflows

**Last Updated**: November 2025  
**Status**: Production-Ready ✅

---

## Executive Summary

Yes! **Conditional nodes and logic-based control flow are fully supported** in the LaborForge workflow system. The system implements LangGraph's conditional edges pattern, which is the **industry standard for late 2025** agentic workflows.

**Key Points**:
- ✅ `ConditionalNode` is implemented and registered
- ✅ LangGraph conditional edges are supported
- ✅ Multiple routing patterns available (binary, multi-way, fan-out)
- ✅ Best practices align with LangGraph 0.6+ recommendations

---

## Table of Contents

1. [What Exists in LaborForge](#what-exists-in-laborforge)
2. [How Conditional Logic Works](#how-conditional-logic-works)
3. [LangGraph Best Practices (2025)](#langgraph-best-practices-2025)
4. [Patterns & Examples](#patterns--examples)
5. [Advanced Patterns](#advanced-patterns)
6. [Recommendations](#recommendations)

---

## What Exists in LaborForge

### 1. ConditionalNode Implementation

**File**: `modules/workflows/nodes/control_flow.py`

**Status**: ✅ Fully Implemented

```python
class ConditionalNode(WorkflowNode):
    """
    Conditional branching (if/else logic).
    
    Config:
        condition_type: "equals" | "not_equals" | "greater_than" | 
                       "less_than" | "contains" | "exists"
        left_operand_key: State key for left side of comparison
        right_operand: Value or state key for right side
        output_key: Key to store condition result (default: "condition_result")
        true_route: Route name if condition is true (default: "true")
        false_route: Route name if condition is false (default: "false")
    """
```

**Supported Operators**:
- `equals`: Equality check
- `not_equals`: Inequality check
- `greater_than`: Numeric comparison (>)
- `less_than`: Numeric comparison (<)
- `contains`: String/array membership check
- `exists`: Null/undefined check

### 2. Conditional Edge Support

**File**: `modules/workflows/compiler.py`

**Status**: ✅ Fully Implemented

The compiler automatically handles conditional edges in ReactFlow definitions:

```python
# Edge with condition
{
    "source": "conditional_node",
    "target": "true_branch",
    "condition": {
        "field": "condition_result",
        "value": true
    }
}
```

**How It Works**:
1. `ConditionalNode` evaluates condition and sets `next_route` in state
2. Compiler builds routing function from edge conditions
3. LangGraph uses routing function to determine next node
4. Supports binary (if/else) and multi-way branching

### 3. Additional Control Flow Nodes

**File**: `modules/workflows/nodes/control_flow.py`

- ✅ `ConditionalNode`: If/else branching
- ✅ `LoopNode`: Iterate over arrays
- ✅ `ParallelNode`: Execute multiple nodes concurrently
- ✅ `WaitNode`: Delay execution

---

## How Conditional Logic Works

### Architecture Overview

```
┌─────────────┐
│   Node A    │
│  (source)   │
└──────┬──────┘
       │
       │ execute()
       │
       ▼
┌─────────────────────┐
│  Conditional Node   │
│  - Evaluates state  │
│  - Sets next_route  │
└──────┬──────────────┘
       │
       │ Sets: state["next_route"] = "true" | "false"
       │
       ▼
┌──────────────────────┐
│ Conditional Edge     │
│ (LangGraph routing)  │
└──────┬───────────────┘
       │
   ┌───┴───┐
   │       │
   ▼       ▼
┌─────┐ ┌─────┐
│True │ │False│
│Node │ │Node │
└─────┘ └─────┘
```

### Flow Diagram

1. **Node Execution**: Previous node updates state
2. **Conditional Node**: Evaluates condition based on state
3. **Route Setting**: Sets `next_route` in state
4. **Edge Routing**: LangGraph routing function reads `next_route`
5. **Branch Selection**: Graph routes to appropriate next node

---

## LangGraph Best Practices (2025)

Based on official LangGraph documentation and examples from late 2025:

### 1. ✅ Use Conditional Edges (Not Embedded Logic)

**Best Practice**: Separate condition evaluation from routing logic.

**✅ Good Pattern**:
```python
# Node evaluates condition
def conditional_node(state: State):
    condition_result = evaluate_condition(state)
    return {"next_route": "continue" if condition_result else "end"}

# Routing function reads state
def route(state: State) -> Literal["continue", "end"]:
    return state.get("next_route", "end")

# Graph uses conditional edge
graph.add_conditional_edges("conditional_node", route, {
    "continue": "next_node",
    "end": END
})
```

**❌ Anti-Pattern** (don't do this):
```python
# Don't embed routing logic in nodes
def node_with_embedded_logic(state: State):
    if some_condition:
        return {"goto": "node_b"}
    else:
        return {"goto": "node_c"}
```

**Why**: Separating concerns makes workflows:
- More testable
- More maintainable
- Easier to visualize
- Aligns with LangGraph's design

### 2. ✅ Use Literal Types for Type Safety

**Best Practice**: Use Python `Literal` types for routing functions.

```python
from typing import Literal

def route(state: State) -> Literal["node_b", "node_c", END]:
    """Type-safe routing function."""
    if state["condition"] == "b":
        return "node_b"
    elif state["condition"] == "c":
        return "node_c"
    return END
```

**Benefits**:
- ✅ Better IDE autocomplete
- ✅ Type checking catches errors
- ✅ LangGraph Studio renders correctly
- ✅ Clear documentation of possible routes

### 3. ✅ Explicit Path Mapping

**Best Practice**: Explicitly map router outputs to target nodes.

```python
# Explicit mapping (preferred)
graph.add_conditional_edges(
    "source_node",
    routing_function,
    {
        "option_a": "node_a",
        "option_b": "node_b",
        "option_c": END
    }
)
```

**Why**: 
- ✅ Clearer intent
- ✅ Prevents undefined edge errors
- ✅ Better visualization in LangGraph Studio
- ✅ Easier debugging

### 4. ✅ State-Based Routing

**Best Practice**: Route based on graph state, not external context.

```python
def route_based_on_state(state: State) -> Literal["generate", "retry", END]:
    """Route based on state values."""
    messages = state.get("messages", [])
    error = state.get("error")
    
    if error:
        return "retry"
    if len(messages) > 10:
        return END
    return "generate"
```

**Why**:
- ✅ Deterministic execution
- ✅ Checkpointable (resumable)
- ✅ Testable
- ✅ Debuggable

### 5. ✅ Multi-Way Branching

**Best Practice**: Support more than just binary if/else.

```python
def multi_way_route(state: State) -> Literal["web_search", "vectorstore", "generate"]:
    """Route to multiple destinations."""
    question_router = state.get("question_router")
    
    if question_router == "web_search":
        return "web_search"
    elif question_router == "vectorstore":
        return "vectorstore"
    else:
        return "generate"
```

**Use Cases**:
- Tool selection (route to different tools)
- Quality gates (pass/rework/reject)
- Multi-strategy approaches (try multiple methods)

### 6. ✅ Fan-Out (Parallel Routes)

**Best Practice**: Route to multiple nodes simultaneously when needed.

```python
from typing import Sequence

def fan_out_route(state: State) -> Sequence[str]:
    """Route to multiple nodes in parallel."""
    if state["which"] == "both":
        return ["node_b", "node_c"]  # Both execute
    return ["node_b"]  # Single route
```

**Use Cases**:
- Parallel processing
- Broadcasting to multiple agents
- Redundant execution for reliability

### 7. ✅ Loop Termination Patterns

**Best Practice**: Clear termination conditions for loops.

```python
def should_continue(state: State) -> Literal["continue", END]:
    """Terminate loop based on clear conditions."""
    messages = state.get("messages", [])
    
    # Multiple termination conditions
    if len(messages) > 10:
        return END
    if messages[-1].content == "FINISHED":
        return END
    if state.get("error") == "fatal":
        return END
    
    return "continue"
```

**Pattern**:
```python
graph.add_conditional_edges("loop_node", should_continue, {
    "continue": "loop_node",  # Loop back
    END: END  # Terminate
})
```

---

## Patterns & Examples

### Pattern 1: Binary If/Else

**Use Case**: Simple true/false branching

**LaborForge Config**:
```yaml
nodes:
  - id: "check_error"
    type: "conditional"
    data:
      config:
        condition_type: "equals"
        left_operand_key: "error"
        right_operand: "null"
        true_route: "success_path"
        false_route: "error_path"
edges:
  - source: "check_error"
    target: "success_path"
    condition: {"field": "next_route", "value": "success_path"}
  - source: "check_error"
    target: "error_path"
    condition: {"field": "next_route", "value": "error_path"}
```

**LangGraph Best Practice**:
```python
def check_error(state: State) -> Literal["success_path", "error_path"]:
    if state.get("error") is None:
        return "success_path"
    return "error_path"

graph.add_conditional_edges("check_error", check_error, {
    "success_path": "success_path",
    "error_path": "error_path"
})
```

### Pattern 2: Tool Routing

**Use Case**: Route to different tools based on agent decision

**LangGraph Best Practice** (from official docs):
```python
def route_tools(state: State):
    """Route to tools if agent requests them."""
    messages = state.get("messages", [])
    last_message = messages[-1]
    
    if hasattr(last_message, "tool_calls") and len(last_message.tool_calls) > 0:
        return "tools"
    return END

graph.add_conditional_edges(
    "agent",
    route_tools,
    {"tools": "tools", END: END}
)
graph.add_edge("tools", "agent")  # Return to agent after tools
```

**LaborForge Equivalent**:
```yaml
nodes:
  - id: "agent"
    type: "agent_call"
  - id: "route_tools"
    type: "conditional"
    data:
      config:
        condition_type: "exists"
        left_operand_key: "tool_calls"
        true_route: "tools"
        false_route: "end"
```

### Pattern 3: Quality Gates

**Use Case**: Multi-stage validation with rework loop

**LangGraph Best Practice**:
```python
def grade_generation(state: State) -> Literal["useful", "not_useful", "not_supported"]:
    """Grade generated content quality."""
    generation = state.get("generation")
    documents = state.get("documents")
    
    # Check grounding
    score = hallucination_grader.invoke({"generation": generation, "documents": documents})
    if score.binary_score != "yes":
        return "not_supported"
    
    # Check relevance
    score = answer_grader.invoke({"question": state["question"], "generation": generation})
    if score.binary_score == "yes":
        return "useful"
    return "not_useful"

graph.add_conditional_edges("generate", grade_generation, {
    "useful": END,
    "not_useful": "transform_query",  # Retry
    "not_supported": "generate"  # Regenerate
})
```

### Pattern 4: Retry Logic

**Use Case**: Retry with max iterations

**LangGraph Best Practice**:
```python
def should_retry(state: State) -> Literal["retry", END]:
    """Retry if error and under max iterations."""
    error = state.get("error")
    iterations = state.get("iterations", 0)
    
    if error and iterations < 3:
        return "retry"
    return END

graph.add_conditional_edges("process", should_retry, {
    "retry": "process",  # Loop back
    END: END
})
```

---

## Advanced Patterns

### Pattern 5: Command-Based Routing

**LangGraph 0.6+ Feature**: Use `Command` object for inline routing.

```python
from langgraph.graph import Command

def my_node(state: State) -> Command[Literal["other_node"]]:
    """Node can return both state update and routing decision."""
    if state["foo"] == "bar":
        return Command(
            update={"foo": "baz"},  # State update
            goto="other_node"  # Routing decision
        )
    return Command(update={"foo": "bar"})  # Just state update, no routing
```

**When to Use**:
- ✅ Complex nodes that need to make routing decisions
- ✅ Nodes that should update state AND route
- ✅ Dynamic routing based on complex logic

**Note**: LaborForge doesn't currently use `Command` objects, but could be added.

### Pattern 6: Multi-Agent Orchestration

**Use Case**: Supervisor routes to different agents

```python
def route_to_agent(state: State) -> Literal["research_agent", "analysis_agent", "writer_agent"]:
    """Supervisor routes task to appropriate specialist."""
    task_type = state.get("task_type")
    
    if task_type == "research":
        return "research_agent"
    elif task_type == "analysis":
        return "analysis_agent"
    else:
        return "writer_agent"
```

**LaborForge**: Uses `multi_agent_orchestrator` node for this pattern.

---

## Recommendations

### ✅ What to Do

1. **Use ConditionalNode for explicit conditions**
   - ✅ Clear separation of concerns
   - ✅ Easy to understand
   - ✅ Testable

2. **Define clear routing functions**
   - ✅ Type-safe with `Literal`
   - ✅ Explicit path mapping
   - ✅ State-based decisions

3. **Document routing logic**
   - ✅ Comment complex conditions
   - ✅ Explain business logic
   - ✅ Note edge cases

4. **Test edge cases**
   - ✅ Test all branches
   - ✅ Test boundary conditions
   - ✅ Test error scenarios

### ❌ What to Avoid

1. **Don't embed routing in regular nodes**
   - ❌ Makes workflows harder to debug
   - ❌ Violates separation of concerns
   - ❌ Harder to visualize

2. **Don't use external state for routing**
   - ❌ Breaks checkpointing
   - ❌ Non-deterministic
   - ❌ Hard to test

3. **Don't create cycles without conditions**
   - ❌ Infinite loops possible
   - ❌ Compiler will warn
   - ❌ Use conditional edges for loops

4. **Don't use complex nested conditions in one node**
   - ❌ Split into multiple conditional nodes
   - ✅ More readable
   - ✅ Easier to debug

---

## Current LaborForge Status

### ✅ Implemented Features

- ✅ `ConditionalNode` with 6 operators
- ✅ LangGraph conditional edge support
- ✅ Binary and multi-way branching
- ✅ State-based routing
- ✅ Loop termination patterns

### ⚠️ Potential Enhancements

1. **Additional Operators**:
   - `starts_with`, `ends_with` (string)
   - `in_range` (numeric)
   - `matches_regex` (pattern)
   - `is_empty` (array/string)

2. **Complex Conditions**:
   - AND/OR/NOT logic
   - Multiple condition evaluation
   - Condition chaining

3. **Command Pattern**:
   - Add `Command` object support
   - Inline routing decisions
   - State + routing in one return

4. **Visual Editor Support**:
   - Conditional edge UI in ReactFlow
   - Condition builder
   - Route visualization

---

## Example Workflow: Quality Gate Pattern

Complete example using conditional logic:

```yaml
nodes:
  - id: "generate"
    type: "agent_call"
    data:
      config:
        agent_id: 1
        message: "Generate content"
  
  - id: "check_hallucination"
    type: "conditional"
    data:
      config:
        condition_type: "equals"
        left_operand_key: "hallucination_score"
        right_operand: "yes"
        true_route: "check_relevance"
        false_route: "regenerate"
  
  - id: "check_relevance"
    type: "conditional"
    data:
      config:
        condition_type: "equals"
        left_operand_key: "relevance_score"
        right_operand: "yes"
        true_route: "end"
        false_route: "retry_query"

edges:
  - source: "generate"
    target: "check_hallucination"
  
  - source: "check_hallucination"
    target: "check_relevance"
    condition: {"field": "next_route", "value": "check_relevance"}
  
  - source: "check_hallucination"
    target: "regenerate"
    condition: {"field": "next_route", "value": "regenerate"}
  
  - source: "check_relevance"
    target: "end"
    condition: {"field": "next_route", "value": "end"}
  
  - source: "check_relevance"
    target: "retry_query"
    condition: {"field": "next_route", "value": "retry_query"}
```

**This pattern**:
- ✅ Validates content in stages
- ✅ Allows retry at different levels
- ✅ Clear decision points
- ✅ Follows LangGraph best practices

---

## Conclusion

**LaborForge's conditional logic system is production-ready** and follows LangGraph best practices for late 2025. The `ConditionalNode` implementation aligns with industry standards, and the compiler correctly handles conditional edges.

**Key Takeaways**:
1. ✅ Conditional nodes exist and work
2. ✅ Follow LangGraph patterns (conditional edges, state-based routing)
3. ✅ Best practices are documented and implemented
4. ✅ System supports complex workflows with branching logic

**Next Steps**:
- Use conditional nodes for agent control flow
- Implement quality gates with multi-way branching
- Add retry logic with loop termination
- Follow LangGraph patterns from official docs

---

**References**:
- LangGraph Official Docs: https://langchain-ai.github.io/langgraph
- LangGraph GitHub: https://github.com/langchain-ai/langgraph
- LaborForge Implementation: `modules/workflows/nodes/control_flow.py`

