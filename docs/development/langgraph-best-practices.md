# LangGraph Best Practices for Our System

## Overview

This document outlines LangGraph-specific best practices tailored to our system's architecture, including user-configurable agents, multiple LLM providers, tool systems, and cascading configurations.

## Critical Best Practices

### 1. **Graph Structure Design**

#### ✅ **Correct Pattern (What We Implemented)**
```python
# Proper conditional routing prevents infinite loops
workflow.add_conditional_edges(
    "agent",
    self._should_use_tools,
    {
        "tools": "tools",
        "end": END
    }
)
workflow.add_edge("tools", END)  # Tools go to END, not back to agent
```

#### ❌ **Avoid This Pattern**
```python
# This creates infinite loops!
workflow.add_edge("agent", "tools")
workflow.add_edge("tools", "agent")  # Circular reference!
```

### 2. **State Management**

#### **Iteration Limits**
```python
# Always set iteration limits to prevent runaway execution
initial_state = {
    "input": message,
    "messages": context_messages,
    "iteration_count": 0,
    "max_iterations": 3,  # Critical for production safety
    "ecosystem_id": self.ecosystem_id,
    "agent_id": self.agent_id
}
```

#### **State Updates**
```python
# Always increment iteration count and prevent loops
def _agent_node(self, state):
    iteration_count = state.get("iteration_count", 0)
    max_iterations = state.get("max_iterations", 3)
    
    if iteration_count >= max_iterations:
        # Force completion to prevent infinite loops
        return force_completion(state)
    
    # Process normally but increment counter
    new_state = state.copy()
    new_state["iteration_count"] = iteration_count + 1
    # ... rest of processing
```

### 3. **Tool Integration**

#### **Tool Validation**
```python
# Always validate tools before adding to graph
def validate_tools(self, tools):
    valid_tools = []
    for tool in tools:
        has_name = hasattr(tool, '__name__')
        has_run = hasattr(tool, 'run')
        has_description = hasattr(tool, 'description')
        
        if has_name and has_run:
            valid_tools.append(tool)
        else:
            logger.warning(f"Invalid tool: {tool}")
    
    return valid_tools
```

#### **Tool Execution Safety**
```python
# Always handle tool execution errors gracefully
def _tools_node(self, state):
    try:
        # Execute tool
        result = tool.run(input)
        return update_state_with_result(state, result)
    except Exception as e:
        logger.error(f"Tool execution failed: {e}")
        # Return state without tool result, don't crash
        return state
```

### 4. **Configuration Integration**

#### **Maintain Existing Config System**
```python
# Our system uses database-stored configurations
agent_instructions = self.agent_config.get("instructions", "")
agent_persona = self.agent_config.get("persona", "")
provider = self.agent_config.get("provider", "ollama")
model = self.agent_config.get("model", "llama3.2")

# Don't hardcode these - use the existing config system
```

#### **Ecosystem-Aware Tool Loading**
```python
# Tools are ecosystem-specific in our system
def _get_tools(self, tool_names: List[str]) -> List[Any]:
    ecosystem_id = self.agent_config.get('ecosystem_id', 1)
    tools = get_tools_by_names(tool_names, ecosystem_id)
    return tools
```

## Common Pitfalls to Avoid

### 1. **Infinite Loops**
- **Problem**: Agent keeps processing without termination
- **Solution**: Always use conditional edges and iteration limits
- **Our fix**: Implemented `_should_use_tools` routing function

### 2. **State Bloat**
- **Problem**: State objects grow too large over time
- **Solution**: Implement state cleanup and summarization
- **Our approach**: Use existing memory system with iteration limits

### 3. **Tool Compatibility**
- **Problem**: Tools don't work with compiled graphs
- **Solution**: Validate tools before graph compilation
- **Our validation**: Check for `__name__`, `run()`, and `description`

### 4. **Provider Hardcoding**
- **Problem**: LLM providers hardcoded in code
- **Solution**: Use existing provider configuration system
- **Our system**: Fully configurable via database and frontend

## Performance Considerations

### 1. **Graph Compilation**
```python
# Compile once, reuse many times
self.graph = self._create_graph()  # Do this in __init__
# Don't recompile for each request
```

### 2. **State Serialization**
```python
# Keep state objects simple and serializable
# Avoid complex objects that can't be JSON serialized
def _clean_messages_for_serialization(self, messages):
    # Convert complex objects to simple dicts
    cleaned_messages = []
    for msg in messages:
        if isinstance(msg, dict):
            cleaned_messages.append(msg)
        elif hasattr(msg, 'content'):
            cleaned_messages.append({
                "role": "ai",
                "content": str(msg.content),
                "timestamp": time.time()
            })
    return cleaned_messages
```

### 3. **Memory Management**
```python
# Use existing memory system, don't duplicate
self.memory = LangGraphMemory(agent_config)  # Existing system
# Don't create new memory objects for each request
```

## Error Handling Patterns

### 1. **Graceful Degradation**
```python
def _agent_node(self, state):
    try:
        # Normal processing
        return process_request(state)
    except Exception as e:
        logger.error(f"Agent node error: {e}")
        # Return error state, don't crash
        return create_error_state(state, str(e))
```

### 2. **Tool Failure Handling**
```python
def _tools_node(self, state):
    if not state.get("needs_tools", False):
        return state  # Early return if no tools needed
    
    try:
        # Execute tools
        return execute_tools(state)
    except Exception as e:
        logger.error(f"Tools execution failed: {e}")
        # Fall back to agent response without tools
        return fallback_to_agent_response(state)
```

## Testing Best Practices

### 1. **Graph Validation**
```python
# Test that graphs compile correctly
def test_graph_compilation():
    agent = LangGraphAgent(agent_config)
    assert agent.graph is not None
    assert hasattr(agent.graph, 'invoke')
    assert hasattr(agent.graph, 'stream')
```

### 2. **Loop Prevention Testing**
```python
# Test that iteration limits work
def test_iteration_limits():
    agent = LangGraphAgent(agent_config)
    # Force high iteration count
    state = {"iteration_count": 10, "max_iterations": 3}
    result = agent._agent_node(state)
    assert "maximum iterations" in result["output"].lower()
```

### 3. **Tool Integration Testing**
```python
# Test that tools work correctly
def test_tool_execution():
    agent = LangGraphAgent(agent_config)
    # Verify tools are loaded
    assert len(agent.tools) > 0
    # Verify tool validation
    for tool in agent.tools:
        assert hasattr(tool, 'name')
        assert hasattr(tool, 'run')
        assert hasattr(tool, 'description')
```

## Production Considerations

### 1. **Monitoring**
- Track iteration counts to detect potential loops
- Monitor tool execution success rates
- Log state sizes to prevent memory bloat

### 2. **Error Tracking**
- Categorize errors by type (timeout, rate limit, etc.)
- Implement error recovery strategies
- Track error frequencies for debugging

### 3. **Performance Metrics**
- Measure graph execution time
- Track memory usage patterns
- Monitor tool execution latency

## Integration with Existing Systems

### 1. **Database Configuration**
- All agent settings remain in existing database schema
- No changes to configuration tables required
- Existing ecosystem settings continue to work

### 2. **Frontend Integration**
- No changes to agent creation/editing interfaces
- Tool assignment continues to work as before
- All existing UI components remain functional

### 3. **API Compatibility**
- Existing API endpoints continue to work
- New LangGraph functionality is additive
- No breaking changes to external integrations

## Summary

Our LangGraph integration follows these key principles:

1. **Maintain existing configurability** - All user settings preserved
2. **Prevent infinite loops** - Proper iteration limits and routing
3. **Integrate with existing systems** - No duplication of functionality
4. **Handle errors gracefully** - Robust error handling and recovery
5. **Performance optimization** - Efficient state management and execution

By following these best practices, we ensure that our LangGraph integration enhances the system's capabilities while maintaining the flexibility and configurability that makes our platform powerful. 