# Multi-Agent Conversations Implementation Review

## Current State Analysis

### ✅ What's Been Completed

**Phase 1: Database Schema (COMPLETE)**
- Extended `conversations` and `messages` tables with multi-agent fields
- Created `ConversationParticipant` model for participant tracking
- Alembic migration ready: `d7f9a82b3f1e_add_multi_agent_conversation_support.py`

**Phase 2: Configuration System (COMPLETE)**
- YAML configuration files created (`conversation_patterns.yaml`, `orchestration_prompts.yaml`)
- Configuration loader with validation (`modules/conversations/config_loader.py`)
- Dynamic prompt resolver with ecosystem overrides (`modules/conversations/prompt_resolver.py`)

**Phase 3: Core Infrastructure (PARTIAL - 2/4)**
- LangGraph state coordinator (`modules/conversations/state_coordinator.py`)
- Agent discovery service (`modules/conversations/agent_discovery.py`)

**Documentation (COMPLETE)**
- 9 comprehensive documentation files covering all aspects

### 📋 Existing Infrastructure Discovered

**Workflows System (ALREADY EXISTS)**
```python
# modules/models.py
class LangGraphWorkflow(Base):
    - ReactFlow-based visual workflow builder
    - langgraph_definition field for compiled graphs
    - WorkflowExecution tracking
    - Ecosystem-scoped with cascading access

# modules/api/workflows.py
- CRUD endpoints for workflows
- Execution with SSE streaming
- Node registry system
- Resource endpoints (collections, models, voices)

# modules/workflows/
- WorkflowCompiler for ReactFlow → LangGraph
- WorkflowExecutor for running workflows
- Node registry for custom node types
```

**Key Discovery**: Multi-agent patterns should integrate as **workflow node types** and **pre-configured workflows**, not a separate system.

## Integration Strategy: Multi-Agent as Workflows

### Approach: Multi-Agent Patterns = Special Workflow Types

Instead of creating a separate multi-agent conversation system, integrate as:

1. **Special Workflow Types** in `LangGraphWorkflow`
2. **Custom Node Types** in workflow node registry
3. **Pre-seeded System Workflows** from ecosystem 1
4. **Extended Execution Context** for multi-party conversations

### Benefits of This Approach

✅ **Reuses Existing Infrastructure**
- Existing workflow CRUD API
- Existing execution tracking
- Existing streaming infrastructure
- Existing UI components (can be extended)

✅ **Maintains Consistency**
- All orchestration through workflows
- Same pattern for single-agent and multi-agent
- Unified execution history

✅ **Enables Visual Building**
- Multi-agent workflows can be built visually in ReactFlow
- Nodes for agents, orchestrators, judges
- Visual flow between participants

✅ **Prevents Code Duplication**
- Don't create competing orchestration systems
- Don't duplicate execution tracking
- Don't duplicate API patterns

## Revised Architecture Plan

### 1. Multi-Agent Workflow Types

Add to `LangGraphWorkflow`:

```python
class LangGraphWorkflow(Base):
    # Existing fields...
    workflow_category: str  # "standard", "multi_agent", "automation", etc.
    conversation_integration: bool  # True for multi-agent patterns
    participant_config: JSON  # Multi-agent specific configuration
```

### 2. Multi-Agent Node Types

Register in workflow node registry:

```python
# modules/workflows/nodes/multi_agent.py

NODE_REGISTRY = {
    "multi_agent_orchestrator": {
        "class": OrchestratorNode,
        "category": "multi_agent",
        "description": "Orchestrates multi-agent conversations",
        "config_schema": {...},
        "uses_system_agent": True,  # orchestrator_agent from ecosystem 1
    },
    "multi_agent_participant": {
        "class": ParticipantNode,
        "category": "multi_agent",
        "description": "Participant agent in multi-agent conversation",
        "config_schema": {...},
    },
    "multi_agent_judge": {
        "class": JudgeNode,
        "category": "multi_agent",
        "description": "Judge agent for conflict resolution",
        "config_schema": {...},
        "uses_system_agent": True,  # judge_agent from ecosystem 1
    }
}
```

### 3. Pre-Configured System Workflows

Seed multi-agent patterns as workflows:

```yaml
# imports/system/workflows/multi_agent_patterns.yaml

workflows:
  - name: "Agent-to-Agent Private Chat"
    slug: "multi-agent-agent-to-agent"
    category: "multi_agent"
    ecosystem_id: 1
    is_public: true
    conversation_integration: true
    
    reactflow_definition:
      nodes:
        - id: "input"
          type: "workflow_input"
          data: 
            fields: ["participant_1_id", "participant_2_id", "initial_message"]
        
        - id: "orchestrator"
          type: "multi_agent_orchestrator"
          data:
            system_agent_slug: "orchestrator_agent"
            mode: "supervised"
            prompt_key: "agent_to_agent_orchestrator_prompt"
        
        - id: "agent_1"
          type: "multi_agent_participant"
          data:
            agent_ref: "{{participant_1_id}}"
            prompt_key: "agent_to_agent_participant_prompt"
        
        - id: "agent_2"
          type: "multi_agent_participant"
          data:
            agent_ref: "{{participant_2_id}}"
            prompt_key: "agent_to_agent_participant_prompt"
        
        - id: "output"
          type: "workflow_output"
          data:
            fields: ["conversation_id", "messages", "status"]
      
      edges:
        - source: "input"
          target: "orchestrator"
        - source: "orchestrator"
          target: "agent_1"
        - source: "agent_1"
          target: "orchestrator"
        - source: "orchestrator"
          target: "agent_2"
        - source: "agent_2"
          target: "orchestrator"
        - source: "orchestrator"
          target: "output"
```

### 4. Execution Integration

Extend `WorkflowExecutor` to handle multi-agent workflows:

```python
# modules/workflows/executor.py

class WorkflowExecutor:
    async def execute_workflow(self, workflow, input_state, ...):
        # Check if multi-agent workflow
        if workflow.conversation_integration:
            # Create conversation record
            conversation = self._create_conversation_for_workflow(
                workflow, input_state
            )
            
            # Add conversation context to state
            input_state["conversation_id"] = conversation.id
            input_state["ecosystem_id"] = workflow.ecosystem_id
        
        # Execute using LangGraph (existing logic)
        async for event in self._execute_langgraph(workflow, input_state):
            # Save messages if multi-agent conversation
            if workflow.conversation_integration:
                self._save_conversation_messages(event, conversation)
            
            yield event
```

### 5. API Integration

Extend workflows API (no new endpoints needed):

```python
# modules/api/workflows.py

# Existing endpoint, works for multi-agent too:
@router.post("/{workflow_id}/execute")
async def execute_workflow(...):
    # Detects multi-agent workflow automatically
    # Creates conversation if needed
    # Streams execution with conversation messages
    pass

# New filter for multi-agent workflows:
@router.get("/")
async def list_workflows(
    category: Optional[str] = None,  # Add filter
    ...
):
    if category == "multi_agent":
        workflows = [w for w in workflows if w.category == "multi_agent"]
    ...
```

### 6. Frontend Integration

Extend `/workflows` UI to show multi-agent patterns:

```typescript
// frontend/src/pages/WorkflowsPage.tsx

// Filter tabs
<Tabs>
  <Tab>All Workflows</Tab>
  <Tab>Automation</Tab>
  <Tab>Multi-Agent</Tab>  {/* NEW */}
  <Tab>Custom</Tab>
</Tabs>

// Multi-agent pattern cards
{workflows
  .filter(w => w.category === 'multi_agent')
  .map(workflow => (
    <WorkflowCard
      workflow={workflow}
      icon={getMultiAgentIcon(workflow.slug)}
      onStart={() => startMultiAgentWorkflow(workflow)}
    />
  ))
}
```

## LangGraph Pattern Integration

Based on Context7 documentation, use native LangGraph patterns:

### Supervisor Pattern

```python
# modules/workflows/nodes/multi_agent/orchestrator.py

class OrchestratorNode:
    """LangGraph node that uses system orchestrator agent."""
    
    def __call__(self, state: ConversationState) -> Command:
        # Invoke system orchestrator agent
        orchestrator = get_system_agent("orchestrator_agent", ecosystem_id=1)
        
        # Resolve dynamic prompt
        prompt = resolve_prompt(
            "supervised_group_supervisor_prompt",
            {
                "specialist_agents_list": format_agents(state),
                "current_task": state.get("task"),
                ...
            }
        )
        
        # Invoke orchestrator with conversation history
        result = orchestrator.invoke({
            "messages": state["messages"],
            "system_prompt": prompt
        })
        
        # Parse routing decision
        next_agent = extract_routing_decision(result)
        
        if next_agent == "COMPLETE":
            return Command(goto=END)
        
        # Route to specified agent
        return Command(
            goto=f"agent_{next_agent}",
            update={"messages": state["messages"] + [result["messages"][-1]]}
        )
```

### Network Pattern

```python
# modules/workflows/nodes/multi_agent/network.py

class NetworkParticipantNode:
    """Agent node that decides next speaker."""
    
    def __call__(self, state: ConversationState) -> Command:
        # Invoke participant agent
        agent = get_agent(self.agent_id)
        
        # Add routing decision prompt
        prompt = resolve_prompt(
            "network_group_routing_prompt",
            {"agent_list": format_agents(state)}
        )
        
        result = agent.invoke({
            "messages": state["messages"],
            "routing_context": prompt
        })
        
        # Extract agent's routing decision
        next_decision = extract_next_decision(result)
        
        if next_decision == "COMPLETE":
            return Command(goto=END)
        elif next_decision == "BROADCAST":
            return Command(goto="round_robin_router")
        else:
            return Command(
                goto=f"agent_{next_decision}",
                update={"messages": [result["messages"][-1]]}
            )
```

### Send API for Parallel Execution

```python
# modules/workflows/nodes/multi_agent/parallel.py

from langgraph.types import Send

def parallel_task_distributor(state: ConversationState):
    """Distribute tasks to multiple agents in parallel."""
    
    tasks = state["tasks"]
    
    # Use Send API for parallel agent invocation
    return [
        Send("agent_node", {"task": task, "agent_id": agent_id})
        for task, agent_id in assign_tasks(tasks, state["participant_ids"])
    ]
```

## Implementation Phases (Revised)

### Phase 3 Remaining: Core Components

**System Agent Manager** (modules/conversations/system_agent_manager.py)
- Load system agents from ecosystem 1
- Dynamic prompt resolution per pattern
- Agent instance creation with configuration

**Workflow Node Implementations** (modules/workflows/nodes/multi_agent/)
- OrchestratorNode
- ParticipantNode  
- JudgeNode
- NetworkRouterNode

### Phase 4: Workflow Integration

**Workflow Seeder** (modules/conversations/seeder.py)
- Create system workflows for each pattern
- Visual graph generation
- Metadata configuration

**Workflow Executor Extensions** (modules/workflows/executor.py)
- Conversation integration
- Message persistence
- Streaming enhancements

### Phase 5: API & Frontend

**API Enhancements** (modules/api/workflows.py)
- Multi-agent workflow filters
- Participant selection endpoints
- Conversation status tracking

**Frontend Components** (frontend/src/)
- Multi-agent workflow cards
- Participant selection UI
- Conversation viewer integration

## Key Decisions

### ✅ Integration Over Separation
Multi-agent patterns integrate into existing workflows system rather than creating separate infrastructure.

### ✅ Configuration-Driven
All behavior from YAML configuration files, zero hardcoding.

### ✅ System Agent Usage
Orchestrator/judge/admin agents from ecosystem 1 handle all coordination.

### ✅ LangGraph Native
Use Command, StateGraph, Send API following LangGraph best practices.

### ✅ Visual Workflow Support
Multi-agent patterns work with existing ReactFlow visual builder.

## Next Steps

1. Complete Phase 3: System Agent Manager + Workflow Nodes
2. Implement Phase 4: Workflow Seeding + Executor Extensions
3. Implement Phase 5: API Enhancements + Frontend

## References

- [Existing Workflows API](../../api/workflows.py)
- [LangGraph Multi-Agent Patterns (Context7)]
- [Configuration Guide](./CONFIGURATION.md)
- [System Agent Integration](./SYSTEM_AGENTS.md)



