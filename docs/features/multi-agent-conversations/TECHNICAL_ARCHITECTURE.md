# Multi-Agent Conversation Technical Architecture

## Overview

The multi-agent conversation system is built on top of existing LaborForge infrastructure, leveraging LangGraph for orchestration, UnifiedAgent for invocations, and cascading configuration for customization. All orchestration is handled by system agents from ecosystem 1, with zero hardcoded behavior.

## Architecture Diagram

```
┌─────────────────────────────────────────────────────────────────┐
│                     Conversation API Layer                       │
│  - Create conversations                                          │
│  - Add messages (user/agent)                                     │
│  - Stream conversation updates                                   │
└────────────────┬────────────────────────────────────────────────┘
                 │
                 ▼
┌─────────────────────────────────────────────────────────────────┐
│              ConversationOrchestrator                            │
│  - Load conversation pattern configuration                       │
│  - Instantiate system agents (orchestrator, judge, admin)        │
│  - Build LangGraph workflow                                      │
│  - Execute conversation flow                                     │
└────────────────┬────────────────────────────────────────────────┘
                 │
         ┌───────┼───────┐
         ▼       ▼       ▼
    ┌────────┐ ┌────────┐ ┌────────┐
    │ System │ │ System │ │ System │
    │ Agent  │ │ Agent  │ │ Agent  │
    │   #1   │ │   #2   │ │   #3   │
    └────────┘ └────────┘ └────────┘
         │       │       │
         │  Orchestrator │
         │    (from      │
         │  ecosystem 1) │
         └───────┬───────┘
                 │
                 ▼
┌─────────────────────────────────────────────────────────────────┐
│                    LangGraph StateGraph                          │
│  - Manage conversation state                                     │
│  - Route between participants                                    │
│  - Handle agent handoffs                                         │
│  - Track iteration count                                         │
└────────────────┬────────────────────────────────────────────────┘
                 │
         ┌───────┼───────────┐
         ▼       ▼           ▼
    ┌────────┐ ┌────────┐ ┌────────┐
    │Particip│ │Particip│ │Particip│
    │ ant 1  │ │ ant 2  │ │ ant 3  │
    │(Agent) │ │(Agent) │ │ (User) │
    └────────┘ └────────┘ └────────┘
         │       │           │
         └───────┴───────────┘
                 │
                 ▼
        ┌────────────────────┐
        │  Message Storage   │
        │  (Database)        │
        └────────────────────┘
```

## Core Components

### 1. ConversationOrchestrator

**Location**: `modules/conversations/orchestrator.py`

**Purpose**: Main orchestration engine that coordinates multi-agent conversations.

**Key Responsibilities**:
- Load conversation pattern configuration from YAML
- Instantiate system agents with dynamic prompts
- Build LangGraph workflow based on pattern
- Execute conversation and save messages
- Handle streaming and real-time updates

**No Hardcoded Behavior**: All logic driven by configuration files.

```python
# modules/conversations/orchestrator.py

from typing import Dict, List, Any, Optional
from sqlalchemy.orm import Session
from langgraph.graph import StateGraph, MessagesState, START, END
from langgraph.types import Command

from modules.models import Conversation, Message, Agent
from modules.conversations.system_agent_manager import SystemAgentManager
from modules.conversations.config_loader import load_conversation_pattern
from modules.conversations.state_coordinator import ConversationState
from modules.agents.unified_agent import UnifiedAgent

class ConversationOrchestrator:
    """
    Orchestrates multi-agent conversations using system agents and configuration.
    
    NO HARDCODED BEHAVIOR - all orchestration driven by:
    - conversation_patterns.yaml
    - orchestration_prompts.yaml
    - System agents from ecosystem 1
    - Ecosystem-specific overrides
    """
    
    def __init__(self, conversation: Conversation, db: Session):
        self.conversation = conversation
        self.db = db
        self.ecosystem_id = conversation.ecosystem_id
        
        # Load conversation pattern configuration
        self.pattern_config = load_conversation_pattern(
            conversation.conversation_type
        )
        
        # Initialize system agent manager
        self.system_agent_manager = SystemAgentManager(self.ecosystem_id, db)
        
        # Load participant agents
        self.participant_agents = self._load_participant_agents()
        
        # Build LangGraph workflow
        self.graph = self._build_graph()
    
    def _load_participant_agents(self) -> Dict[int, Agent]:
        """Load all participant agents from database."""
        
        agent_participants = [
            p for p in self.conversation.participants
            if p["type"] == "agent"
        ]
        
        agents = {}
        for p in agent_participants:
            agent = self.db.query(Agent).get(p["id"])
            if agent:
                agents[agent.id] = agent
        
        return agents
    
    def _build_graph(self) -> StateGraph:
        """
        Build LangGraph workflow based on conversation pattern.
        
        Routing strategy comes from configuration, not hardcoded logic.
        """
        
        routing_strategy = self.pattern_config["routing"]["strategy"]
        
        # Dispatch to appropriate graph builder
        if routing_strategy == "turn_based":
            return self._build_turn_based_graph()
        elif routing_strategy == "supervisor_directed":
            return self._build_supervisor_directed_graph()
        elif routing_strategy == "agent_directed":
            return self._build_agent_directed_graph()
        elif routing_strategy == "trigger_based":
            return self._build_trigger_based_graph()
        else:
            raise ValueError(f"Unknown routing strategy: {routing_strategy}")
    
    def _build_supervisor_directed_graph(self) -> StateGraph:
        """
        Build supervisor-directed graph.
        
        System orchestrator agent controls all routing decisions.
        """
        
        graph = StateGraph(ConversationState)
        
        # Get orchestrator system agent
        conversation_context = {
            "conversation_type": self.conversation.conversation_type,
            "conversation_objective": self.conversation.title,
            "participant_list": self._format_participant_list(),
            "specialist_agents_list": self._format_specialist_list(),
            "routing_guidelines": self._get_routing_guidelines()
        }
        
        orchestrator = self.system_agent_manager.get_orchestrator(
            self.conversation.conversation_type,
            conversation_context
        )
        
        # Supervisor node - uses system agent
        def supervisor_node(state: ConversationState) -> Command:
            """System orchestrator agent decides routing."""
            
            # Invoke orchestrator with conversation state
            orchestrator_state = self._build_orchestrator_state(state)
            result = orchestrator.compiled_graph.invoke(orchestrator_state)
            
            # Parse routing decision from orchestrator response
            routing_decision = self._parse_routing_decision(result)
            
            if routing_decision == "COMPLETE":
                return Command(goto=END)
            
            # Route to specified agent
            target_agent_id = routing_decision["agent_id"]
            return Command(
                goto=f"agent_{target_agent_id}",
                update={
                    "routing_decision": routing_decision,
                    "messages": state["messages"] + [result["messages"][-1]]
                }
            )
        
        graph.add_node("supervisor", supervisor_node)
        
        # Add participant agent nodes
        for agent_id, agent in self.participant_agents.items():
            def agent_node(
                state: ConversationState,
                agent_id: int = agent_id
            ) -> Command:
                """Execute participant agent, return to supervisor."""
                
                agent_instance = self._get_participant_agent_instance(
                    agent_id,
                    state
                )
                
                result = agent_instance.compiled_graph.invoke(
                    self._build_agent_state(state)
                )
                
                return Command(
                    goto="supervisor",
                    update={
                        "messages": [result["messages"][-1]],
                        "last_agent_id": agent_id
                    }
                )
            
            graph.add_node(f"agent_{agent_id}", agent_node)
        
        # Set entry point
        graph.add_edge(START, "supervisor")
        
        # All agents return to supervisor
        for agent_id in self.participant_agents.keys():
            graph.add_edge(f"agent_{agent_id}", "supervisor")
        
        return graph.compile()
    
    def _build_agent_directed_graph(self) -> StateGraph:
        """
        Build agent-directed (network) graph.
        
        Agents decide who speaks next, orchestrator provides guidance.
        """
        
        graph = StateGraph(ConversationState)
        
        # Get orchestrator as guide (not controller)
        conversation_context = {
            "conversation_type": self.conversation.conversation_type,
            "network_participants": self._format_participant_list(),
            "conversation_context": self.conversation.title
        }
        
        orchestrator = self.system_agent_manager.get_orchestrator(
            self.conversation.conversation_type,
            conversation_context
        )
        
        # Optional guidance node
        def guidance_node(state: ConversationState) -> Command:
            """Orchestrator provides guidance, doesn't control."""
            
            # Only invoke guidance every N messages
            guidance_frequency = self.pattern_config["routing"]["config"].get(
                "guidance_frequency",
                5
            )
            
            if len(state["messages"]) % guidance_frequency == 0:
                guidance_state = self._build_orchestrator_state(state)
                result = orchestrator.compiled_graph.invoke(guidance_state)
                
                # Add guidance as system message
                return Command(
                    goto=state.get("next_agent", "agent_0"),
                    update={"guidance": result["messages"][-1].content}
                )
            
            return Command(goto=state.get("next_agent", "agent_0"))
        
        graph.add_node("guidance", guidance_node)
        
        # Add agent nodes that decide next speaker
        for agent_id, agent in self.participant_agents.items():
            def agent_node(
                state: ConversationState,
                agent_id: int = agent_id
            ) -> Command:
                """Agent responds and decides who speaks next."""
                
                # Add routing decision prompt to agent instructions
                agent_instance = self._get_participant_agent_instance(
                    agent_id,
                    state,
                    include_routing_prompt=True
                )
                
                result = agent_instance.compiled_graph.invoke(
                    self._build_agent_state(state)
                )
                
                # Parse agent's routing decision
                response_content = result["messages"][-1].content
                next_decision = self._extract_next_decision(response_content)
                
                if next_decision == "COMPLETE":
                    goto = END
                elif next_decision == "BROADCAST":
                    # Round-robin to next agent
                    goto = self._get_next_round_robin(agent_id)
                else:
                    goto = next_decision
                
                return Command(
                    goto=goto,
                    update={
                        "messages": [result["messages"][-1]],
                        "next_agent": goto
                    }
                )
            
            graph.add_node(f"agent_{agent_id}", agent_node)
        
        # Start with guidance
        graph.add_edge(START, "guidance")
        
        return graph.compile()
    
    def _get_participant_agent_instance(
        self,
        agent_id: int,
        state: ConversationState,
        include_routing_prompt: bool = False
    ) -> UnifiedAgent:
        """
        Get participant agent instance with dynamic prompt.
        
        Prompt includes:
        - Base agent instructions
        - Conversation context
        - Pattern-specific guidelines
        - Optional routing instructions
        """
        
        agent = self.participant_agents[agent_id]
        
        # Resolve participant context prompt
        from modules.conversations.prompt_resolver import OrchestrationPromptResolver
        
        prompt_resolver = OrchestrationPromptResolver(self.ecosystem_id)
        prompt_key = self.pattern_config["prompts"]["participant_context_key"]
        
        variables = {
            "agent_role": agent.persona,
            "agent_expertise": ", ".join(agent.capabilities or []),
            "participant_list": self._format_participant_list(),
            "conversation_type": self.conversation.conversation_type
        }
        
        context_prompt = prompt_resolver.resolve_prompt(prompt_key, variables)
        
        # Add routing prompt if needed
        if include_routing_prompt:
            routing_prompt_key = self.pattern_config["prompts"].get(
                "routing_decision_key"
            )
            if routing_prompt_key:
                routing_prompt = prompt_resolver.resolve_prompt(
                    routing_prompt_key,
                    {
                        "agent_list": self._format_agent_list(),
                        "conversation_context": state.get("guidance", "")
                    }
                )
                context_prompt += "\n\n" + routing_prompt
        
        # Combine base instructions with context
        full_instructions = f"{agent.instructions}\n\n{context_prompt}"
        
        # Create agent instance
        agent_config = {
            "agent_id": agent.id,
            "ecosystem_id": self.ecosystem_id,
            "provider": agent.provider,
            "model": agent.model,
            "instructions": full_instructions,  # Dynamic!
            "tools": agent.tools,
            "temperature": agent.settings.get("temperature", 0.7)
        }
        
        return UnifiedAgent(agent_config)
    
    def execute(self) -> List[Message]:
        """
        Execute conversation and return saved messages.
        
        Streams results in real-time if configured.
        """
        
        # Load conversation history
        history = self._load_conversation_history()
        
        # Build initial state
        initial_state = ConversationState(
            messages=self._convert_to_langchain_messages(history),
            conversation_id=self.conversation.id,
            ecosystem_id=self.ecosystem_id,
            iteration_count=0,
            max_iterations=self.pattern_config["routing"]["config"].get(
                "max_iterations",
                10
            ),
            participant_ids=list(self.participant_agents.keys())
        )
        
        # Execute graph
        saved_messages = []
        
        for chunk in self.graph.stream(initial_state):
            # Process each node execution
            for node_name, node_output in chunk.items():
                if "messages" in node_output:
                    for msg in node_output["messages"]:
                        if hasattr(msg, 'content') and msg.content:
                            # Save to database
                            saved_msg = self._save_message(msg, node_name)
                            saved_messages.append(saved_msg)
        
        return saved_messages
    
    def _save_message(
        self,
        langchain_message: Any,
        node_name: str
    ) -> Message:
        """Save message to database."""
        
        # Determine sender
        if node_name == "supervisor":
            sender_id = self.system_agent_manager._system_agents[
                "orchestrator_agent"
            ].id
            sender_type = "agent"
        elif node_name.startswith("agent_"):
            sender_id = int(node_name.split("_")[1])
            sender_type = "agent"
        else:
            sender_id = 0
            sender_type = "system"
        
        message = Message(
            conversation_id=self.conversation.id,
            sender_id=sender_id,
            sender_type=sender_type,
            content=langchain_message.content,
            role="assistant",
            sender="agent"
        )
        
        self.db.add(message)
        self.db.commit()
        
        return message
    
    # Helper methods for prompt formatting...
    def _format_participant_list(self) -> str:
        """Format participant list for prompts."""
        participants = []
        for p in self.conversation.participants:
            if p["type"] == "user":
                user = self.db.query(User).get(p["id"])
                participants.append(f"- {user.email} (Human User)")
            elif p["type"] == "agent":
                agent = self.participant_agents.get(p["id"])
                if agent:
                    participants.append(f"- {agent.name}: {agent.persona} (AI Agent)")
        return "\n".join(participants)
```

### 2. SystemAgentManager

See [System Agent Integration](./SYSTEM_AGENTS.md) for complete documentation.

### 3. ConversationState

**Location**: `modules/conversations/state_coordinator.py`

**Purpose**: Manages conversation state for LangGraph execution.

```python
# modules/conversations/state_coordinator.py

from typing import TypedDict, List, Optional, Any
from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages

class ConversationState(TypedDict):
    """
    State schema for multi-agent conversations.
    
    Passed through LangGraph nodes during conversation execution.
    """
    
    # Core state
    messages: List[BaseMessage]  # Conversation history
    conversation_id: int
    ecosystem_id: int
    
    # Iteration tracking
    iteration_count: int
    max_iterations: int
    
    # Participant tracking
    participant_ids: List[int]
    active_participant_id: Optional[int]
    last_agent_id: Optional[int]
    
    # Routing state
    routing_decision: Optional[Dict[str, Any]]
    next_agent: Optional[str]
    guidance: Optional[str]  # From orchestrator
    
    # Metadata
    conversation_metadata: Optional[Dict[str, Any]]
```

### 4. Configuration Loader

**Location**: `modules/conversations/config_loader.py`

**Purpose**: Loads and validates conversation pattern configuration.

```python
# modules/conversations/config_loader.py

import yaml
from typing import Dict, Any
from pathlib import Path

_CONVERSATION_PATTERNS = None

def load_conversation_patterns() -> Dict[str, Any]:
    """Load conversation patterns from YAML."""
    
    global _CONVERSATION_PATTERNS
    
    if _CONVERSATION_PATTERNS is None:
        patterns_file = Path("imports/system/conversation_patterns.yaml")
        with open(patterns_file, 'r') as f:
            config = yaml.safe_load(f)
        _CONVERSATION_PATTERNS = config["conversation_patterns"]
    
    return _CONVERSATION_PATTERNS

def load_conversation_pattern(pattern_type: str) -> Dict[str, Any]:
    """Load specific conversation pattern configuration."""
    
    patterns = load_conversation_patterns()
    
    if pattern_type not in patterns:
        raise ValueError(
            f"Unknown conversation pattern: {pattern_type}. "
            f"Available: {list(patterns.keys())}"
        )
    
    return patterns[pattern_type]
```

## Data Flow

### Message Creation Flow

```
1. User/Agent creates message
   ↓
2. API validates sender is participant
   ↓
3. Message saved to database
   ↓
4. ConversationOrchestrator invoked
   ↓
5. System agent (orchestrator) loaded from ecosystem 1
   ↓
6. Dynamic prompt resolved with conversation context
   ↓
7. LangGraph workflow executed
   ↓
8. System agent makes routing decision
   ↓
9. Target participant agent invoked
   ↓
10. Agent response saved to database
    ↓
11. Results streamed to frontend
```

### Configuration Resolution Flow

```
1. Load base pattern from conversation_patterns.yaml
   ↓
2. Check for ecosystem override in ecosystem.settings
   ↓
3. Merge: ecosystem override > base pattern > defaults
   ↓
4. Load system agent from ecosystem 1
   ↓
5. Check for ecosystem system agent override
   ↓
6. Load base prompt from orchestration_prompts.yaml
   ↓
7. Check for ecosystem prompt override
   ↓
8. Substitute variables in prompt template
   ↓
9. Create UnifiedAgent instance with resolved config
```

## Integration with Existing Systems

### UnifiedAgent Integration

All agents (system and participant) use existing `UnifiedAgent` class:
- No special orchestrator code
- Same tool access
- Same streaming support
- Same analytics tracking

### Cascading Configuration

Follows existing cascading config pattern:
- System defaults (ecosystem 1)
- Ecosystem overrides
- Runtime variables
- No hardcoded values

### LangGraph Integration

Uses native LangGraph patterns:
- `StateGraph` for workflow
- `Command` for routing
- `MessagesState` for history
- `Send` API for parallel execution

### Streaming Integration

Leverages existing streaming infrastructure:
- Server-Sent Events
- Real-time updates
- Tool usage visibility
- Metadata tracking

## Performance Considerations

### Caching

```python
# Cache system agents per ecosystem
@lru_cache(maxsize=100)
def get_cached_system_agent(ecosystem_id: int, agent_slug: str) -> Agent:
    """Cache system agent lookups."""
    pass

# Cache conversation patterns
@lru_cache(maxsize=50)
def get_cached_pattern_config(pattern_type: str) -> Dict:
    """Cache pattern configurations."""
    pass
```

### Parallel Execution

For supervised groups, enable parallel agent execution:

```yaml
supervised_group:
  routing:
    config:
      parallel_execution: true
      max_parallel_agents: 3
```

### Message Batching

Batch message saves for high-frequency conversations:

```python
# Batch messages and commit once
messages_to_save = []
# ... collect messages ...
db.bulk_save_objects(messages_to_save)
db.commit()
```

## See Also

- [Configuration Guide](./CONFIGURATION.md)
- [System Agent Integration](./SYSTEM_AGENTS.md)
- [Implementation Guide](./IMPLEMENTATION.md)
- [API Documentation](./API.md)



