# Context Manager Module

## Overview

The `modules/context_manager.py` module provides context management functionality for agent actions in the LaborForge platform. It assembles context information including input data and memory for agent operations.

## Purpose

This module handles:
- Context assembly for agent actions
- Input data context management
- Memory context integration
- Task context building

## Key Components

### 1. Context Building Function

#### **`build_context(task)`**
**Purpose**: Build context for agent actions by assembling input data and memory.

**Implementation**:
```python
def build_context(task):
    context = {"input": task.get("input_data", {})}
    context["memory"] = load_memory()
    return context
```

**Key Features**:
- **Input Data**: Extracts input data from task
- **Memory Integration**: Loads memory context using memory module
- **Context Assembly**: Combines input and memory into context
- **Task Processing**: Processes task data for context building

**Parameters**:
- `task`: Task dictionary containing input data and other task information

**Returns**:
- `dict`: Context dictionary with input data and memory

**Context Structure**:
```python
{
    "input": {
        # Task input data
    },
    "memory": {
        # Memory context from load_memory()
    }
}
```

## Usage Examples

### 1. Basic Context Building
```python
from modules.context_manager import build_context

# Create a task with input data
task = {
    "input_data": {
        "user_message": "Hello, how are you?",
        "user_id": "user_123",
        "ecosystem_id": "1"
    },
    "task_type": "chat",
    "agent_id": "agent_456"
}

# Build context for the task
context = build_context(task)
print(f"Context: {context}")
# Output: Context: {
#     "input": {
#         "user_message": "Hello, how are you?",
#         "user_id": "user_123",
#         "ecosystem_id": "1"
#     },
#     "memory": {
#         # Memory context from load_memory()
#     }
# }
```

### 2. Agent Integration
```python
from modules.context_manager import build_context

class Agent:
    def process_task(self, task):
        # Build context for the task
        context = build_context(task)
        
        # Use context in agent processing
        user_message = context["input"].get("user_message")
        memory = context["memory"]
        
        # Process with context
        response = self.generate_response(user_message, memory)
        return response
```

### 3. Task Processing
```python
from modules.context_manager import build_context

def process_agent_task(task):
    """Process an agent task with context."""
    try:
        # Build context
        context = build_context(task)
        
        # Extract input data
        input_data = context["input"]
        memory = context["memory"]
        
        # Process task with context
        result = execute_agent_action(input_data, memory)
        
        return {
            "success": True,
            "result": result,
            "context_used": context
        }
        
    except Exception as e:
        return {
            "success": False,
            "error": str(e),
            "context_attempted": context if 'context' in locals() else None
        }
```

### 4. Memory Context Usage
```python
from modules.context_manager import build_context

def chat_with_memory(task):
    """Chat with agent using memory context."""
    context = build_context(task)
    
    # Get user message from input
    user_message = context["input"].get("user_message", "")
    
    # Get memory context
    memory = context["memory"]
    
    # Use memory in conversation
    if memory and "conversation_history" in memory:
        conversation_history = memory["conversation_history"]
        # Process with conversation history
        response = generate_response_with_history(user_message, conversation_history)
    else:
        # Process without history
        response = generate_response(user_message)
    
    return response
```

## Integration with Other Modules

### 1. Memory Module
```python
# modules/memory.py
def load_memory():
    """Load memory context for agent operations."""
    # Memory loading implementation
    return memory_context

# modules/context_manager.py
from modules.memory import load_memory

def build_context(task):
    context = {"input": task.get("input_data", {})}
    context["memory"] = load_memory()  # Integration with memory module
    return context
```

### 2. Agent System
```python
# Agent processing with context
class AgentProcessor:
    def __init__(self):
        self.context_manager = build_context
    
    def process_task(self, task):
        # Build context using context manager
        context = self.context_manager(task)
        
        # Process with context
        return self.execute_with_context(context)
```

### 3. Task System
```python
# Task processing with context
def execute_task(task):
    """Execute a task with context."""
    # Build context for task
    context = build_context(task)
    
    # Execute task with context
    return execute_with_context(task, context)
```

## Error Handling

### 1. Missing Input Data
```python
def build_context_safe(task):
    """Build context with error handling."""
    try:
        context = {"input": task.get("input_data", {})}
        context["memory"] = load_memory()
        return context
    except Exception as e:
        # Return minimal context on error
        return {
            "input": task.get("input_data", {}),
            "memory": {},
            "error": str(e)
        }
```

### 2. Memory Loading Errors
```python
def build_context_with_fallback(task):
    """Build context with memory fallback."""
    context = {"input": task.get("input_data", {})}
    
    try:
        context["memory"] = load_memory()
    except Exception as e:
        # Fallback to empty memory on error
        context["memory"] = {}
        context["memory_error"] = str(e)
    
    return context
```

## Performance Considerations

### 1. Memory Loading
- **Lazy Loading**: Memory loaded on demand
- **Caching**: Consider caching memory context
- **Efficiency**: Minimize memory loading overhead

### 2. Context Building
- **Simple Assembly**: Minimal overhead for context building
- **Dictionary Operations**: Efficient dictionary operations
- **Memory Usage**: Minimal memory usage for context

### 3. Task Processing
- **Input Extraction**: Efficient input data extraction
- **Context Passing**: Efficient context passing to agents
- **Memory Integration**: Efficient memory integration

## Dependencies

### External Libraries
- None (uses only internal modules)

### Internal Modules
- **`modules.memory`**: Memory loading functionality

## Testing

### Unit Tests
- Test context building with various task inputs
- Test memory integration
- Test error handling
- Test context structure
- Test input data extraction

### Integration Tests
- Test with memory module
- Test with agent system
- Test with task system
- Test end-to-end context flow

## Maintenance

### Regular Tasks
- Monitor context building performance
- Review memory integration
- Update context structure as needed
- Review error handling

### Monitoring
- Track context building performance
- Monitor memory loading success rates
- Alert on context building errors
- Monitor memory integration performance

## Future Enhancements

### Planned Features
- **Enhanced Context**: More comprehensive context building
- **Context Caching**: Context caching for performance
- **Context Validation**: Context validation and verification
- **Context Transformation**: Context transformation and enrichment
- **Context Persistence**: Context persistence and retrieval

### Performance Improvements
- **Context Caching**: Cache frequently used contexts
- **Lazy Loading**: Optimize memory loading
- **Context Optimization**: Optimize context structure
- **Memory Optimization**: Optimize memory integration
