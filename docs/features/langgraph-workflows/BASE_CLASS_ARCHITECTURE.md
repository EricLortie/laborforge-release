# Workflow Node Base Class Architecture

**Date**: October 4, 2025  
**Version**: 0.6.15  
**Question**: Should prompt assembly be in the base class?  
**Answer**: **NO** - But we created `AgentAwareNode` for agent-specific functionality

---

## The Question

> "Is there a base class for nodes? Will that have to be added to every node? Should it be? Will it be? Right now it seems like every workflow starts with the system prompt, ecosystem prompt, and agent instructions, which is a good framework to follow system wide. If that's the case will this be added to every node? Is that optimal?"

---

## The Answer: **NO, and here's why**

### Current Node Distribution

**Total Nodes**: 31  
**Agent Nodes** (need prompt assembly): **3** (10%)  
**Non-Agent Nodes** (don't need prompt assembly): **28** (90%)

```
WorkflowNode (28 nodes)
├── Agent Nodes (3) ← ONLY THESE need prompt assembly
│   ├── AgentCallNode
│   ├── AgentStreamNode
│   └── MultiAgentDebateNode
│
├── Data Source Nodes (8)
│   ├── HTTPRequestNode
│   ├── DatabaseQueryNode
│   ├── FileReadNode
│   ├── VectorSearchNode
│   ├── VectorUpsertNode
│   ├── DocumentProcessNode
│   └── MCPToolCallNode
│
├── I/O Nodes (4)
│   ├── FileWriteNode
│   ├── HTTPResponseNode
│   ├── EmailSendNode
│   └── NotificationNode
│
├── Control Flow Nodes (4)
│   ├── ConditionalNode
│   ├── LoopNode
│   ├── ParallelNode
│   └── WaitNode
│
├── Transformation Nodes (4)
│   ├── JSONTransformNode
│   ├── TextProcessNode
│   ├── DataMergeNode
│   └── TemplateRenderNode
│
├── System Nodes (3)
│   ├── TaskCreateNode
│   ├── LogNode
│   └── MetricsNode
│
└── Trigger Nodes (4)
    ├── ScheduleTriggerNode
    ├── ManualTriggerNode
    ├── WebhookTriggerNode
    └── EventTriggerNode
```

---

## Why NOT Put Prompt Assembly in Base Class

### 1. **Violates Single Responsibility Principle**
- `WorkflowNode` should provide common workflow functionality (state management, error handling, logging)
- Prompt assembly is **agent-specific**, not workflow-specific
- 90% of nodes have nothing to do with agents or LLMs

### 2. **Pollutes the Base Class**
```python
# BAD: Adding agent-specific code to base class
class WorkflowNode(ABC):
    def __init__(self, ...):
        # ... workflow stuff ...
        self.settings_manager = settings_manager  # ← Why do HTTP nodes need this?
    
    def _assemble_prompt(self, ...):  # ← Why do database nodes need this?
        pass
```

### 3. **Creates Unnecessary Dependencies**
- Non-agent nodes would import `settings_manager` unnecessarily
- Increases coupling between unrelated components
- Makes testing more complex

### 4. **Reduces Flexibility**
- What if some agent nodes need different prompt assembly logic?
- What if we add non-LLM agent nodes in the future?
- Base class becomes rigid and hard to extend

---

## The Optimal Solution: Specialized Base Classes

### Architecture Pattern

```python
WorkflowNode (abstract base)
    ├── ProviderAwareNode (for provider-specific nodes)
    │   ├── FileReadNode
    │   ├── FileWriteNode
    │   ├── VectorSearchNode
    │   ├── VectorUpsertNode
    │   └── DocumentProcessNode
    │
    └── AgentAwareNode (for agent-specific nodes) ← NEW!
        ├── AgentCallNode
        ├── AgentStreamNode
        └── MultiAgentDebateNode
```

### Why This is Better

✅ **Separation of Concerns**: Each specialized base class handles its domain  
✅ **No Pollution**: Base class stays clean and focused  
✅ **Reusable Helpers**: Agent nodes share common agent logic  
✅ **Extensible**: Easy to add new specialized base classes  
✅ **Testable**: Each layer can be tested independently  

---

## The `AgentAwareNode` Base Class

### Purpose

Provides reusable helper methods for nodes that interact with AI agents:
- Assembling hierarchical prompts (System → Ecosystem → Agent)
- Creating `UnifiedAgent` instances with proper configuration
- Accessing agent-related database models

### Implementation

```python
class AgentAwareNode(WorkflowNode):
    """
    Base class for nodes that interact with AI agents.
    
    Provides:
    - _assemble_agent_prompt(): Hierarchical prompt assembly
    - _create_agent(): UnifiedAgent factory wrapper
    - _get_agent_from_db(): Database access helper
    """
    
    def __init__(self, node_id, node_type, config, label=None, db=None):
        super().__init__(node_id, node_type, config, label)
        self.db = db
    
    def _assemble_agent_prompt(self, ecosystem_id, agent_instructions=""):
        """Assemble System -> Ecosystem -> Agent prompt hierarchy"""
        from modules.settings_manager import settings_manager
        return settings_manager.assemble_system_prompt(
            ecosystem_id=ecosystem_id,
            agent_instructions=agent_instructions
        )
    
    def _create_agent(self, agent_id, ecosystem_id, assembled_prompt, 
                     temperature=None, max_tokens=None, tools=None):
        """Create UnifiedAgent with proper configuration"""
        from modules.agents.factory import UnifiedAgentFactory
        agent_config = {
            "agent_id": agent_id,
            "ecosystem_id": ecosystem_id,
            "instructions": assembled_prompt,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "tools": tools or [],
        }
        return UnifiedAgentFactory.create_agent(agent_config, db_session=self.db)
    
    def _get_agent_from_db(self, agent_id):
        """Get agent from database with error handling"""
        from modules.models import Agent
        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            raise NodeExecutionError(self.node_id, f"Agent {agent_id} not found")
        return agent
```

### Usage in Agent Nodes

**Before** (duplicated code in each node):
```python
class AgentCallNode(WorkflowNode):
    async def execute(self, state):
        # Import settings_manager
        from modules.settings_manager import settings_manager
        
        # Assemble prompt (duplicated)
        assembled_prompt = settings_manager.assemble_system_prompt(
            ecosystem_id=ecosystem_id,
            agent_instructions=agent.instructions or agent.persona or ""
        )
        
        # Create agent (duplicated)
        agent_config = {
            "agent_id": agent.id,
            "ecosystem_id": ecosystem_id,
            "instructions": assembled_prompt,
            "temperature": temperature,
            "tools": tools,
        }
        unified_agent = UnifiedAgentFactory.create_agent(agent_config, db_session=db)
        
        # ... rest of logic ...
```

**After** (clean, reusable):
```python
class AgentCallNode(AgentAwareNode):  # ← Inherit from AgentAwareNode
    async def execute(self, state):
        # Get agent
        agent = self._get_agent_from_db(agent_id)  # ← Helper method
        
        # Assemble prompt
        assembled_prompt = self._assemble_agent_prompt(  # ← Helper method
            ecosystem_id=ecosystem_id,
            agent_instructions=agent.instructions or agent.persona or ""
        )
        
        # Create agent
        unified_agent = self._create_agent(  # ← Helper method
            agent_id=agent.id,
            ecosystem_id=ecosystem_id,
            assembled_prompt=assembled_prompt,
            temperature=temperature,
            tools=tools
        )
        
        # ... rest of logic ...
```

---

## Benefits of This Approach

### For Developers ✅

**Code Reuse**:
- Agent-specific logic in one place
- No duplication across agent nodes
- Easy to maintain and extend

**Clarity**:
- Clear inheritance hierarchy
- Each node's capabilities are obvious from its base class
- Easy to understand what each node can do

**Testability**:
- Test `AgentAwareNode` helpers independently
- Mock agent creation in node tests
- Clear separation of concerns

### For the Codebase ✅

**Clean Architecture**:
- Base class stays focused on workflow concerns
- Specialized classes handle domain-specific logic
- No unnecessary dependencies

**Extensibility**:
- Easy to add new specialized base classes
- Example: `DatabaseAwareNode`, `APIAwareNode`, etc.
- Doesn't break existing nodes

**Maintainability**:
- Change prompt assembly logic in one place
- All agent nodes automatically benefit
- Reduces risk of inconsistencies

### For Users ✅

**Consistency**:
- All agent nodes behave the same way
- Predictable prompt assembly
- No surprises

**Quality**:
- Shared logic is better tested
- Fewer bugs due to code reuse
- More reliable agent behavior

---

## Comparison: Base Class vs Specialized Class

### Option 1: Add to Base Class ❌

```python
class WorkflowNode(ABC):
    def __init__(self, ...):
        self.settings_manager = settings_manager  # All nodes get this
        self.db = db  # All nodes get this
    
    def _assemble_prompt(self, ...):  # All nodes get this
        pass
```

**Problems**:
- ❌ 90% of nodes don't need it
- ❌ Pollutes base class
- ❌ Increases coupling
- ❌ Violates SRP
- ❌ Hard to test

### Option 2: Duplicate in Each Agent Node ❌

```python
class AgentCallNode(WorkflowNode):
    async def execute(self, state):
        # Duplicate prompt assembly code
        assembled_prompt = settings_manager.assemble_system_prompt(...)
        # Duplicate agent creation code
        agent_config = {...}
        unified_agent = UnifiedAgentFactory.create_agent(...)
```

**Problems**:
- ❌ Code duplication (3 times)
- ❌ Maintenance burden
- ❌ Risk of inconsistencies
- ❌ Harder to refactor

### Option 3: Specialized Base Class ✅

```python
class AgentAwareNode(WorkflowNode):
    def _assemble_agent_prompt(self, ...): pass
    def _create_agent(self, ...): pass
    def _get_agent_from_db(self, ...): pass

class AgentCallNode(AgentAwareNode):
    async def execute(self, state):
        # Use helper methods
        agent = self._get_agent_from_db(agent_id)
        prompt = self._assemble_agent_prompt(...)
        unified_agent = self._create_agent(...)
```

**Benefits**:
- ✅ Code reuse (DRY)
- ✅ Clean architecture
- ✅ Easy to maintain
- ✅ Testable
- ✅ Extensible
- ✅ No pollution

---

## Future Extensibility

### Pattern for New Specialized Base Classes

```python
# Example: Database-aware nodes
class DatabaseAwareNode(WorkflowNode):
    def _get_db_connection(self, state): pass
    def _execute_query(self, query): pass
    def _handle_transaction(self, func): pass

# Example: API-aware nodes
class APIAwareNode(WorkflowNode):
    def _make_request(self, url, method, data): pass
    def _handle_auth(self, provider): pass
    def _retry_with_backoff(self, func): pass

# Example: Streaming-aware nodes
class StreamingAwareNode(WorkflowNode):
    def _create_stream(self, source): pass
    def _handle_chunks(self, stream): pass
    def _aggregate_results(self, chunks): pass
```

### Adding New Agent Node Types

```python
# Future agent nodes automatically get prompt assembly
class AgentChainNode(AgentAwareNode):
    async def execute(self, state):
        # Use inherited helper methods
        agents = [self._get_agent_from_db(id) for id in agent_ids]
        prompts = [self._assemble_agent_prompt(...) for agent in agents]
        # ... chain logic ...

class AgentEnsembleNode(AgentAwareNode):
    async def execute(self, state):
        # Use inherited helper methods
        agent = self._get_agent_from_db(agent_id)
        prompt = self._assemble_agent_prompt(...)
        # ... ensemble logic ...
```

---

## Implementation Status

### Current State ✅

- ✅ `WorkflowNode` - Base class for all nodes
- ✅ `ProviderAwareNode` - For provider-specific nodes (5 nodes)
- ✅ `AgentAwareNode` - For agent-specific nodes (3 nodes)
- ✅ All agent nodes use prompt assembly helpers
- ✅ No code duplication
- ✅ Clean architecture

### Files

- `modules/workflows/nodes/base.py`:
  - `WorkflowNode` (lines 28-252)
  - `ProviderAwareNode` (lines 254-356)
  - `AgentAwareNode` (lines 359-482) ← NEW

---

## Conclusion

**Should prompt assembly be in the base class?**  
**NO** - It should be in a specialized `AgentAwareNode` class.

**Why?**
- Only 10% of nodes need it (3 out of 31)
- Keeps base class clean and focused
- Provides reusable helpers without pollution
- Follows SOLID principles
- Easy to extend and maintain

**The Pattern**:
```
WorkflowNode (abstract base)
    ├── ProviderAwareNode (for provider operations)
    └── AgentAwareNode (for agent operations)
```

**This is optimal because**:
- ✅ Separation of concerns
- ✅ Code reuse without duplication
- ✅ Clean architecture
- ✅ Extensible for future node types
- ✅ Easy to test and maintain

---

**Status**: ✅ Implemented  
**Quality**: Production-ready  
**Pattern**: Reusable for future specialized node types
