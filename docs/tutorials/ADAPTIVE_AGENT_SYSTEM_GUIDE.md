# Adaptive Agent System Guide

## Overview

The Adaptive Agent System is LaborForge's provider-aware, model-specific agent creation system that automatically configures the optimal response format and agent type based on the provider, model, and available tools. This guide explains how to use and configure the system.

## Table of Contents

1. [System Overview](#system-overview)
2. [Supported Providers](#supported-providers)
3. [Configuration Options](#configuration-options)
4. [Usage Examples](#usage-examples)
5. [Advanced Configuration](#advanced-configuration)
6. [Troubleshooting](#troubleshooting)

## System Overview

### Key Components

#### 1. AgentCapabilityManager
Automatically detects capabilities for different LLM providers and models:

```python
from modules.langchain_agents import AgentCapabilityManager

# Get capabilities for OpenAI GPT-4
capabilities = AgentCapabilityManager.get_provider_capabilities("openai", "gpt-4o")
print(capabilities)
# Output: {
#   'function_calling': True,
#   'tool_use': True,
#   'reasoning': True,
#   'structured_output': True,
#   'streaming': True,
#   'context_length': 128000,
#   'recommended_response_format': 'function_calling'
# }
```

#### 2. AdaptiveResponseParser
Handles different response formats gracefully:

```python
from modules.langchain_agents import AdaptiveResponseParser

# Create parser for OpenAI GPT-4
parser = AdaptiveResponseParser("openai", "gpt-4o", "auto")

# Parse different response formats
result = parser.parse("Thought: I need to search for information\nAction: web_search\nAction Input: latest AI news")
```

#### 3. AdaptiveAgentFactory
Creates optimally configured agents:

```python
from modules.langchain_agents import AdaptiveAgentFactory

agent_config = {
    "provider": "openai",
    "model": "gpt-4o",
    "tools": ["web_search", "calculator"],
    "response_format": "auto"
}

agent = AdaptiveAgentFactory.create_agent(agent_config, db_session)
```

## Supported Providers

### OpenAI
- **Models**: GPT-4, GPT-3.5, GPT-4o
- **Agent Type**: Function Calling
- **Response Format**: Function Calling/ReAct
- **Tool Support**: ✅ Full
- **Context Length**: 128K (GPT-4o), 16K (GPT-3.5)

### Anthropic
- **Models**: Claude-3-Opus, Claude-3-Sonnet, Claude-3-Haiku
- **Agent Type**: ReAct
- **Response Format**: ReAct
- **Tool Support**: ✅ Full
- **Context Length**: 200K

### Gemini
- **Models**: Gemini-1.5-Pro, Gemini-1.5-Flash
- **Agent Type**: ReAct
- **Response Format**: ReAct
- **Tool Support**: ✅ Full
- **Context Length**: 1M

### Ollama
- **Models**: Llama3.2, Mistral, CodeLlama
- **Agent Type**: ReAct/Conversational
- **Response Format**: ReAct/Natural
- **Tool Support**: ✅ Limited
- **Context Length**: 8K/4K

### HuggingFace
- **Models**: Various (Llama, Mistral, etc.)
- **Agent Type**: Conversational
- **Response Format**: Natural
- **Tool Support**: ❌ None
- **Context Length**: 4K

### DeepSeek
- **Models**: DeepSeek-Coder, DeepSeek-Chat
- **Agent Type**: ReAct
- **Response Format**: ReAct
- **Tool Support**: ✅ Full
- **Context Length**: 32K

### Mistral
- **Models**: Mistral-Large, Mistral-Medium
- **Agent Type**: ReAct
- **Response Format**: ReAct
- **Tool Support**: ✅ Full
- **Context Length**: 32K

### Groq
- **Models**: Llama3-8b, Llama3-70b
- **Agent Type**: Conversational
- **Response Format**: Natural
- **Tool Support**: ❌ None
- **Context Length**: 8K

## Configuration Options

### Response Formats

#### `auto` (Recommended)
Automatically detects optimal format based on provider/model:

```python
agent_config = {
    "provider": "openai",
    "model": "gpt-4o",
    "response_format": "auto"  # Will use function_calling
}
```

#### `react`
ReAct format with structured reasoning:

```
Thought: I need to search for information
Action: web_search
Action Input: latest AI news
Final Answer: Here's what I found...
```

#### `natural`
Natural conversation responses:

```
I'll help you find the latest AI news. Let me search for that information.
```

#### `function_calling`
Native function calling (OpenAI-style):

```json
{
  "function_call": {
    "name": "web_search",
    "arguments": "{\"query\": \"latest AI news\"}"
  }
}
```

### Agent Types

#### `function_calling`
Uses native function calling capabilities:

```python
# For OpenAI GPT-4 with function calling
agent_type = "function_calling"
```

#### `react`
Traditional ReAct agent with tool usage:

```python
# For most providers with tools
agent_type = "react"
```

#### `conversational`
Simple conversational agent without tools:

```python
# For providers without tool support
agent_type = "conversational"
```

## Usage Examples

### Example 1: OpenAI GPT-4 with Tools

```python
from modules.langchain_agents import AdaptiveAgentFactory

# Create agent with automatic configuration
agent_config = {
    "provider": "openai",
    "model": "gpt-4o",
    "tools": ["web_search", "calculator"],
    "response_format": "auto",
    "instructions": "You are a helpful assistant with access to web search and calculator tools.",
    "temperature": 0.7
}

agent = AdaptiveAgentFactory.create_agent(agent_config, db_session)

# The system will automatically:
# - Detect function_calling capabilities
# - Use function_calling agent type
# - Configure function_calling response format
# - Set max_iterations to 3
```

### Example 2: Ollama Llama3.2 with Tools

```python
agent_config = {
    "provider": "ollama",
    "model": "llama3.2",
    "tools": ["web_search"],
    "response_format": "auto",
    "instructions": "You are a helpful assistant with web search capabilities.",
    "temperature": 0.7
}

agent = AdaptiveAgentFactory.create_agent(agent_config, db_session)

# The system will automatically:
# - Detect ReAct capabilities
# - Use ReAct agent type
# - Configure ReAct response format
# - Set max_iterations to 3
```

### Example 3: HuggingFace Model without Tools

```python
agent_config = {
    "provider": "huggingface",
    "model": "meta-llama/Llama-2-7b",
    "tools": [],
    "response_format": "auto",
    "instructions": "You are a helpful conversational assistant.",
    "temperature": 0.7
}

agent = AdaptiveAgentFactory.create_agent(agent_config, db_session)

# The system will automatically:
# - Detect no tool capabilities
# - Use conversational agent type
# - Configure natural response format
# - Set max_iterations to 1
```

### Example 4: Manual Configuration Override

```python
agent_config = {
    "provider": "openai",
    "model": "gpt-4o",
    "tools": ["web_search"],
    "response_format": "react",  # Override auto-detection
    "instructions": "You are a helpful assistant. Use ReAct format.",
    "temperature": 0.7
}

agent = AdaptiveAgentFactory.create_agent(agent_config, db_session)

# The system will:
# - Use function_calling agent type (based on capabilities)
# - Use ReAct response format (manual override)
# - Set max_iterations to 3
```

## Advanced Configuration

### Custom Provider Capabilities

You can extend the system for new providers by modifying `AgentCapabilityManager`:

```python
# In modules/langchain_agents.py
def _get_model_capabilities(self, provider: str, model: str) -> Dict[str, bool]:
    capabilities = {
        "function_calling": False,
        "tool_use": False,
        "reasoning": False,
        "structured_output": False
    }
    
    # Add your custom provider
    if provider == "your_provider":
        if "advanced" in model:
            capabilities["function_calling"] = True
            capabilities["tool_use"] = True
        else:
            capabilities["reasoning"] = True
    
    return capabilities
```

### Custom Response Parsers

Extend `AdaptiveResponseParser` for custom formats:

```python
class CustomResponseParser(AdaptiveResponseParser):
    def _parse_custom_format(self, text: str) -> Union[AgentAction, AgentFinish]:
        # Your custom parsing logic
        pass
    
    def _auto_detect_and_parse(self, text: str) -> Union[AgentAction, AgentFinish]:
        # Add custom format detection
        if re.search(r'CustomPattern:', text):
            return self._parse_custom_format(text)
        
        return super()._auto_detect_and_parse(text)
```

### Database Configuration

The system uses the `response_format` field in the agents table:

```sql
-- Add response_format to existing agents
ALTER TABLE agents ADD COLUMN response_format VARCHAR(50);

-- Update existing agents with default format
UPDATE agents SET response_format = 'auto' WHERE response_format IS NULL;

-- Set specific formats for different agents
UPDATE agents 
SET response_format = 'react' 
WHERE provider = 'anthropic' AND tools IS NOT NULL;

UPDATE agents 
SET response_format = 'natural' 
WHERE provider = 'huggingface';
```

## Troubleshooting

### Common Issues

#### 1. "No module named 'tools'" Error
**Cause**: Agent is trying to use tools but the tools module isn't available.

**Solution**: Ensure tools are properly configured in the ecosystem:

```python
# Check if tools are available
agent_config = {
    "provider": "openai",
    "model": "gpt-4o",
    "tools": [],  # Empty tools list for conversational agent
    "response_format": "natural"
}
```

#### 2. Malformed Response Parsing
**Cause**: LLM response doesn't match expected format.

**Solution**: The system automatically handles this with graceful fallbacks:

```python
# The AdaptiveResponseParser will:
# 1. Try to parse as ReAct format
# 2. Try to parse as function calling
# 3. Fall back to natural response
# 4. Provide default error message if all fail
```

#### 3. Provider Not Supported
**Cause**: Provider not recognized by the capability manager.

**Solution**: Add provider to `AgentCapabilityManager`:

```python
# In modules/langchain_agents.py
elif provider == "your_provider":
    capabilities.update({
        "reasoning": True,
        "context_length": 4096,
        "recommended_response_format": "natural"
    })
```

#### 4. Memory Allocation Error
**Cause**: Docker container running out of memory.

**Solution**: Increase Docker memory limits or optimize the build:

```bash
# In docker-compose.yml
services:
  api:
    deploy:
      resources:
        limits:
          memory: 4G
```

### Debug Mode

Enable debug logging to see configuration decisions:

```python
import logging
logging.basicConfig(level=logging.INFO)

# Create agent with debug output
agent = AdaptiveAgentFactory.create_agent(agent_config, db_session)
```

### Testing

Use the test script to verify configurations:

```bash
# Run the adaptive agent test
python test_adaptive_agents.py
```

This will test all provider configurations and show optimal settings for each.

## Best Practices

### 1. Use Auto-Detection
Prefer `response_format: "auto"` to let the system choose the optimal format:

```python
agent_config = {
    "response_format": "auto"  # Recommended
}
```

### 2. Match Tools to Provider
Ensure tools are appropriate for the provider's capabilities:

```python
# Good: OpenAI with tools
agent_config = {
    "provider": "openai",
    "model": "gpt-4o",
    "tools": ["web_search", "calculator"]
}

# Good: HuggingFace without tools
agent_config = {
    "provider": "huggingface",
    "model": "meta-llama/Llama-2-7b",
    "tools": []
}
```

### 3. Monitor Performance
Track agent performance and adjust configurations:

```python
# Check agent capabilities
capabilities = AgentCapabilityManager.get_provider_capabilities(provider, model)
print(f"Provider capabilities: {capabilities}")

# Get optimal configuration
optimal_config = AgentCapabilityManager.get_optimal_agent_config(
    provider, model, tools, "auto"
)
print(f"Optimal config: {optimal_config}")
```

### 4. Graceful Degradation
The system automatically falls back to simpler modes when needed:

```python
# If function calling fails, falls back to ReAct
# If ReAct fails, falls back to natural responses
# If parsing fails, provides helpful error message
```

## Conclusion

The Adaptive Agent System provides a robust, scalable solution for creating agents that work optimally with different providers and models. By automatically detecting capabilities and configuring appropriately, it eliminates the need for provider-specific code while ensuring the best possible performance for each combination of provider, model, and tools.

For more information, see:
- [Architecture Documentation](../ARCHITECTURE.md)
- [Modules Documentation](../MODULES_DOCUMENTATION.md)
- [Database Schema](../DATABASE_SCHEMA.md) 