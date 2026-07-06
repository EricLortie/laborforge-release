# Mention-Based Conversation Flow

**Version**: 0.32.0  
**Date**: 2025-11-10  
**Status**: Implemented

## Overview

Detailed explanation of how @mentions affect conversation flow and agent routing across multiple turns.

## Turn-by-Turn Behavior

### Key Principle: **Per-Turn Routing**

Agent routing via @mentions is **per-turn**, not persistent. Each message is evaluated independently:
- **With @mention**: Route to mentioned agent
- **Without @mention**: Route to primary conversation agent

This allows dynamic, fluid collaboration without changing the conversation owner.

---

## Example Conversation Flow

```
Conversation: #7 "Chat with Admin Agent"
Primary Agent: Admin Agent (ID: 1)
```

### Turn 1: User Mentions Judge
```
User: "@judge does that make sense?"

System Processing:
├─ Parse message: "@judge" detected
├─ Resolve: @judge → Agent ID 6
├─ Route: Override primary agent (1) → Judge (6)
├─ Build Graph: Judge's configuration
│   ├─ LLM: Judge's model (e.g., gpt-4)
│   ├─ Tools: Judge's tool set
│   └─ Prompt: Judge's system prompt
└─ Execute: Judge agent processes message

Response: Judge (ID: 6)
"From a quality assessment perspective, this approach..."

State After:
- conversation.agent_id: Still 1 (Admin Agent) - UNCHANGED
- Last responder: Judge (logged in message.sender_id)
- Graph cache: Invalidated for judge mention
```

### Turn 2: User Continues Without Mention
```
User: "Thanks! What about the error handling?"

System Processing:
├─ Parse message: No @mention detected
├─ Route: Default to primary agent (1)
├─ Build Graph: Admin Agent's configuration (cached)
│   ├─ LLM: Admin's model
│   ├─ Tools: Admin's tool set (all: '*')
│   └─ Prompt: Admin's system prompt
└─ Execute: Admin agent processes message

Response: Admin Agent (ID: 1)
"The error handling system has two layers..."

State After:
- conversation.agent_id: Still 1 (Admin Agent)
- Last responder: Admin Agent
- Graph cache: Admin Agent graph cached
```

### Turn 3: User Mentions Orchestrator
```
User: "@orchestrator can you analyze this workflow?"

System Processing:
├─ Parse message: "@orchestrator" detected
├─ Resolve: @orchestrator → Agent ID 4
├─ Route: Override primary agent (1) → Orchestrator (4)
├─ Build Graph: Orchestrator's configuration
│   ├─ LLM: Orchestrator's model
│   ├─ Tools: Orchestrator's tool set (workflow_planning, etc.)
│   └─ Prompt: Orchestrator's system prompt
└─ Execute: Orchestrator agent processes message

Response: Orchestrator (ID: 4)
"Looking at this workflow, I see several optimization opportunities..."

State After:
- conversation.agent_id: Still 1 (Admin Agent) - UNCHANGED
- Last responder: Orchestrator
- Graph cache: Invalidated for orchestrator mention
```

### Turn 4: User Mentions Multiple Agents (Future)
```
User: "@judge @ethicist what do you both think?"

Current Behavior:
├─ Parse message: ["@judge", "@ethicist"] detected
├─ Route: First mention only → Judge (6)
└─ Execute: Judge responds (Ethicist not invoked)

Future Behavior (Planned):
├─ Parse message: ["@judge", "@ethicist"] detected
├─ Upgrade: Convert to mixed-group conversation
├─ Route: Trigger multi-agent workflow
│   ├─ MentionBasedOrchestratorNode
│   └─ Route to both Judge and Ethicist
└─ Execute: Both agents respond (coordinated or parallel)
```

---

## Technical Implementation

### Code Path

```
User Message → API Endpoint
  ↓
graph_executor.execute_turn()
  ↓
MentionParser.parse_mentions(message)
  ↓
if mentions:
  ├─ Load mentioned agent from DB
  ├─ Invalidate graph cache
  ├─ Build graph with mentioned agent
  └─ Execute with mentioned agent's config
else:
  ├─ Use primary conversation.agent
  ├─ Use cached graph
  └─ Execute with primary agent's config
```

### Key Functions

**1. Parse Mentions** (`modules/services/mention_parser.py`):
```python
mentions = MentionParser.parse_mentions(
    content=user_message,
    current_ecosystem_id=ecosystem_id,
    db=db
)
# Returns: [{"agent_id": 6, "slug": "judge", "name": "Judge", ...}]
```

**2. Route to Agent** (`modules/conversations/graph_executor.py`):
```python
if mentions and len(mentions) > 0:
    mentioned_agent_id = mentions[0]["agent_id"]
    agent = db.query(Agent).filter_by(
        id=mentioned_agent_id,
        ecosystem_id=ecosystem_id
    ).first()
    logger.info(f"✅ ROUTING: Using mentioned agent '{agent.name}'")
else:
    agent = conversation.agent  # Primary agent
```

**3. Build Graph for Agent** (`modules/conversations/graph_factory.py`):
```python
if mentions:
    self.invalidate_graph_cache(conversation.id)
    graph = self.graph_factory.build_graph_for_agent(conversation, agent)
else:
    graph = self._get_or_build_graph(conversation)  # Cached
```

---

## Memory and Context

### What Agents See

**History Context**:
- All agents see the full conversation history
- Includes messages from user, primary agent, AND previously mentioned agents
- Filtered by agent's `memory_scope` setting

**Example**:
```
Turn 1: User → "How's my project going?"
Turn 2: Admin Agent → "Your React project is progressing well..."
Turn 3: User → "@judge is the code quality good?"
Turn 4: Judge → [Sees full history including Admin's response]
        "Based on the conversation, the React project mentioned..."
```

**Memory Scope Options**:
- `session`: Only current conversation
- `user`: All conversations with this user
- `team`: Conversations with shared participants
- `all`: All conversations in ecosystem

---

## Conversation Metadata

### What Changes

When an agent is mentioned:

**Changed**:
- ❌ Active executing agent (this turn only)
- ❌ Graph configuration (rebuilt with mentioned agent)
- ❌ Message.sender_id (set to mentioned agent ID)

**Unchanged**:
- ✅ `conversation.agent_id` (primary agent remains)
- ✅ `conversation.conversation_type` (unless upgraded to multi-agent)
- ✅ Conversation history
- ✅ LangGraph thread_id

### Tracking

Mentioned agents are tracked in two places:

1. **Message metadata**:
```json
{
  "mentioned_agents": [
    {"agent_id": 6, "agent_slug": "judge"}
  ]
}
```

2. **Conversation participants** (if upgraded to multi-agent):
```json
{
  "participants": [
    {"id": 1, "type": "agent", "role": "primary", "name": "Admin Agent"},
    {"id": 6, "type": "agent", "role": "tagged", "name": "Judge"}
  ]
}
```

---

## Performance Considerations

### Graph Cache Invalidation

**Impact**: 100-200ms on first mention
- Graph must be rebuilt with mentioned agent's configuration
- Subsequent mentions to same agent: Cached
- Mention different agent: Cache invalidated again

**Optimization Strategies**:
1. **Multi-Agent Cache**: Key by `(conversation_id, agent_id)`
   - Pros: No rebuild for repeated mentions
   - Cons: Higher memory usage

2. **Lazy Build**: Only rebuild if agent config differs
   - Pros: Skip rebuild for similar agents
   - Cons: Complex comparison logic

3. **Persistent Graphs**: Store compiled graphs in Redis
   - Pros: Shared across instances
   - Cons: Serialization complexity

**Current**: Simple invalidation on any mention (optimize later if needed)

---

## Multi-Agent Conversation Upgrade

When multiple agents are mentioned frequently, the system can upgrade the conversation:

### Trigger Conditions (Future)

1. **Multiple mentions in one message**:
   ```
   "@agent1 @agent2 what do you think?"
   ```

2. **Frequent mentions** (threshold):
   ```
   3+ different agents mentioned in last 5 turns
   ```

3. **Explicit multi-agent request**:
   ```
   "/multi-agent orchestrator judge ethicist"
   ```

### Upgrade Process

```
user-agent → mixed-group
├─ conversation.conversation_type: "mixed-group"
├─ conversation.orchestration_mode: "network"
├─ Add all mentioned agents to participants list
└─ Use MentionBasedOrchestratorNode for future turns
```

---

## UI/UX Flow

### Frontend Behavior

**After Selecting @mention**:
1. Mention inserted: `@judge`
2. Space added after: `@judge |` (cursor here)
3. Input focused
4. Font weight increases (visual indicator)

**Autocomplete Popup**:
- Triggered by: Typing `@`
- Filtered by: Characters after `@`
- Selection: Arrow keys + Enter, or Click
- Styling: Theme-aware colors (dark/light mode)

### Visual Indicators

**Input Field**:
- Font weight: 400 → 500 when @mentions present
- Makes @mentions more visually distinct

**Message Display**:
- Sender changes based on who responded
- User sees different agent names/avatars
- Clear indication of which agent replied

---

## Error Handling

### Mention Not Found

```python
if not agent:
    logger.error(f"Mentioned agent {mentioned_agent_id} not found")
    agent = conversation.agent  # Fallback to primary
```

**User sees**: Primary agent responds (seamless fallback)

### Agent Not Accessible

**Scenario**: User mentions agent from different ecosystem
**Current**: Mention not resolved (name not in ADP cache)
**Future**: Cross-ecosystem mentions with permission checks

### Graph Build Failure

```python
except Exception as e:
    logger.error(f"Failed to build graph for mentioned agent: {e}")
    # Fall back to cached primary agent graph
    graph = self._get_or_build_graph(conversation)
```

---

## Logging

Key log messages for debugging:

```
🏷️ MENTION DETECTED: Routing message to @judge (ID: 6) instead of primary agent 1
✅ ROUTING: Using mentioned agent 'Judge' for this turn
🔄 REBUILDING GRAPH: Using mentioned agent's configuration
🔀 MENTION ROUTING: Building graph with agent 6 (Judge) instead of 1
```

**Log Levels**:
- INFO: Mention detection and routing
- DEBUG: Graph cache operations
- ERROR: Mention resolution failures

---

## Testing Scenarios

### Manual Test Cases

1. **Single Mention**:
   - Send: `@judge test`
   - Expect: Judge responds

2. **No Mention After**:
   - Send: `thanks`
   - Expect: Primary agent (Admin) responds

3. **Different Mention**:
   - Send: `@orchestrator analyze`
   - Expect: Orchestrator responds

4. **Multiple Mentions**:
   - Send: `@judge @ethicist thoughts?`
   - Expect: First mentioned agent (Judge) responds

5. **Invalid Mention**:
   - Send: `@nonexistent help`
   - Expect: Primary agent responds (graceful fallback)

### Automated Tests (Future)

```python
def test_mention_routing():
    # Create conversation with Admin
    conv = create_conversation(agent_id=admin.id)
    
    # Mention Judge
    response = send_message(conv.id, "@judge test")
    assert response.sender_id == judge.id
    
    # No mention - back to Admin
    response = send_message(conv.id, "thanks")
    assert response.sender_id == admin.id
    
    # Verify primary agent unchanged
    conv = get_conversation(conv.id)
    assert conv.agent_id == admin.id
```

---

## Related Documentation

- [Mention-Based Routing](./MENTION_BASED_ROUTING.md)
- [Agent Discovery Protocol](./ADP_IMPLEMENTATION_ROADMAP.md)
- [LangGraph Execution](./LANGGRAPH_IMPLEMENTATION.md)
- [Multi-Agent Conversations](../architecture/modules/api/conversations.md)

---

**Last Updated**: 2025-11-10  
**Status**: Core routing implemented, multi-mention pending

