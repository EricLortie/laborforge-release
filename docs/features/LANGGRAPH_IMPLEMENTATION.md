# LangGraph Implementation Guide

## Overview

This document describes the complete LangGraph-based agent system implementation in LaborForge. The system replaces the previous LangChain agent architecture with a modern, scalable LangGraph workflow that provides better tool usage, state management, and extensibility.

## Architecture

### Core Components

#### 1. LangGraphAgent (`modules/langgraph/core/agent.py`)
The main agent class that implements the LangGraph workflow:

- **State Management**: Uses `LangGraphStateManager` for conversation state
- **Graph Execution**: Implements conditional routing between agent and tools nodes
- **Tool Integration**: Native LangGraph `ToolNode` integration
- **LLM Invocation**: Provider-agnostic LLM handling

#### 2. LangGraphStateManager (`modules/langgraph/core/memory.py`)
Manages conversation state following current LangGraph best practices:

- **State Creation**: Builds comprehensive system prompts
- **Message Management**: Handles user, AI, and system messages
- **Conversation History**: Loads and manages conversation context
- **State Persistence**: Maintains state across graph executions

#### 3. LangGraphAgentFactory (`modules/langgraph/factory.py`)
Factory for creating LangGraph agent instances:

- **Agent Creation**: Centralized agent instantiation
- **Configuration Management**: Handles agent configuration
- **Tool Loading**: Integrates with existing tool system

### State Schema

The LangGraph state uses a flexible dictionary schema:

```python
state = {
    "input": "user input message",
    "messages": [BaseMessage objects],
    "current_step": "agent",
    "iteration_count": 0,
    "max_iterations": 2,
    "agent_config": {...},
    "needs_tools": False,
    "tool_request": "",
    "output": "",
    "tool_result": None,
    "tool_used": None
}
```

## Workflow

### 1. Agent Initialization

```python
# Agent is created with configuration
agent = LangGraphAgentFactory.create_agent(agent_config, db_session)

# Tools are loaded and validated
tools = agent._get_tools(tool_names)

# Graph is created with agent and tools nodes
graph = agent._create_graph()
```

### 2. Conversation Flow

```
User Input → Initial State Creation → Agent Node → Tool Analysis → Routing Decision
                                                                    ↓
                                                              [needs_tools?]
                                                                    ↓
                                                              Yes → Tools Node
                                                                    ↓
                                                              No → End
```

#### Agent Node (`_agent_node`)
- Processes user input
- Generates LLM response
- Analyzes response for tool usage
- Updates state with response and tool needs

#### Tool Analysis (`_analyze_response_for_tool_usage`)
- Detects patterns indicating tool usage
- Special handling for weather queries
- Enhanced detection for system agents
- Returns boolean indicating if tools are needed

#### Routing Decision (`_should_use_tools`)
- Checks iteration limits
- Evaluates tool needs
- Routes to tools node or ends execution

#### Tools Node (`_tools_node`)
- Executes appropriate tools
- Processes tool results
- Updates state with tool output
- Prevents infinite loops

### 3. System Prompt Construction

The system prompt is built in layers:

```python
# 1. Agent Instructions (from config)
instructions = agent_config.get("instructions", "")

# 2. Agent Persona (from config)
persona = agent_config.get("persona", "")

# 3. Tool Usage Guidance (built-in)
tool_guidance = """
You have access to powerful tools that can help you provide accurate, up-to-date information.
Use these tools when:
- User asks for current information (weather, news, real-time data)
- User asks for information you don't have
- User asks you to search, find, or look up information
- You need to verify or get the latest information
"""

# 4. Tool-Specific Information (dynamic)
tool_details = f"""
Available Tools:
- {tool1.name}: {tool1.description}
- {tool2.name}: {tool2.description}
"""
```

## Tool Integration

### Tool Loading

Tools are loaded through the existing `modules.langchain_tools.get_tools_by_names()` system:

```python
def _get_tools(self, tool_names: List[str]) -> List[Any]:
    from modules.langchain_tools import get_tools_by_names
    
    ecosystem_id = self.agent_config.get('ecosystem_id', 1)
    tools = get_tools_by_names(tool_names, ecosystem_id)
    
    # Convert to LangGraph-compatible format
    langgraph_tools = []
    for tool in tools:
        langgraph_tool = self._create_langgraph_compatible_tool(tool, ecosystem_id)
        langgraph_tools.append(langgraph_tool)
    
    return langgraph_tools
```

### Tool Compatibility

Tools are wrapped to ensure LangGraph compatibility:

```python
class ConfigurableTool(BaseTool):
    name: str = Field(default="", description="Tool name")
    description: str = Field(default="", description="Tool description")
    
    model_config = ConfigDict(arbitrary_types_allowed=True)
    
    def _run(self, *args, **kwargs):
        # Execute the original tool
        if hasattr(self._original_tool, '_run'):
            return self._original_tool._run(*args, **kwargs)
        elif hasattr(self._original_tool, 'run'):
            return self._original_tool.run(*args, **kwargs)
        else:
            return self._original_tool(*args, **kwargs)
```

### Tool Selection

The system intelligently selects appropriate tools:

```python
def _select_appropriate_tool(self, tool_request: str) -> Tuple[Any, str]:
    # Analyze tool request to determine best tool
    # Return selected tool and input for the tool
    pass
```

## Configuration

### Agent Configuration

```yaml
# Example agent configuration
name: "Admin Agent"
provider: "openai"
model: "gpt-4"
ecosystem_id: 1
instructions: "You are an administrative assistant..."
persona: "Professional and helpful administrator"
tools: ["tavily_search", "browser_tool"]
```

### Ecosystem Configuration

```yaml
# Ecosystem-level settings
ecosystem:
  name: "Main Ecosystem"
  api_keys:
    openai: "${OPENAI_API_KEY}"
    tavily: "${TAVILY_API_KEY}"
  tools:
    - name: "tavily_search"
      description: "Search the web for current information"
    - name: "browser_tool"
      description: "Browse websites and extract content"
```

## Usage Examples

### Basic Agent Usage

```python
from modules.langgraph.factory import LangGraphAgentFactory

# Create agent
agent = LangGraphAgentFactory.create_agent(agent_config, db_session)

# Single invocation
response = agent.invoke({"input": "What's the weather in Halifax?"})

# Streaming
for chunk in agent.stream(initial_state):
    print(chunk)
```

### Custom Agent Creation

```python
# Create custom agent configuration
agent_config = {
    "name": "Weather Specialist",
    "provider": "openai",
    "model": "gpt-4",
    "instructions": "You are a weather specialist...",
    "tools": ["tavily_search", "weather_api"],
    "ecosystem_id": 1
}

# Create agent instance
agent = LangGraphAgentFactory.create_agent(agent_config, db_session)
```

## Debugging and Monitoring

### Comprehensive Logging

The system provides extensive debugging throughout the workflow:

```python
# Agent Node Debug
logger.info("=== AGENT NODE DEBUG ===")
logger.info(f"State keys: {list(state.keys())}")
logger.info(f"Tool availability: {len(self.tools)} tools")

# Tool Analysis Debug
logger.info("=== TOOL ANALYSIS DEBUG ===")
logger.info(f"User input: '{user_input}'")
logger.info(f"LLM response: '{response_content}'")
logger.info(f"Tool usage analysis: {needs_tools}")

# Routing Debug
logger.info("=== ROUTING DECISION DEBUG ===")
logger.info(f"needs_tools: {needs_tools}")
logger.info(f"Available tools: {[tool.name for tool in self.tools]}")
```

### State Inspection

```python
# Inspect agent state
logger.info(f"Final state: {state}")
logger.info(f"Messages: {[type(msg).__name__ for msg in state['messages']]}")
logger.info(f"Tool needs: {state.get('needs_tools')}")
```

## Best Practices

### 1. State Management
- Always use `LangGraphStateManager` methods for state manipulation
- Preserve system messages when clearing conversation history
- Use proper state copying to avoid mutations

### 2. Tool Integration
- Ensure tools have proper `name`, `description`, and `run` attributes
- Use `EcosystemAwareTool` wrapper for ecosystem-specific functionality
- Validate tools before adding to the graph

### 3. Error Handling
- Implement proper error handling in all nodes
- Reset tool flags on errors to prevent infinite loops
- Provide meaningful error messages to users

### 4. Performance
- Use graph caching for identical configurations
- Implement proper iteration limits to prevent infinite loops
- Monitor tool execution times and performance

## Troubleshooting

### Common Issues

#### 1. Tools Not Being Used
- Check if tools are properly loaded in agent initialization
- Verify tool attributes (`name`, `description`, `run`)
- Check system prompt for tool usage guidance
- Review tool analysis logic and patterns

#### 2. Infinite Loops
- Check iteration limits in state
- Verify routing logic in `_should_use_tools`
- Ensure tools node properly sets `needs_tools = False`

#### 3. State Issues
- Verify state schema consistency
- Check message format in state
- Ensure proper state copying and updates

### Debug Commands

```python
# Check tool availability
logger.info(f"Agent tools: {[tool.name for tool in agent.tools]}")

# Inspect system prompt
for msg in agent.state['messages']:
    if isinstance(msg, SystemMessage):
        logger.info(f"System: {msg.content}")

# Check routing decision
logger.info(f"Routing: {agent._should_use_tools(state)}")
```

## Future Enhancements

### Planned Features

1. **Advanced Prompt Engineering**
   - Dynamic prompt generation based on context
   - A/B testing for prompt optimization
   - Prompt versioning and rollback

2. **Enhanced Tool Selection**
   - Machine learning-based tool selection
   - Tool performance metrics and optimization
   - Multi-tool orchestration

3. **Memory Systems**
   - Long-term memory storage
   - Context-aware memory retrieval
   - Memory summarization and compression

4. **Multi-Agent Workflows**
   - Agent collaboration and coordination
   - Specialized agent types
   - Agent communication protocols

### Extension Points

The system is designed with clear extension points:

```python
# Custom agent types
class SpecializedAgent(LangGraphAgent):
    def _create_specialized_prompt(self):
        # Custom prompt logic
        pass

# Custom tool selection
def custom_tool_selection(self, tool_request):
    # Custom tool selection logic
    pass

# Custom state management
class CustomStateManager(LangGraphStateManager):
    def custom_state_operation(self, state):
        # Custom state operations
        pass
```

## Conclusion

This LangGraph implementation provides a robust, scalable foundation for LaborForge's agent system. It maintains full compatibility with existing app components while introducing modern LangGraph best practices for state management, tool integration, and workflow execution.

The system is designed to be easily extensible and maintainable, with comprehensive debugging and monitoring capabilities. It follows current best practices and provides a solid foundation for future enhancements and feature additions.

For questions or issues, refer to the debugging sections above and check the comprehensive logging output throughout the system. 