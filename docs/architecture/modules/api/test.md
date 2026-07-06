# Test API

## Overview

The Test API provides endpoints for testing LangChain integration and system functionality. This module enables developers and administrators to verify that LangChain components are properly installed and functioning, test memory systems, and validate core system capabilities.

## Key Features

- **LangChain Integration Testing**: Verify LangChain modules and providers
- **Memory System Testing**: Test memory storage and retrieval
- **Provider Testing**: Test various LLM providers and their capabilities
- **System Health Checks**: Validate core system functionality
- **Import Validation**: Verify that required modules can be imported

## API Endpoints

### LangChain Integration Tests

#### `GET /test/langchain/imports`
Test that LangChain modules can be imported successfully.

**Response:**
```json
{
  "success": true,
  "message": "LangChain imports successful",
  "version": "0.3.27",
  "providers": ["openai", "anthropic", "ollama", "gemini"]
}
```

**Error Response:**
```json
{
  "success": false,
  "error": "Import failed: No module named 'langchain'"
}
```

#### `GET /test/langchain/memory`
Test LangChain memory system functionality.

**Response:**
```json
{
  "success": true,
  "message": "Memory system test passed",
  "memory_types": ["conversation_buffer", "conversation_summary"],
  "test_results": {
    "buffer_memory": "passed",
    "summary_memory": "passed",
    "retrieval_memory": "passed"
  }
}
```

#### `GET /test/langchain/providers`
Test LangChain provider integrations.

**Response:**
```json
{
  "success": true,
  "message": "Provider tests completed",
  "providers": {
    "openai": {
      "status": "available",
      "models": ["gpt-4", "gpt-3.5-turbo"],
      "test_result": "passed"
    },
    "anthropic": {
      "status": "available",
      "models": ["claude-3-sonnet", "claude-3-haiku"],
      "test_result": "passed"
    },
    "ollama": {
      "status": "available",
      "models": ["llama2", "codellama"],
      "test_result": "passed"
    }
  }
}
```

### System Integration Tests

#### `GET /test/system/embedding`
Test embedding generation functionality.

**Response:**
```json
{
  "success": true,
  "message": "Embedding test passed",
  "embedding_model": "text-embedding-ada-002",
  "embedding_dimension": 1536,
  "test_text": "This is a test sentence",
  "embedding_sample": [0.1, 0.2, 0.3, "..."]
}
```

#### `GET /test/system/vector-store`
Test vector store initialization and operations.

**Response:**
```json
{
  "success": true,
  "message": "Vector store test passed",
  "vector_store_type": "chroma",
  "collection_name": "test_collection",
  "operations": {
    "create_collection": "passed",
    "add_documents": "passed",
    "search_documents": "passed",
    "delete_collection": "passed"
  }
}
```

#### `GET /test/system/agents`
Test agent creation and basic functionality.

**Response:**
```json
{
  "success": true,
  "message": "Agent test passed",
  "agent_id": "test_agent_123",
  "agent_type": "unified_agent",
  "capabilities": ["chat", "tools", "memory"],
  "test_results": {
    "creation": "passed",
    "configuration": "passed",
    "tool_integration": "passed"
  }
}
```

### Provider-Specific Tests

#### `GET /test/providers/openai`
Test OpenAI provider integration.

**Response:**
```json
{
  "success": true,
  "message": "OpenAI provider test passed",
  "provider": "openai",
  "models_available": ["gpt-4", "gpt-3.5-turbo", "text-embedding-ada-002"],
  "api_status": "connected",
  "test_results": {
    "model_listing": "passed",
    "chat_completion": "passed",
    "embedding_generation": "passed"
  }
}
```

#### `GET /test/providers/anthropic`
Test Anthropic provider integration.

**Response:**
```json
{
  "success": true,
  "message": "Anthropic provider test passed",
  "provider": "anthropic",
  "models_available": ["claude-3-sonnet", "claude-3-haiku", "claude-3-opus"],
  "api_status": "connected",
  "test_results": {
    "model_listing": "passed",
    "chat_completion": "passed",
    "message_streaming": "passed"
  }
}
```

#### `GET /test/providers/ollama`
Test Ollama provider integration.

**Response:**
```json
{
  "success": true,
  "message": "Ollama provider test passed",
  "provider": "ollama",
  "models_available": ["llama2", "codellama", "mistral"],
  "api_status": "connected",
  "test_results": {
    "model_listing": "passed",
    "chat_completion": "passed",
    "local_inference": "passed"
  }
}
```

### Comprehensive System Tests

#### `GET /test/system/comprehensive`
Run comprehensive system tests covering all major components.

**Response:**
```json
{
  "success": true,
  "message": "Comprehensive system test completed",
  "test_summary": {
    "total_tests": 15,
    "passed": 14,
    "failed": 1,
    "success_rate": 0.93
  },
  "test_results": {
    "langchain_imports": "passed",
    "provider_connections": "passed",
    "memory_systems": "passed",
    "vector_stores": "passed",
    "agent_creation": "passed",
    "tool_integration": "passed",
    "embedding_generation": "passed",
    "conversation_flow": "passed",
    "error_handling": "passed",
    "authentication": "passed",
    "database_connections": "passed",
    "file_storage": "passed",
    "scheduling": "passed",
    "analytics": "passed",
    "api_endpoints": "failed"
  },
  "failed_tests": [
    {
      "test": "api_endpoints",
      "error": "Timeout connecting to API server",
      "suggestion": "Check API server status and configuration"
    }
  ]
}
```

## Test Categories

### Import Tests
Verify that all required modules can be imported:
- LangChain core modules
- Provider-specific modules
- Custom LaborForge modules
- Database and utility modules

### Provider Tests
Test integration with various LLM providers:
- **OpenAI**: GPT models and embeddings
- **Anthropic**: Claude models and streaming
- **Ollama**: Local model inference
- **Google**: Gemini models and capabilities

### Memory Tests
Test memory system functionality:
- **Buffer Memory**: Conversation history storage
- **Summary Memory**: Conversation summarization
- **Retrieval Memory**: Document retrieval and search
- **Vector Memory**: Vector-based memory storage

### System Tests
Test core system functionality:
- **Database**: Connection and query execution
- **File Storage**: File upload and retrieval
- **Authentication**: User authentication and authorization
- **Scheduling**: Task scheduling and execution
- **Analytics**: Data collection and reporting

## Usage Examples

### Test LangChain Integration
```python
import requests

# Test LangChain imports
response = requests.get("/test/langchain/imports")
result = response.json()

if result["success"]:
    print(f"LangChain {result['version']} imported successfully")
    print(f"Available providers: {', '.join(result['providers'])}")
else:
    print(f"Import failed: {result['error']}")
```

### Test Provider Connections
```python
import requests

# Test OpenAI provider
response = requests.get("/test/providers/openai")
result = response.json()

if result["success"]:
    print(f"OpenAI provider: {result['api_status']}")
    print(f"Available models: {', '.join(result['models_available'])}")
else:
    print(f"OpenAI test failed: {result['error']}")
```

### Run Comprehensive Tests
```python
import requests

# Run all system tests
response = requests.get("/test/system/comprehensive")
result = response.json()

print(f"Test Summary: {result['test_summary']['passed']}/{result['test_summary']['total_tests']} passed")
print(f"Success Rate: {result['test_summary']['success_rate']:.2%}")

if result["failed_tests"]:
    print("Failed Tests:")
    for test in result["failed_tests"]:
        print(f"  - {test['test']}: {test['error']}")
```

## Error Handling

### Common Error Scenarios

**Import Errors:**
```json
{
  "success": false,
  "error": "Import failed: No module named 'langchain_openai'"
}
```

**Provider Connection Errors:**
```json
{
  "success": false,
  "error": "Provider connection failed: Invalid API key"
}
```

**System Errors:**
```json
{
  "success": false,
  "error": "System test failed: Database connection timeout"
}
```

**Configuration Errors:**
```json
{
  "success": false,
  "error": "Configuration error: Missing required environment variables"
}
```

## Test Configuration

### Environment Variables
Tests require proper configuration of environment variables:
- `OPENAI_API_KEY`: OpenAI API key for testing
- `ANTHROPIC_API_KEY`: Anthropic API key for testing
- `OLLAMA_BASE_URL`: Ollama server URL
- `DATABASE_URL`: Database connection string
- `VECTOR_STORE_URL`: Vector store connection string

### Test Data
Tests use minimal test data to avoid affecting production:
- **Test Models**: Use lightweight models for testing
- **Test Collections**: Use isolated test collections
- **Test Users**: Use test user accounts
- **Test Data**: Use synthetic test data

## Performance Considerations

### Test Execution Time
- **Import Tests**: < 1 second
- **Provider Tests**: 5-10 seconds per provider
- **System Tests**: 10-30 seconds
- **Comprehensive Tests**: 1-2 minutes

### Resource Usage
- Tests use minimal system resources
- No persistent data is created during tests
- Test collections are cleaned up after execution
- Memory usage is optimized for testing

## Security Considerations

### Test Isolation
- Tests run in isolated environments
- No access to production data
- Test API keys are used when available
- No sensitive information is logged

### Access Control
- Test endpoints are accessible to authenticated users
- Some tests may require superuser privileges
- Test results don't expose sensitive configuration
- Error messages are sanitized for security

## Dependencies

- `modules.utils.get_embedding`: Embedding generation utility
- `modules.utils.init_vector_store`: Vector store initialization
- `langchain`: LangChain core library
- `langchain_openai`: OpenAI provider for LangChain
- `langchain_anthropic`: Anthropic provider for LangChain
- `langchain_community.llms.Ollama`: Ollama provider for LangChain
