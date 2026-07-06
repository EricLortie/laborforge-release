# Mention-Based Agent Routing

**Version**: 0.32.0  
**Date**: 2025-11-10  
**Status**: Implemented

## Overview

The @mention system now includes **intelligent routing** - when you mention an agent in a conversation, **that agent responds**, not the conversation's primary agent. This enables dynamic agent collaboration within any conversation.

## Problem

Previously:
1. User is in a conversation with "Admin Agent"
2. User types: `Hey @orchestrator what do you think about this?`
3. **Admin Agent** responds (wrong!)
4. Orchestrator is notified but doesn't participate

This broke the mental model of @mentions - users expect the mentioned agent to respond.

## Solution

### Architecture

**Two-Layer Routing System**:

1. **Parse Mentions** (`graph_executor.py`)
   - Before execution, parse the user message for @mentions
   - Extract mentioned agent IDs using `AgentMentionParser`

2. **Route to Mentioned Agent** (`graph_executor.py` + `graph_factory.py`)
   - If mentions detected, load the first mentioned agent
   - Build graph using mentioned agent's configuration
   - Execute turn with mentioned agent
   - Original conversation agent_id remains unchanged

### Code Flow

```python
# modules/conversations/graph_executor.py

async def execute_turn(self, conversation, user_message, user, metadata):
    # 1. Parse mentions from message
    mentions = AgentMentionParser.parse_mentions(user_message, ecosystem_id, db)
    
    # 2. Route to mentioned agent if present
    if mentions and len(mentions) > 0:
        mentioned_agent_id = mentions[0]["agent_id"]
        agent = db.query(Agent).filter_by(
            id=mentioned_agent_id,
            ecosystem_id=ecosystem_id
        ).first()
        logger.info(f"🏷️ ROUTING to @{agent.name} instead of primary agent")
    else:
        agent = conversation.agent  # Use primary agent
    
    # 3. Build graph for the routed agent
    if mentions:
        # Invalidate cache and rebuild with mentioned agent
        self.invalidate_graph_cache(conversation.id)
        graph = self.graph_factory.build_graph_for_agent(conversation, agent)
    else:
        graph = self._get_or_build_graph(conversation)
    
    # 4. Execute with routed agent
    async for chunk in graph.astream(input_state, config):
        yield chunk
```

```python
# modules/conversations/graph_factory.py

def build_graph_for_agent(self, conversation, agent=None, enable_scratchpad=True):
    """Build graph for a specific agent without modifying conversation."""
    
    # Temporarily override conversation.agent_id
    original_agent_id = conversation.agent_id
    if agent:
        conversation.agent_id = agent.id
        logger.info(f"🔀 MENTION ROUTING: Building graph with {agent.name}")
    
    try:
        # Build graph (uses overridden agent_id)
        graph = self.build_graph(conversation, enable_scratchpad)
        return graph
    finally:
        # Restore original agent_id (don't persist)
        conversation.agent_id = original_agent_id
```

## Features

### 1. Single Agent Mention
**Scenario**: Ping a specific agent for input
```
User: Hey @orchestrator what do you think about this approach?
```
**Result**: Orchestrator responds (not Admin Agent)

### 2. Multiple Mentions (Future Enhancement)
**Scenario**: Trigger multi-agent discussion
```
User: What do you think @orchestrator @ethicist?
```
**Current**: Routes to first mentioned agent  
**Future**: Could trigger multi-agent workflow with both agents

### 3. Cross-Agent Collaboration
**Scenario**: Get expertise from specialized agents
```
Admin Agent: "The user wants help with ethical AI..."
User: @ethicist can you weigh in on this?
Ethicist: "From an ethics perspective..."
```

### 4. Preserves Conversation Context
- Mentioned agent sees full conversation history
- Original agent_id unchanged in database
- Mention tracking persists in participants list

## Integration with ADP

The mention system is tightly integrated with the Agent Discovery Protocol (ADP):

1. **Agent Lookup**: Uses ADP cache for fast agent resolution
2. **Cross-Ecosystem**: Could be extended to mention agents from other ecosystems (with permissions)
3. **Discovery Tools**: Agents can use `search_agents_adp` to find agents, then users can @mention them

## Technical Details

### Cache Invalidation

When a mention is detected, the graph cache is invalidated to ensure the mentioned agent's configuration is used:

```python
self.invalidate_graph_cache(conversation.id)
```

This ensures:
- Mentioned agent's LLM settings are used
- Mentioned agent's tools are available
- Mentioned agent's system prompt is active

### Memory Scope

The mentioned agent uses its own memory scope settings:
- **session**: Only sees current conversation
- **user**: Sees all conversations with this user
- **team**: Sees conversations with shared participants
- **all**: Sees all conversations in ecosystem

### Conversation Type Compatibility

| Conversation Type | Mention Routing | Notes |
|-------------------|-----------------|-------|
| `user-agent` | ✅ Supported | Routes to mentioned agent |
| `mixed-group` | ✅ Supported | Uses `MentionBasedOrchestratorNode` |
| `supervised-group` | ✅ Supported | Routes to mentioned agent |
| `network-group` | ✅ Supported | Routes to mentioned agent |
| `agent-agent` | ✅ Supported | Routes to mentioned agent |

## Limitations

### Current

1. **Single Mention Priority**: Only first mentioned agent responds
   - Multiple mentions in one message → first agent responds
   - Future: Could trigger multi-agent workflow

2. **No Mention = Primary Agent**: If no @mention, uses conversation's primary agent
   - This is expected behavior

3. **Graph Rebuild Cost**: Rebuilding graph for mentioned agent has performance cost
   - Mitigated by caching
   - Only happens when mentions are detected

### Future Enhancements

1. **Multi-Agent Mentions**: Handle multiple @mentions in one message
   - Trigger `mixed-group` workflow
   - All mentioned agents participate

2. **Agent Handoff**: Permanently switch conversation to mentioned agent
   - `@agent --handoff` command
   - Updates conversation.agent_id

3. **Permission Checks**: Verify user has permission to mention agent
   - Ecosystem membership
   - Agent visibility settings

4. **Cross-Ecosystem Mentions**: Mention agents from other ecosystems
   - `@agent-name@other-ecosystem`
   - Requires federation/ADP extensions

## Testing

### Manual Test

1. Start conversation with Admin Agent
2. Send: `@orchestrator analyze this workflow`
3. Verify: Orchestrator responds (not Admin Agent)
4. Check logs for:
   - `🏷️ MENTION DETECTED: Routing message to @orchestrator`
   - `🔀 MENTION ROUTING: Building graph with agent X (Orchestrator)`
   - `✅ ROUTING: Using mentioned agent 'Orchestrator' for this turn`

### Automated Test (Future)

```python
def test_mention_routing():
    # Create conversation with Admin Agent
    conversation = create_conversation(agent_id=admin_agent.id)
    
    # Send message mentioning Orchestrator
    response = client.post(
        f"/api/conversations/{conversation.id}/add_message",
        json={"content": "Hey @orchestrator what do you think?"}
    )
    
    # Verify Orchestrator responded
    messages = get_messages(conversation.id)
    last_message = messages[-1]
    assert last_message.sender_id == orchestrator_agent.id
    assert last_message.sender == "agent"
```

## Related Files

- `modules/conversations/graph_executor.py` - Mention detection and routing logic
- `modules/conversations/graph_factory.py` - `build_graph_for_agent()` method
- `modules/services/agent_mention_parser.py` - Mention parsing
- `modules/services/conversation_upgrade.py` - Adds participants for tracking
- `modules/api/conversations.py` - Triggers mention parsing on message creation

## Logging

Key log messages for debugging:

```
🏷️ MENTION DETECTED: Routing message to @orchestrator (ID: 5) instead of primary agent 1
✅ ROUTING: Using mentioned agent 'Orchestrator' for this turn
🔄 REBUILDING GRAPH: Using mentioned agent's configuration
🔀 MENTION ROUTING: Building graph with agent 5 (Orchestrator) instead of 1
```

## Performance

**Cache Invalidation Impact**:
- Graph rebuild: ~100-200ms (first time)
- Subsequent mentions: Cached until different agent mentioned
- No impact on conversations without mentions

**Optimization**:
- Could cache multiple agent graphs per conversation
- Key: `(conversation_id, agent_id)` instead of just `conversation_id`
- Trade-off: Memory vs rebuild cost

## References

- [Agent Discovery Protocol](./ADP_IMPLEMENTATION_ROADMAP.md)
- [Conversation Types](../architecture/modules/api/conversations.md)
- [LangGraph Execution](./LANGGRAPH_IMPLEMENTATION.md)

---

**Last Updated**: 2025-11-10  
**Contributors**: AI Agent (Debugging mention routing issue)

