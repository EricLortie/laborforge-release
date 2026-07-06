# Prompts API

## Overview

The Prompts API provides functionality for previewing and managing agent prompts. This module allows users to preview how prompts will be assembled and rendered for specific agents and conversations, providing insight into the prompt engineering process.

## Key Features

- **Prompt Preview**: Preview assembled system prompts for agents
- **Conversation Context**: Include conversation context in prompt previews
- **Adaptive Templates**: Show adaptive prompt template assembly
- **Sectioned Responses**: Detailed breakdown of prompt components
- **Ecosystem Isolation**: Multi-tenant support with ecosystem-specific prompts

## API Endpoints

### Prompt Preview

#### `POST /prompts/preview`
Preview the assembled system prompt for a specific agent and optional conversation.

**Request Body:**
```json
{
  "agent_id": 123,
  "conversation_id": 456
}
```

**Response:**
```json
{
  "agent_id": 123,
  "conversation_id": 456,
  "system_prompt": "You are a helpful AI assistant...",
  "adaptive_template": "You are a helpful AI assistant. Context: {{context}}...",
  "sections": {
    "base_instructions": "You are a helpful AI assistant",
    "persona": "You are knowledgeable and friendly",
    "context": "Current conversation context...",
    "tools": "Available tools: web_search, calculator...",
    "formatting": "Respond in JSON format when requested"
  },
  "placeholders": {
    "context": "{{context}}",
    "user_name": "{{user_name}}",
    "ecosystem": "{{ecosystem}}"
  },
  "agent_config": {
    "provider": "openai",
    "model": "gpt-4",
    "temperature": 0.7,
    "response_format": "auto"
  }
}
```

**Error Responses:**
- `404 Not Found`: Agent or conversation not found
- `403 Forbidden`: Conversation not in agent ecosystem (non-superuser)

## Data Models

### PromptPreviewRequest
Request model for prompt preview.

**Fields:**
- `agent_id` (int): ID of the agent to preview
- `conversation_id` (Optional[int]): Optional conversation ID for context

### PromptPreviewResponse
Response model for prompt preview.

**Fields:**
- `agent_id` (int): Agent ID
- `conversation_id` (Optional[int]): Conversation ID if provided
- `system_prompt` (str): Complete assembled system prompt
- `adaptive_template` (str): Adaptive template with placeholders
- `sections` (Dict[str, str]): Breakdown of prompt sections
- `placeholders` (Dict[str, str]): Available template placeholders
- `agent_config` (Dict[str, Any]): Agent configuration used

## Prompt Assembly Process

### System Prompt Components
The system prompt is assembled from multiple components:

1. **Base Instructions**: Core agent instructions from agent configuration
2. **Persona**: Agent personality and behavior guidelines
3. **Context**: Conversation context and history
4. **Tools**: Available tools and their usage instructions
5. **Formatting**: Response format requirements
6. **Ecosystem Context**: Ecosystem-specific settings and constraints

### Adaptive Template System
The adaptive template system allows for dynamic prompt assembly:

- **Placeholder Substitution**: Variables are replaced with actual values
- **Conditional Sections**: Sections are included based on context
- **Dynamic Content**: Content is generated based on current state
- **Context Awareness**: Prompts adapt to conversation context

### Template Placeholders
Available placeholders in adaptive templates:

- `{{context}}`: Current conversation context
- `{{user_name}}`: Name of the current user
- `{{ecosystem}}`: Ecosystem name and settings
- `{{tools}}`: Available tools and their descriptions
- `{{format}}`: Response format requirements
- `{{timestamp}}`: Current timestamp
- `{{agent_name}}`: Name of the agent

## Usage Examples

### Basic Prompt Preview
```python
import requests

# Preview prompt for an agent
response = requests.post("/prompts/preview", json={
    "agent_id": 123
})

preview = response.json()
print(f"System Prompt: {preview['system_prompt']}")
print(f"Template: {preview['adaptive_template']}")
```

### Conversation Context Preview
```python
import requests

# Preview prompt with conversation context
response = requests.post("/prompts/preview", json={
    "agent_id": 123,
    "conversation_id": 456
})

preview = response.json()
print(f"Context Section: {preview['sections']['context']}")
print(f"Available Placeholders: {list(preview['placeholders'].keys())}")
```

### Prompt Section Analysis
```python
import requests

# Analyze prompt sections
response = requests.post("/prompts/preview", json={
    "agent_id": 123
})

preview = response.json()
sections = preview['sections']

for section_name, content in sections.items():
    print(f"{section_name}: {len(content)} characters")
    if section_name == "tools":
        print(f"  Tools: {content}")
```

## Security and Access Control

### Authentication
- All endpoints require valid user authentication
- Users must be authenticated to preview prompts

### Authorization
- Users can preview prompts for agents in their ecosystem
- Superusers can preview prompts for any agent
- Conversation context is only included if user has access to the conversation

### Ecosystem Isolation
- Prompts are assembled with ecosystem-specific context
- Users cannot preview prompts from other ecosystems
- Ecosystem settings influence prompt assembly

## Error Handling

### Common Error Scenarios

**Agent Not Found:**
```json
{
  "detail": "Agent not found"
}
```

**Conversation Not Found:**
```json
{
  "detail": "Conversation not found"
}
```

**Access Denied:**
```json
{
  "detail": "Conversation not in agent ecosystem"
}
```

**Invalid Request:**
```json
{
  "detail": "Invalid request parameters"
}
```

## Integration with Agent System

### UnifiedAgentFactory Integration
The prompts API integrates with the UnifiedAgentFactory:

- **Agent Creation**: Uses factory to create agent instances
- **Configuration Assembly**: Assembles agent configuration
- **Prompt Building**: Leverages internal prompt building methods
- **Template System**: Uses adaptive template system

### Prompt Builder Integration
The API works with the prompt builder system:

- **Graph Execution**: Can preview prompts from prompt graphs
- **Template Variables**: Supports prompt graph variables
- **Dynamic Assembly**: Handles dynamic prompt assembly
- **Context Injection**: Injects conversation and ecosystem context

## Performance Considerations

### Caching
- Agent configurations are cached for performance
- Prompt templates are cached to avoid regeneration
- Conversation context is cached for repeated requests

### Optimization
- Lazy loading of prompt components
- Efficient template rendering
- Minimal database queries for prompt assembly

## Dependencies

- `modules.api.auth.current_active_user`: Authentication dependency
- `modules.database.SessionLocal`: Database session management
- `modules.models.Agent`: Agent model
- `modules.models.Conversation`: Conversation model
- `modules.models.User`: User model
- `modules.agents.factory.UnifiedAgentFactory`: Agent factory for prompt assembly
