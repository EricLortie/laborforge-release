# Memory Module

## Overview

The `modules/memory.py` module provides memory management functionality for conversation context and agent memory in the LaborForge platform. It handles storing and retrieving conversation context, managing agent memory, and creating optimized context windows for LLM interactions.

## Purpose

This module handles:
- Conversation memory management
- Agent memory and context retrieval
- Context window optimization for LLMs
- Conversation summarization for long contexts
- Memory persistence and retrieval

## Key Components

### 1. Legacy Memory Functions

#### **`save_memory(memory_entry: Dict[str, Any]) -> None`**
**Purpose**: Save a memory entry to the database (legacy function for compatibility).

**Implementation**:
```python
def save_memory(memory_entry: Dict[str, Any]) -> None:
    """Save a memory entry to the database."""
    # This is the existing memory function - keeping for compatibility
    pass
```

**Status**: Legacy function maintained for compatibility but not implemented.

#### **`load_memory() -> List[Dict[str, Any]]`**
**Purpose**: Load memory entries from the database (legacy function for compatibility).

**Implementation**:
```python
def load_memory() -> List[Dict[str, Any]]:
    """Load memory entries from the database."""
    # This is the existing memory function - keeping for compatibility
    return []
```

**Status**: Legacy function maintained for compatibility but returns empty list.

### 2. ConversationMemory Class

#### **Purpose**
Manages conversation context and memory for agents with advanced context window optimization.

#### **Key Features**
- **Conversation Context**: Manages conversation history and context
- **Agent Memory**: Retrieves agent-specific memory and capabilities
- **Context Optimization**: Creates optimized context windows for LLMs
- **Conversation Summarization**: Generates summaries for long conversations
- **Token Management**: Manages token limits for LLM interactions

#### **Initialization**
```python
class ConversationMemory:
    def __init__(self, conversation_id: int, agent_id: int, db: Session):
        self.conversation_id = conversation_id
        self.agent_id = agent_id
        self.db = db
```

**Parameters**:
- `conversation_id`: ID of the conversation
- `agent_id`: ID of the agent
- `db`: Database session

### 3. Core Methods

#### **`get_recent_context(limit: int = 10) -> List[Message]`**
**Purpose**: Get recent messages for context.

**Implementation**:
```python
def get_recent_context(self, limit: int = 10) -> List[Message]:
    """Get recent messages for context."""
    return self.db.query(Message).filter(
        Message.conversation_id == self.conversation_id
    ).order_by(Message.created_at.desc()).limit(limit).all()
```

**Features**:
- **Recent Messages**: Retrieves most recent messages
- **Configurable Limit**: Adjustable message limit
- **Chronological Order**: Messages ordered by creation time
- **Database Query**: Efficient database query with filtering

#### **`get_conversation_summary() -> str`**
**Purpose**: Generate a summary of the conversation for long contexts.

**Implementation**:
```python
def get_conversation_summary(self) -> str:
    """Generate a summary of the conversation for long contexts."""
    messages = self.db.query(Message).filter(
        Message.conversation_id == self.conversation_id
    ).order_by(Message.created_at).all()

    if len(messages) <= 5:
        return ""

    # Create a simple summary of key points
    summary_points = []
    for msg in messages[:len(messages)//2]:  # First half
        if msg.role == "user" and len(msg.content) > 30:
            summary_points.append(f"User: {msg.content[:100]}...")
        elif msg.role == "assistant" and len(msg.content) > 50:
            summary_points.append(f"Agent: {msg.content[:100]}...")

    if summary_points:
        return "Conversation summary:\n" + "\n".join(summary_points[:3])
    return ""
```

**Features**:
- **Long Conversation Handling**: Only creates summaries for conversations with >5 messages
- **Key Point Extraction**: Extracts key points from first half of conversation
- **Content Filtering**: Filters messages by length and role
- **Truncation**: Truncates long messages to 100 characters
- **Summary Format**: Structured summary format

#### **`get_agent_memory() -> Dict[str, Any]`**
**Purpose**: Get agent-specific memory and context.

**Implementation**:
```python
def get_agent_memory(self) -> Dict[str, Any]:
    """Get agent-specific memory and context."""
    agent = self.db.query(Agent).filter(Agent.id == self.agent_id).first()
    if not agent:
        return {}

    return {
        "agent_name": agent.name,
        "agent_persona": agent.persona,
        "agent_capabilities": agent.capabilities,
        "agent_confidence": agent.confidence,
        "memory_scope": agent.memory_scope
    }
```

**Features**:
- **Agent Information**: Retrieves agent details from database
- **Persona Access**: Gets agent persona for context
- **Capabilities**: Retrieves agent capabilities
- **Confidence**: Gets agent confidence level
- **Memory Scope**: Retrieves agent memory scope
- **Error Handling**: Returns empty dict if agent not found

#### **`create_context_window(max_tokens: int = 8000) -> List[Dict[str, str]]`**
**Purpose**: Create an optimized context window for the LLM with token management.

**Implementation**:
```python
def create_context_window(self, max_tokens: int = 8000) -> List[Dict[str, str]]:
    """
    Create an optimized context window for the LLM.
    Prioritizes recent messages while staying within token limits.
    """
    messages = self.get_recent_context(limit=50)  # Get more than we'll use
    llm_messages = []

    # Get agent memory
    agent_memory = self.get_agent_memory()
    system_prompt = agent_memory.get("agent_persona", "")

    # Add system prompt
    if system_prompt:
        llm_messages.append({
            "role": "system",
            "content": system_prompt
        })

    # Add conversation summary for long conversations
    if len(messages) > 10:
        summary = self.get_conversation_summary()
        if summary:
            llm_messages.append({
                "role": "system",
                "content": summary
            })

    # Add recent messages (most recent first, but maintain chronological order)
    messages.reverse()  # Now in chronological order
    total_tokens = sum(len(msg.content) // 4 for msg in llm_messages)  # Rough token estimate

    for msg in messages:
        msg_tokens = len(msg.content) // 4  # Rough estimate
        if total_tokens + msg_tokens > max_tokens:
            break

        llm_messages.append({
            "role": msg.role,
            "content": msg.content
        })
        total_tokens += msg_tokens

    return llm_messages
```

**Features**:
- **Token Management**: Manages token limits for LLM interactions
- **System Prompt**: Includes agent persona as system prompt
- **Conversation Summary**: Adds summary for long conversations
- **Chronological Order**: Maintains chronological message order
- **Token Estimation**: Rough token estimation (4 chars per token)
- **Optimization**: Prioritizes recent messages within token limits

### 4. Factory Function

#### **`create_conversation_memory(conversation_id: int, agent_id: int, db: Session) -> ConversationMemory`**
**Purpose**: Factory function to create a conversation memory instance.

**Implementation**:
```python
def create_conversation_memory(conversation_id: int, agent_id: int, db: Session) -> ConversationMemory:
    """Factory function to create a conversation memory instance."""
    return ConversationMemory(conversation_id, agent_id, db)
```

**Features**:
- **Factory Pattern**: Creates ConversationMemory instances
- **Parameter Validation**: Validates required parameters
- **Instance Creation**: Creates properly initialized instances

## Usage Examples

### 1. Basic Conversation Memory
```python
from modules.memory import create_conversation_memory
from modules.database import get_db_session

# Create conversation memory
for db in get_db_session():
    memory = create_conversation_memory(
        conversation_id=123,
        agent_id=456,
        db=db
    )
    
    # Get recent context
    recent_messages = memory.get_recent_context(limit=5)
    print(f"Recent messages: {len(recent_messages)}")
    
    # Get agent memory
    agent_memory = memory.get_agent_memory()
    print(f"Agent: {agent_memory.get('agent_name')}")
    break
```

### 2. Context Window Creation
```python
from modules.memory import create_conversation_memory

# Create memory instance
memory = create_conversation_memory(123, 456, db)

# Create optimized context window
context_window = memory.create_context_window(max_tokens=4000)

print(f"Context window has {len(context_window)} messages")
for msg in context_window:
    print(f"{msg['role']}: {msg['content'][:50]}...")
```

### 3. Conversation Summarization
```python
from modules.memory import create_conversation_memory

# Create memory instance
memory = create_conversation_memory(123, 456, db)

# Get conversation summary
summary = memory.get_conversation_summary()
if summary:
    print("Conversation Summary:")
    print(summary)
else:
    print("No summary needed (short conversation)")
```

### 4. Agent Memory Integration
```python
from modules.memory import create_conversation_memory

# Create memory instance
memory = create_conversation_memory(123, 456, db)

# Get agent memory
agent_memory = memory.get_agent_memory()

if agent_memory:
    print(f"Agent: {agent_memory['agent_name']}")
    print(f"Persona: {agent_memory['agent_persona']}")
    print(f"Capabilities: {agent_memory['agent_capabilities']}")
    print(f"Confidence: {agent_memory['agent_confidence']}")
    print(f"Memory Scope: {agent_memory['memory_scope']}")
else:
    print("Agent not found")
```

### 5. LLM Integration
```python
from modules.memory import create_conversation_memory

def chat_with_agent(conversation_id: int, agent_id: int, user_message: str):
    """Chat with agent using memory context."""
    for db in get_db_session():
        # Create memory instance
        memory = create_conversation_memory(conversation_id, agent_id, db)
        
        # Create context window
        context_window = memory.create_context_window(max_tokens=8000)
        
        # Add user message
        context_window.append({
            "role": "user",
            "content": user_message
        })
        
        # Send to LLM
        response = send_to_llm(context_window)
        
        # Save response to conversation
        save_message(conversation_id, "assistant", response)
        
        return response
```

## Integration with Other Modules

### 1. Database Models
```python
# modules/models.py
class Conversation(Base):
    __tablename__ = "conversations"
    id = Column(Integer, primary_key=True)
    # ... other fields

class Message(Base):
    __tablename__ = "messages"
    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"))
    role = Column(String, nullable=False)
    content = Column(Text, nullable=False)
    created_at = Column(TIMESTAMP, default=func.now())
    # ... other fields

class Agent(Base):
    __tablename__ = "agents"
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    persona = Column(Text, nullable=True)
    capabilities = Column(JSON, nullable=True)
    confidence = Column(Float, default=0.8)
    memory_scope = Column(String, default="conversation")
    # ... other fields
```

### 2. Context Manager
```python
# modules/context_manager.py
from modules.memory import load_memory

def build_context(task):
    context = {"input": task.get("input_data", {})}
    context["memory"] = load_memory()  # Uses legacy function
    return context
```

### 3. Agent System
```python
# Agent processing with memory
class AgentProcessor:
    def __init__(self, conversation_id: int, agent_id: int, db: Session):
        self.memory = create_conversation_memory(conversation_id, agent_id, db)
    
    def process_message(self, user_message: str):
        # Create context window
        context_window = self.memory.create_context_window()
        
        # Add user message
        context_window.append({
            "role": "user",
            "content": user_message
        })
        
        # Process with LLM
        response = self.send_to_llm(context_window)
        
        # Save response
        self.save_message("assistant", response)
        
        return response
```

## Performance Considerations

### 1. Database Queries
- **Efficient Queries**: Uses indexed queries on conversation_id
- **Limit Queries**: Limits message retrieval to prevent large queries
- **Ordered Queries**: Uses ordered queries for chronological access

### 2. Token Management
- **Token Estimation**: Rough token estimation (4 chars per token)
- **Token Limits**: Respects token limits for LLM interactions
- **Optimization**: Prioritizes recent messages within limits

### 3. Memory Usage
- **Context Windows**: Manages context window size
- **Message Limits**: Limits message retrieval to prevent memory issues
- **Summary Generation**: Generates summaries to reduce context size

## Dependencies

### External Libraries
- **`json`**: JSON handling (imported but not used in current implementation)
- **`sqlite3`**: SQLite database access (imported but not used in current implementation)
- **`datetime`**: Date and time handling
- **`sqlalchemy`**: SQLAlchemy ORM

### Internal Modules
- **`modules.database`**: Database session management
- **`modules.models`**: Database models (Conversation, Message, Agent)

## Testing

### Unit Tests
- Test conversation memory creation
- Test recent context retrieval
- Test conversation summarization
- Test agent memory retrieval
- Test context window creation
- Test token management
- Test error handling

### Integration Tests
- Test with database models
- Test with agent system
- Test with LLM integration
- Test end-to-end memory flow

## Maintenance

### Regular Tasks
- Monitor memory usage and performance
- Review token estimation accuracy
- Update context window optimization
- Review conversation summarization quality
- Monitor database query performance

### Monitoring
- Track context window creation performance
- Monitor token usage and limits
- Alert on memory-related errors
- Monitor conversation summarization quality

## Future Enhancements

### Planned Features
- **Advanced Summarization**: More sophisticated conversation summarization
- **Memory Persistence**: Persistent memory across conversations
- **Context Caching**: Context window caching for performance
- **Token Optimization**: More accurate token estimation
- **Memory Compression**: Memory compression for large conversations

### Performance Improvements
- **Query Optimization**: Optimize database queries
- **Caching**: Implement context caching
- **Lazy Loading**: Optimize memory loading
- **Token Management**: Improve token management efficiency
