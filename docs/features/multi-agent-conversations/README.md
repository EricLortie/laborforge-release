# Multi-Agent Conversation System

## Overview

The Multi-Agent Conversation System enables seamless communication between any combination of users and agents in various conversation formats. The system is **participant-agnostic** - it treats all participants (human or AI) uniformly, with routing and orchestration handled dynamically based on configuration rather than hardcoded logic.

## Key Principles

### 1. System Agent Orchestration
- **All orchestration uses system agents from ecosystem 1**
- Orchestrator Agent, Judge Agent, and Admin Agent provide coordination
- No ad-hoc agent creation - reuse existing system infrastructure
- Configuration specifies which system agent handles which pattern

### 2. Zero Hardcoding
- All conversation patterns defined in configuration files
- Prompts are dynamic and ecosystem-customizable
- Routing logic configured via workflow definitions
- No hardcoded agent names, models, or decision logic

### 3. Configuration-Driven Architecture
- Conversation patterns defined in `imports/system/conversation_patterns.yaml`
- Orchestration logic defined in `imports/system/workflow_orchestration.yaml`
- Ecosystem-level overrides via cascading configuration
- Runtime behavior fully controllable via settings

### 4. Workflow Integration
- Multi-agent conversations are workflow nodes
- Leverage existing LangGraph state management
- Integrate with tool system and streaming infrastructure
- Compatible with existing agent capabilities

## Conversation Patterns

The system supports four primary conversation patterns:

### 1. **Agent-to-Agent (Private)**
Two agents exchange messages privately, coordinated by system agents.

### 2. **Supervised Group (Agents)**
Multiple agents collaborate with orchestrator coordination.

### 3. **Network/Broadcast (Peer-to-Peer)**
Agents communicate freely, with orchestrator providing guidance.

### 4. **Mixed Group (Users + Agents)**
Humans and agents collaborate seamlessly in shared conversations.

## Documentation Structure

- **[Architecture Decision](./ARCHITECTURE_DECISION.md)** - **READ THIS FIRST** - Why workflows ARE conversations
- **[Quick Start Guide](./QUICK_START.md)** - Get started in 15 minutes
- **[Launcher Integration](./LAUNCHER_INTEGRATION.md)** - Reset/seed to /workflows UI flow
- **[Seeding Integration](./SEEDING_INTEGRATION.md)** - Technical seeding details and agent discovery
- **[Technical Architecture](./TECHNICAL_ARCHITECTURE.md)** - System design and components
- **[Configuration Guide](./CONFIGURATION.md)** - YAML configuration specifications
- **[System Agent Integration](./SYSTEM_AGENTS.md)** - Using orchestrator, judge, admin agents
- **[Implementation Guide](./IMPLEMENTATION.md)** - Development roadmap
- **[Summary](./SUMMARY.md)** - Executive overview and feature summary

## Quick Start

**🎉 NEW**: After database reset, each ecosystem automatically gets an "All Agents Group Chat" with all its agents ready to collaborate!

1. **Copy Configuration Files**: 
   ```bash
   cp imports/system/conversation_patterns.yaml.example imports/system/conversation_patterns.yaml
   cp imports/system/orchestration_prompts.yaml.example imports/system/orchestration_prompts.yaml
   ```

2. **Seed Database** (includes system agents + workflows + group chats):
   ```bash
   # Via launcher
   python installer/launcher.py
   # Select: Reset Database → Yes
   # Automatically seeds:
   #   - System agents (orchestrator, judge, admin)
   #   - 4 multi-agent workflow templates
   #   - "All Agents Group Chat" for each ecosystem
   ```

3. **Use Pre-Seeded Group Chat**: 
   - Navigate to `/conversations` in the UI
   - Find "{Your Ecosystem} - All Agents Group Chat"
   - Start chatting! Orchestrator coordinates all your agents

4. **Or Run Workflows**: Navigate to `/workflows` to see multi-agent patterns

See [Quick Start Guide](./QUICK_START.md) for detailed walkthrough.

## Integration Points

### Existing Systems
- **UnifiedAgent**: Used for all agent invocations
- **LangGraph**: Provides state management and orchestration
- **Cascading Config**: Handles ecosystem-specific overrides
- **Streaming**: Real-time updates for all conversation types
- **Tool Registry**: Agents use existing tool infrastructure

### New Components
- **ConversationOrchestrator**: Manages multi-party conversations
- **ParticipantManager**: Handles user/agent participant lifecycle
- **RoutingEngine**: Dynamic message routing based on configuration
- **StateCoordinator**: Manages conversation state across participants

## References

- [LangGraph Multi-Agent Patterns](https://langchain-ai.github.io/langgraph/concepts/multi_agent/)
- [Cascading Configuration](../../architecture/modules/cascading_config.md)
- [System Agent Architecture](../../architecture/agents/system-agents.md)
- [Workflow System](../workflows/README.md)
