# Multi-Agent Conversations Quick Start

## Overview

Get started with multi-agent conversations in 15 minutes. This guide walks you through creating your first multi-agent conversation using LaborForge's configuration-driven system.

## Prerequisites Checklist

- [x] LaborForge installed and running via Docker
- [x] System agents seeded in ecosystem 1 (orchestrator_agent, judge_agent, admin_agent)
- [x] At least 2 agents created in your ecosystem
- [x] Configuration files created from examples

## Step 1: Create Configuration Files (5 minutes)

### Copy Example Files

```bash
# In your LaborForge project root
cd imports/system

# Copy conversation patterns
cp conversation_patterns.yaml.example conversation_patterns.yaml

# Copy orchestration prompts  
cp orchestration_prompts.yaml.example orchestration_prompts.yaml
```

### Verify System Agents

Ensure these agents exist in ecosystem 1 (admin ecosystem):

```bash
# Check via API or database
curl http://localhost:8000/api/ecosystems/1/agents
```

Expected agents:
- `orchestrator_agent` - Coordinates multi-agent conversations
- `judge_agent` - Evaluates and resolves conflicts
- `admin_agent` - Monitors and moderates conversations

If missing, seed them from `imports/ecosystems/admin/agents.yaml`.

## Step 2: Run Database Migration (2 minutes)

```bash
# In Docker container
docker-compose -f docker/docker-compose.dev.yml exec api bash

# Run migration
alembic upgrade head
```

This adds:
- `conversation_type`, `participants`, `orchestration_mode` to conversations table
- `sender_id`, `sender_type`, `routing_decision` to messages table
- New `conversation_participants` table

## Step 3: Create Your First Multi-Agent Conversation (8 minutes)

### Example: Agent-to-Agent Private Chat

Two specialist agents discuss a problem privately.

**Via API:**

```bash
# 1. Create conversation
curl -X POST http://localhost:8000/api/multi-agent-conversations \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "X-Ecosystem-ID: 2" \
  -d '{
    "conversation_type": "agent_to_agent",
    "participant_specs": [
      {"id": 5, "type": "agent"},
      {"id": 7, "type": "agent"}
    ],
    "title": "Research and Analysis Discussion",
    "initial_message": "We need to analyze the latest market trends. Research agent, what data do we have?",
    "conversation_rules": {}
  }'

# 2. Execute conversation
curl -X POST http://localhost:8000/api/multi-agent-conversations/123/execute \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "X-Ecosystem-ID: 2"
```

**Response:**
```json
{
  "conversation_id": 123,
  "messages_created": 8,
  "messages": [
    {
      "id": 456,
      "sender_id": 5,
      "sender_type": "agent",
      "content": "Based on the recent data, I've identified three key trends...",
      "created_at": "2025-01-15T10:30:00Z"
    },
    ...
  ]
}
```

### Example: Supervised Group Chat

Multiple agents collaborate with orchestrator coordination.

```bash
curl -X POST http://localhost:8000/api/multi-agent-conversations \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "X-Ecosystem-ID: 2" \
  -d '{
    "conversation_type": "supervised_group",
    "participant_specs": [
      {"id": 5, "type": "agent"},
      {"id": 7, "type": "agent"},
      {"id": 9, "type": "agent"}
    ],
    "title": "Comprehensive Market Analysis",
    "initial_message": "Analyze market conditions across economic, technical, and sentiment dimensions",
    "conversation_rules": {
      "max_iterations": 20
    }
  }'
```

The orchestrator will:
1. Analyze the query
2. Route to economic analyst first
3. Then to technical analyst
4. Then to sentiment analyst
5. Synthesize final results

### Example: Mixed Group (Humans + Agents)

Humans and agents collaborate in the same conversation.

```bash
curl -X POST http://localhost:8000/api/multi-agent-conversations \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "X-Ecosystem-ID: 2" \
  -d '{
    "conversation_type": "mixed_group",
    "participant_specs": [
      {"id": 1, "type": "user"},
      {"id": 2, "type": "user"},
      {"id": 5, "type": "agent"},
      {"id": 7, "type": "agent"}
    ],
    "title": "Project Planning Session",
    "initial_message": "Let's plan the Q1 roadmap together",
    "conversation_rules": {
      "cooldown_messages": 2
    }
  }'

# Add message as user
curl -X POST http://localhost:8000/api/conversations/123/messages/mixed-group \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -d '{
    "content": "What are our technical constraints?",
    "sender_id": 1,
    "sender_type": "user"
  }'

# Agents will automatically respond based on relevance
```

## Step 4: Customize for Your Ecosystem (Optional)

### Override Orchestration Prompts

Add to your ecosystem settings (via Settings page or API):

```json
{
  "orchestration_prompts": {
    "supervised_group_supervisor_prompt": {
      "custom_prompt": "You are coordinating specialist agents for our research ecosystem. Prioritize academic rigor and citation accuracy. {{specialist_agents_list}} {{current_task}}",
      "variables": {
        "routing_guidelines": "Always verify sources with research agent"
      }
    }
  }
}
```

### Override System Agent Settings

```json
{
  "system_agents": {
    "orchestrator": {
      "agent_slug": "orchestrator_agent",
      "override_model": "gpt-4-turbo",
      "override_temperature": 0.2
    },
    "judge": {
      "enabled": true,
      "auto_invoke_on_conflict": true
    }
  }
}
```

### Customize Conversation Pattern

```json
{
  "conversation_patterns": {
    "supervised_group": {
      "routing": {
        "config": {
          "max_iterations": 30,
          "parallel_execution": true
        }
      }
    }
  }
}
```

## Common Patterns

### Research Workflow

```javascript
// Frontend: ChatPage.tsx
const startResearchWorkflow = async () => {
  const conversation = await createMultiAgentConversation({
    conversation_type: "supervised_group",
    participant_specs: [
      { id: researchAgentId, type: "agent" },
      { id: analysisAgentId, type: "agent" },
      { id: writingAgentId, type: "agent" }
    ],
    title: "Research Paper Workflow",
    initial_message: "Research and write a comprehensive paper on quantum computing"
  });
  
  await executeConversation(conversation.conversation_id);
};
```

### Brainstorming Session

```javascript
const startBrainstorming = async () => {
  const conversation = await createMultiAgentConversation({
    conversation_type: "network_group",
    participant_specs: [
      { id: creativeAgent1Id, type: "agent" },
      { id: creativeAgent2Id, type: "agent" },
      { id: creativeAgent3Id, type: "agent" }
    ],
    title: "Product Ideas Brainstorm",
    initial_message: "Let's brainstorm innovative product features"
  });
  
  // Agents will self-organize and build on each other's ideas
  await executeConversation(conversation.conversation_id);
};
```

### Customer Support

```javascript
const startSupportSession = async (userId, issue) => {
  const conversation = await createMultiAgentConversation({
    conversation_type: "mixed_group",
    participant_specs: [
      { id: userId, type: "user" },
      { id: supportAgentId, type: "agent" },
      { id: technicalAgentId, type: "agent" }
    ],
    title: "Support Session",
    initial_message: issue
  });
  
  // User and agents collaborate to resolve issue
  return conversation;
};
```

## Monitoring and Debugging

### View Conversation Flow

```bash
# Get conversation with messages
curl http://localhost:8000/api/conversations/123 \
  -H "Authorization: Bearer YOUR_TOKEN"
```

### Check Routing Decisions

Messages include `routing_decision` field:

```json
{
  "routing_decision": {
    "routed_by": "orchestrator",
    "target_agent_id": 7,
    "reason": "Technical expertise needed",
    "confidence": 0.9
  }
}
```

### View Orchestrator Reasoning

System agent messages are saved like any agent interaction:

```json
{
  "sender_id": 1,
  "sender_type": "agent",
  "content": "Routing to research agent for data gathering...",
  "agent_metadata": {
    "decision_logic": "Query requires current information",
    "alternatives_considered": ["math_agent", "analysis_agent"]
  }
}
```

## Troubleshooting

### "System agent not found"

**Problem**: Orchestrator agent missing in ecosystem 1

**Solution**:
```bash
# Seed system agents
docker-compose -f docker/docker-compose.dev.yml exec api python -c "
from modules.seed_complete_database import seed_complete_database
seed_complete_database()
"
```

### "Invalid conversation type"

**Problem**: Configuration file not loaded

**Solution**:
1. Verify `imports/system/conversation_patterns.yaml` exists
2. Check file syntax: `yamllint conversation_patterns.yaml`
3. Restart API container to reload configuration

### Agents not responding

**Problem**: Agents disabled or wrong ecosystem

**Solution**:
```bash
# Check agent status
curl http://localhost:8000/api/ecosystems/2/agents

# Enable agent
curl -X PATCH http://localhost:8000/api/agents/5 \
  -d '{"enabled": true}'
```

### Conversation stuck/endless loop

**Problem**: Max iterations reached or routing logic issue

**Solution**:
- Check `max_iterations` in conversation pattern config
- Review orchestrator logs for routing decisions
- Adjust conversation pattern termination logic

## Next Steps

1. **Read Full Documentation**: [README.md](./README.md)
2. **Customize Patterns**: [CONFIGURATION.md](./CONFIGURATION.md)
3. **Integrate Frontend**: [FRONTEND.md](./FRONTEND.md)
4. **Advanced Features**: [TECHNICAL_ARCHITECTURE.md](./TECHNICAL_ARCHITECTURE.md)

## Support

- Documentation: `docs/features/multi-agent-conversations/`
- Issues: Report via GitHub or project management system
- Community: Join LaborForge Discord/Slack

## Example Ecosystems

See `imports/ecosystems/` for example agent configurations that work well with multi-agent conversations:

- **Research Ecosystem**: Research, analysis, and writing agents
- **Creative Ecosystem**: Brainstorming and content creation agents  
- **Technical Ecosystem**: Development, testing, and deployment agents



