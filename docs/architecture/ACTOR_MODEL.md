# LaborForge Actor Model

> **Last Updated**: 2026-01-01  
> **Status**: Implemented  
> **Key Files**: `modules/conversations/actor_envelope.py`, `modules/api/internal_workflow.py`, `modules/conversations/graph_executor.py`

---

## Overview

LaborForge supports multiple types of actors (humans, agents, system) in conversations. This document explains how the system distinguishes between actors and ensures proper handling across the stack.

---

## Core Concepts

### The Two-Axis Model

Actor identity in LaborForge is defined along **two separate axes**:

| Axis | Field | Purpose | Values |
|------|-------|---------|--------|
| **LLM Protocol Role** | `message.role` | Direction in the LLM prompt | `user`, `assistant`, `system` |
| **Actor Attribution** | `message.sender_type` | Who actually sent the message | `user`, `agent`, `system` |

**These are independent concerns and should not be conflated.**

### Why Two Axes?

Consider agent-to-agent communication:

1. **Agent A** sends a message to **Agent B**
2. From the LLM's perspective, this is an "input to respond to" → `role="user"`
3. From the platform's perspective, the sender is an agent → `sender_type="agent"`

If we only used `role`, we'd lose actor attribution.  
If we only used `sender_type`, we'd break LLM prompt construction.

---

## Database Schema

### Message Table

```sql
CREATE TABLE messages (
    id SERIAL PRIMARY KEY,
    conversation_id INTEGER NOT NULL,
    
    -- LLM Protocol Role (prompt direction)
    role VARCHAR NOT NULL,  -- "user", "assistant", "system"
    
    -- Actor Attribution (who sent it)
    sender VARCHAR,         -- Legacy field, deprecated
    sender_type VARCHAR,    -- "user", "agent", "system"
    sender_id INTEGER,      -- User ID or Agent ID
    
    -- Content
    content TEXT,
    -- ... other fields
);
```

### Key Relationships

| sender_type | sender_id references | Example |
|-------------|---------------------|---------|
| `user` | `users.id` | Human sent a chat message |
| `agent` | `agents.id` | Agent sent a response or initiated conversation |
| `system` | NULL | Scheduler, internal workflow, platform message |

---

## Actor Envelope System

The `ActorEnvelope` class provides a unified way to represent and annotate actor identity:

```python
from modules.conversations.actor_envelope import (
    ActorEnvelope,
    ActorType,
    ConversationType,
    build_actor_envelope,
    annotate_message_with_actor,
    is_autonomous_conversation,
)

# Build an envelope
envelope = build_actor_envelope(
    sender_type="agent",
    sender_id=5,
    sender_name="Orchestrator"
)
# envelope.prefix = "[From: Agent 'Orchestrator' (ID: 5)]"
# envelope.is_agent = True
# envelope.is_human = False

# Annotate a message for LLM consumption
annotated = annotate_message_with_actor(
    content="Please analyze the workflow",
    sender_type="agent",
    sender_id=5,
    sender_name="Orchestrator"
)
# Result:
# [From: Agent 'Orchestrator' (ID: 5)]
# Please analyze the workflow
```

---

## Flow: Agent-to-Agent Message

### 1. Agent A initiates conversation with Agent B

```
POST /internal/workflow/start-agent-conversation
{
    "requesting_agent_id": 5,    // Agent A
    "target_agent_id": 10,       // Agent B
    "initial_message": "Please analyze the current workflow"
}
```

### 2. Message is created in database

```python
Message(
    conversation_id=123,
    sender="agent",           # Legacy
    sender_type="agent",      # Actor: Agent A
    sender_id=5,              # Agent A's ID
    content="Please analyze the current workflow",
    role="user",              # LLM role: input to respond to
    conversation_type="agent-agent",
)
```

### 3. Auto-trigger recipient response

The `_trigger_agent_reply` function:

1. Looks up Agent A's name
2. Annotates the message with actor envelope:
   ```
   [From: Agent 'Orchestrator' (ID: 5)]
   Please analyze the current workflow
   ```
3. Calls `execute_turn` for Agent B to respond

### 4. Agent B sees annotated message

Agent B's LLM receives a HumanMessage with the actor envelope prefix.  
This ensures Agent B knows the message came from Agent A, not a human.

---

## Flow: History Loading

When loading conversation history from the database:

### Before (broken):
```python
if msg.sender_type == "user":
    lc_messages.append(HumanMessage(content=msg.content))
elif msg.sender_type == "agent":
    lc_messages.append(AIMessage(content=msg.content))
```

**Problem**: This uses actor type to determine LLM message type.  
In agent-to-agent, a message with `sender_type="agent"` but `role="user"` would become `AIMessage`, breaking prompt construction.

### After (correct):
```python
# Use LLM role (not sender_type) to determine message type
role = msg.role or ("user" if msg.sender_type == "user" else "assistant")

if role == "user":
    # Annotate with actor envelope if from agent in autonomous conversation
    if msg.sender_type == "agent" and is_autonomous:
        content = annotate_message_with_actor(content, "agent", msg.sender_id, agent_name)
    lc_messages.append(HumanMessage(content=content))
elif role == "assistant":
    lc_messages.append(AIMessage(content=content))
```

---

## Quota and Rate Limiting

The quota system uses actor information for different rate limit pools:

```python
context = {
    "user_initiated": user_initiated,
    "agent_to_agent": is_autonomous_conversation(conversation_type),
    "triggering_actor_type": triggering_actor_type,  # "user", "agent", "system"
    "is_autonomous": is_autonomous,
}
```

This allows:
- Human-initiated actions: Higher priority, more lenient limits
- Agent-initiated actions: Normal priority, standard limits
- System-initiated actions: Background priority, tighter limits

---

## Conversation Types

| Type | Description | Is Autonomous |
|------|-------------|---------------|
| `user-agent` | Human ↔ Agent (standard chat) | No |
| `agent-agent` | Agent ↔ Agent (autonomous) | Yes |
| `journal` | Agent self-reflection | Yes |
| `supervised-group` | Multi-agent with supervisor | Yes |
| `network-group` | Multi-agent peer network | Yes |
| `mixed-group` | Mixed human and agent group | No |

Use `is_autonomous_conversation(type)` to check.

---

## Best Practices

### DO:
- ✅ Use `role` for LLM message type (HumanMessage vs AIMessage)
- ✅ Use `sender_type` for actor attribution (permissions, quotas, display)
- ✅ Annotate agent-sent HumanMessages with actor envelope in autonomous conversations
- ✅ Pass `triggering_actor_type` in metadata for quota decisions

### DON'T:
- ❌ Conflate `role` and `sender_type`
- ❌ Use `role="user"` to mean "human" (it means "input to model")
- ❌ Make permissions decisions based on `role`
- ❌ Skip actor annotation in agent-to-agent messages

---

## Implementation Checklist

For any new feature involving messages:

- [ ] Store both `role` (LLM direction) and `sender_type` (actor) in database
- [ ] Use `role` for LangChain message type conversion
- [ ] Use `sender_type` for permissions, quotas, and UI display
- [ ] Annotate agent-sent user-role messages with actor envelope
- [ ] Pass actor context in metadata for downstream processing

---

## Related Files

| File | Purpose |
|------|---------|
| `modules/conversations/actor_envelope.py` | Actor envelope utilities and constants |
| `modules/api/internal_workflow.py` | Agent-to-agent conversation endpoints |
| `modules/conversations/graph_executor.py` | History loading and quota checks |
| `modules/conversations/message_converter.py` | LangChain message conversion |
| `modules/models.py` | Database schema (Message model) |

---

## Migration Notes

If migrating existing code:

1. Add `sender_type` and `sender_id` to any message creation
2. Use `role` for LLM message direction
3. Update history loading to use `_convert_db_messages_to_langchain`
4. Ensure quota checks receive `triggering_actor_type` in metadata












