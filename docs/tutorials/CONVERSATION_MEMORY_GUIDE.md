# Conversation Memory & Context Management Guide

## Overview

This guide explains how the conversation memory system works in LaborForge, ensuring LLMs have proper context awareness during conversations.

## Problem Statement

**Issue**: LLMs lose context of previous conversation turns, leading to:
- Repetitive responses
- Inconsistent conversation flow
- Loss of conversation state
- Poor user experience

**Solution**: Implemented a comprehensive conversation memory system with token-aware context management.

## Architecture

### 1. **ConversationMemory Class**
Located in `modules/memory.py`, this class manages:
- Recent message retrieval
- Conversation summarization
- Agent-specific memory
- Token-aware context windows

### 2. **Token Management**
- **MAX_TOKENS**: 8000 (conservative limit)
- **RESERVE_TOKENS**: 1000 (for response generation)
- **Token Counting**: Using `tiktoken` for accurate token estimation

### 3. **Context Optimization Strategies**

#### A. **Sliding Window Approach**
```python
# Get recent messages (most recent first)
messages = memory.get_recent_context(limit=50)
```

#### B. **Conversation Summarization**
```python
# For long conversations (>10 messages)
summary = memory.get_conversation_summary()
```

#### C. **Token-Aware Truncation**
```python
# Only include messages that fit within token limit
for msg in messages:
    if total_tokens + msg_tokens > max_tokens:
        break
```

## Best Practices Implemented

### 1. **System Prompt Preservation**
- Agent persona is always included
- System prompt takes priority in token allocation
- Truncated if necessary while preserving core identity

### 2. **Recent Message Priority**
- Most recent messages are prioritized
- Maintains chronological order within token limits
- Ensures conversation flow continuity

### 3. **Conversation Summarization**
- For conversations >10 messages
- Summarizes early conversation points
- Provides context without consuming tokens

### 4. **Token Management**
- Accurate token counting with `tiktoken`
- Conservative limits to prevent API errors
- Reserve tokens for response generation

### 5. **Memory Metadata**
- Tracks context usage in message metadata
- Logs token estimates for monitoring
- Enables debugging and optimization

## Usage Examples

### Basic Conversation
```python
# Create memory manager
memory = create_conversation_memory(conversation_id, agent_id, db)

# Get optimized context
llm_messages = memory.create_context_window(max_tokens=8000)

# Add current user message
llm_messages.append({
    "role": "user", 
    "content": user_message.content
})
```

### Long Conversation Handling
```python
# Memory system automatically:
# 1. Includes system prompt
# 2. Adds conversation summary
# 3. Includes recent messages
# 4. Stays within token limits
```

## Configuration

### Token Limits
```python
MAX_TOKENS = 8000  # Conservative limit
RESERVE_TOKENS = 1000  # For response generation
MAX_MESSAGES = 20  # Fallback limit
```

### Model-Specific Adjustments
```python
# Different models have different context windows
if model == "gpt-4":
    max_tokens = 8000
elif model == "llama3.2":
    max_tokens = 4000
```

## Monitoring & Debugging

### Logging
The system logs:
- Number of messages included in context
- Estimated token usage
- Context optimization decisions

### Metadata Tracking
Each message includes:
- `context_messages_used`: Number of messages in context
- `estimated_tokens`: Token usage estimate
- `agent_name`: Agent identity
- `agent_persona`: Agent personality

## Performance Considerations

### 1. **Database Queries**
- Efficient message retrieval with limits
- Indexed queries on conversation_id and created_at

### 2. **Token Counting**
- Cached token counts where possible
- Rough estimates for performance vs accuracy trade-off

### 3. **Memory Usage**
- Streaming for large conversations
- Lazy loading of conversation history

## Future Enhancements

### 1. **Semantic Memory**
- Vector embeddings for semantic search
- Retrieve relevant past conversations

### 2. **Dynamic Summarization**
- AI-powered conversation summarization
- Maintain key insights across sessions

### 3. **Multi-Agent Memory**
- Shared memory between agents
- Cross-conversation context

### 4. **Memory Persistence**
- Long-term memory storage
- Conversation archiving and retrieval

## Troubleshooting

### Common Issues

#### 1. **Token Limit Exceeded**
**Symptoms**: API errors about context length
**Solution**: Reduce MAX_TOKENS or implement better summarization

#### 2. **Poor Context Quality**
**Symptoms**: LLM seems to forget conversation
**Solution**: Check token counting accuracy and message ordering

#### 3. **Performance Issues**
**Symptoms**: Slow response times
**Solution**: Optimize database queries and reduce context window

### Debug Commands
```python
# Check token usage
total_tokens = sum(count_tokens(f"{msg['role']}: {msg['content']}") for msg in llm_messages)
print(f"Token usage: {total_tokens}")

# Check context quality
for i, msg in enumerate(llm_messages):
    print(f"{i}: {msg['role']} - {msg['content'][:50]}...")
```

## Integration with Frontend

The frontend automatically benefits from this system:
- Messages are displayed in chronological order
- Context is maintained across page refreshes
- Conversation state is preserved in database

## Conclusion

This conversation memory system ensures that:
1. **Context is preserved** across conversation turns
2. **Token limits are respected** to prevent API errors
3. **Recent messages are prioritized** for relevance
4. **Conversation flow is maintained** for better UX
5. **System is scalable** for long conversations

The implementation follows LLM best practices and provides a solid foundation for advanced conversation features. 