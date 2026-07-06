# Launcher Integration Guide

## Overview

Multi-agent conversations are fully integrated with LaborForge's launcher system. This document explains how the feature works from database reset through to functional workflows.

## Launcher Flow

### 1. Reset Database Operation

When you run the launcher and select "Reset Database":

```bash
python installer/launcher.py
```

```
┌─────────────────────────────────────────┐
│      LaborForge Launcher v2.0           │
├─────────────────────────────────────────┤
│  1. Reset Database                      │
│  2. Install System                      │
│  3. Seed Database                       │
│  4. Run Tests                           │
│  5. System Status                       │
│  ...                                    │
└─────────────────────────────────────────┘

Select option: 1

⚠️  This will WIPE all data. Continue? (y/n): y

🔄 Resetting database...
✅ Database reset complete

🌱 Seeding database...
✅ System configurations loaded
✅ Provider configurations seeded
✅ System agents seeded (3 agents)
   - Orchestrator Agent
   - Judge Agent  
   - Admin Agent
✅ Conversation system seeded
   - 4 conversation patterns loaded
   - 8 orchestration prompts loaded
   - 4 workflows created
✅ Example ecosystems seeded (2 ecosystems)
✅ Tools registry seeded (12 tools)

Database seed complete! 🎉
```

### 2. What Gets Seeded

**System Agents** (ecosystem 1):
```yaml
# From: imports/ecosystems/admin/agents.yaml

agents:
  - name: "Orchestrator Agent"
    slug: "orchestrator_agent"
    persona: "Sophisticated coordinator of multi-agent conversations"
    ecosystem_id: 1
    is_platform_agent: true
    provider: "openai"
    model: "gpt-4o"
    
  - name: "Judge Agent"
    slug: "judge_agent"
    persona: "Impartial evaluator and conflict resolver"
    ecosystem_id: 1
    is_platform_agent: true
    provider: "anthropic"
    model: "claude-3-5-sonnet"
    
  - name: "Admin Agent"
    slug: "admin_agent"
    persona: "System administrator and conversation moderator"
    ecosystem_id: 1
    is_platform_agent: true
    provider: "openai"
    model: "gpt-4o"
```

**Conversation Patterns**:
```yaml
# From: imports/system/conversation_patterns.yaml

conversation_patterns:
  agent_to_agent: {...}
  supervised_group: {...}
  network_group: {...}
  mixed_group: {...}
```

**Orchestration Prompts**:
```yaml
# From: imports/system/orchestration_prompts.yaml

orchestration_prompts:
  agent_to_agent_orchestrator_prompt: {...}
  supervised_group_supervisor_prompt: {...}
  network_group_guidance_prompt: {...}
  mixed_group_moderator_prompt: {...}
  # ... 8 total prompts
```

**Workflows** (created programmatically):
```python
# 4 workflows created in database:

Workflow(
    name="multi_agent_agent_to_agent",
    display_name="Agent-to-Agent Private Chat",
    workflow_type="multi_agent_conversation",
    category="collaboration",
    is_system_workflow=True,
    # ... full configuration
)

# Repeated for all 4 patterns
```

### 3. Verification Commands

After seeding, verify everything is ready:

```bash
# Check system agents exist
curl http://localhost:8000/api/ecosystems/1/agents \
  -H "Authorization: Bearer $TOKEN" \
  | jq '.agents[] | select(.is_platform_agent==true)'

# Check workflows created  
curl http://localhost:8000/api/workflows \
  -H "X-Ecosystem-ID: 1" \
  | jq '.workflows[] | select(.workflow_type=="multi_agent_conversation")'

# Check conversation patterns loaded
curl http://localhost:8000/api/multi-agent-conversations/patterns \
  -H "X-Ecosystem-ID: 2"
```

## Using from /workflows UI

### 1. Navigate to Workflows

```
http://localhost:3000/workflows
```

You'll see:

```
┌────────────────────────────────────────────────┐
│  Workflows                                     │
├────────────────────────────────────────────────┤
│                                                │
│  🔍 Search workflows...                        │
│                                                │
│  Categories: [All] [Collaboration] [Analysis]  │
│                                                │
│  ┌──────────────────────────────────────────┐ │
│  │ 👥 Agent-to-Agent Private Chat           │ │
│  │ Two agents exchange messages privately   │ │
│  │                                          │ │
│  │ Participants: 2 agents                   │ │
│  │ Duration: 1-2 minutes                    │ │
│  │ [Start Workflow] [View Details]          │ │
│  └──────────────────────────────────────────┘ │
│                                                │
│  ┌──────────────────────────────────────────┐ │
│  │ 🎯 Supervised Agent Group                │ │
│  │ Multiple agents with supervisor          │ │
│  │                                          │ │
│  │ Participants: 2-10 agents                │ │
│  │ Duration: 2-5 minutes                    │ │
│  │ [Start Workflow] [View Details]          │ │
│  └──────────────────────────────────────────┘ │
│                                                │
│  ┌──────────────────────────────────────────┐ │
│  │ 🕸️ Network Agent Chat                    │ │
│  │ Peer-to-peer agent collaboration         │ │
│  │                                          │ │
│  │ Participants: 2-8 agents                 │ │
│  │ Duration: 2-5 minutes                    │ │
│  │ [Start Workflow] [View Details]          │ │
│  └──────────────────────────────────────────┘ │
│                                                │
│  ┌──────────────────────────────────────────┐ │
│  │ 🤝 Mixed User-Agent Group                │ │
│  │ Humans and agents collaborate            │ │
│  │                                          │ │
│  │ Participants: 2-15 users/agents          │ │
│  │ Duration: Variable                       │ │
│  │ [Start Workflow] [View Details]          │ │
│  └──────────────────────────────────────────┘ │
│                                                │
└────────────────────────────────────────────────┘
```

### 2. Start a Workflow

Click "Start Workflow" on any pattern:

```
┌────────────────────────────────────────────────┐
│  Start: Supervised Agent Group                 │
├────────────────────────────────────────────────┤
│                                                │
│  Conversation Title:                           │
│  ┌──────────────────────────────────────────┐ │
│  │ Market Analysis Collaboration            │ │
│  └──────────────────────────────────────────┘ │
│                                                │
│  Initial Message:                              │
│  ┌──────────────────────────────────────────┐ │
│  │ Analyze Q1 market trends across          │ │
│  │ economic, technical, and sentiment        │ │
│  │ dimensions                                │ │
│  └──────────────────────────────────────────┘ │
│                                                │
│  Select Participant Agents (2-10):             │
│  ┌──────────────────────────────────────────┐ │
│  │ ✓ Economic Analyst Agent                 │ │
│  │   "Expert in economic data analysis"     │ │
│  │                                          │ │
│  │ ✓ Technical Analyst Agent                │ │
│  │   "Specializes in technical indicators"  │ │
│  │                                          │ │
│  │ ✓ Sentiment Analyst Agent                │ │
│  │   "Analyzes market sentiment"            │ │
│  │                                          │ │
│  │ ☐ Research Agent                         │ │
│  │   "Gathers current information"          │ │
│  └──────────────────────────────────────────┘ │
│                                                │
│  Advanced Settings (optional):                 │
│  ▼ Show                                        │
│                                                │
│  [Cancel] [Start Conversation]                 │
│                                                │
└────────────────────────────────────────────────┘
```

### 3. Workflow Execution

After clicking "Start Conversation":

```
┌────────────────────────────────────────────────┐
│  Conversation: Market Analysis Collaboration   │
├────────────────────────────────────────────────┤
│                                                │
│  🎯 Orchestrator Agent                         │
│  Analyzing query and routing to specialists... │
│  ↓ Routing to Economic Analyst Agent           │
│                                                │
│  💼 Economic Analyst Agent                     │
│  Based on Q1 data, I see three key trends:    │
│  1. GDP growth of 2.3%...                      │
│  2. Inflation stabilizing at...                │
│  [tools used: tavily_search_tool]              │
│                                                │
│  🎯 Orchestrator Agent                         │
│  ↓ Routing to Technical Analyst Agent          │
│                                                │
│  📊 Technical Analyst Agent                    │
│  Technical indicators show:                    │
│  - Moving averages trending upward...          │
│  - RSI indicates...                            │
│                                                │
│  🎯 Orchestrator Agent                         │
│  ↓ Routing to Sentiment Analyst Agent          │
│                                                │
│  😊 Sentiment Analyst Agent                    │
│  Market sentiment analysis reveals:            │
│  - Consumer confidence at 65...                │
│  - Social media sentiment positive...          │
│                                                │
│  🎯 Orchestrator Agent                         │
│  ✅ Task complete. All analysts contributed.   │
│                                                │
│  [View Full Report] [Export] [Start New]       │
│                                                │
└────────────────────────────────────────────────┘
```

## Agent Discovery & Communication

### How Agents Find Each Other

**Scenario**: An agent needs expertise from another agent

```python
# Agent A is responding and needs market data expertise

# 1. Agent signals need for collaboration
response = "I need current market data to answer this question. [COLLABORATE: market_data]"

# 2. Orchestrator detects collaboration request
orchestrator_detects_keyword("[COLLABORATE: market_data]")

# 3. AgentDiscoveryService finds matching agent
discovery = AgentDiscoveryService(db, ecosystem_id)
matching_agents = discovery.discover_agents_by_capability(
    required_capabilities=["market_data", "research", "data_analysis"]
)

# 4. Orchestrator routes to best match
best_agent = matching_agents[0]  # Agent B with market_data capability
route_to_agent(best_agent)

# 5. Agent B responds with expertise
agent_b_response = "Here's the current market data: ..."

# 6. Orchestrator routes back to Agent A
route_to_agent(agent_a, context=agent_b_response)

# 7. Agent A continues with data
agent_a_final = "Based on the data from Agent B, my analysis is..."
```

### Discovery API Endpoints

```python
# Find agents by capability
POST /api/workflows/agents/discover
{
  "capabilities": ["research", "analysis"],
  "exclude_ids": [5]
}

Response:
{
  "agents": [
    {
      "id": 7,
      "name": "Research Agent",
      "capabilities": ["research", "data_gathering"],
      "availability": "available"
    }
  ]
}

# Suggest collaborators for current agent
GET /api/workflows/agents/7/suggest-collaborators?context=market%20analysis

Response:
{
  "suggestions": [
    {
      "id": 9,
      "name": "Market Analyst",
      "reason": "Complementary expertise in market analysis",
      "relevance_score": 0.92
    }
  ]
}
```

## Complete Integration Flow

```
┌────────────────────────────────────────────┐
│  1. Launcher Reset/Seed                    │
│     └─> seed_complete_database()           │
│         └─> seed_conversation_system()     │
└─────────────────┬──────────────────────────┘
                  ↓
┌────────────────────────────────────────────┐
│  2. Database Populated                     │
│     • System agents (3)                    │
│     • Conversation patterns (4)            │
│     • Orchestration prompts (8)            │
│     • Workflows (4)                        │
│     • Regular agents (N)                   │
└─────────────────┬──────────────────────────┘
                  ↓
┌────────────────────────────────────────────┐
│  3. UI Shows Workflows                     │
│     • /workflows page loads                │
│     • Lists all multi-agent patterns       │
│     • Shows available agents               │
└─────────────────┬──────────────────────────┘
                  ↓
┌────────────────────────────────────────────┐
│  4. User Starts Workflow                   │
│     • Selects pattern                      │
│     • Chooses participant agents           │
│     • Sets title + initial message         │
│     • Clicks "Start"                       │
└─────────────────┬──────────────────────────┘
                  ↓
┌────────────────────────────────────────────┐
│  5. Conversation Created                   │
│     • ConversationOrchestrator initialized │
│     • System agents loaded from ecosystem 1│
│     • Dynamic prompts resolved             │
│     • LangGraph compiled                   │
└─────────────────┬──────────────────────────┘
                  ↓
┌────────────────────────────────────────────┐
│  6. Agents Communicate                     │
│     • Orchestrator routes messages         │
│     • Agents discover each other           │
│     • Participant agents respond           │
│     • Judge evaluates if needed            │
│     • Messages saved to database           │
└─────────────────┬──────────────────────────┘
                  ↓
┌────────────────────────────────────────────┐
│  7. Results Displayed                      │
│     • Real-time streaming to UI            │
│     • Full conversation history            │
│     • Routing decisions visible            │
│     • Export/share available               │
└────────────────────────────────────────────┘
```

## Configuration Files Required

After launcher setup, ensure these files exist:

```bash
# Required configuration files
imports/system/conversation_patterns.yaml    ✅ Auto-created from .example
imports/system/orchestration_prompts.yaml    ✅ Auto-created from .example

# System agent definitions (already exist)
imports/ecosystems/admin/agents.yaml         ✅ Contains system agents

# Regular agent definitions (per ecosystem)
imports/ecosystems/research/agents.yaml      ✅ Optional: specialist agents
imports/ecosystems/creative/agents.yaml      ✅ Optional: creative agents
```

## Troubleshooting

### Workflows Don't Appear

**Problem**: `/workflows` page doesn't show multi-agent patterns

**Solution**:
```bash
# Re-run seeding
docker-compose -f docker/docker-compose.dev.yml exec api python -c "
from modules.seed_complete_database import seed_conversation_system
seed_conversation_system()
"

# Or full reset
python installer/launcher.py
# Select: Reset Database
```

### System Agents Not Found

**Problem**: "System agent 'orchestrator_agent' not found in ecosystem 1"

**Solution**:
```bash
# Check if system agents exist
curl http://localhost:8000/api/ecosystems/1/agents

# If missing, re-seed
docker-compose -f docker/docker-compose.dev.yml exec api python -c "
from modules.seed_handlers import seed_agents
seed_agents('imports/ecosystems/admin/agents.yaml', 1)
"
```

### No Agents Available for Selection

**Problem**: Workflow UI shows "No agents available"

**Solution**:
```bash
# Create some agents in your ecosystem
# Either via UI at /agents or seed from YAML:

# imports/ecosystems/my_ecosystem/agents.yaml
agents:
  - name: "Research Agent"
    slug: "research_agent"
    persona: "Expert researcher"
    ecosystem_id: 2
    enabled: true
    provider: "openai"
    model: "gpt-4o"
    capabilities:
      - research
      - data_gathering

# Then seed
python scripts/seed_ecosystem.py my_ecosystem
```

## Next Steps

1. ✅ **Verify Seeding**: Check system agents and workflows exist
2. ✅ **Browse Workflows**: Navigate to `/workflows` and see patterns
3. ✅ **Create Agents**: Add specialist agents to your ecosystem
4. ✅ **Start Conversations**: Select a pattern and start collaborating
5. ✅ **Customize**: Override prompts and configuration per ecosystem

## See Also

- [Quick Start Guide](./QUICK_START.md) - Detailed tutorial
- [Seeding Integration](./SEEDING_INTEGRATION.md) - Technical seeding details
- [Configuration Guide](./CONFIGURATION.md) - Customization options



