# LangChain Implementation Plan for Tool Usage Fix

## Overview

This plan provides a practical, step-by-step approach to leverage LangChain's ecosystem to fix our tool usage issues. The implementation is designed to be gradual, testable, and low-risk.

## Current Issues to Address

1. **Agent not using tools** - Agents say "Thought: Do I need to use a tool? No" when they should use tools
2. **Manual agent type selection** - Custom logic for determining agent capabilities
3. **Tool name transformation bugs** - Tools losing `_tool` suffix
4. **Response parsing issues** - Not capturing reasoning/thought blocks properly
5. **Complex custom code** - 1,500+ lines of custom agent logic

## Implementation Strategy

### Phase 1: Quick Wins (Immediate - 1-2 days)

#### 1.1 Fix Tool Name Issues
**Current Problem**: Tools losing `_tool` suffix in streaming conversations
**Solution**: Use LangChain's tool framework

```python
# modules/langchain_tools.py - Quick fix
from langchain_community.tools import DuckDuckGoSearchRun, WikipediaQueryRun
from langchain_core.tools import tool

def get_tools_by_names(tool_names: List[str], ecosystem_id: int = 1) -> List[BaseTool]:
    """Get tools using LangChain's proven implementations."""
    available_tools = {
        "duckduckgo_search_tool": DuckDuckGoSearchRun(),
        "wikipedia_tool": WikipediaQueryRun(),
        "tavily_search_tool": TavilySearchTool(ecosystem_id),
        "browser_tool": BrowserTool(),
    }
    
    tools = []
    for name in tool_names:
        if name in available_tools:
            tools.append(available_tools[name])
            logger.info(f"✅ Loaded tool: {name}")
        else:
            logger.warning(f"❌ Tool '{name}' not found")
    
    return tools
```

#### 1.2 Use LangChain Agent Framework
**Current Problem**: Custom agent creation logic
**Solution**: Use LangChain's proven agent framework

```python
# modules/langchain_agents.py - Simplified agent creation
from langchain.agents import create_openai_functions_agent, create_react_agent
from langchain.agents import AgentExecutor

class LangChainAgentWithTools:
    def _create_agent(self) -> AgentExecutor:
        """Create agent using LangChain's framework."""
        try:
            logger.info("Creating LangChain agent...")
            
            # Create prompt template
            prompt = self._create_prompt_template()
            
            # Determine agent type based on LLM capabilities
            if hasattr(self.llm, 'bind_tools'):
                logger.info("Using function calling agent")
                agent = create_openai_functions_agent(self.llm, self.tools, prompt)
            else:
                logger.info("Using ReAct agent")
                agent = create_react_agent(self.llm, self.tools, prompt)
            
            # Create executor with memory
            executor = AgentExecutor(
                agent=agent,
                tools=self.tools,
                memory=self.memory,
                verbose=True,
                handle_parsing_errors=True,
                max_iterations=5
            )
            
            logger.info(f"✅ Created {type(agent).__name__} with {len(self.tools)} tools")
            return executor
            
        except Exception as e:
            logger.error(f"Failed to create agent: {e}")
            raise
```

#### 1.3 Implement LangChain Prompt Templates
**Current Problem**: Manual prompt assembly
**Solution**: Use LangChain's structured prompt templates

```python
# modules/langchain_prompts.py - New module
from langchain.prompts import ChatPromptTemplate, MessagesPlaceholder

def create_agent_prompt(agent_config: Dict[str, Any], tools: List[BaseTool]) -> ChatPromptTemplate:
    """Create structured prompt using LangChain templates."""
    
    # Build tool descriptions
    tool_descriptions = []
    for tool in tools:
        tool_descriptions.append(f"- {tool.name}: {tool.description}")
    
    # Get agent instructions
    instructions = agent_config.get("instructions", "You are a helpful AI assistant.")
    
    system_template = f"""{instructions}

You have access to the following tools:
{chr(10).join(tool_descriptions)}

IMPORTANT: When you need current information, specific data, or to perform actions, you MUST use the available tools. Do not make up information.

For simple conversations, respond naturally without using tools.
"""

    return ChatPromptTemplate.from_messages([
        ("system", system_template),
        MessagesPlaceholder(variable_name="chat_history"),
        ("human", "{input}")
    ])
```

### Phase 2: Enhanced Features (Week 1)

#### 2.1 Add LangChain Callbacks for Monitoring
**Current Problem**: Limited debugging and monitoring
**Solution**: Use LangChain's callback system

```python
# modules/langchain_callbacks.py - New module
from langchain.callbacks import BaseCallbackHandler
import time
import logging

logger = logging.getLogger(__name__)

class ToolUsageCallback(BaseCallbackHandler):
    def __init__(self):
        self.tool_usage = []
        self.current_tool = None
    
    def on_tool_start(self, serialized, input_str, **kwargs):
        self.current_tool = {
            "tool": serialized["name"],
            "input": input_str,
            "start_time": time.time()
        }
        logger.info(f"🔧 Using tool: {serialized['name']} with input: {input_str}")
    
    def on_tool_end(self, output, **kwargs):
        if self.current_tool:
            self.current_tool["output"] = output
            self.current_tool["duration"] = time.time() - self.current_tool["start_time"]
            self.tool_usage.append(self.current_tool)
            logger.info(f"✅ Tool completed: {self.current_tool['tool']} in {self.current_tool['duration']:.2f}s")
            self.current_tool = None
    
    def on_llm_start(self, serialized, prompts, **kwargs):
        logger.info(f"🤖 LLM started with {len(prompts)} prompts")
    
    def on_llm_end(self, response, **kwargs):
        logger.info(f"🤖 LLM completed with {len(response.generations)} generations")
    
    def get_tool_usage_summary(self):
        return {
            "total_tools_used": len(self.tool_usage),
            "tools": self.tool_usage
        }
```

#### 2.2 Implement Structured Response Parsing
**Current Problem**: Manual response parsing and cleaning
**Solution**: Use LangChain's output parsers

```python
# modules/langchain_parsers.py - New module
from langchain.output_parsers import PydanticOutputParser
from pydantic import BaseModel, Field
from typing import Optional

class AgentResponse(BaseModel):
    thought: Optional[str] = Field(description="Agent's reasoning process")
    action: Optional[str] = Field(description="Tool to use", default="")
    action_input: Optional[str] = Field(description="Input for tool", default="")
    observation: Optional[str] = Field(description="Tool result", default="")
    final_answer: str = Field(description="Final response to user")

def create_response_parser():
    return PydanticOutputParser(pydantic_object=AgentResponse)

def parse_agent_response(response_text: str) -> AgentResponse:
    """Parse agent response using structured parser."""
    try:
        parser = create_response_parser()
        return parser.parse(response_text)
    except Exception as e:
        logger.warning(f"Failed to parse structured response: {e}")
        # Fallback to simple parsing
        return AgentResponse(final_answer=response_text)
```

### Phase 3: Advanced Integration (Week 2)

#### 3.1 Replace Custom Memory with LangChain Memory
**Current Problem**: Custom memory implementation
**Solution**: Use LangChain's memory system

```python
# modules/langchain_memory.py - New module
from langchain.memory import ConversationBufferWindowMemory
from langchain.memory import ConversationSummaryMemory

def create_memory(agent_config: Dict[str, Any]):
    """Create appropriate memory based on agent config."""
    memory_type = agent_config.get("memory_type", "buffer")
    max_messages = agent_config.get("memory_window", 10)
    
    if memory_type == "summary":
        return ConversationSummaryMemory(
            llm=agent_config.get("llm"),
            max_token_limit=2000,
            memory_key="chat_history"
        )
    else:
        return ConversationBufferWindowMemory(
            k=max_messages,
            return_messages=True,
            memory_key="chat_history"
        )
```

#### 3.2 Add LangChain Streaming Support
**Current Problem**: Manual streaming implementation
**Solution**: Use LangChain's built-in streaming

```python
# modules/langchain_streaming.py - New module
from langchain.callbacks import StreamingStdOutCallbackHandler
from langchain.schema import BaseMessage
import json

class StreamingResponseCallback(StreamingStdOutCallbackHandler):
    def __init__(self):
        super().__init__()
        self.chunks = []
    
    def on_llm_new_token(self, token: str, **kwargs):
        self.chunks.append(token)
        # Yield token for streaming
        yield f"data: {json.dumps({'token': token})}\n\n"
    
    def on_tool_start(self, serialized, input_str, **kwargs):
        yield f"data: {json.dumps({'tool_start': serialized['name'], 'input': input_str})}\n\n"
    
    def on_tool_end(self, output, **kwargs):
        yield f"data: {json.dumps({'tool_end': output})}\n\n"
```

### Phase 4: Optimization & Testing (Week 3)

#### 4.1 Add LangChain Caching
**Current Problem**: No caching for tool results
**Solution**: Use LangChain's caching system

```python
# modules/langchain_cache.py - New module
from langchain.cache import InMemoryCache
from langchain.cache import RedisCache
import os

def setup_caching():
    """Setup LangChain caching."""
    cache_type = os.getenv("LANGCHAIN_CACHE_TYPE", "memory")
    
    if cache_type == "redis":
        redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
        langchain.cache = RedisCache(redis_url=redis_url)
        logger.info("✅ Using Redis cache")
    else:
        langchain.cache = InMemoryCache()
        logger.info("✅ Using in-memory cache")
```

#### 4.2 Implement Comprehensive Testing
**Current Problem**: Limited testing of agent behavior
**Solution**: Use LangChain's testing framework

```python
# tests/test_langchain_agents.py - New test file
import pytest
from modules.langchain_agents import LangChainAgentWithTools

def test_agent_uses_tools():
    """Test that agent uses tools when appropriate."""
    agent_config = {
        "provider": "openai",
        "model": "gpt-3.5-turbo",
        "tools": ["duckduckgo_search_tool"],
        "instructions": "You are a helpful assistant with access to search tools."
    }
    
    agent = LangChainAgentWithTools(agent_config)
    
    # Test query that should use tools
    response = agent.run("What's the current weather in London?")
    
    # Verify tool usage
    assert "tool_usage" in response
    assert len(response["tool_usage"]) > 0
    assert "duckduckgo_search" in str(response["tool_usage"])

def test_agent_responds_naturally():
    """Test that agent responds naturally to simple queries."""
    agent_config = {
        "provider": "openai",
        "model": "gpt-3.5-turbo",
        "tools": ["duckduckgo_search_tool"],
        "instructions": "You are a helpful assistant."
    }
    
    agent = LangChainAgentWithTools(agent_config)
    
    # Test simple query that shouldn't need tools
    response = agent.run("Hello, how are you?")
    
    # Verify natural response
    assert "tool_usage" not in response or len(response["tool_usage"]) == 0
    assert len(response["final_answer"]) > 0
```

## Implementation Steps

### Step 1: Quick Fixes (Day 1)
1. ✅ **Fix tool name transformation** - Remove `_tool` suffix stripping
2. ✅ **Update agent creation** - Use LangChain's agent framework
3. ✅ **Implement prompt templates** - Use structured prompts

### Step 2: Enhanced Monitoring (Day 2-3)
1. **Add LangChain callbacks** - Monitor tool usage and performance
2. **Implement response parsing** - Use structured output parsing
3. **Add comprehensive logging** - Track agent behavior

### Step 3: Advanced Features (Week 1)
1. **Replace custom memory** - Use LangChain memory system
2. **Add streaming support** - Use LangChain's streaming
3. **Implement caching** - Cache tool results

### Step 4: Testing & Optimization (Week 2)
1. **Comprehensive testing** - Test all agent scenarios
2. **Performance optimization** - Optimize for speed and reliability
3. **Documentation updates** - Update docs with new patterns

## Expected Benefits

### 1. Reduced Code Complexity
- **Before**: 1,500+ lines of custom agent code
- **After**: ~300 lines using LangChain framework
- **Reduction**: 80% less custom code

### 2. Improved Reliability
- **Before**: Custom error handling and edge cases
- **After**: Battle-tested LangChain implementations
- **Benefit**: Fewer bugs and edge cases

### 3. Enhanced Features
- **Before**: Basic tool integration
- **After**: Rich ecosystem of tools and features
- **Benefit**: More capabilities out of the box

### 4. Better Debugging
- **Before**: Limited visibility into agent behavior
- **After**: Comprehensive callbacks and monitoring
- **Benefit**: Easier to debug and optimize

## Risk Mitigation

### 1. Gradual Migration
- Implement changes in phases
- Test each phase thoroughly
- Rollback capability for each phase

### 2. Comprehensive Testing
- Unit tests for each component
- Integration tests for full workflow
- Performance testing for speed impact

### 3. Monitoring & Alerting
- Add monitoring for agent behavior
- Alert on tool usage failures
- Track performance metrics

### 4. Documentation
- Document all changes
- Provide migration guides
- Update troubleshooting docs

## Success Metrics

### 1. Tool Usage Success Rate
- **Target**: >90% of appropriate queries use tools
- **Measurement**: Track tool usage in callbacks

### 2. Response Quality
- **Target**: Improved response accuracy with tools
- **Measurement**: User feedback and testing

### 3. Performance
- **Target**: No significant performance degradation
- **Measurement**: Response time monitoring

### 4. Code Maintainability
- **Target**: Reduced custom code by 80%
- **Measurement**: Lines of code comparison

## Conclusion

This implementation plan leverages LangChain's proven ecosystem to fix our tool usage issues while significantly reducing code complexity and improving reliability. The phased approach ensures low risk while delivering immediate benefits.

The key insight is that LangChain has already solved most of our problems with well-tested, widely-used implementations. By adopting these solutions, we can focus on our unique value-add rather than reinventing the wheel. 