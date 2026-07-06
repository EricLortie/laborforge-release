# LangGraph Quick Reference

## 🚀 **Quick Start**

### **Create Agent**
```python
from modules.langgraph.factory import LangGraphAgentFactory

agent = LangGraphAgentFactory.create_agent(agent_config, db_session)
```

### **Use Agent**
```python
# Single invocation
response = agent.invoke({"input": "What's the weather?"})

# Streaming
for chunk in agent.stream(initial_state):
    print(chunk)
```

## 🔧 **Key Components**

| Component | File | Purpose |
|-----------|------|---------|
| **LangGraphAgent** | `modules/langgraph/core/agent.py` | Main agent class with workflow |
| **LangGraphStateManager** | `modules/langgraph/core/memory.py` | State and conversation management |
| **LangGraphAgentFactory** | `modules/langgraph/factory.py` | Agent creation factory |

## 📊 **State Schema**

```python
state = {
    "input": "user message",
    "messages": [BaseMessage objects],
    "iteration_count": 0,
    "max_iterations": 2,
    "needs_tools": False,
    "tool_request": "",
    "output": "",
    "tool_result": None
}
```

## 🔄 **Workflow**

```
User Input → Agent Node → Tool Analysis → Routing Decision
                                    ↓
                              [needs_tools?]
                                    ↓
                              Yes → Tools Node
                                    ↓
                              No → End
```

## 🛠️ **Tool Integration**

### **Tool Loading**
```python
# Tools are automatically loaded from existing system
tools = agent._get_tools(tool_names)

# Tools are wrapped for LangGraph compatibility
langgraph_tools = [self._create_langgraph_compatible_tool(tool) for tool in tools]
```

### **Tool Detection**
```python
# Automatic detection for:
- Weather queries
- Search requests  
- Current information needs
- System agent limitations
```

## 🎯 **Key Methods**

| Method | Purpose | Returns |
|--------|---------|---------|
| `_agent_node()` | Process input, generate response | Updated state |
| `_tools_node()` | Execute tools when needed | Tool results |
| `_should_use_tools()` | Route to tools or end | "tools" or "END" |
| `_analyze_response_for_tool_usage()` | Detect if tools needed | Boolean |

## 🐛 **Debugging**

### **Enable Debug Logging**
```python
# Comprehensive logging is built-in:
logger.info("=== AGENT NODE DEBUG ===")
logger.info("=== TOOL AVAILABILITY DEBUG ===")
logger.info("=== ROUTING DECISION DEBUG ===")
logger.info("=== SYSTEM PROMPT DEBUG ===")
```

### **Check Tool Availability**
```python
logger.info(f"Agent tools: {[tool.name for tool in agent.tools]}")
logger.info(f"Tool count: {len(agent.tools)}")
```

### **Inspect State**
```python
logger.info(f"State keys: {list(state.keys())}")
logger.info(f"needs_tools: {state.get('needs_tools')}")
logger.info(f"Messages: {len(state.get('messages', []))}")
```

## ⚙️ **Configuration**

### **Agent Config**
```yaml
name: "My Agent"
provider: "openai"
model: "gpt-4"
instructions: "You are a helpful assistant..."
tools: ["tavily_search", "browser_tool"]
ecosystem_id: 1
```

### **System Prompt Layers**
1. **Agent Instructions** (from config)
2. **Agent Persona** (from config)
3. **Tool Usage Guidance** (built-in)
4. **Tool-Specific Information** (dynamic)

## 🔍 **Common Issues & Fixes**

| Issue | Cause | Solution |
|-------|-------|----------|
| Tools not being used | Missing tool attributes | Ensure tools have `name`, `description`, `run` |
| Infinite loops | Missing iteration limits | Check `max_iterations` and routing logic |
| State errors | Incorrect state schema | Use `LangGraphStateManager` methods |

## 📚 **Full Documentation**

For complete details, see: **[LANGGRAPH_IMPLEMENTATION.md](LANGGRAPH_IMPLEMENTATION.md)**

## 🚀 **Next Steps**

1. **Test the implementation** with weather queries
2. **Check the logs** for comprehensive debugging info
3. **Verify tool usage** is working correctly
4. **Customize prompts** as needed for your use case 