# Message Visibility Standards

**Last Updated**: 2025-01-10  
**Version**: 1.1.0  
**Status**: Production Standard

---

## Overview

LaborForge uses the standard LangChain/LangGraph message role taxonomy to **style and distinguish** messages in conversation UIs. This aligns with industry best practices and ensures compatibility with LangChain tooling.

**Key Principles**: 
1. Use the `role` field (existing database column) for message type classification
2. **Show all messages by default** - transparency is core to LaborForge
3. Style different message types distinctly so users understand the system

---

## Philosophy: Transparency First

**LaborForge is not a consumer chat app** - it's a platform for building, understanding, and debugging AI agents.

### Why Show All Messages?

✅ **Debugging**: See orchestrator routing decisions, tool calls, workflow coordination  
✅ **Learning**: Understand how multi-agent systems work under the hood  
✅ **Trust**: No hidden "magic" - users see exactly what's happening  
✅ **Development**: Developers need full visibility to build and refine agents  

### Contrast with Consumer Apps

| Consumer Apps (ChatGPT, Claude) | LaborForge |
|--------------------------------|------------|
| Hide system prompts | **Show system prompts** |
| Hide tool calls | **Show tool calls** (styled differently) |
| Hide orchestrator logic | **Show orchestrator logic** (styled differently) |
| Focus: Clean UX | Focus: **Transparency & Understanding** |

**Bottom Line**: If something happens in a conversation, show it. Style it clearly, but don't hide it.

---

## Message Role Taxonomy

### Message Roles & Styling

#### `role="user"`
- **Purpose**: Human input to the conversation
- **Sender**: `"user"` (actual user) or `"system"` (system-generated user input)
- **Visibility**: ✅ **Always shown**
- **Styling**: User bubble (blue background, left-aligned)
- **Examples**:
  - User typing a message in chat
  - User uploading a file with a question
  - System-generated "continue" prompts from workflow nodes

#### `role="assistant"`
- **Purpose**: AI agent responses
- **Sender**: `"agent"` (agent ID in `sender_id`)
- **Visibility**: ✅ **Always shown**
- **Styling**: Agent bubble (grey background, right-aligned, agent icon)
- **Examples**:
  - Agent text responses
  - Agent-generated artifacts (tables, charts, code)
  - Agent acknowledgments ("I'm working on that...")

---

#### `role="system"`
- **Purpose**: Internal instructions, meta-prompts, orchestration logic
- **Sender**: `"system"`
- **Visibility**: ✅ **Always shown** (styled distinctly)
- **Styling**: Warning background (amber/yellow), BuildIcon, full-width card
- **Examples**:
  - Task instructions for scheduled agent check-ins
  - Orchestrator routing decisions
  - System health checks
  - Agent self-check-in meta-prompts
  - Workflow coordination messages

#### `role="tool"`
- **Purpose**: Tool execution results, intermediate processing
- **Sender**: `"system"` or `"agent"`
- **Visibility**: ✅ **Always shown** (styled distinctly, may be collapsible)
- **Styling**: Info background (light blue), code-style formatting
- **Examples**:
  - RAG document retrieval results
  - API call responses
  - Database query results
  - File processing outputs

---

## Implementation

### Backend: Creating Messages

**✅ Correct Pattern**:
```python
# User message (visible)
user_message = Message(
    conversation_id=conversation.id,
    sender="user",
    role="user",  # Visible
    content="How do I reset my password?"
)

# Agent response (visible)
agent_message = Message(
    conversation_id=conversation.id,
    sender="agent",
    sender_id=agent.id,
    role="assistant",  # Visible
    content="Here's how to reset your password..."
)

# System instruction (internal, hidden)
system_message = Message(
    conversation_id=conversation.id,
    sender="system",
    role="system",  # Hidden
    content="Check in with the user about their onboarding progress."
)

# Tool result (internal, hidden)
tool_message = Message(
    conversation_id=conversation.id,
    sender="system",
    role="tool",  # Hidden
    content='{"documents": [...], "similarity_scores": [...]}'
)
```

**❌ Incorrect Pattern** (deprecated):
```python
# Don't use custom metadata flags
user_message = Message(
    conversation_id=conversation.id,
    sender="system",
    role="user",  # WRONG: system sender with user role
    content="Internal instruction...",
    message_metadata={
        "internal_instruction": True,  # Don't do this
        "visible_to_user": False       # Don't do this
    }
)
```

---

### Frontend: Message Display

**✅ Correct Pattern** (Transparency First):
```typescript
// Show ALL messages - no filtering
// LaborForge is about transparency and understanding
conversation.messages.map((message, index) => renderMessage(message, index))

// renderMessage handles styling based on role:
const renderMessage = (message: Message) => {
  if (message.role === 'system') {
    return <SystemMessageCard icon={<BuildIcon />} bgcolor="warning.50" />
  }
  if (message.role === 'tool') {
    return <ToolMessageCard icon={<CodeIcon />} bgcolor="info.50" />
  }
  // ... user/assistant styling
}
```

**Optional: Simplified View Toggle** (for presentations/demos):
```typescript
// Optional toggle for hiding system/tool messages in demos
const [showInternalMessages, setShowInternalMessages] = useState(true);

const displayedMessages = showInternalMessages 
  ? conversation.messages  // Show all (default)
  : conversation.messages.filter(msg => 
      msg.role === 'user' || msg.role === 'assistant'
    );  // Simplified view
```

**❌ Incorrect Pattern** (hiding by default):
```typescript
// DON'T hide messages by default - transparency is key
const visibleMessages = conversation.messages.filter(
  msg => msg.role === 'user' || msg.role === 'assistant'  // BAD!
);
```

---

## Database Schema

The `messages` table already has the necessary fields:

```sql
CREATE TABLE messages (
    id SERIAL PRIMARY KEY,
    conversation_id INTEGER NOT NULL,
    sender VARCHAR NOT NULL,          -- "user", "agent", "system"
    sender_id INTEGER,                -- User ID or Agent ID
    sender_type VARCHAR,              -- "user", "agent", "system"
    role VARCHAR NOT NULL,            -- "user", "assistant", "system", "tool"
    content TEXT NOT NULL,
    message_metadata JSONB DEFAULT '{}'::jsonb
);
```

**No migration needed** - the `role` column already exists and is used throughout the codebase.

---

## LangChain/LangGraph Alignment

### LangChain Message Types → Database Roles

| LangChain Class | Database `role` | Visibility | Use Case |
|----------------|-----------------|------------|----------|
| `HumanMessage` | `"user"` | Visible | User input |
| `AIMessage` | `"assistant"` | Visible | Agent output |
| `SystemMessage` | `"system"` | Hidden | Internal instructions |
| `ToolMessage` | `"tool"` | Hidden | Tool execution results |

### Existing Codebase Alignment

**Already implemented** in `modules/api/conversations.py:1714-1716`:
```python
for msg in previous_messages:
    if msg.role not in {"user", "assistant"}:
        continue  # Skip system and tool messages
    history_messages.append({"role": msg.role, "content": msg.content})
```

**Already implemented** in `modules/conversations/graph_executor.py:685-686`:
```python
if message_type not in ["ai", "assistant"]:
    logger.debug(f"Skipping non-AI message type '{message_type}' from streaming output")
    continue
```

This refactor **standardizes** existing partial implementations into a consistent pattern.

---

## Optional: Simplified View Mode

**Default**: Show all messages (transparency first)  
**Optional**: Simplified view toggle for demos/presentations

### Proposed UI Toggle

```typescript
// Conversation viewer with optional simplified view
const ConversationViewer = () => {
  const [simplifiedView, setSimplifiedView] = useState(false);  // Default: show all
  
  const displayedMessages = simplifiedView
    ? conversation.messages.filter(msg => 
        msg.role === 'user' || msg.role === 'assistant'
      )  // Simplified: hide system/tool
    : conversation.messages;  // Default: show everything
  
  return (
    <>
      <Tooltip title="Hide system messages and tool calls for cleaner demo view">
        <Switch 
          label="Simplified View" 
          checked={simplifiedView}
          onChange={setSimplifiedView}
        />
      </Tooltip>
      {displayedMessages.map(renderMessage)}
    </>
  );
};
```

**Use Cases for Simplified View**:
- Demo presentations to non-technical audiences
- Marketing screenshots
- Client presentations where internal details are distracting

**Default Behavior**: Always show everything - users opt-in to hiding, not opt-in to seeing

---

## Migration Guide

### For Existing Code Creating Internal Messages

**Before**:
```python
message = Message(
    sender="system",
    role="user",  # Wrong
    message_metadata={"internal_instruction": True}
)
```

**After**:
```python
message = Message(
    sender="system",
    role="system",  # Correct - aligns with LangChain
    message_metadata={"message_type": "task_instruction"}  # Optional category
)
```

### For Frontend Message Filtering

**Before**:
```typescript
messages.filter(msg => !msg.metadata?.internal_instruction)
```

**After**:
```typescript
messages.filter(msg => msg.role === 'user' || msg.role === 'assistant')
```

---

## Benefits

✅ **Transparency**: Users see exactly how the system works - no hidden "magic"  
✅ **Standards Compliance**: Aligns with LangChain/LangGraph message taxonomy  
✅ **No Migration**: Uses existing `role` column (no schema changes)  
✅ **Interoperability**: Works with LangChain tooling out-of-the-box  
✅ **Clear Distinction**: One field (`role`) + styling instead of hiding  
✅ **Debug-Friendly**: All information visible by default  
✅ **Educational**: Users learn how multi-agent systems work  
✅ **Trust-Building**: No black boxes - everything is observable  
✅ **Industry Standard**: Uses established AI agent patterns for classification  

---

## References

- **LangChain Message Types**: https://python.langchain.com/docs/modules/model_io/chat/message_types/
- **LangGraph State Management**: https://langchain-ai.github.io/langgraph/concepts/low_level/#state
- **LaborForge Message Model**: `modules/models.py` (lines 335-410)
- **Graph Executor Filtering**: `modules/conversations/graph_executor.py` (lines 685-686)
- **API Message Filtering**: `modules/api/conversations.py` (lines 1714-1716)

---

## Related Documents

- `docs/architecture/modules/api/conversations.md` - Conversation API
- `docs/features/LANGGRAPH_IMPLEMENTATION.md` - LangGraph integration
- `docs/features/ADP_IMPLEMENTATION_ROADMAP.md` - Agent Discovery Protocol (uses @mentions)

