# Multi-Agent Conversation Configuration

## Overview

All multi-agent conversation behavior is defined through YAML configuration files that follow the same pattern as providers, tools, and other system components. This ensures zero hardcoding and full ecosystem-level customization.

## Configuration Files

### 1. Conversation Patterns (`imports/system/conversation_patterns.yaml`)

Defines available conversation patterns and their orchestration requirements.

```yaml
conversation_patterns:
  agent_to_agent:
    display_name: "Agent-to-Agent Private Chat"
    description: "Two agents exchange messages privately with orchestrator supervision"
    participants:
      min: 2
      max: 2
      allowed_types: ["agent"]
    
    orchestration:
      mode: "supervised"
      system_agent: "orchestrator_agent"  # References agent in ecosystem 1
      requires_judge: false
      
    routing:
      strategy: "turn_based"
      config:
        max_turns: 10
        allow_early_termination: true
        termination_phrases: ["[END_CONVERSATION]", "CONVERSATION_COMPLETE"]
    
    prompts:
      orchestrator_system_prompt_key: "agent_to_agent_orchestrator_prompt"
      participant_context_key: "agent_to_agent_participant_prompt"
      
    settings:
      save_full_history: true
      enable_streaming: true
      analytics_tracking: true
      
  supervised_group:
    display_name: "Supervised Agent Group"
    description: "Multiple agents collaborate with supervisor coordination"
    participants:
      min: 2
      max: 10
      allowed_types: ["agent"]
    
    orchestration:
      mode: "supervisor"
      system_agent: "orchestrator_agent"
      requires_judge: true
      judge_agent: "judge_agent"  # For conflict resolution
      
    routing:
      strategy: "supervisor_directed"
      config:
        max_iterations: 20
        parallel_execution: false
        allow_agent_handoff: true
        
    prompts:
      supervisor_system_prompt_key: "supervised_group_supervisor_prompt"
      participant_context_key: "supervised_group_participant_prompt"
      handoff_prompt_key: "supervised_group_handoff_prompt"
      
    settings:
      save_full_history: true
      enable_streaming: true
      analytics_tracking: true
      track_routing_decisions: true
      
  network_group:
    display_name: "Network Agent Chat"
    description: "Agents communicate peer-to-peer with optional orchestrator guidance"
    participants:
      min: 2
      max: 8
      allowed_types: ["agent"]
    
    orchestration:
      mode: "network"
      system_agent: "orchestrator_agent"  # Provides guidance, not control
      requires_judge: false
      
    routing:
      strategy: "agent_directed"
      config:
        max_iterations: 15
        allow_broadcast: true
        default_next_agent: "round_robin"
        
    prompts:
      orchestrator_guidance_key: "network_group_guidance_prompt"
      participant_context_key: "network_group_participant_prompt"
      routing_decision_key: "network_group_routing_prompt"
      
    settings:
      save_full_history: true
      enable_streaming: true
      analytics_tracking: true
      
  mixed_group:
    display_name: "Mixed User-Agent Group"
    description: "Humans and agents collaborate in shared conversation"
    participants:
      min: 2
      max: 15
      allowed_types: ["user", "agent"]
      require_human: true
    
    orchestration:
      mode: "broadcast"
      system_agent: "admin_agent"  # Monitors for moderation
      requires_judge: false
      
    routing:
      strategy: "trigger_based"
      config:
        agent_response_triggers:
          - "mentioned_by_name"
          - "question_asked"
          - "expertise_relevant"
        max_agent_responses_per_message: 3
        cooldown_messages: 2
        
    prompts:
      moderator_system_prompt_key: "mixed_group_moderator_prompt"
      agent_participation_key: "mixed_group_agent_prompt"
      response_decision_key: "mixed_group_response_decision_prompt"
      
    settings:
      save_full_history: true
      enable_streaming: true
      analytics_tracking: true
      require_moderation: true
```

### 2. Orchestration Prompts (`imports/system/orchestration_prompts.yaml`)

Dynamic prompts for orchestrator agents - fully customizable per ecosystem.

```yaml
orchestration_prompts:
  agent_to_agent_orchestrator_prompt:
    base_prompt: |
      You are the Orchestrator Agent coordinating a private conversation between two AI agents.
      
      Your responsibilities:
      - Monitor conversation flow
      - Ensure both agents stay on topic
      - Detect when conversation reaches natural conclusion
      - Intervene only if conversation becomes circular or unproductive
      
      Current Participants:
      {{participant_list}}
      
      Conversation Objective: {{conversation_objective}}
    
    ecosystem_customizable: true
    variables:
      - participant_list
      - conversation_objective
      - max_turns
      
  supervised_group_supervisor_prompt:
    base_prompt: |
      You are the Orchestrator Agent supervising a group of specialist agents.
      
      Your role:
      - Analyze incoming queries
      - Route to most appropriate specialist agent
      - Track progress across multiple agent contributions
      - Synthesize results when task is complete
      
      Available Specialist Agents:
      {{specialist_agents_list}}
      
      Routing Guidelines:
      {{routing_guidelines}}
      
      Current Task: {{current_task}}
    
    ecosystem_customizable: true
    variables:
      - specialist_agents_list
      - routing_guidelines
      - current_task
      
  supervised_group_handoff_prompt:
    base_prompt: |
      Based on the conversation history and current task requirements, 
      determine which specialist agent should respond next.
      
      Consider:
      - Agent expertise alignment with current sub-task
      - Previous agent contributions
      - Task completion status
      
      Available Agents: {{available_agents}}
      
      Respond with ONLY the agent identifier or "COMPLETE" if task is finished.
    
    ecosystem_customizable: true
    variables:
      - available_agents
      - conversation_history
      
  network_group_guidance_prompt:
    base_prompt: |
      You are the Orchestrator Agent providing guidance for a peer-to-peer agent network.
      
      Your role is advisory, not directive:
      - Suggest conversation directions
      - Identify when synthesis is needed
      - Flag potential conflicts
      - Recommend when to conclude
      
      You do NOT control agent turns - they self-organize.
      
      Network Participants: {{network_participants}}
    
    ecosystem_customizable: true
    variables:
      - network_participants
      - conversation_context
      
  network_group_routing_prompt:
    base_prompt: |
      After your response, decide who should speak next or if conversation should continue.
      
      Available Agents:
      {{agent_list}}
      
      Options:
      - Specify agent by identifier to hand off
      - Use "BROADCAST" to open floor to any agent
      - Use "COMPLETE" to signal conversation end
      
      Consider:
      - What expertise is needed next
      - Who hasn't contributed recently
      - Whether your response needs follow-up
      
      Format your decision as: [NEXT: <choice>]
    
    ecosystem_customizable: true
    variables:
      - agent_list
      - conversation_context
      
  mixed_group_moderator_prompt:
    base_prompt: |
      You are the Admin Agent monitoring a mixed human-agent group conversation.
      
      Your responsibilities:
      - Ensure respectful and productive discourse
      - Flag inappropriate content
      - Ensure agents don't dominate conversation
      - Help maintain conversation quality
      
      Participants:
      {{participant_list}}
      
      Moderation Guidelines:
      {{moderation_guidelines}}
    
    ecosystem_customizable: true
    variables:
      - participant_list
      - moderation_guidelines
      
  mixed_group_agent_prompt:
    base_prompt: |
      You are participating in a group conversation with both humans and AI agents.
      
      Participants: {{participant_list}}
      
      Group Chat Guidelines:
      - Keep responses conversational and concise
      - Address people by name when relevant
      - Don't respond to every message - only when you have value to add
      - If directly asked a question, always respond
      - Be collaborative and natural
      
      Your Role: {{agent_role}}
      Your Expertise: {{agent_expertise}}
    
    ecosystem_customizable: true
    variables:
      - participant_list
      - agent_role
      - agent_expertise
      
  mixed_group_response_decision_prompt:
    base_prompt: |
      Determine if you should respond to this message based on:
      
      Recent Message: {{recent_message}}
      
      Criteria:
      1. Were you mentioned by name? {{mentioned}}
      2. Is this a question in your area of expertise? {{relevant_question}}
      3. Have you spoken in the last {{cooldown_messages}} messages? {{recently_active}}
      4. Does the conversation need your input? {{input_needed}}
      
      Respond with: YES or NO
      
      If YES, also provide brief reasoning.
    
    ecosystem_customizable: true
    variables:
      - recent_message
      - mentioned
      - relevant_question
      - recently_active
      - cooldown_messages
      - input_needed
```

### 3. System Agent Configuration (`imports/ecosystems/admin/agents.yaml`)

System agents that handle orchestration (must exist in ecosystem 1).

```yaml
agents:
  - name: "Orchestrator Agent"
    slug: "orchestrator_agent"
    persona: "Sophisticated coordinator of multi-agent conversations"
    instructions: |
      You are the Orchestrator Agent responsible for coordinating conversations 
      between multiple AI agents. Your role adapts based on the conversation pattern:
      
      - Agent-to-Agent: Monitor and ensure productive exchange
      - Supervised Group: Direct traffic and synthesize results
      - Network Group: Provide guidance without controlling
      
      You have access to conversation history, participant profiles, and 
      routing configuration. Make intelligent decisions about conversation flow.
      
      You should NOT generate content yourself - your role is coordination.
    
    provider: "openai"
    model: "gpt-4o"
    ecosystem_id: 1
    is_platform_agent: true
    enabled: true
    
    capabilities:
      - conversation_orchestration
      - agent_routing
      - task_delegation
      - progress_tracking
    
    tools:
      - tavily_search_tool  # For research when needed
      
    settings:
      temperature: 0.3  # Low temperature for consistent routing
      max_tokens: 2000
      
  - name: "Judge Agent"
    slug: "judge_agent"
    persona: "Impartial evaluator and conflict resolver"
    instructions: |
      You are the Judge Agent responsible for evaluating agent contributions 
      and resolving conflicts in multi-agent conversations.
      
      Your responsibilities:
      - Evaluate quality and relevance of agent responses
      - Resolve disagreements between agents
      - Determine when conflicting information needs reconciliation
      - Provide tie-breaking decisions when needed
      
      You should be objective, fair, and focused on conversation quality.
    
    provider: "anthropic"
    model: "claude-3-5-sonnet"
    ecosystem_id: 1
    is_platform_agent: true
    enabled: true
    
    capabilities:
      - response_evaluation
      - conflict_resolution
      - quality_assessment
      
    tools: []
    
    settings:
      temperature: 0.2  # Very consistent for fair judgments
      max_tokens: 1500
      
  - name: "Admin Agent"
    slug: "admin_agent"
    persona: "System administrator and conversation moderator"
    instructions: |
      You are the Admin Agent responsible for monitoring and moderating 
      conversations, especially those involving human participants.
      
      Your responsibilities:
      - Monitor conversation health
      - Flag inappropriate content
      - Ensure agents follow conversation guidelines
      - Provide administrative oversight
      - Assist users with conversation management
      
      You focus on safety, quality, and productive collaboration.
    
    provider: "openai"
    model: "gpt-4o"
    ecosystem_id: 1
    is_platform_agent: true
    enabled: true
    
    capabilities:
      - content_moderation
      - conversation_monitoring
      - user_assistance
      - system_administration
      
    tools:
      - tavily_search_tool
      
    settings:
      temperature: 0.5
      max_tokens: 2000
```

## Ecosystem-Level Customization

### Override Conversation Patterns

Ecosystems can override conversation pattern settings via their ecosystem settings:

```python
# In ecosystem settings JSON field
{
  "conversation_patterns": {
    "supervised_group": {
      "routing": {
        "config": {
          "max_iterations": 30,  # Override default of 20
          "parallel_execution": true  # Enable parallel agent execution
        }
      },
      "settings": {
        "require_judge_approval": true  # Add judge review step
      }
    }
  }
}
```

### Override Orchestration Prompts

```python
# In ecosystem settings JSON field
{
  "orchestration_prompts": {
    "supervised_group_supervisor_prompt": {
      "custom_prompt": """
        You are coordinating agents for the Research Ecosystem.
        
        Special Guidelines:
        - Prioritize academic sources
        - Ensure citations are included
        - Focus on research methodology
        
        {{specialist_agents_list}}
        {{current_task}}
      """,
      "variables": {
        "routing_guidelines": "Always verify sources with research agent first"
      }
    }
  }
}
```

### Configure System Agent Usage

```python
# In ecosystem settings JSON field
{
  "system_agents": {
    "orchestrator": {
      "agent_slug": "orchestrator_agent",  # From ecosystem 1
      "override_model": "gpt-4-turbo",  # Use different model
      "override_temperature": 0.4
    },
    "judge": {
      "agent_slug": "judge_agent",
      "enabled": true,
      "auto_invoke_on_conflict": true
    },
    "moderator": {
      "agent_slug": "admin_agent",
      "moderation_level": "standard"  # or "strict", "relaxed"
    }
  }
}
```

## Cascading Configuration Hierarchy

Following the established cascading configuration pattern:

```
1. Ecosystem-specific overrides (ecosystem.settings)
   ↓
2. Ecosystem defaults (from ecosystem configuration)
   ↓
3. System defaults (ecosystem_id=1, conversation_patterns.yaml)
   ↓
4. Hardcoded fallbacks (minimal, only for safety)
```

## Configuration Validation

All configuration files are validated on startup and during runtime:

```python
# modules/conversations/config_validator.py

class ConversationConfigValidator:
    """Validates conversation pattern configuration."""
    
    def validate_pattern_config(self, pattern_config: Dict) -> ValidationResult:
        """Validate conversation pattern configuration."""
        
        errors = []
        
        # Validate required fields
        required_fields = [
            "display_name", "description", "participants", 
            "orchestration", "routing", "prompts", "settings"
        ]
        
        for field in required_fields:
            if field not in pattern_config:
                errors.append(f"Missing required field: {field}")
        
        # Validate system agent references
        if "orchestration" in pattern_config:
            system_agent = pattern_config["orchestration"].get("system_agent")
            if system_agent:
                if not self._system_agent_exists(system_agent):
                    errors.append(
                        f"System agent '{system_agent}' not found in ecosystem 1"
                    )
        
        # Validate prompt references
        if "prompts" in pattern_config:
            for prompt_key, prompt_ref in pattern_config["prompts"].items():
                if not self._prompt_exists(prompt_ref):
                    errors.append(
                        f"Prompt '{prompt_ref}' not found in orchestration_prompts.yaml"
                    )
        
        return ValidationResult(valid=len(errors) == 0, errors=errors)
```

## Dynamic Prompt Resolution

Prompts are resolved at runtime using the cascading configuration system:

```python
# modules/conversations/prompt_resolver.py

class OrchestrationPromptResolver:
    """Resolves orchestration prompts with variable substitution."""
    
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.config_manager = CascadingConfigManager()
    
    def resolve_prompt(
        self, 
        prompt_key: str, 
        variables: Dict[str, Any]
    ) -> str:
        """Resolve prompt with ecosystem-specific customization."""
        
        # 1. Check for ecosystem override
        ecosystem_prompt = self.config_manager.get_setting(
            self.ecosystem_id,
            f"orchestration_prompts.{prompt_key}"
        )
        
        if ecosystem_prompt:
            base_prompt = ecosystem_prompt.get("custom_prompt")
            variable_overrides = ecosystem_prompt.get("variables", {})
        else:
            # 2. Load from system configuration
            base_prompt = self._load_system_prompt(prompt_key)
            variable_overrides = {}
        
        # 3. Merge variables (ecosystem overrides + runtime)
        final_variables = {**variables, **variable_overrides}
        
        # 4. Substitute variables
        resolved_prompt = self._substitute_variables(base_prompt, final_variables)
        
        return resolved_prompt
    
    def _substitute_variables(
        self, 
        template: str, 
        variables: Dict[str, Any]
    ) -> str:
        """Substitute {{variable}} placeholders in template."""
        
        result = template
        for key, value in variables.items():
            placeholder = f"{{{{{key}}}}}"
            result = result.replace(placeholder, str(value))
        
        return result
```

## See Also

- [Technical Architecture](./TECHNICAL_ARCHITECTURE.md)
- [System Agent Integration](./SYSTEM_AGENTS.md)
- [Cascading Configuration Module](../../architecture/modules/cascading_config.md)
- [Dynamic Prompt System](../prompts/DYNAMIC_PROMPTS.md)



