# Prompt Assembly Unification Plan

## Executive Summary

Unify the two divergent prompt assembly paths in `graph_factory.py` into a single canonical implementation that combines the sophisticated budget management of Path 1 with the scratchpad/todos support of Path 2.

**Current Problem:**
- Two code paths with different features, ordering, and capabilities
- Path 2 (simpler, missing features) is the DEFAULT
- Path 1 (sophisticated) is only used when `enable_scratchpad=False`
- Inconsistent agent behavior depending on conversation type
- `prompt_debugger` can only mirror one path

**Solution:**
- Single unified path with all features
- Configurable sections (scratchpad optional, structured output optional, etc.)
- Consistent ordering based on Anthropic + LangGraph best practices
- Full `prompt_debugger` alignment

---

## Current State Analysis

### Path 1: `_build_single_agent_graph` (lines 511-1315)

**Architecture:** LangGraph `create_react_agent` with prompt closure
**Used when:** `enable_scratchpad=False`

**Features:**
- PromptBudgetManager (token allocation)
- Modality augmentation (voice/video/sms)
- Curator artifact injection
- Vector collection context
- Structured output support
- Tool summarization
- Prompt caching (partial)

**Missing:**
- Scratchpad support
- Todos management
- Iteration tracking
- Interaction context (speaker identity)

### Path 2: `_build_single_agent_graph_with_memory_and_scratchpad` (lines 1580-1881)

**Architecture:** Custom StateGraph with explicit nodes
**Used when:** `enable_scratchpad=True` (DEFAULT)

**Features:**
- Scratchpad persistence
- Todos management
- Iteration tracking
- Interaction context
- Custom state graph with explicit nodes

**Missing:**
- PromptBudgetManager
- Modality augmentation
- Curator artifacts
- Vector collection context
- Structured output
- Tool summarization
- Prompt caching

---

## Target Architecture

### Unified Prompt Assembly Order

```
Position  Component                 Budget Priority   Truncatable
────────────────────────────────────────────────────────────────
1         Modality Context          PROTECTED         No
2         System Alerts             PROTECTED         No
3         System Prompt             Priority 1        Yes (last resort)
4         Ecosystem Prompt          Priority 2        Yes (last resort)
5         Audience & Safety         Priority 3        No
6         Interaction Context       Priority 4        No
7         Agent Instructions        Priority 5        Yes
8         Conversation Context      Priority 6        Yes
9         Memory Context            Priority 7        Yes
10        Scratchpad & Todos        Priority 8        Yes
11        Tool Descriptions         Priority 9        Yes (summarizable)
12        Structured Output         Priority 10       Yes
```

### Unified State Schema

```python
class UnifiedAgentState(TypedDict):
    """Single state schema for all single-agent conversations."""
    # Core LangGraph fields
    messages: Annotated[list[BaseMessage], add_messages]

    # Memory/context (from Path 1)
    ecosystem_id: Optional[int]
    user_id: Optional[int]

    # Scratchpad/todos (from Path 2)
    scratchpad: list[SystemMessage]
    todos: list[dict[str, Any]]

    # Iteration control (from Path 2)
    iteration_count: int
    max_iterations: int

    # Interaction context (from Path 2)
    interaction_context: Optional[dict[str, Any]]

    # Reflection (from Path 2, optional)
    improved_prompt: Optional[str]
    reflection_count: int
```

### Unified Graph Structure

```
                    ┌─────────────────┐
                    │      START      │
                    └────────┬────────┘
                             │
                             ▼
                    ┌─────────────────┐
                    │   agent_node    │◄─────────────────┐
                    │  (unified       │                  │
                    │   prompt        │                  │
                    │   assembly)     │                  │
                    └────────┬────────┘                  │
                             │                           │
                             ▼                           │
                    ┌─────────────────┐                  │
                    │ should_continue │                  │
                    │  (conditional)  │                  │
                    └────────┬────────┘                  │
                             │                           │
              ┌──────────────┼──────────────┐           │
              │              │              │           │
              ▼              ▼              ▼           │
         ┌────────┐    ┌──────────┐   ┌─────────┐      │
         │  END   │    │  tools   │   │ reflect │      │
         └────────┘    └────┬─────┘   └────┬────┘      │
                            │              │           │
                            ▼              │           │
                    ┌─────────────────┐    │           │
                    │  update_state   │◄───┘           │
                    │  (todos +       │                │
                    │   scratchpad)   │                │
                    └────────┬────────┘                │
                             │                         │
                             └─────────────────────────┘
```

---

## Implementation Steps

### Phase 1: Preparation (Non-Breaking)

#### Step 1.1: Create Unified State Schema
**File:** `modules/conversations/agent_state.py` (NEW)

```python
"""
Unified agent state schema for all single-agent conversations.
"""
from typing import TypedDict, Annotated, Optional, Any
from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages

class UnifiedAgentState(TypedDict):
    """Single state schema combining Path 1 + Path 2 capabilities."""
    # Core
    messages: Annotated[list[BaseMessage], add_messages]

    # Context identifiers
    ecosystem_id: Optional[int]
    user_id: Optional[int]

    # Multi-step reasoning (from Path 2)
    scratchpad: list[dict[str, Any]]
    todos: list[dict[str, Any]]

    # Iteration control
    iteration_count: int
    max_iterations: int

    # Speaker context
    interaction_context: Optional[dict[str, Any]]
```

#### Step 1.2: Create Unified Prompt Builder
**File:** `modules/conversations/unified_prompt_builder.py` (NEW)

```python
"""
Unified prompt assembly following canonical ordering.
Single source of truth for all prompt construction.
"""

class UnifiedPromptBuilder:
    """
    Assembles prompts in canonical order with budget management.

    Order:
    1. Modality Context (protected)
    2. System Alerts (protected)
    3. System Prompt
    4. Ecosystem Prompt
    5. Audience & Safety
    6. Interaction Context
    7. Agent Instructions
    8. Conversation Context
    9. Memory Context
    10. Scratchpad & Todos
    11. Tool Descriptions
    12. Structured Output
    """

    def __init__(
        self,
        db: Session,
        agent: Agent,
        conversation: Conversation,
        budget_manager: PromptBudgetManager,
    ):
        self.db = db
        self.agent = agent
        self.conversation = conversation
        self.budget_manager = budget_manager

    def build(
        self,
        state: UnifiedAgentState,
        *,
        include_scratchpad: bool = True,
        include_structured_output: bool = False,
    ) -> str:
        """Build complete prompt with all sections in canonical order."""
        sections = PromptSections()

        # 1. Modality (protected - never truncate)
        sections.modality = self._build_modality_context()

        # 2. Alerts (protected - never truncate)
        sections.alerts = self._build_alert_context()

        # 3-12. Budgeted sections
        sections.system_prompt = self._load_system_prompt()
        sections.ecosystem_prompt = self._load_ecosystem_prompt()
        sections.audience = self._build_audience_context()
        sections.interaction = self._build_interaction_context(state)
        sections.agent_instructions = self._build_agent_instructions()
        sections.conversation_context = self._build_conversation_context()
        sections.memory = self._build_memory_context(state)

        if include_scratchpad:
            sections.scratchpad = self._build_scratchpad_context(state)

        sections.tools = self._build_tool_descriptions()

        if include_structured_output:
            sections.structured_output = self._build_structured_output()

        # Apply budget and assemble
        return self._assemble_with_budget(sections)
```

#### Step 1.3: Update PromptBudgetManager
**File:** `modules/conversations/prompt_budget.py` (MODIFY)

Add new section types:
- `alerts` (protected, no truncation)
- `audience` (protected, no truncation)
- `interaction_context` (protected, no truncation)
- `scratchpad` (truncatable, priority 8)

```python
class PromptBudgetConfig:
    # ... existing fields ...

    # New protected sections
    alerts: int = 500  # Reserved, not counted against budget
    audience: int = 300
    interaction_context: int = 400

    # New truncatable section
    scratchpad: int = 1000  # Can be truncated if needed
```

### Phase 2: Unified Graph Builder

#### Step 2.1: Create Unified Single-Agent Graph
**File:** `modules/conversations/graph_factory.py` (MODIFY)

Add new method that replaces both existing methods:

```python
def _build_unified_single_agent_graph(
    self,
    conversation: Conversation,
    *,
    enable_scratchpad: bool = True,
    enable_structured_output: bool = None,  # Auto-detect if None
) -> CompiledGraph:
    """
    Unified single-agent graph with all capabilities.

    Combines:
    - Budget management (from Path 1)
    - Modality support (from Path 1)
    - Structured output (from Path 1)
    - Scratchpad/todos (from Path 2)
    - Interaction context (from Path 2)
    - Iteration tracking (from Path 2)

    This is the ONLY single-agent graph builder.
    """
    from modules.conversations.unified_prompt_builder import UnifiedPromptBuilder
    from modules.conversations.agent_state import UnifiedAgentState

    # === SETUP ===
    agent = self._get_agent(conversation)
    llm = self._get_agent_llm(agent)
    tools = self._get_agent_tools(agent, conversation)
    memory_store = get_memory_store(self.db, ecosystem_id=agent.ecosystem_id)

    # Auto-detect structured output
    if enable_structured_output is None:
        enable_structured_output = self._should_use_structured_output(agent)

    # Budget manager
    budget_manager = PromptBudgetManager(
        provider=agent.provider,
        model=agent.model,
        ecosystem_id=agent.ecosystem_id,
    )

    # Prompt builder
    prompt_builder = UnifiedPromptBuilder(
        db=self.db,
        agent=agent,
        conversation=conversation,
        budget_manager=budget_manager,
    )

    # === NODES ===
    def agent_node(state: UnifiedAgentState) -> dict:
        """Main agent node with unified prompt assembly."""
        # Build prompt with all sections
        prompt = prompt_builder.build(
            state,
            include_scratchpad=enable_scratchpad,
            include_structured_output=enable_structured_output,
        )

        # Trim history to memory window
        history = state["messages"][-memory_window:]

        # Invoke LLM
        messages = [SystemMessage(content=prompt)] + history
        response = llm.bind_tools(tools).invoke(messages)

        return {
            "messages": [response],
            "iteration_count": state.get("iteration_count", 0) + 1,
        }

    def update_state_node(state: UnifiedAgentState) -> dict:
        """Update scratchpad and todos from tool results."""
        updates = {}

        if enable_scratchpad:
            # Extract todo updates from last message
            updates["todos"] = extract_todos(state["messages"][-1])
            updates["scratchpad"] = update_scratchpad(
                state["scratchpad"],
                state["messages"][-1],
            )

        return updates

    def should_continue(state: UnifiedAgentState) -> str:
        """Route based on tool calls and iteration limits."""
        # Check iteration limit
        if state.get("iteration_count", 0) >= state.get("max_iterations", 10):
            return END

        # Check for tool calls
        last_message = state["messages"][-1]
        if hasattr(last_message, "tool_calls") and last_message.tool_calls:
            return "tools"

        return END

    # === GRAPH ===
    graph = StateGraph(UnifiedAgentState)

    graph.add_node("agent", agent_node)
    graph.add_node("tools", ToolNode(tools))
    graph.add_node("update_state", update_state_node)

    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", should_continue, {
        "tools": "tools",
        END: END,
    })
    graph.add_edge("tools", "update_state")
    graph.add_edge("update_state", "agent")

    return graph.compile(checkpointer=self.checkpointer)
```

#### Step 2.2: Update Routing Logic
**File:** `modules/conversations/graph_factory.py` (MODIFY)

```python
def build_graph(self, conversation: Conversation, enable_scratchpad: bool = True):
    """Build appropriate graph type for conversation."""
    conversation_type = conversation.conversation_type

    # Single-agent types -> unified builder
    if conversation_type in ["user-agent", "agent_task", "sms", "journal"]:
        return self._build_unified_single_agent_graph(
            conversation,
            enable_scratchpad=enable_scratchpad,
        )

    # Multi-agent types (unchanged)
    elif conversation_type in ["supervised-group", "network-group", "mixed-group"]:
        return self._build_multi_agent_graph(conversation)
    elif conversation_type == "agent-agent":
        return self._build_agent_to_agent_graph(conversation)
    else:
        raise ValueError(f"Unknown conversation type: {conversation_type}")
```

### Phase 3: Prompt Debugger Alignment

#### Step 3.1: Update Prompt Debugger
**File:** `modules/conversations/prompt_debugger.py` (MODIFY)

```python
def compile_prompt_for_debug(...) -> Dict[str, Any]:
    """
    Compile prompt using UnifiedPromptBuilder for exact runtime match.
    """
    from modules.conversations.unified_prompt_builder import UnifiedPromptBuilder

    # Use same builder as runtime
    prompt_builder = UnifiedPromptBuilder(
        db=db,
        agent=agent,
        conversation=conversation,
        budget_manager=budget_manager,
    )

    # Build with same options
    mock_state = create_mock_state(conversation, user_message)

    final_prompt = prompt_builder.build(
        mock_state,
        include_scratchpad=True,
        include_structured_output=use_structured_output,
    )

    return {
        # ... existing fields ...
        "sections_raw": prompt_builder.get_raw_sections(),
        "sections_budgeted": prompt_builder.get_budgeted_sections(),
        "assembly_order": prompt_builder.get_assembly_order(),
        "final_system_prompt": final_prompt,
    }
```

### Phase 4: Migration & Cleanup

#### Step 4.1: Deprecate Old Methods
**File:** `modules/conversations/graph_factory.py` (MODIFY)

```python
def _build_single_agent_graph(self, conversation: Conversation):
    """
    DEPRECATED: Use _build_unified_single_agent_graph instead.

    This method is kept for backward compatibility during migration.
    Will be removed in v2.x.
    """
    import warnings
    warnings.warn(
        "_build_single_agent_graph is deprecated. "
        "Use _build_unified_single_agent_graph instead.",
        DeprecationWarning,
        stacklevel=2,
    )
    return self._build_unified_single_agent_graph(
        conversation,
        enable_scratchpad=False,
    )

def _build_single_agent_graph_with_memory_and_scratchpad(self, conversation: Conversation):
    """
    DEPRECATED: Use _build_unified_single_agent_graph instead.
    """
    import warnings
    warnings.warn(
        "_build_single_agent_graph_with_memory_and_scratchpad is deprecated. "
        "Use _build_unified_single_agent_graph instead.",
        DeprecationWarning,
        stacklevel=2,
    )
    return self._build_unified_single_agent_graph(
        conversation,
        enable_scratchpad=True,
    )
```

#### Step 4.2: Remove Old Code (Future Release)
After migration period, remove:
- `_build_single_agent_graph` (old implementation)
- `_build_single_agent_graph_with_memory_and_scratchpad` (old implementation)
- Related helper functions only used by old paths

---

## File Changes Summary

| File | Action | Description |
|------|--------|-------------|
| `modules/conversations/agent_state.py` | CREATE | Unified state schema |
| `modules/conversations/unified_prompt_builder.py` | CREATE | Single prompt assembly class |
| `modules/conversations/prompt_budget.py` | MODIFY | Add new section types |
| `modules/conversations/graph_factory.py` | MODIFY | Add unified builder, deprecate old |
| `modules/conversations/prompt_debugger.py` | MODIFY | Use UnifiedPromptBuilder |
| `modules/conversations/conversation_context.py` | MODIFY | Ensure alert injection works |
| `modules/services/alert_context_service.py` | VERIFY | Already created |

---

## Testing Strategy

### Unit Tests
```
tests/unit/conversations/
├── test_unified_prompt_builder.py
│   ├── test_section_ordering
│   ├── test_budget_enforcement
│   ├── test_modality_injection
│   ├── test_alert_injection
│   ├── test_scratchpad_formatting
│   └── test_truncation_priority
├── test_agent_state.py
│   ├── test_state_initialization
│   └── test_state_updates
└── test_graph_factory_unified.py
    ├── test_routing_to_unified
    ├── test_deprecation_warnings
    └── test_feature_parity
```

### Integration Tests
```
tests/integration/conversations/
├── test_unified_graph_execution.py
│   ├── test_user_agent_conversation
│   ├── test_agent_task_execution
│   ├── test_journal_continuation
│   └── test_sms_conversation
└── test_prompt_debugger_alignment.py
    └── test_debugger_matches_runtime
```

### Verification Checklist
- [ ] All conversation types route to unified builder
- [ ] Budget management works for all sections
- [ ] Scratchpad persists across iterations
- [ ] Todos extracted and formatted correctly
- [ ] Modality context appears at top
- [ ] Alerts injected for all conversations
- [ ] Interaction context includes speaker identity
- [ ] prompt_debugger output matches runtime
- [ ] No regression in existing functionality
- [ ] Deprecation warnings emitted for old methods

---

## Rollout Plan

### Stage 1: Feature Flag (Week 1)
- Deploy unified builder behind feature flag
- A/B test against existing paths
- Monitor for regressions

### Stage 2: Default On (Week 2)
- Enable unified path by default
- Keep old paths available via flag
- Collect metrics on prompt assembly

### Stage 3: Deprecation (Week 3-4)
- Add deprecation warnings to old methods
- Update all direct callers
- Document migration path

### Stage 4: Removal (Future Release)
- Remove deprecated methods
- Clean up dead code
- Update documentation

---

## Success Metrics

1. **Consistency**: All single-agent conversations use identical prompt assembly
2. **Debuggability**: prompt_debugger output exactly matches runtime
3. **Feature Completeness**: All features from both paths available
4. **Performance**: No regression in prompt assembly time
5. **Token Efficiency**: Budget management prevents overflow

---

## Appendix: Canonical Prompt Order Rationale

| Position | Component | Rationale |
|----------|-----------|-----------|
| 1 | Modality | Critical for voice/video - must not be buried |
| 2 | Alerts | Operational context agent must see immediately |
| 3 | System | Platform identity establishes authority |
| 4 | Ecosystem | Tenant rules cascade from platform |
| 5 | Audience | Safety constraints before behavior |
| 6 | Interaction | Who they're talking to informs response |
| 7 | Agent | Role/persona after constraints defined |
| 8 | Conversation | Context about this specific chat |
| 9 | Memory | User history informs personalization |
| 10 | Scratchpad | Working state, ephemeral |
| 11 | Tools | Capabilities available |
| 12 | Output | Format requirements last |

This order follows Anthropic's recommendation: IDENTITY → CONSTRAINTS → CONTEXT → TASK → FORMAT
