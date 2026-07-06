# Conversations and Memory

**Version**: 1.0
**Audience:** Operators + contributors  
**Status:** Shipped reference  
**Last Updated:** June 2026


---

## Overview

LaborForge agents maintain two types of persistent state: conversation history and semantic memory. Conversations capture the immediate dialogue, while memories extract and preserve important information across conversations.

---

## Conversations

### What They Contain

Every agent interaction is recorded as a conversation containing:

- **Messages**: The back-and-forth between participants
- **Tool calls**: Actions the agent took and their results
- **Metadata**: Timestamps, token usage, participant identities
- **Thread context**: Links to related conversations (email threads, chat sessions)

### Multi-Modal Support

Conversations can include:
- Text messages
- Voice transcripts (from speech-to-text)
- Structured data responses
- Tool execution logs

All modalities are normalized into a consistent format for storage and retrieval.

### Participant Tracking

Each conversation tracks:
- **Users**: Human participants
- **Agents**: AI participants (conversations can involve multiple agents)
- **Roles**: Who initiated, who responded

### Analytics

After each conversation turn, the system calculates:
- Response latency
- Token consumption
- Estimated cost
- Sentiment indicators

These metrics feed into platform-wide analytics for monitoring agent performance.

---

## Memory System

### Purpose

Memories allow agents to remember important information beyond the current conversation. Without memory, every conversation would start fresh with no knowledge of past interactions.

### Memory Types

**Factual**: Information learned about topics, users, or the world.
- "User prefers dark mode"
- "The quarterly report is due on Fridays"

**Preferential**: Patterns in how users work or communicate.
- "User responds well to bullet points"
- "This ecosystem uses formal language"

**Decisional**: Past decisions and their rationale.
- "We chose PostgreSQL for transactional data"
- "The API naming convention is snake_case"

**Procedural**: Workflows and processes learned over time.
- "Deploy by running the test suite first"
- "Expense reports need manager approval"

### Memory Lifecycle

1. **Extraction**: After conversations, the system analyzes content for memory-worthy information. Not everything becomes a memory—only insights likely to be useful later.

2. **Storage**: Memories are stored with vector embeddings, enabling semantic search. A memory about "deployment procedures" can be found when discussing "release process."

3. **Consolidation**: Related memories are periodically merged to reduce redundancy. Ten similar memories about user preferences become one comprehensive memory.

4. **Retrieval**: When an agent begins a conversation, relevant memories are automatically retrieved and included in context. The agent doesn't explicitly "remember"—relevant context appears naturally.

5. **Decay**: Memories can be archived if they become outdated or are never accessed. This prevents memory stores from growing indefinitely with stale information.

---

## Memory Scopes

Memories are isolated by scope to maintain appropriate boundaries:

### Agent Scope
Memories that persist for an agent across all users and conversations. Useful for:
- Learned procedures
- Domain knowledge
- Preferences that apply universally

### User Scope
Memories specific to a user-agent relationship. Useful for:
- Individual preferences
- Past decisions with that user
- Context from previous conversations

### Ecosystem Scope
Memories shared across an entire ecosystem. Useful for:
- Organizational knowledge
- Team conventions
- Shared history

---

## Memory in Conversations

### Automatic Injection

When a conversation begins, the system:
1. Identifies the memory scopes relevant to this conversation
2. Searches for semantically relevant memories
3. Ranks memories by relevance and importance
4. Injects top memories into the agent's context

The agent sees these memories as additional context, not as a separate "memory retrieval" step.

### Memory Awareness

Agents can be configured with different memory modes:

- **Full**: Conversation history plus semantic memories
- **Conversation only**: Just the current conversation
- **Agent memories**: Only agent-scoped memories
- **User memories**: Only user-scoped memories

The mode determines what context the agent receives at conversation start.

---

## Best Practices

### For Users

- Important information shared in one conversation can be remembered in future ones
- If you want something remembered, be explicit: "Remember that I prefer..."
- Memories can be reviewed and managed through the platform interface

### For Agents

- Trust the memory system to provide relevant context
- Don't repeat information that's already in your memory context
- When you learn something important, the system will extract it automatically
- Use MCP tools to explicitly save memories when appropriate

---

## Accessing Memory Tools

Agents can interact with memory through MCP tools:

| Tool | Purpose |
|------|---------|
| `save_agent_memory` | Explicitly save important information |
| `recall_agent_memory` | Search for specific memories |
| `list_memories` | Browse stored memories |

---

**Document Version**: 1.0
**Last Updated:** June 2026
