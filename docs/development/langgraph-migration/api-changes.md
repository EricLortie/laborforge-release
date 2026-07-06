# LangGraph Migration: API Changes

## Overview

This document details all the changes to the API endpoints, request/response formats, and integration points required for the LangGraph migration. The changes are significant but designed to maintain backward compatibility where possible.

## 🔄 API Endpoint Changes

### Current vs. New Endpoints

| Current Endpoint | New Endpoint | Changes | Migration Required |
|------------------|--------------|---------|-------------------|
| `POST /conversations/{id}/messages` | `POST /conversations/{id}/messages` | **Complete rewrite** | ✅ Yes |
| `POST /conversations/{id}/messages/stream` | `POST /conversations/{id}/messages/stream` | **Complete rewrite** | ✅ Yes |
| `GET /conversations/{id}` | `GET /conversations/{id}` | **Minor changes** | ⚠️ Partial |
| `POST /agents` | `POST /agents` | **Minor changes** | ⚠️ Partial |
| `GET /agents/{id}` | `GET /agents/{id}` | **Minor changes** | ⚠️ Partial |

## 📡 New Conversation Endpoints

### 1. Send Message (Non-Streaming)

#### Current Endpoint
```http
POST /conversations/{conversation_id}/messages
Content-Type: application/json

{
  "content": "Hello, how are you?",
  "content_type": "text",
  "metadata": {}
}
```

#### New Endpoint
```http
POST /conversations/{conversation_id}/messages
Content-Type: application/json

{
  "content": "Hello, how are you?",
  "content_type": "text",
  "metadata": {},
  "stream": false,
  "agent_config": {
    "temperature": 0.7,
    "max_iterations": 10,
    "tool_timeout": 30
  }
}
```

#### Response Changes
```json
// Current Response
{
  "id": 123,
  "conversation_id": 456,
  "sender": "agent",
  "content": "I'm doing well, thank you!",
  "content_type": "text",
  "role": "assistant",
  "created_at": "2025-08-20T20:00:00Z"
}

// New Response
{
  "id": 123,
  "conversation_id": 456,
  "sender": "agent",
  "content": "I'm doing well, thank you!",
  "content_type": "text",
  "role": "assistant",
  "created_at": "2025-08-20T20:00:00Z",
  "metadata": {
    "agent_id": 789,
    "model_used": "gemini-1.5-flash",
    "provider_used": "gemini",
    "tokens_used": 45,
    "execution_time_ms": 1250,
    "tools_used": [],
    "iteration_count": 1,
    "final_state": "completed"
  }
}
```

### 2. Send Message (Streaming)

#### Current Endpoint
```http
POST /conversations/{conversation_id}/messages/stream
Content-Type: application/json

{
  "content": "Hello, how are you?",
  "content_type": "text",
  "metadata": {}
}
```

#### New Endpoint
```http
POST /conversations/{conversation_id}/messages/stream
Content-Type: application/json

{
  "content": "Hello, how are you?",
  "content_type": "text",
  "metadata": {},
  "agent_config": {
    "temperature": 0.7,
    "max_iterations": 10,
    "tool_timeout": 30
  }
}
```

#### Streaming Response Changes

**Current Streaming Format:**
```
data: {"type": "content", "content": "H"}
data: {"type": "content", "content": "e"}
data: {"type": "content", "content": "l"}
data: {"type": "content", "content": "l"}
data: {"type": "content", "content": "o"}
data: {"type": "content", "content": "!"}
```

**New Streaming Format:**
```json
data: {"type": "content", "content": "H", "timestamp": "2025-08-20T20:00:00.123Z", "chunk_id": 1}
data: {"type": "content", "content": "e", "timestamp": "2025-08-20T20:00:00.124Z", "chunk_id": 2}
data: {"type": "content", "content": "l", "timestamp": "2025-08-20T20:00:00.125Z", "chunk_id": 3}
data: {"type": "content", "content": "l", "timestamp": "2025-08-20T20:00:00.126Z", "chunk_id": 4}
data: {"type": "content", "content": "o", "timestamp": "2025-08-20T20:00:00.127Z", "chunk_id": 5}
data: {"type": "content", "content": "!", "timestamp": "2025-08-20T20:00:00.128Z", "chunk_id": 6}
data: {"type": "complete", "metadata": {"final_length": 6, "execution_time_ms": 1250}}
```

### 3. New Streaming Event Types

#### Content Events
```json
{
  "type": "content",
  "content": "Hello!",
  "timestamp": "2025-08-20T20:00:00.123Z",
  "chunk_id": 1,
  "metadata": {
    "agent_id": 789,
    "model_used": "gemini-1.5-flash"
  }
}
```

#### Tool Execution Events
```json
{
  "type": "tool_start",
  "tool_name": "tavily_search_tool",
  "timestamp": "2025-08-20T20:00:00.200Z",
  "input": {"query": "latest AI news"},
  "metadata": {
    "tool_id": "tavily_search_tool",
    "ecosystem_id": 1
  }
}

{
  "type": "tool_result",
  "tool_name": "tavily_search_tool",
  "timestamp": "2025-08-20T20:00:00.800Z",
  "result": "Found 5 articles about AI...",
  "execution_time_ms": 600,
  "metadata": {
    "tool_id": "tavily_search_tool",
    "success": true
  }
}
```

#### State Events
```json
{
  "type": "state_update",
  "state": "thinking",
  "timestamp": "2025-08-20T20:00:00.100Z",
  "metadata": {
    "iteration": 1,
    "max_iterations": 10
  }
}

{
  "type": "state_update",
  "state": "tool_execution",
  "timestamp": "2025-08-20T20:00:00.200Z",
  "metadata": {
    "tool_name": "tavily_search_tool",
    "iteration": 1
  }
}
```

#### Error Events
```json
{
  "type": "error",
  "error": "Tool execution failed",
  "error_code": "TOOL_EXECUTION_ERROR",
  "timestamp": "2025-08-20T20:00:00.500Z",
  "metadata": {
    "tool_name": "tavily_search_tool",
    "error_details": "API rate limit exceeded"
  }
}
```

## 🔧 New Agent Management Endpoints

### 1. Create LangGraph Agent

```http
POST /agents/langgraph
Content-Type: application/json

{
  "name": "Research Assistant",
  "type": "tool_using",
  "personality": "You are a helpful research assistant...",
  "tools": ["tavily_search_tool", "wikipedia_tool"],
  "ecosystem_id": 1,
  "config": {
    "temperature": 0.7,
    "max_iterations": 15,
    "tool_timeout": 30,
    "memory_window": 20,
    "response_format": "markdown"
  }
}
```

### 2. Update Agent Configuration

```http
PUT /agents/{agent_id}/langgraph
Content-Type: application/json

{
  "config": {
    "temperature": 0.8,
    "max_iterations": 20,
    "tool_timeout": 45
  }
}
```

### 3. Get Agent Capabilities

```http
GET /agents/{agent_id}/capabilities
```

**Response:**
```json
{
  "agent_id": 789,
  "type": "tool_using",
  "capabilities": {
    "tools": [
      {
        "name": "tavily_search_tool",
        "description": "Search the web for current information",
        "schema": {...},
        "status": "enabled"
      }
    ],
    "memory": {
      "type": "conversation",
      "max_messages": 20,
      "persistence": "checkpoint"
    },
    "execution": {
      "max_iterations": 15,
      "tool_timeout": 30,
      "streaming": true
    }
  }
}
```

## 📊 New Monitoring Endpoints

### 1. Agent Performance Metrics

```http
GET /agents/{agent_id}/metrics
Query Parameters:
- start_time: ISO timestamp
- end_time: ISO timestamp
- granularity: 1m, 5m, 1h, 1d
```

**Response:**
```json
{
  "agent_id": 789,
  "period": {
    "start": "2025-08-20T00:00:00Z",
    "end": "2025-08-20T23:59:59Z"
  },
  "metrics": {
    "total_requests": 1250,
    "successful_requests": 1198,
    "failed_requests": 52,
    "average_response_time_ms": 1450,
    "p95_response_time_ms": 3200,
    "tool_execution_count": 3420,
    "tool_success_rate": 0.987,
    "memory_usage_mb": 45.2
  }
}
```

### 2. Conversation State

```http
GET /conversations/{conversation_id}/state
```

**Response:**
```json
{
  "conversation_id": 456,
  "current_state": "agent_thinking",
  "iteration": 2,
  "max_iterations": 10,
  "messages_count": 8,
  "tools_used": [
    {
      "name": "tavily_search_tool",
      "execution_count": 1,
      "last_used": "2025-08-20T20:00:00.800Z"
    }
  ],
  "memory_summary": "Conversation has 8 messages, 2 tool executions",
  "execution_time_ms": 1250,
  "estimated_completion_ms": 500
}
```

## 🔄 Migration Strategy

### Phase 1: Parallel Implementation
- **Keep existing endpoints** working
- **Add new LangGraph endpoints** alongside
- **Use feature flags** to switch between implementations
- **Monitor both systems** for comparison

### Phase 2: Gradual Migration
- **Migrate conversations** to new system one by one
- **Update frontend** to use new endpoints
- **Maintain backward compatibility** for existing conversations
- **Validate functionality** before full migration

### Phase 3: Complete Migration
- **Remove old endpoints** after validation
- **Clean up old code** and dependencies
- **Update documentation** and monitoring
- **Performance optimization** and tuning

## 📋 Frontend Integration Changes

### 1. Streaming Response Handling

**Current Frontend Code:**
```javascript
const response = await fetch('/conversations/123/messages/stream', {
  method: 'POST',
  body: JSON.stringify({ content: 'Hello' })
});

const reader = response.body.getReader();
while (true) {
  const { done, value } = await reader.read();
  if (done) break;
  
  const chunk = new TextDecoder().decode(value);
  const lines = chunk.split('\n');
  
  for (const line of lines) {
    if (line.startsWith('data: ')) {
      const data = JSON.parse(line.slice(6));
      if (data.type === 'content') {
        appendContent(data.content);
      }
    }
  }
}
```

**New Frontend Code:**
```javascript
const response = await fetch('/conversations/123/messages/stream', {
  method: 'POST',
  body: JSON.stringify({ 
    content: 'Hello',
    agent_config: { temperature: 0.7 }
  })
});

const reader = response.body.getReader();
while (true) {
  const { done, value } = await reader.read();
  if (done) break;
  
  const chunk = new TextDecoder().decode(value);
  const lines = chunk.split('\n');
  
  for (const line of lines) {
    if (line.startsWith('data: ')) {
      const data = JSON.parse(line.slice(6));
      
      switch (data.type) {
        case 'content':
          appendContent(data.content);
          break;
        case 'tool_start':
          showToolExecution(data.tool_name);
          break;
        case 'tool_result':
          showToolResult(data.tool_name, data.result);
          break;
        case 'state_update':
          updateExecutionState(data.state);
          break;
        case 'error':
          showError(data.error);
          break;
        case 'complete':
          finalizeResponse(data.metadata);
          break;
      }
    }
  }
}
```

### 2. Agent Configuration

**Current Frontend Code:**
```javascript
const agent = await fetch('/agents/123').then(r => r.json());
console.log(agent.name, agent.persona);
```

**New Frontend Code:**
```javascript
const agent = await fetch('/agents/123').then(r => r.json());
const capabilities = await fetch('/agents/123/capabilities').then(r => r.json());

console.log(agent.name, agent.persona);
console.log('Tools:', capabilities.capabilities.tools);
console.log('Memory:', capabilities.capabilities.memory);
```

## 🧪 Testing Requirements

### 1. API Compatibility Testing
- **Request format validation** for all endpoints
- **Response format validation** for all endpoints
- **Error handling validation** for all scenarios
- **Performance testing** for response times

### 2. Frontend Integration Testing
- **Streaming response handling** with new event types
- **Tool execution visualization** in real-time
- **State management** updates and persistence
- **Error handling** and user feedback

### 3. End-to-End Testing
- **Complete conversation flow** with tools
- **Multi-turn conversations** with memory
- **Error scenarios** and recovery
- **Performance under load** testing

## 📊 Monitoring & Observability

### 1. New Metrics
- **Agent execution time** by type and configuration
- **Tool execution performance** by tool and ecosystem
- **Memory usage** and persistence performance
- **Streaming response** latency and throughput

### 2. New Alerts
- **High error rates** in agent execution
- **Slow response times** for conversations
- **Tool execution failures** and timeouts
- **Memory usage** exceeding thresholds

### 3. New Dashboards
- **Agent performance** overview and trends
- **Tool usage** statistics and performance
- **Conversation flow** analysis and optimization
- **System health** and resource utilization

## 🚨 Breaking Changes

### 1. Streaming Response Format
- **New event types** for tool execution and state updates
- **Additional metadata** in each chunk
- **New completion event** for response finalization

### 2. Response Metadata
- **Additional fields** for execution details
- **Tool usage information** in responses
- **Performance metrics** in streaming responses

### 3. Error Handling
- **New error types** for tool execution failures
- **Enhanced error context** for debugging
- **Recovery mechanisms** for failed tool executions

## 🔄 Rollback Plan

### 1. Feature Flags
- **Maintain both implementations** during migration
- **Use configuration** to switch between systems
- **Quick rollback** capability if issues arise

### 2. Data Compatibility
- **Preserve conversation data** in both formats
- **Migration scripts** for data transformation
- **Backward compatibility** for existing conversations

### 3. Monitoring
- **Real-time monitoring** of both systems
- **Performance comparison** during migration
- **User experience tracking** throughout process

## 📈 Success Metrics

### 1. Technical Metrics
- **API response times** ≤ existing system
- **Streaming performance** ≥ existing system
- **Error rates** ≤ existing system
- **Tool execution success** ≥ 99%

### 2. User Experience Metrics
- **Conversation completion rate** ≥ existing system
- **Tool usage success rate** ≥ 95%
- **Response quality** ≥ existing system
- **User satisfaction** ≥ existing system

### 3. System Metrics
- **Uptime** ≥ 99.9%
- **Scalability** supports planned growth
- **Maintainability** improved over existing system
- **Performance** optimized for production use

## 🔍 Next Steps

1. **Review API changes** and provide feedback
2. **Approve endpoint modifications** and response formats
3. **Plan frontend integration** changes
4. **Set up testing environment** for new endpoints
5. **Begin implementation** of new API structure 