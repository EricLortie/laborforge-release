# LaborForge API Documentation

## Overview

The LaborForge API is built with FastAPI and provides comprehensive endpoints for managing AI agents, conversations, analytics, and tool configurations. This document covers all available endpoints, request/response formats, and authentication requirements.

## Base URL

- **Development**: `http://localhost:8080`
- **Production**: `https://api.laborforge.com`

## Authentication

All API endpoints require authentication using JWT tokens, except for login and registration endpoints.

### Headers
```
Authorization: Bearer <jwt_token>
Content-Type: application/json
```

### Token Refresh
```
POST /api/auth/refresh
```

## Core Endpoints

### Authentication

#### Login
```http
POST /api/auth/login
```

**Request Body:**
```json
{
  "email": "user@example.com",
  "password": "password123"
}
```

**Response:**
```json
{
  "access_token": "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9...",
  "refresh_token": "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9...",
  "token_type": "bearer",
  "user": {
    "id": 1,
    "email": "user@example.com",
    "role": "admin",
    "ecosystem_id": 1
  }
}
```

#### Register
```http
POST /api/auth/register
```

**Request Body:**
```json
{
  "email": "newuser@example.com",
  "password": "password123",
  "first_name": "John",
  "last_name": "Doe"
}
```

### Agents

#### List Agents
```http
GET /api/agents?ecosystem_id=1&page=1&limit=10
```

**Response:**
```json
{
  "agents": [
    {
      "id": 1,
      "name": "Assistant Agent",
      "description": "A helpful AI assistant",
      "model": "gpt-4",
      "provider": "openai",
      "system_prompt": "You are a helpful assistant...",
      "is_active": true,
      "ecosystem_id": 1,
      "created_at": "2024-01-01T00:00:00Z",
      "updated_at": "2024-01-01T00:00:00Z"
    }
  ],
  "total": 1,
  "page": 1,
  "limit": 10
}
```

#### Create Agent
```http
POST /api/agents
```

**Request Body:**
```json
{
  "name": "New Agent",
  "description": "A new AI agent",
  "model": "gpt-4",
  "provider": "openai",
  "system_prompt": "You are a helpful assistant...",
  "ecosystem_id": 1
}
```

#### Update Agent
```http
PUT /api/agents/{agent_id}
```

**Request Body:**
```json
{
  "name": "Updated Agent",
  "description": "An updated AI agent",
  "system_prompt": "Updated system prompt..."
}
```

#### Delete Agent
```http
DELETE /api/agents/{agent_id}
```

### Conversations

#### List Conversations
```http
GET /api/conversations?ecosystem_id=1&page=1&limit=10
```

**Response:**
```json
{
  "conversations": [
    {
      "id": 1,
      "title": "Chat Session",
      "agent_id": 1,
      "ecosystem_id": 1,
      "status": "active",
      "created_by_user_id": 1,
      "created_at": "2024-01-01T00:00:00Z",
      "updated_at": "2024-01-01T00:00:00Z"
    }
  ],
  "total": 1,
  "page": 1,
  "limit": 10
}
```

#### Create Conversation
```http
POST /api/conversations
```

**Request Body:**
```json
{
  "title": "New Chat",
  "agent_id": 1,
  "ecosystem_id": 1
}
```

#### Get Conversation Messages
```http
GET /api/conversations/{conversation_id}/messages
```

**Response:**
```json
{
  "messages": [
    {
      "id": 1,
      "conversation_id": 1,
      "sender": "user",
      "content": "Hello, how are you?",
      "created_at": "2024-01-01T00:00:00Z"
    },
    {
      "id": 2,
      "conversation_id": 1,
      "sender": "assistant",
      "content": "I'm doing well, thank you!",
      "created_at": "2024-01-01T00:00:01Z"
    }
  ]
}
```

#### Add Message
```http
POST /api/conversations/{conversation_id}/messages
```

**Request Body:**
```json
{
  "content": "Hello, how are you?",
  "sender": "user"
}
```

### Analytics

#### Platform Analytics
```http
GET /api/analytics/platform
```

**Response:**
```json
{
  "total_users": 150,
  "total_agents": 25,
  "total_conversations": 500,
  "total_messages": 2500,
  "total_cost": 125.50,
  "active_conversations": 15,
  "system_health": {
    "cpu_usage": 45.2,
    "memory_usage": 67.8,
    "disk_usage": 23.4,
    "network_usage": 12.1
  }
}
```

#### Ecosystem Analytics
```http
GET /api/ecosystems/{ecosystem_id}/analytics
```

**Response:**
```json
{
  "ecosystem_id": 1,
  "total_users": 50,
  "total_agents": 10,
  "total_conversations": 200,
  "total_messages": 1000,
  "total_cost": 45.25,
  "popular_agents": [
    {
      "agent_id": 1,
      "name": "Assistant Agent",
      "conversation_count": 50,
      "message_count": 250
    }
  ]
}
```

## Tool Management Endpoints

### Tool Configuration

#### Get Ecosystem Tools
```http
GET /api/ecosystems/{ecosystem_slug}/tools
```

**Response:**
```json
{
  "tools": [
    {
      "id": 1,
      "ecosystem_id": 1,
      "tool_id": "tavily_search_tool",
      "tool_name": "tavily_search_tool",
      "display_name": "Tavily Search",
      "description": "Web search tool using Tavily API",
      "is_enabled": true,
      "ecosystem_restricted": false,
      "api_key": null,
      "api_keys": {
        "api_key": "tavily_api_key_here"
      },
      "config_data": {
        "search_depth": "basic",
        "include_answer": true,
        "include_raw_content": false,
        "max_results": 5,
        "timeout": 30
      },
      "usage_limits": {
        "requests_per_minute": 10,
        "requests_per_hour": 100,
        "max_query_length": 500,
        "daily_limit": 1000
      },
      "when_to_use_prompt": "Use this tool when you need current information...",
      "how_to_use_prompt": "Provide a clear, specific search query...",
      "system_prompt_addition": "You have access to real-time web search...",
      "created_at": "2024-01-01T00:00:00Z",
      "updated_at": "2024-01-01T00:00:00Z"
    }
  ]
}
```

#### Update Tool Configuration
```http
PUT /api/ecosystems/{ecosystem_slug}/tools/{tool_id}/config
```

**Request Body:**
```json
{
  "config_data": {
    "search_depth": "advanced",
    "include_answer": true,
    "include_raw_content": true,
    "max_results": 10,
    "timeout": 60
  },
  "usage_limits": {
    "requests_per_minute": 20,
    "requests_per_hour": 200,
    "max_query_length": 1000,
    "daily_limit": 2000
  },
  "api_keys": {
    "api_key": "new_tavily_api_key"
  },
  "when_to_use_prompt": "Updated when to use instructions...",
  "how_to_use_prompt": "Updated how to use instructions...",
  "system_prompt_addition": "Updated system prompt addition..."
}
```

**Response:**
```json
{
  "message": "Tool configuration updated successfully",
  "tool_id": "tavily_search_tool",
  "ecosystem_id": 1
}
```

#### Toggle Tool
```http
PUT /api/ecosystems/{ecosystem_slug}/tools/{tool_id}/toggle
```

**Response:**
```json
{
  "message": "Tool toggled successfully",
  "tool_id": "tavily_search_tool",
  "is_enabled": true
}
```

#### Test Tool
```http
POST /api/ecosystems/{ecosystem_slug}/tools/{tool_id}/test
```

**Request Body:**
```json
{
  "test_input": "test search query",
  "test_parameters": {
    "search_depth": "basic",
    "max_results": 3
  }
}
```

**Response:**
```json
{
  "success": true,
  "result": "Test search results...",
  "execution_time": 1.25,
  "tokens_used": 150,
  "cost": 0.0025
}
```

### Tool Registry Management (Admin Only)

#### Update Tool Registry Settings
```http
PUT /api/tools/registry/{tool_id}/settings
```

**Request Body:**
```json
{
  "ecosystem_restricted": true,
  "permission_level": "admin",
  "display_name": "Updated Tool Name",
  "description": "Updated tool description"
}
```

**Response:**
```json
{
  "message": "Tool registry settings updated successfully",
  "tool_id": "tavily_search_tool"
}
```

#### Get Tool Registry
```http
GET /api/tools/registry
```

**Response:**
```json
{
  "tools": [
    {
      "id": 1,
      "tool_name": "tavily_search_tool",
      "display_name": "Tavily Search",
      "description": "Web search tool using Tavily API",
      "requires_api_key": true,
      "api_key_name": "TAVILY_API_KEY",
      "ecosystem_restricted": false,
      "permission_level": "user",
      "created_at": "2024-01-01T00:00:00Z"
    }
  ]
}
```

## Cascading Configuration Endpoints

### Settings Management

#### Get System Prompt
```http
GET /api/ecosystems/{ecosystem_id}/settings/system-prompt
```

**Response:**
```json
{
  "system_prompt": "You are part of an autonomous AI ecosystem...",
  "source": "ecosystem",
  "inherited_from": null
}
```

#### Update System Prompt
```http
PUT /api/ecosystems/{ecosystem_id}/settings/system-prompt
```

**Request Body:**
```json
{
  "system_prompt": "Updated system prompt for this ecosystem..."
}
```

#### Get Tool Configuration
```http
GET /api/ecosystems/{ecosystem_id}/tools/{tool_name}/config
```

**Response:**
```json
{
  "tool_name": "tavily_search_tool",
  "config_data": {
    "search_depth": "basic",
    "include_answer": true,
    "include_raw_content": false,
    "max_results": 5,
    "timeout": 30
  },
  "usage_limits": {
    "requests_per_minute": 10,
    "requests_per_hour": 100,
    "max_query_length": 500,
    "daily_limit": 1000
  },
  "prompts": {
    "when_to_use": "Use this tool when you need current information...",
    "how_to_use": "Provide a clear, specific search query...",
    "system_addition": "You have access to real-time web search..."
  },
  "source": "ecosystem",
  "inherited_from": null
}
```

#### Get API Key
```http
GET /api/ecosystems/{ecosystem_id}/api-keys/{key_name}
```

**Response:**
```json
{
  "key_name": "TAVILY_API_KEY",
  "value": "tavily_api_key_here",
  "source": "ecosystem",
  "inherited_from": null
}
```

#### Update API Key
```http
PUT /api/ecosystems/{ecosystem_id}/api-keys/{key_name}
```

**Request Body:**
```json
{
  "value": "new_api_key_value"
}
```

## Admin Endpoints

### System Health

#### Get System Health
```http
GET /api/admin/system-health
```

**Response:**
```json
{
  "status": "healthy",
  "timestamp": "2024-01-01T00:00:00Z",
  "metrics": {
    "cpu_usage": 45.2,
    "memory_usage": 67.8,
    "disk_usage": 23.4,
    "network_usage": 12.1,
    "database_connections": 5,
    "active_conversations": 15
  },
  "alerts": []
}
```

#### Get System Monitoring
```http
GET /api/admin/system-monitoring
```

**Response:**
```json
{
  "system_metrics": {
    "cpu": {
      "usage_percent": 45.2,
      "count": 8,
      "frequency": 2400
    },
    "memory": {
      "total": 16777216,
      "available": 8388608,
      "used": 8388608,
      "percent": 50.0
    },
    "disk": {
      "total": 1000000000,
      "used": 250000000,
      "free": 750000000,
      "percent": 25.0
    },
    "network": {
      "bytes_sent": 1024000,
      "bytes_recv": 2048000,
      "packets_sent": 1000,
      "packets_recv": 2000
    }
  },
  "application_metrics": {
    "active_users": 25,
    "active_conversations": 15,
    "total_requests": 1000,
    "average_response_time": 250
  }
}
```

### Task Scheduler

#### Get Scheduled Tasks
```http
GET /api/admin/scheduler/tasks
```

**Response:**
```json
{
  "tasks": [
    {
      "id": "collect_analytics",
      "name": "Collect Analytics",
      "func": "modules.analytics_collector.collect_platform_analytics",
      "schedule": "0 */5 * * * *",
      "next_run": "2024-01-01T00:05:00Z",
      "status": "running",
      "last_run": "2024-01-01T00:00:00Z",
      "last_result": "success"
    }
  ]
}
```

#### Start Task
```http
POST /api/admin/scheduler/tasks/{task_id}/start
```

**Response:**
```json
{
  "message": "Task started successfully",
  "task_id": "collect_analytics",
  "next_run": "2024-01-01T00:00:30Z"
}
```

#### Pause Task
```http
POST /api/admin/scheduler/tasks/{task_id}/pause
```

**Response:**
```json
{
  "message": "Task paused successfully",
  "task_id": "collect_analytics"
}
```

#### Resume Task
```http
POST /api/admin/scheduler/tasks/{task_id}/resume
```

**Response:**
```json
{
  "message": "Task resumed successfully",
  "task_id": "collect_analytics"
}
```

## Error Responses

### Standard Error Format
```json
{
  "detail": "Error message",
  "error_code": "ERROR_CODE",
  "timestamp": "2024-01-01T00:00:00Z"
}
```

### Common Error Codes

#### Authentication Errors
- `INVALID_CREDENTIALS`: Invalid email or password
- `TOKEN_EXPIRED`: JWT token has expired
- `INVALID_TOKEN`: Invalid or malformed JWT token
- `INSUFFICIENT_PERMISSIONS`: User lacks required permissions

#### Validation Errors
- `VALIDATION_ERROR`: Request body validation failed
- `INVALID_JSON`: Invalid JSON format in request
- `MISSING_REQUIRED_FIELD`: Required field is missing
- `INVALID_TOOL_CONFIG`: Invalid tool configuration

#### System Errors
- `INTERNAL_SERVER_ERROR`: Unexpected server error
- `DATABASE_ERROR`: Database operation failed
- `EXTERNAL_API_ERROR`: External API call failed
- `TOOL_EXECUTION_ERROR`: Tool execution failed

#### Resource Errors
- `RESOURCE_NOT_FOUND`: Requested resource not found
- `RESOURCE_ALREADY_EXISTS`: Resource already exists
- `RESOURCE_IN_USE`: Resource is currently in use
- `RESOURCE_LIMIT_EXCEEDED`: Resource limit exceeded

### Error Response Examples

#### Validation Error
```json
{
  "detail": "Request validation failed",
  "error_code": "VALIDATION_ERROR",
  "timestamp": "2024-01-01T00:00:00Z",
  "errors": [
    {
      "field": "config_data",
      "message": "Invalid JSON format"
    },
    {
      "field": "usage_limits.requests_per_minute",
      "message": "Must be a positive integer"
    }
  ]
}
```

#### Permission Error
```json
{
  "detail": "Insufficient permissions to access this resource",
  "error_code": "INSUFFICIENT_PERMISSIONS",
  "timestamp": "2024-01-01T00:00:00Z",
  "required_role": "admin",
  "user_role": "user"
}
```

#### Tool Execution Error
```json
{
  "detail": "Tool execution failed",
  "error_code": "TOOL_EXECUTION_ERROR",
  "timestamp": "2024-01-01T00:00:00Z",
  "tool_id": "tavily_search_tool",
  "error_type": "API_ERROR",
  "error_message": "Invalid API key provided"
}
```

## Rate Limiting

### Rate Limit Headers
```
X-RateLimit-Limit: 100
X-RateLimit-Remaining: 95
X-RateLimit-Reset: 1640995200
```

### Rate Limit Responses
```json
{
  "detail": "Rate limit exceeded",
  "error_code": "RATE_LIMIT_EXCEEDED",
  "timestamp": "2024-01-01T00:00:00Z",
  "retry_after": 60
}
```

## WebSocket Endpoints

### Chat Streaming
```http
WS /api/conversations/{conversation_id}/stream
```

**Message Format:**
```json
{
  "type": "message",
  "sender": "assistant",
  "content": "Streaming response content...",
  "timestamp": "2024-01-01T00:00:00Z"
}
```

**Control Messages:**
```json
{
  "type": "start",
  "conversation_id": 1
}
```

```json
{
  "type": "end",
  "conversation_id": 1,
  "total_tokens": 150,
  "cost": 0.0025
}
```

## Data Import Endpoints

### Import Data
```http
POST /api/admin/import/data
```

**Request Body:**
```json
{
  "import_type": "complete",
  "include_test_data": true,
  "ecosystems": ["admin", "laborforge"],
  "overwrite_existing": false
}
```

**Response:**
```json
{
  "message": "Data import completed successfully",
  "import_results": {
    "ecosystems": 2,
    "users": 5,
    "agents": 8,
    "tool_configs": 12
  },
  "import_time": 15.5
}
```

### Get Import Status
```http
GET /api/admin/import/status
```

**Response:**
```json
{
  "last_import": "2024-01-01T00:00:00Z",
  "import_status": "completed",
  "import_results": {
    "ecosystems": 2,
    "users": 5,
    "agents": 8,
    "tool_configs": 12
  },
  "errors": []
}
```

## Testing Endpoints

### Health Check
```http
GET /api/health
```

**Response:**
```json
{
  "status": "healthy",
  "timestamp": "2024-01-01T00:00:00Z",
  "version": "1.0.0",
  "environment": "development"
}
```

### Test Tool Configuration
```http
POST /api/test/tool-config
```

**Request Body:**
```json
{
  "tool_name": "tavily_search_tool",
  "config_data": {
    "search_depth": "basic",
    "max_results": 5
  },
  "test_input": "test search query"
}
```

**Response:**
```json
{
  "success": true,
  "result": "Test search results...",
  "execution_time": 1.25,
  "config_valid": true,
  "api_key_valid": true
}
```

## SDK Examples

### Python SDK
```python
import requests

class LaborForgeAPI:
    def __init__(self, base_url, api_key):
        self.base_url = base_url
        self.headers = {"Authorization": f"Bearer {api_key}"}
    
    def get_tools(self, ecosystem_slug):
        response = requests.get(
            f"{self.base_url}/api/ecosystems/{ecosystem_slug}/tools",
            headers=self.headers
        )
        return response.json()
    
    def update_tool_config(self, ecosystem_slug, tool_id, config):
        response = requests.put(
            f"{self.base_url}/api/ecosystems/{ecosystem_slug}/tools/{tool_id}/config",
            headers=self.headers,
            json=config
        )
        return response.json()
    
    def test_tool(self, ecosystem_slug, tool_id, test_input):
        response = requests.post(
            f"{self.base_url}/api/ecosystems/{ecosystem_slug}/tools/{tool_id}/test",
            headers=self.headers,
            json={"test_input": test_input}
        )
        return response.json()
```

### JavaScript SDK
```javascript
class LaborForgeAPI {
    constructor(baseUrl, apiKey) {
        this.baseUrl = baseUrl;
        this.headers = {
            'Authorization': `Bearer ${apiKey}`,
            'Content-Type': 'application/json'
        };
    }
    
    async getTools(ecosystemSlug) {
        const response = await fetch(
            `${this.baseUrl}/api/ecosystems/${ecosystemSlug}/tools`,
            { headers: this.headers }
        );
        return response.json();
    }
    
    async updateToolConfig(ecosystemSlug, toolId, config) {
        const response = await fetch(
            `${this.baseUrl}/api/ecosystems/${ecosystemSlug}/tools/${toolId}/config`,
            {
                method: 'PUT',
                headers: this.headers,
                body: JSON.stringify(config)
            }
        );
        return response.json();
    }
    
    async testTool(ecosystemSlug, toolId, testInput) {
        const response = await fetch(
            `${this.baseUrl}/api/ecosystems/${ecosystemSlug}/tools/${toolId}/test`,
            {
                method: 'POST',
                headers: this.headers,
                body: JSON.stringify({ test_input: testInput })
            }
        );
        return response.json();
    }
}
```

## Best Practices

### 1. Error Handling
- Always check for error responses
- Implement retry logic for transient errors
- Handle rate limiting gracefully
- Log errors for debugging

### 2. Authentication
- Store tokens securely
- Implement token refresh logic
- Handle authentication errors gracefully
- Use HTTPS in production

### 3. Performance
- Use pagination for large datasets
- Implement caching where appropriate
- Monitor API response times
- Use WebSocket for real-time features

### 4. Security
- Validate all inputs
- Sanitize user data
- Use HTTPS for all communications
- Implement proper access controls

This comprehensive API documentation provides all the information needed to integrate with the LaborForge platform, including the new tool management and cascading configuration features. 