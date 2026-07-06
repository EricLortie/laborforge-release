# Provider Factory Module

## Overview

The `modules/providers/factory.py` module provides a factory pattern implementation for creating and managing LLM (Large Language Model) clients across different providers. It handles dynamic provider instantiation, ecosystem-specific API key management, and configuration management for various LLM providers.

## Purpose

This module handles:
- Dynamic LLM client creation based on provider type
- Ecosystem-specific API key management and retrieval
- Provider configuration and customization
- Provider registry integration
- Multi-tenant provider access control
- Provider health and availability management

## Key Components

### 1. Provider Factory Function

#### `get_llm_client(provider: str, cfg: Dict[str, Any], ecosystem_id: int = 1) -> BaseLLMClient`
**Purpose**: Main factory function for creating LLM clients.

**Parameters**:
- `provider`: Provider name (e.g., "openai", "anthropic", "gemini")
- `cfg`: Configuration dictionary containing provider settings
- `ecosystem_id`: Target ecosystem ID (defaults to 1 for admin ecosystem)

**Returns**: Configured `BaseLLMClient` instance

**Key Features**:
- Dynamic provider instantiation
- Ecosystem-specific API key retrieval
- Custom endpoint and configuration support
- Provider availability validation
- Error handling and fallback mechanisms

### 2. Provider Configuration Management

#### Configuration Sources
1. **Provider Registry**: Default provider configurations
2. **Ecosystem API Keys**: Ecosystem-specific API keys and custom configurations
3. **Settings Configuration**: Global provider settings and overrides
4. **Custom Endpoints**: Ecosystem-specific endpoint customizations

#### Configuration Hierarchy
```
Ecosystem API Key Config > Settings Config > Provider Registry Defaults
```

### 3. API Key Management

#### Ecosystem API Key Integration
**Purpose**: Retrieve and manage API keys per ecosystem.

**Features**:
- Ecosystem-specific API key storage
- Custom endpoint configuration
- Custom provider configuration
- API key validation and testing
- Secure key management

#### API Key Retrieval Process
```python
def get_api_key(ecosystem_id: int, provider: str):
    # 1. Query ecosystem API key table
    api_key_record = db.query(EcosystemAPIKey).filter(
        EcosystemAPIKey.ecosystem_id == ecosystem_id,
        EcosystemAPIKey.provider == provider,
        EcosystemAPIKey.is_active == True
    ).first()
    
    # 2. Return API key if found
    if api_key_record:
        return api_key_record.api_key
    
    # 3. Fall back to default ecosystem (1)
    if ecosystem_id != 1:
        return get_api_key(1, provider)
    
    # 4. Raise error if no key found
    raise ValueError(f"No API key found for provider {provider}")
```

## Supported Providers

### 1. OpenAI
**Provider Name**: `openai`
**Configuration**:
- API key from ecosystem
- Custom endpoint support
- Model selection
- Temperature and other parameters

**Example Usage**:
```python
client = get_llm_client("openai", config, ecosystem_id=1)
response = client.generate("Hello, world!")
```

### 2. Anthropic
**Provider Name**: `anthropic`
**Configuration**:
- API key from ecosystem
- Custom endpoint support
- Model selection (Claude variants)
- Safety parameters

**Example Usage**:
```python
client = get_llm_client("anthropic", config, ecosystem_id=1)
response = client.generate("Hello, world!")
```

### 3. Google Gemini
**Provider Name**: `gemini`
**Configuration**:
- API key from ecosystem
- Custom endpoint support
- Model selection (Gemini variants)
- Safety settings

**Example Usage**:
```python
client = get_llm_client("gemini", config, ecosystem_id=1)
response = client.generate("Hello, world!")
```

### 4. Mistral
**Provider Name**: `mistral`
**Configuration**:
- API key from ecosystem
- Custom endpoint support
- Model selection
- Temperature and other parameters

### 5. Hugging Face
**Provider Name**: `huggingface`
**Configuration**:
- API key from ecosystem
- Custom endpoint support
- Model selection
- Inference parameters

### 6. Ollama
**Provider Name**: `ollama`
**Configuration**:
- Custom endpoint (local Ollama instance)
- Model selection
- Local inference parameters

### 7. OpenRouter
**Provider Name**: `openrouter`
**Configuration**:
- API key from ecosystem
- Model selection from OpenRouter catalog
- Custom parameters

## Configuration Management

### 1. Provider Registry Integration

#### Registry Lookup
```python
def get_provider_config(provider: str):
    # Get provider configuration from registry
    provider_config = provider_registry.get_provider_config(provider)
    if not provider_config:
        raise ValueError(f"Provider {provider} is not supported")
    return provider_config
```

#### Configuration Structure
```python
provider_config = {
    "name": "openai",
    "display_name": "OpenAI",
    "config_data": {
        "base_url": "https://api.openai.com/v1",
        "models": ["gpt-4", "gpt-3.5-turbo"],
        "default_model": "gpt-4",
        "capabilities": ["chat", "completion", "embedding"]
    }
}
```

### 2. Ecosystem-Specific Configuration

#### Custom Endpoints
```python
# Ecosystem can override default endpoint
custom_endpoint = "https://custom-openai.example.com/v1"
```

#### Custom Configuration
```python
# Ecosystem can provide custom configuration
custom_config = {
    "temperature": 0.7,
    "max_tokens": 2000,
    "timeout": 30
}
```

### 3. Settings Configuration

#### Provider Settings
```python
providers_config = {
    "openai": {
        "enabled": True,
        "default_model": "gpt-4",
        "max_retries": 3,
        "timeout": 30
    },
    "anthropic": {
        "enabled": True,
        "default_model": "claude-3-sonnet",
        "max_retries": 3,
        "timeout": 30
    }
}
```

## Error Handling

### 1. Provider Not Found
```python
try:
    client = get_llm_client("unsupported_provider", config)
except ValueError as e:
    print(f"Provider error: {e}")
    # Handle unsupported provider
```

### 2. API Key Not Found
```python
try:
    client = get_llm_client("openai", config, ecosystem_id=999)
except ValueError as e:
    print(f"API key error: {e}")
    # Handle missing API key
```

### 3. Provider Disabled
```python
try:
    client = get_llm_client("disabled_provider", config)
except RuntimeError as e:
    print(f"Provider disabled: {e}")
    # Handle disabled provider
```

### 4. Configuration Error
```python
try:
    client = get_llm_client("openai", invalid_config)
except Exception as e:
    print(f"Configuration error: {e}")
    # Handle configuration error
```

## Usage Examples

### 1. Basic Provider Usage
```python
from modules.providers.factory import get_llm_client

# Get OpenAI client for ecosystem 1
config = {"providers_config": {"openai": {"enabled": True}}}
client = get_llm_client("openai", config, ecosystem_id=1)

# Generate response
response = client.generate("What is the capital of France?")
print(response)
```

### 2. Multi-Provider Usage
```python
# Try multiple providers with fallback
providers = ["openai", "anthropic", "gemini"]
config = {"providers_config": {}}

for provider in providers:
    try:
        client = get_llm_client(provider, config, ecosystem_id=1)
        response = client.generate("Hello, world!")
        print(f"Success with {provider}: {response}")
        break
    except Exception as e:
        print(f"Failed with {provider}: {e}")
        continue
```

### 3. Custom Configuration
```python
# Use custom endpoint and configuration
config = {
    "providers_config": {
        "openai": {
            "enabled": True,
            "default_model": "gpt-4",
            "temperature": 0.7
        }
    }
}

client = get_llm_client("openai", config, ecosystem_id=1)
response = client.generate(
    "Write a short story",
    temperature=0.8,
    max_tokens=500
)
```

### 4. Ecosystem-Specific Usage
```python
# Use different providers for different ecosystems
ecosystem_configs = {
    1: "openai",      # Admin ecosystem uses OpenAI
    2: "anthropic",   # LaborForge ecosystem uses Anthropic
    3: "gemini"       # Sonder ecosystem uses Gemini
}

for ecosystem_id, provider in ecosystem_configs.items():
    try:
        client = get_llm_client(provider, config, ecosystem_id=ecosystem_id)
        response = client.generate(f"Hello from ecosystem {ecosystem_id}")
        print(f"Ecosystem {ecosystem_id}: {response}")
    except Exception as e:
        print(f"Ecosystem {ecosystem_id} failed: {e}")
```

## Dependencies

### External Libraries
- `typing`: Type hints and annotations
- `sqlalchemy`: Database ORM for API key management

### Internal Modules
- `modules.providers.base`: Base LLM client interface
- `modules.ecosystem_api_keys`: API key management
- `modules.providers.registry`: Provider registry
- `modules.database`: Database connection
- `modules.models`: Database models

## Performance Considerations

### 1. Client Caching
- Implement client caching to avoid repeated instantiation
- Cache clients per ecosystem and provider combination
- Implement cache invalidation on configuration changes

### 2. API Key Caching
- Cache API keys to avoid database queries
- Implement secure key caching with expiration
- Use connection pooling for database operations

### 3. Provider Health Monitoring
- Monitor provider availability and response times
- Implement circuit breaker pattern for failing providers
- Use health checks to validate provider status

## Security Considerations

### 1. API Key Security
- Store API keys securely in database
- Use encryption for sensitive configuration data
- Implement key rotation and expiration policies

### 2. Access Control
- Validate ecosystem access to providers
- Implement provider-specific permissions
- Audit provider usage and access patterns

### 3. Configuration Security
- Validate configuration data before use
- Sanitize custom endpoints and configurations
- Implement configuration change auditing

## Testing

### Unit Tests
- Test provider instantiation for all supported providers
- Test API key retrieval and validation
- Test configuration merging and override logic
- Test error handling and fallback mechanisms

### Integration Tests
- Test end-to-end provider usage
- Test multi-ecosystem provider access
- Test custom configuration scenarios
- Test provider failover and recovery

### Security Tests
- Test API key security and access control
- Test configuration validation and sanitization
- Test provider isolation and access control
- Test audit logging and monitoring

## Maintenance

### Regular Tasks
- Monitor provider availability and performance
- Update provider configurations and capabilities
- Review and rotate API keys
- Update provider registry with new providers

### Monitoring
- Track provider usage and performance metrics
- Monitor API key usage and expiration
- Alert on provider failures and issues
- Monitor configuration changes and impacts

## Future Enhancements

### Planned Features
- Provider load balancing and failover
- Advanced provider health monitoring
- Provider usage analytics and reporting
- Dynamic provider scaling and optimization

### Performance Improvements
- Advanced client caching strategies
- Provider connection pooling
- Asynchronous provider operations
- Real-time provider health monitoring
