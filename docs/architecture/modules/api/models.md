# API Models

## Overview

The API Models module contains Pydantic models for request and response validation across the LaborForge API. These models ensure type safety, data validation, and consistent API contracts throughout the system.

## Key Features

- **Request Validation**: Comprehensive validation for all API requests
- **Response Models**: Standardized response formats across all endpoints
- **Type Safety**: Full type hints and validation using Pydantic
- **Documentation**: Auto-generated API documentation from model schemas
- **Data Transformation**: Automatic serialization and deserialization

## Core Models

### Tool Configuration Models

#### ToolConfigRequest
Request model for configuring tools at the ecosystem level.

**Fields:**
- `is_enabled` (bool): Whether the tool is enabled
- `config_data` (Dict[str, Any]): Tool-specific configuration data
- `api_keys` (Dict[str, str]): API keys required for the tool
- `usage_limits` (Dict[str, Any]): Usage limits and quotas
- `when_to_use_prompt` (Optional[str]): Prompt for when to use the tool
- `how_to_use_prompt` (Optional[str]): Prompt for how to use the tool
- `system_prompt_addition` (Optional[str]): Additional system prompt text

**Example:**
```json
{
  "is_enabled": true,
  "config_data": {
    "max_requests_per_minute": 100,
    "timeout_seconds": 30
  },
  "api_keys": {
    "openai_api_key": "sk-...",
    "anthropic_api_key": "sk-ant-..."
  },
  "usage_limits": {
    "daily_limit": 1000,
    "monthly_limit": 30000
  },
  "when_to_use_prompt": "Use this tool when you need to search the web for current information",
  "how_to_use_prompt": "Provide a clear search query and specify the type of information needed"
}
```

#### AgentToolConfigRequest
Request model for configuring tools at the agent level.

**Fields:**
- `is_enabled` (bool): Whether the tool is enabled for this agent
- `when_to_use_prompt` (Optional[str]): Agent-specific prompt for when to use
- `how_to_use_prompt` (Optional[str]): Agent-specific prompt for how to use
- `system_prompt_addition` (Optional[str]): Additional system prompt text

### Tool Response Models

#### ToolResponse
Complete tool information including capabilities and configuration.

**Fields:**
- `tool_id` (str): Unique identifier for the tool
- `name` (str): Human-readable tool name
- `description` (Optional[str]): Tool description
- `category` (str): Tool category (e.g., "search", "analysis", "communication")
- `provider` (Optional[str]): Tool provider or source
- `implemented` (bool): Whether the tool is fully implemented
- `system_level_enabled` (bool): Whether enabled at system level
- `ecosystem_level_enabled` (bool): Whether enabled at ecosystem level
- `agent_level_enabled` (bool): Whether enabled at agent level
- `async_support` (bool): Whether tool supports async operations
- `streaming_support` (bool): Whether tool supports streaming responses
- `capabilities` (List[str]): List of tool capabilities
- `config_schema` (Optional[Dict[str, Any]]): Configuration schema
- `prompt_template` (Optional[str]): Default prompt template
- `rate_limits` (Optional[Dict[str, Any]]): Rate limiting configuration
- `validation_schema` (Optional[Dict[str, Any]]): Input validation schema

#### EcosystemToolResponse
Tool configuration for a specific ecosystem.

**Fields:**
- `tool_id` (str): Unique identifier for the tool
- `name` (str): Human-readable tool name
- `description` (Optional[str]): Tool description
- `category` (str): Tool category
- `provider` (Optional[str]): Tool provider
- `is_enabled` (bool): Whether enabled for this ecosystem
- `config_data` (Dict[str, Any]): Ecosystem-specific configuration
- `api_keys` (Dict[str, str]): Required API keys
- `usage_limits` (Dict[str, Any]): Usage limits and quotas
- `when_to_use_prompt` (Optional[str]): When to use prompt
- `how_to_use_prompt` (Optional[str]): How to use prompt
- `system_prompt_addition` (Optional[str]): System prompt addition

### Agent Configuration Models

#### AgentConfigRequest
Request model for creating or updating agent configurations.

**Fields:**
- `name` (str): Agent name
- `description` (Optional[str]): Agent description
- `system_prompt` (Optional[str]): System prompt for the agent
- `model_config` (Dict[str, Any]): Model configuration
- `tools` (List[AgentToolConfigRequest]): Tool configurations
- `settings` (Dict[str, Any]): Additional agent settings

#### AgentResponse
Complete agent information and configuration.

**Fields:**
- `agent_id` (str): Unique identifier for the agent
- `name` (str): Agent name
- `description` (Optional[str]): Agent description
- `ecosystem_id` (int): Associated ecosystem ID
- `system_prompt` (Optional[str]): System prompt
- `model_config` (Dict[str, Any]): Model configuration
- `tools` (List[AgentToolResponse]): Configured tools
- `settings` (Dict[str, Any]): Agent settings
- `created_at` (datetime): Creation timestamp
- `updated_at` (datetime): Last update timestamp

### Conversation Models

#### MessageRequest
Request model for sending messages in conversations.

**Fields:**
- `content` (str): Message content
- `role` (str): Message role (user, assistant, system)
- `metadata` (Optional[Dict[str, Any]]): Additional message metadata
- `tool_calls` (Optional[List[Dict[str, Any]]]): Tool calls to execute

#### MessageResponse
Response model for conversation messages.

**Fields:**
- `message_id` (str): Unique identifier for the message
- `content` (str): Message content
- `role` (str): Message role
- `timestamp` (datetime): Message timestamp
- `metadata` (Optional[Dict[str, Any]]): Message metadata
- `tool_calls` (Optional[List[Dict[str, Any]]]): Executed tool calls
- `tool_results` (Optional[List[Dict[str, Any]]]): Tool execution results

### User and Authentication Models

#### UserCreateRequest
Request model for creating new users.

**Fields:**
- `username` (str): Unique username
- `email` (str): User email address
- `full_name` (Optional[str]): User's full name
- `password` (str): User password
- `ecosystem_id` (Optional[int]): Target ecosystem ID

#### UserResponse
User information response model.

**Fields:**
- `user_id` (str): Unique identifier for the user
- `username` (str): Username
- `email` (str): Email address
- `full_name` (Optional[str]): Full name
- `is_active` (bool): Whether user account is active
- `is_superuser` (bool): Whether user has superuser privileges
- `ecosystem_id` (int): Associated ecosystem ID
- `created_at` (datetime): Account creation timestamp
- `last_login` (Optional[datetime]): Last login timestamp

### Error Response Models

#### ErrorResponse
Standard error response format.

**Fields:**
- `error` (str): Error code
- `message` (str): Error message
- `details` (Optional[Dict[str, Any]]): Additional error details
- `timestamp` (datetime): Error timestamp
- `request_id` (Optional[str]): Request identifier for tracking

**Example:**
```json
{
  "error": "VALIDATION_ERROR",
  "message": "Invalid input data",
  "details": {
    "field": "email",
    "issue": "Invalid email format"
  },
  "timestamp": "2024-01-01T10:00:00Z",
  "request_id": "req_12345"
}
```

### Pagination Models

#### PaginationRequest
Request model for paginated endpoints.

**Fields:**
- `page` (int, default=1): Page number
- `page_size` (int, default=20): Number of items per page
- `sort_by` (Optional[str]): Field to sort by
- `sort_order` (Optional[str]): Sort order (asc, desc)

#### PaginationResponse
Response model for paginated data.

**Fields:**
- `items` (List[Any]): List of items
- `total` (int): Total number of items
- `page` (int): Current page number
- `page_size` (int): Items per page
- `total_pages` (int): Total number of pages
- `has_next` (bool): Whether there are more pages
- `has_prev` (bool): Whether there are previous pages

## Validation Features

### Field Validation
All models include comprehensive field validation:

- **Type Validation**: Automatic type checking and conversion
- **Range Validation**: Min/max values for numeric fields
- **Format Validation**: Email, URL, and custom format validation
- **Required Fields**: Automatic validation of required fields
- **Optional Fields**: Proper handling of optional fields with defaults

### Custom Validators
Custom validation functions for complex business logic:

- **Email Validation**: RFC-compliant email format validation
- **Password Strength**: Password complexity requirements
- **API Key Format**: Validation of API key formats
- **Configuration Schema**: Validation against tool configuration schemas

### Error Messages
Detailed error messages for validation failures:

- **Field-specific Errors**: Clear indication of which field failed validation
- **Error Codes**: Standardized error codes for programmatic handling
- **Suggestions**: Helpful suggestions for fixing validation errors

## Usage Examples

### Creating a Tool Configuration
```python
from modules.api.models import ToolConfigRequest

# Create tool configuration
config = ToolConfigRequest(
    is_enabled=True,
    config_data={
        "max_requests_per_minute": 100,
        "timeout_seconds": 30
    },
    api_keys={
        "openai_api_key": "sk-..."
    },
    usage_limits={
        "daily_limit": 1000
    },
    when_to_use_prompt="Use for web searches",
    how_to_use_prompt="Provide clear search queries"
)

# Validate the configuration
if config.is_enabled:
    print(f"Tool configured with {len(config.api_keys)} API keys")
```

### Handling API Responses
```python
from modules.api.models import ToolResponse

# Parse API response
response_data = {
    "tool_id": "web_search",
    "name": "Web Search",
    "description": "Search the web for information",
    "category": "search",
    "implemented": True,
    "system_level_enabled": True,
    "capabilities": ["search", "summarize"]
}

tool = ToolResponse(**response_data)
print(f"Tool: {tool.name} - {tool.description}")
```

### Error Handling
```python
from modules.api.models import ErrorResponse

# Handle API errors
try:
    # API call that might fail
    pass
except HTTPException as e:
    error = ErrorResponse(
        error="API_ERROR",
        message=str(e.detail),
        timestamp=datetime.now()
    )
    print(f"Error: {error.message}")
```

## Integration with FastAPI

### Automatic Documentation
All models automatically generate OpenAPI documentation:

- **Schema Generation**: Automatic JSON schema generation
- **Type Information**: Full type information in API docs
- **Validation Rules**: Validation rules visible in documentation
- **Example Values**: Example values for all fields

### Request/Response Validation
Automatic validation for all API endpoints:

- **Request Validation**: Incoming requests are automatically validated
- **Response Serialization**: Responses are automatically serialized
- **Error Handling**: Validation errors are automatically handled
- **Type Conversion**: Automatic type conversion where possible

## Best Practices

### Model Design
- **Single Responsibility**: Each model should have a single, clear purpose
- **Composition**: Use composition for complex models
- **Inheritance**: Use inheritance for shared functionality
- **Validation**: Include comprehensive validation rules

### Field Design
- **Clear Names**: Use descriptive field names
- **Appropriate Types**: Choose the most specific type possible
- **Optional Fields**: Use Optional for truly optional fields
- **Defaults**: Provide sensible defaults where appropriate

### Documentation
- **Field Descriptions**: Include descriptions for all fields
- **Examples**: Provide examples for complex fields
- **Validation Rules**: Document validation rules clearly
- **Usage Examples**: Include usage examples in docstrings

## Dependencies

- `pydantic.BaseModel`: Base class for all models
- `pydantic.Field`: Field configuration and validation
- `typing`: Type hints and generic types
- `datetime`: Date and time handling
- `uuid`: Unique identifier generation
