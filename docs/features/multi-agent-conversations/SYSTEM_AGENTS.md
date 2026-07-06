# System Agent Integration

## Overview

Multi-agent conversations leverage **system agents** from ecosystem 1 (Admin Ecosystem) for all orchestration, coordination, and moderation tasks. This ensures consistency, reduces code duplication, and allows centralized configuration of conversation management behavior.

## System Agents

### 1. Orchestrator Agent

**Purpose**: Coordinates multi-agent conversations and manages conversation flow.

**Agent Configuration** (from `imports/ecosystems/admin/agents.yaml`):
```yaml
name: "Orchestrator Agent"
slug: "orchestrator_agent"
ecosystem_id: 1
is_platform_agent: true
```

**Responsibilities**:
- Route messages between agents in supervised conversations
- Monitor conversation progress and health
- Decide when conversations are complete
- Manage agent handoffs and turn-taking
- Track conversation objectives and outcomes

**Usage in Conversation Patterns**:

```python
# Agent-to-Agent conversations
orchestrator_role = "monitor"  # Passive observation, minimal intervention

# Supervised Group conversations
orchestrator_role = "supervisor"  # Active routing and coordination

# Network Group conversations
orchestrator_role = "guide"  # Advisory only, agents self-organize
```

**Dynamic Prompt Resolution**:

The orchestrator's behavior adapts based on conversation pattern:

```python
# modules/conversations/system_agent_manager.py

def get_orchestrator_instance(
    conversation_type: str,
    ecosystem_id: int,
    db: Session
) -> UnifiedAgent:
    """Get orchestrator agent with pattern-specific configuration."""
    
    # Load system agent from ecosystem 1
    orchestrator = db.query(Agent).filter(
        Agent.slug == "orchestrator_agent",
        Agent.ecosystem_id == 1
    ).first()
    
    if not orchestrator:
        raise ValueError("Orchestrator agent not found in ecosystem 1")
    
    # Resolve prompt for this conversation pattern
    prompt_resolver = OrchestrationPromptResolver(ecosystem_id)
    pattern_config = load_conversation_pattern(conversation_type)
    
    prompt_key = pattern_config["prompts"]["orchestrator_system_prompt_key"]
    variables = {
        "conversation_type": conversation_type,
        "participant_list": get_participant_list(),
        # ... other context variables
    }
    
    resolved_instructions = prompt_resolver.resolve_prompt(prompt_key, variables)
    
    # Create agent instance with dynamic instructions
    agent_config = {
        "agent_id": orchestrator.id,
        "ecosystem_id": 1,  # System agent always from ecosystem 1
        "provider": orchestrator.provider,
        "model": orchestrator.model,
        "instructions": resolved_instructions,  # Dynamic!
        "tools": orchestrator.tools,
        "temperature": orchestrator.settings.get("temperature", 0.3)
    }
    
    return UnifiedAgent(agent_config)
```

### 2. Judge Agent

**Purpose**: Evaluates agent contributions and resolves conflicts.

**Agent Configuration**:
```yaml
name: "Judge Agent"
slug: "judge_agent"
ecosystem_id: 1
is_platform_agent: true
```

**Responsibilities**:
- Evaluate quality and relevance of agent responses
- Resolve disagreements between agents
- Determine when multiple conflicting answers need reconciliation
- Provide tie-breaking decisions
- Assess task completion criteria

**When Judge is Invoked**:

```python
# Automatic invocation scenarios (configurable)
judge_triggers = {
    "conflicting_responses": {
        "enabled": True,
        "threshold": 2  # Number of conflicting agent responses
    },
    "quality_threshold": {
        "enabled": True,
        "min_confidence": 0.7  # Response confidence below threshold
    },
    "explicit_request": {
        "enabled": True,
        "keywords": ["judge", "evaluate", "which is correct"]
    },
    "completion_decision": {
        "enabled": True,
        "use_for": ["supervised_group"]  # Patterns that need judge approval
    }
}
```

**Dynamic Prompt Resolution**:

```python
def get_judge_instance(
    evaluation_context: str,
    agents_to_evaluate: List[Agent],
    ecosystem_id: int,
    db: Session
) -> UnifiedAgent:
    """Get judge agent with evaluation-specific configuration."""
    
    # Load system agent from ecosystem 1
    judge = db.query(Agent).filter(
        Agent.slug == "judge_agent",
        Agent.ecosystem_id == 1
    ).first()
    
    if not judge:
        raise ValueError("Judge agent not found in ecosystem 1")
    
    # Build evaluation prompt
    prompt_resolver = OrchestrationPromptResolver(ecosystem_id)
    
    variables = {
        "evaluation_context": evaluation_context,
        "agents_evaluated": [f"{a.name} ({a.persona})" for a in agents_to_evaluate],
        "evaluation_criteria": get_evaluation_criteria(ecosystem_id),
        "conversation_history": get_recent_history()
    }
    
    resolved_instructions = prompt_resolver.resolve_prompt(
        "judge_evaluation_prompt",
        variables
    )
    
    agent_config = {
        "agent_id": judge.id,
        "ecosystem_id": 1,
        "provider": judge.provider,
        "model": judge.model,
        "instructions": resolved_instructions,
        "tools": judge.tools,
        "temperature": 0.2  # Very consistent judgments
    }
    
    return UnifiedAgent(agent_config)
```

### 3. Admin Agent

**Purpose**: Monitors conversations and provides moderation.

**Agent Configuration**:
```yaml
name: "Admin Agent"
slug: "admin_agent"
ecosystem_id: 1
is_platform_agent: true
```

**Responsibilities**:
- Monitor conversation health and quality
- Flag inappropriate content or behavior
- Ensure agents follow conversation guidelines
- Provide user assistance and support
- Handle administrative tasks (user invitations, permissions)

**Usage in Mixed Group Conversations**:

```python
def get_admin_moderator_instance(
    conversation: Conversation,
    ecosystem_id: int,
    db: Session
) -> UnifiedAgent:
    """Get admin agent configured as conversation moderator."""
    
    # Load system agent from ecosystem 1
    admin = db.query(Agent).filter(
        Agent.slug == "admin_agent",
        Agent.ecosystem_id == 1
    ).first()
    
    if not admin:
        raise ValueError("Admin agent not found in ecosystem 1")
    
    # Get moderation guidelines from ecosystem settings
    moderation_config = get_ecosystem_setting(
        ecosystem_id,
        "moderation_guidelines"
    )
    
    prompt_resolver = OrchestrationPromptResolver(ecosystem_id)
    
    variables = {
        "participant_list": get_participant_summary(conversation),
        "moderation_guidelines": moderation_config,
        "conversation_type": conversation.conversation_type,
        "moderation_level": moderation_config.get("level", "standard")
    }
    
    resolved_instructions = prompt_resolver.resolve_prompt(
        "mixed_group_moderator_prompt",
        variables
    )
    
    agent_config = {
        "agent_id": admin.id,
        "ecosystem_id": 1,
        "provider": admin.provider,
        "model": admin.model,
        "instructions": resolved_instructions,
        "tools": admin.tools,
        "temperature": 0.5
    }
    
    return UnifiedAgent(agent_config)
```

## System Agent Manager

Centralized management of system agent instances:

```python
# modules/conversations/system_agent_manager.py

from typing import Dict, Optional, List
from sqlalchemy.orm import Session
from modules.models import Agent, Conversation
from modules.agents.unified_agent import UnifiedAgent
from modules.conversations.prompt_resolver import OrchestrationPromptResolver
from modules.conversations.config_loader import load_conversation_pattern
from modules.cascading_config import CascadingConfigManager

class SystemAgentManager:
    """Manages system agent instances for conversation orchestration."""
    
    def __init__(self, ecosystem_id: int, db: Session):
        self.ecosystem_id = ecosystem_id
        self.db = db
        self.config_manager = CascadingConfigManager()
        self.prompt_resolver = OrchestrationPromptResolver(ecosystem_id)
        
        # Cache system agents
        self._system_agents = self._load_system_agents()
    
    def _load_system_agents(self) -> Dict[str, Agent]:
        """Load all system agents from ecosystem 1."""
        
        system_agents = self.db.query(Agent).filter(
            Agent.ecosystem_id == 1,
            Agent.is_platform_agent == True,
            Agent.enabled == True
        ).all()
        
        return {agent.slug: agent for agent in system_agents}
    
    def get_orchestrator(
        self,
        conversation_type: str,
        conversation_context: Dict[str, any]
    ) -> UnifiedAgent:
        """Get orchestrator agent for conversation pattern."""
        
        # Load conversation pattern config
        pattern_config = load_conversation_pattern(conversation_type)
        orchestration_config = pattern_config["orchestration"]
        
        # Get system agent slug (configurable per pattern)
        system_agent_slug = orchestration_config["system_agent"]
        
        # Check for ecosystem override
        ecosystem_override = self.config_manager.get_setting(
            self.ecosystem_id,
            f"system_agents.orchestrator"
        )
        
        if ecosystem_override and "agent_slug" in ecosystem_override:
            system_agent_slug = ecosystem_override["agent_slug"]
        
        # Load system agent
        orchestrator = self._system_agents.get(system_agent_slug)
        if not orchestrator:
            raise ValueError(
                f"System agent '{system_agent_slug}' not found in ecosystem 1"
            )
        
        # Resolve dynamic prompt
        prompt_key = pattern_config["prompts"]["orchestrator_system_prompt_key"]
        resolved_instructions = self.prompt_resolver.resolve_prompt(
            prompt_key,
            conversation_context
        )
        
        # Check for ecosystem model override
        provider = orchestrator.provider
        model = orchestrator.model
        temperature = orchestrator.settings.get("temperature", 0.3)
        
        if ecosystem_override:
            provider = ecosystem_override.get("override_provider", provider)
            model = ecosystem_override.get("override_model", model)
            temperature = ecosystem_override.get("override_temperature", temperature)
        
        # Create agent instance
        agent_config = {
            "agent_id": orchestrator.id,
            "ecosystem_id": 1,  # Always from ecosystem 1
            "provider": provider,
            "model": model,
            "instructions": resolved_instructions,  # Dynamic prompt
            "tools": orchestrator.tools,
            "temperature": temperature
        }
        
        return UnifiedAgent(agent_config)
    
    def get_judge(
        self,
        evaluation_context: Dict[str, any]
    ) -> Optional[UnifiedAgent]:
        """Get judge agent if required for this conversation."""
        
        # Check if judge is required
        conversation_type = evaluation_context.get("conversation_type")
        pattern_config = load_conversation_pattern(conversation_type)
        
        if not pattern_config["orchestration"].get("requires_judge"):
            return None
        
        # Get judge agent slug
        judge_slug = pattern_config["orchestration"].get(
            "judge_agent",
            "judge_agent"  # Default
        )
        
        # Check for ecosystem override
        ecosystem_override = self.config_manager.get_setting(
            self.ecosystem_id,
            f"system_agents.judge"
        )
        
        if ecosystem_override:
            if not ecosystem_override.get("enabled", True):
                return None  # Judge disabled for this ecosystem
            
            judge_slug = ecosystem_override.get("agent_slug", judge_slug)
        
        # Load judge agent
        judge = self._system_agents.get(judge_slug)
        if not judge:
            raise ValueError(f"Judge agent '{judge_slug}' not found in ecosystem 1")
        
        # Resolve dynamic prompt
        resolved_instructions = self.prompt_resolver.resolve_prompt(
            "judge_evaluation_prompt",
            evaluation_context
        )
        
        # Create agent instance
        agent_config = {
            "agent_id": judge.id,
            "ecosystem_id": 1,
            "provider": judge.provider,
            "model": judge.model,
            "instructions": resolved_instructions,
            "tools": judge.tools,
            "temperature": 0.2  # Consistent judgments
        }
        
        return UnifiedAgent(agent_config)
    
    def get_moderator(
        self,
        conversation: Conversation
    ) -> Optional[UnifiedAgent]:
        """Get admin agent as moderator for mixed group conversations."""
        
        if conversation.conversation_type != "mixed-group":
            return None
        
        # Get admin agent
        admin_slug = "admin_agent"
        
        # Check for ecosystem override
        ecosystem_override = self.config_manager.get_setting(
            self.ecosystem_id,
            f"system_agents.moderator"
        )
        
        if ecosystem_override:
            admin_slug = ecosystem_override.get("agent_slug", admin_slug)
        
        # Load admin agent
        admin = self._system_agents.get(admin_slug)
        if not admin:
            raise ValueError(f"Admin agent '{admin_slug}' not found in ecosystem 1")
        
        # Build moderation context
        moderation_context = {
            "participant_list": self._get_participant_summary(conversation),
            "moderation_guidelines": self._get_moderation_guidelines(),
            "conversation_type": conversation.conversation_type,
            "moderation_level": ecosystem_override.get("moderation_level", "standard")
        }
        
        # Resolve dynamic prompt
        resolved_instructions = self.prompt_resolver.resolve_prompt(
            "mixed_group_moderator_prompt",
            moderation_context
        )
        
        # Create agent instance
        agent_config = {
            "agent_id": admin.id,
            "ecosystem_id": 1,
            "provider": admin.provider,
            "model": admin.model,
            "instructions": resolved_instructions,
            "tools": admin.tools,
            "temperature": 0.5
        }
        
        return UnifiedAgent(agent_config)
    
    def _get_participant_summary(self, conversation: Conversation) -> str:
        """Get formatted participant list for prompt."""
        
        participants = []
        for p in conversation.participants:
            if p["type"] == "user":
                user = self.db.query(User).get(p["id"])
                participants.append(f"- {user.email} (User)")
            elif p["type"] == "agent":
                agent = self.db.query(Agent).get(p["id"])
                participants.append(f"- {agent.name} (Agent: {agent.persona})")
        
        return "\n".join(participants)
    
    def _get_moderation_guidelines(self) -> str:
        """Get moderation guidelines from ecosystem settings."""
        
        guidelines = self.config_manager.get_setting(
            self.ecosystem_id,
            "moderation_guidelines"
        )
        
        if not guidelines:
            # Default guidelines
            guidelines = {
                "respect": "All participants must be respectful",
                "on_topic": "Keep conversation focused on objectives",
                "no_spam": "Avoid repetitive or low-quality contributions",
                "collaboration": "Encourage constructive collaboration"
            }
        
        return "\n".join([f"- {k}: {v}" for k, v in guidelines.items()])
```

## Benefits of System Agent Pattern

### 1. **Centralized Configuration**
- All orchestration behavior defined in one place (ecosystem 1)
- Changes to orchestrator agent affect all conversations consistently
- Easy to update orchestration logic without code changes

### 2. **Ecosystem Customization**
- Each ecosystem can override system agent behavior
- Different models, temperatures, or prompts per ecosystem
- Maintain base behavior while allowing specialization

### 3. **No Code Duplication**
- Reuse existing UnifiedAgent infrastructure
- No special "orchestrator" code - just configured agents
- Consistent invocation patterns across all agent types

### 4. **Observable & Auditable**
- System agent decisions logged like any agent interaction
- Full conversation history includes orchestrator reasoning
- Analytics track orchestration effectiveness

### 5. **Tool Access**
- System agents can use tools when orchestrating
- Orchestrator can search for context before routing
- Judge can access reference material for evaluations

## See Also

- [Configuration Guide](./CONFIGURATION.md)
- [Technical Architecture](./TECHNICAL_ARCHITECTURE.md)
- [System Agents Documentation](../../architecture/agents/system-agents.md)
- [Dynamic Prompt System](../prompts/DYNAMIC_PROMPTS.md)



