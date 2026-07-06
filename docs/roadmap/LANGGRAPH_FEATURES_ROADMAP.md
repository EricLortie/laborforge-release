# LangGraph Features Development Roadmap

**Date**: 2025-11-24  
**Status**: Active Development  
**Current Phase**: Interrupt Nodes Complete (Phase 1 & 2) ✅

---

## Overview

This roadmap outlines the prioritized development plan for modern LangGraph features in LaborForge. Features are evaluated based on **win/complexity ratio**, **production value**, and **integration effort**.

---

## ✅ Completed Features

### 1. Interrupt Nodes (Human & Agent-in-the-Loop) ✅
**Status**: Complete (Phase 1 & 2)  
**Effort**: ~20-28 hours  
**Priority**: 🔴 HIGH

**What We Built**:
- ✅ Approval routing configuration (tool → ecosystem → agent hierarchy)
- ✅ Human approval flow with notifications
- ✅ Agent-to-agent approval flow
- ✅ Configuration overrides at ecosystem and agent levels
- ✅ Agent reviewer selection with role/capability filtering
- ✅ Resume API endpoint for graph execution continuation
- ✅ Frontend integration with notification system

**Files**:
- `modules/conversations/interrupt_config.py`
- `modules/conversations/interrupt_handler.py`
- `modules/api/conversations.py` (resume endpoint)
- `mcp_server/admin_server.py` (review_tool_approval tool)
- Frontend notification components

**Next Step**: End-to-end testing (see `docs/testing/INTERRUPT_NODES_E2E_TESTING_GUIDE.md`)

---

## 🔴 Next Priority: Reflection/Retry Patterns

**Status**: Next Up  
**Effort**: ~12-16 hours  
**Priority**: 🔴 HIGH  
**Win Score**: ⭐⭐⭐⭐  
**Complexity**: 🟡 Medium

### What It Is

Self-correction loops where agents reflect on output quality and automatically retry with improved prompts if the response doesn't meet quality thresholds.

### Pattern

```
User Query → Agent Response → Reflection Node → 
    [Quality Check] → 
        Good? → End
        Bad? → Retry with improved prompt
```

### Why It's High Value

- ✅ **Reliability**: Automatically catch and fix errors
- ✅ **Quality**: Self-improving responses
- ✅ **Cost Reduction**: Fix errors before user sees them
- ✅ **Fewer Support Tickets**: Better first-attempt success rate

### Current Problem

If an agent makes a mistake, the user has to report it and wait for correction. Reflection/retry catches issues automatically before users see them.

### Implementation Plan

#### Phase 1: Basic Reflection (4-6 hours)
- Add reflection node to graph
- Simple quality scoring (check for errors, completeness)
- Single retry attempt with improved prompt
- Opt-in via agent configuration

#### Phase 2: Enhanced Quality Scoring (4-6 hours)
- Multi-dimensional quality metrics:
  - Accuracy (factual correctness)
  - Completeness (answered all parts)
  - Clarity (well-structured)
  - Relevance (on-topic)
- Confidence score integration
- Historical performance tracking

#### Phase 3: Advanced Retry Logic (4-6 hours)
- Adaptive retry strategies
- Context-aware prompt improvement
- Maximum retry limits
- Fallback to human intervention if all retries fail

### Code Changes Required

```python
# Add reflection node to graph
def reflection_node(state):
    """Evaluate response quality and decide if retry needed"""
    response = state["messages"][-1]
    
    # Simple quality check (can enhance later)
    quality_score = evaluate_response_quality(response)
    
    if quality_score < 0.7:  # Threshold
        return {"should_retry": True, "improved_prompt": add_guidance(response)}
    return {"should_retry": False}

# Add to graph
builder.add_node("reflection", reflection_node)
builder.add_conditional_edges(
    "agent",
    lambda state: "reflection" if state.get("needs_reflection") else END
)
builder.add_conditional_edges(
    "reflection",
    lambda state: "agent" if state.get("should_retry") else END
)
```

### Integration Points

- **Existing**: Quality scoring utilities (`modules/agents/confidence_utils.py`)
- **Existing**: Retry service (`modules/retry/tool_retry_service.py`)
- **New**: Reflection node in graph factory
- **New**: Quality evaluation service

### Wins

- ✅ Significant quality improvement
- ✅ Better user experience
- ✅ Self-healing system
- ✅ Reduces manual intervention

---

## 🟡 Nice to Have: Graph Visualization/Debugging

**Status**: Future  
**Effort**: ~12-16 hours  
**Priority**: 🟡 MEDIUM  
**Win Score**: ⭐⭐⭐⭐  
**Complexity**: 🟡 Low-Medium

### What It Is

Visual representation of conversation graph execution, showing node states, data flow, and execution path in real-time.

### Why It's Useful

- ✅ **Debugging**: See exactly what happened in conversation execution
- ✅ **Monitoring**: Real-time graph visualization during chat
- ✅ **Documentation**: Visual graphs help understand agent behavior
- ✅ **Onboarding**: New developers can see conversation flow

### Implementation Complexity

🟢 **LOW** - Reuses existing workflow visualization components!

### Integration Points

**Existing Components to Reuse**:
- ✅ `WorkflowCanvas.tsx` - ReactFlow-based canvas (adapt for conversation graphs)
- ✅ `ExecutionPanel.tsx` - Execution monitoring drawer (add conversation graph tab)
- ✅ `StateInspector.tsx` - State inspection component
- ✅ `ExecutionProgress.tsx` - Node execution tracking

**Backend API**:
```python
@router.get("/api/conversations/{conversation_id}/graph-structure")
def get_conversation_graph_structure(conversation_id: int):
    graph = get_graph_for_conversation(conversation_id)
    state = graph.get_state(config)
    return {
        "nodes": graph.get_nodes(),
        "edges": graph.get_edges(),
        "current_checkpoint": state.checkpoint_id if state else None,
        "execution_path": get_execution_path(state)  # Which nodes executed
    }
```

### Implementation Plan

1. **Backend** (4-6 hours):
   - Expose conversation graph structure API
   - Track execution path in checkpoints
   - Return node states and transitions

2. **Frontend** (8-10 hours):
   - Extend `ExecutionPanel.tsx` with conversation graph tab
   - Adapt `WorkflowCanvas.tsx` for conversation graphs
   - Show node execution order and state
   - Real-time updates during streaming

### Wins

- ✅ Better debugging experience
- ✅ System transparency
- ✅ Developer productivity
- ✅ Leverages existing ReactFlow infrastructure
- ✅ Consistent UI with workflow visualization

---

## 🟢 If Time Permits: Enhanced Checkpointer Features

**Status**: Future  
**Effort**: ~6-8 hours  
**Priority**: 🟢 LOW  
**Win Score**: ⭐⭐⭐  
**Complexity**: 🟢 Low

### What It Is

Better state inspection, time-travel debugging, and state snapshots using existing `AsyncPostgresSaver`.

### Features

- View state at any checkpoint
- Compare states between checkpoints
- Export/import state snapshots
- State diff visualization

### Why It's Lower Priority

- Current checkpointing works fine
- Not user-facing feature
- Mainly benefits debugging (which is less critical now)

### Implementation

**Work with Existing Checkpointer**:
- Extend `modules/conversations/checkpointer.py` with inspection methods
- Use existing `AsyncPostgresSaver.list()` to get checkpoints
- Add API endpoints for checkpoint inspection
- Extend `ExecutionPanel.tsx` with checkpoint timeline

### Wins

- ✅ Better debugging tools
- ✅ Historical state analysis
- ✅ Time-travel debugging
- ✅ Leverages existing checkpointer infrastructure

---

## 🟡 Later: Tool State Injection

**Status**: Future  
**Effort**: ~12-16 hours  
**Priority**: 🟡 MEDIUM  
**Win Score**: ⭐⭐⭐  
**Complexity**: 🟡 Medium

### What It Is

MCP tools can access full LangGraph state (scratchpad, iteration count, message history) via context.

### Why It's Medium Priority

- Tools already work well with current approach
- MCP-first migration: Legacy tools are being phased out
- `MCPToolWrapper` already passes context: `agent_id`, `ecosystem_id`, `user_id`, `conversation_id`
- Benefits are incremental (tools already have ecosystem context)

### Current MCP Context Passing

```python
# MCPToolWrapper already passes context:
result = await self.client_manager.call_tool(
    server_id=self.server_id,
    tool_name=self.tool_name,
    arguments=sanitized_kwargs,
    ecosystem_id=self.ecosystem_id,  # ✅ Already passed
    agent_id=self.agent_id,          # ✅ Already passed
    user_id=self.user_id,            # ✅ Already passed
    conversation_id=self.conversation_id  # ✅ Already passed
)
```

### What's Missing

Full LangGraph state (scratchpad, iteration_count, messages history)

### Implementation for MCP Tools

```python
# In graph factory, pass additional state via context
# MCP tools receive context via FastMCP Context parameter

@mcp.tool()
async def my_tool(input_data: str, ctx: Context = None):
    """MCP tool can access full LangGraph state via context"""
    context = _extract_context(ctx)
    
    # Already available:
    ecosystem_id = context.get("ecosystem_id")
    agent_id = context.get("agent_id")
    
    # NEW: Pass additional state via context metadata
    scratchpad = context.get("metadata", {}).get("scratchpad", [])
    iteration_count = context.get("metadata", {}).get("iteration_count", 0)
    recent_messages = context.get("metadata", {}).get("recent_messages", [])
```

### Code Changes Required

1. Extend `MCPToolWrapper`: Pass additional state in context metadata
2. Update MCP client manager: Include state metadata in context
3. MCP servers: Extract state from context.metadata (no tool signature changes needed)

### Wins

- ✅ More context-aware MCP tools
- ✅ Tools can access scratchpad, iteration count
- ✅ Better tool integration
- ⚠️ But: Current tools work fine, benefits are incremental

---

## Recommended Implementation Order

### Phase 1: Safety & Reliability (Current Sprint) ✅
1. ✅ **Interrupt Nodes** (COMPLETE)
   - Human & agent approval flows
   - Configuration overrides
   - Agent reviewer selection

### Phase 2: Quality & Reliability (Next Sprint) 🔴
2. 🔴 **Reflection/Retry Patterns** (12-16 hours)
   - Self-correction loops
   - Quality scoring
   - Automatic retry logic
   - **Why Next**: Significant quality improvement, manageable complexity

### Phase 3: Developer Experience (Future Sprint) 🟡
3. 🟡 **Graph Visualization** (12-16 hours)
   - Conversation graph visualization
   - Real-time execution monitoring
   - **Why Later**: Nice to have, leverages existing components

### Phase 4: Nice-to-Haves (Future) 🟢
4. 🟢 **Enhanced Checkpointer Features** (6-8 hours)
   - Time-travel debugging
   - State inspection
   - **Why Last**: Low priority, debugging-focused

5. 🟡 **Tool State Injection** (12-16 hours)
   - Full state access in MCP tools
   - **Why Last**: Incremental benefit, current tools work fine

---

## Summary: What's Next?

**Immediate Next Steps**:
1. ✅ **Interrupt Nodes**: Complete (Phase 1 & 2 done, testing pending)
2. 🔴 **Reflection/Retry Patterns**: Next priority (12-16 hours)
   - High value quality improvement
   - Medium complexity
   - Self-healing system

**After Reflection/Retry**:
- Graph Visualization (nice to have)
- Enhanced Checkpointer (if time permits)
- Tool State Injection (later, if needed)

---

## Related Documentation

- **Feature Evaluation**: `docs/analysis/LANGGRAPH_MODERN_FEATURES_EVALUATION.md`
- **Interrupt Nodes Plan**: `docs/analysis/INTERRUPT_NODES_IMPLEMENTATION_PLAN.md`
- **Interrupt Nodes Phase 2**: `docs/analysis/INTERRUPT_NODES_PHASE_2_COMPLETE.md`
- **Testing Guide**: `docs/testing/INTERRUPT_NODES_E2E_TESTING_GUIDE.md`
- **Reflection Patterns**: `docs/architecture/REFLECTION_NODE_TECHNICAL_GUIDE.md`

---

**Next Action**: Implement Reflection/Retry Patterns (Phase 2) after interrupt nodes testing is complete.


