# Provider Capabilities

## Overview

The Provider Capabilities module defines the capability system for LLM providers in LaborForge. This module provides structured definitions of provider capabilities, a catalog system for managing capabilities, and utilities for capability discovery and validation.

## Key Features

- **Structured Capability Definitions**: Pydantic models for capability specification
- **Capability Catalog**: Centralized catalog for managing provider capabilities
- **Capability Discovery**: Dynamic capability detection and validation
- **Provider Overrides**: Support for capability overrides and customizations
- **Ecosystem Integration**: Ecosystem-specific capability management

## Core Models

### ProviderCapabilities

Pydantic model defining capabilities for a specific provider/model combination.

#### Fields

- **`provider`** (str): Provider name (e.g., "openai", "anthropic")
- **`model`** (str): Model name (e.g., "gpt-4", "claude-3-sonnet")
- **`tool_calling`** (bool, default=False): Supports tool/function calling
- **`function_calling`** (bool, default=False): Supports function execution
- **`vision`** (bool, default=False): Supports image/multimodal input
- **`streaming`** (bool, default=True): Supports streaming responses
- **`temperature_min`** (float, default=0.0): Minimum temperature value
- **`temperature_max`** (float, default=1.0): Maximum temperature value
- **`max_tokens`** (Optional[int]): Maximum token limit
- **`context_window`** (Optional[int]): Context window size
- **`required_params`** (List[str]): Required parameters for the model
- **`optional_params`** (List[str]): Optional parameters for the model
- **`base_url`** (Optional[str]): Base URL for API calls
- **`custom_config`** (Dict[str, Any]): Custom configuration options

#### Example

```python
from modules.providers.capabilities import ProviderCapabilities

# Define GPT-4 capabilities
gpt4_capabilities = ProviderCapabilities(
    provider="openai",
    model="gpt-4",
    tool_calling=True,
    function_calling=True,
    vision=False,
    streaming=True,
    temperature_min=0.0,
    temperature_max=2.0,
    max_tokens=4096,
    context_window=128000,
    required_params=["api_key"],
    optional_params=["temperature", "max_tokens", "top_p"],
    base_url="https://api.openai.com/v1",
    custom_config={
        "supports_json_mode": True,
        "supports_parallel_tool_calls": True
    }
)
```

### CapabilityCatalog

Pydantic model for managing a collection of provider capabilities.

#### Fields

- **`capabilities`** (List[ProviderCapabilities]): List of capability definitions

#### Methods

##### `add(capability: ProviderCapabilities)`
Add a capability to the catalog.

**Parameters:**
- `capability` (ProviderCapabilities): Capability to add

**Example:**
```python
from modules.providers.capabilities import CapabilityCatalog, ProviderCapabilities

catalog = CapabilityCatalog()

# Add OpenAI capabilities
openai_capabilities = ProviderCapabilities(
    provider="openai",
    model="gpt-4",
    tool_calling=True,
    streaming=True
)
catalog.add(openai_capabilities)

# Add Anthropic capabilities
anthropic_capabilities = ProviderCapabilities(
    provider="anthropic", 
    model="claude-3-sonnet",
    tool_calling=True,
    streaming=True
)
catalog.add(anthropic_capabilities)
```

##### `find(provider: str, model: str) -> Optional[Dict[str, Any]]`
Find capabilities for a provider/model combination.

**Parameters:**
- `provider` (str): Provider name
- `model` (str): Model name

**Returns:**
- `Optional[Dict[str, Any]]`: Capability data or None if not found

**Example:**
```python
# Find GPT-4 capabilities
capabilities = catalog.find("openai", "gpt-4")
if capabilities:
    print(f"GPT-4 supports tool calling: {capabilities['tool_calling']}")
    print(f"Max tokens: {capabilities['max_tokens']}")
```

##### `merge_overrides(overrides: List[Dict[str, Any]]) -> CapabilityCatalog`
Merge capability overrides into a new catalog.

**Parameters:**
- `overrides` (List[Dict[str, Any]]): List of capability overrides

**Returns:**
- `CapabilityCatalog`: New catalog with overrides applied

**Example:**
```python
# Define capability overrides
overrides = [
    {
        "provider": "openai",
        "model": "gpt-4",
        "max_tokens": 8192,  # Override max tokens
        "custom_config": {
            "supports_json_mode": True
        }
    }
]

# Create new catalog with overrides
updated_catalog = catalog.merge_overrides(overrides)
```

## Capability Types

### Core Capabilities

#### Tool Calling
- **`tool_calling`** (bool): Supports tool/function calling
- **`function_calling`** (bool): Supports function execution
- **Use Cases**: Agent tool integration, API calls, data processing

#### Vision Support
- **`vision`** (bool): Supports image/multimodal input
- **Use Cases**: Image analysis, document processing, visual question answering

#### Streaming
- **`streaming`** (bool): Supports real-time response streaming
- **Use Cases**: Real-time chat, progressive response generation

### Configuration Capabilities

#### Temperature Control
- **`temperature_min`** (float): Minimum temperature value
- **`temperature_max`** (float): Maximum temperature value
- **Use Cases**: Response creativity control, deterministic vs. creative outputs

#### Token Limits
- **`max_tokens`** (int): Maximum token limit per request
- **`context_window`** (int): Maximum context window size
- **Use Cases**: Response length control, context management

### API Configuration

#### Parameters
- **`required_params`** (List[str]): Required parameters
- **`optional_params`** (List[str]): Optional parameters
- **Use Cases**: API validation, parameter documentation

#### Endpoints
- **`base_url`** (str): Base URL for API calls
- **Use Cases**: Custom endpoints, proxy configurations

## Usage Examples

### Basic Capability Management
```python
from modules.providers.capabilities import CapabilityCatalog, ProviderCapabilities

# Create capability catalog
catalog = CapabilityCatalog()

# Define provider capabilities
openai_gpt4 = ProviderCapabilities(
    provider="openai",
    model="gpt-4",
    tool_calling=True,
    function_calling=True,
    streaming=True,
    max_tokens=4096,
    context_window=128000
)

anthropic_claude = ProviderCapabilities(
    provider="anthropic",
    model="claude-3-sonnet", 
    tool_calling=True,
    function_calling=True,
    streaming=True,
    max_tokens=4096,
    context_window=200000
)

# Add to catalog
catalog.add(openai_gpt4)
catalog.add(anthropic_claude)

# Find capabilities
gpt4_caps = catalog.find("openai", "gpt-4")
claude_caps = catalog.find("anthropic", "claude-3-sonnet")
```

### Capability-Based Model Selection
```python
def select_model_for_task(task_requirements):
    """Select best model based on task requirements."""
    available_models = [
        ("openai", "gpt-4"),
        ("openai", "gpt-3.5-turbo"),
        ("anthropic", "claude-3-sonnet"),
        ("anthropic", "claude-3-haiku")
    ]
    
    for provider, model in available_models:
        capabilities = catalog.find(provider, model)
        if capabilities and meets_requirements(capabilities, task_requirements):
            return provider, model
    
    return None, None

def meets_requirements(capabilities, requirements):
    """Check if capabilities meet task requirements."""
    if requirements.get("tool_calling") and not capabilities.get("tool_calling"):
        return False
    if requirements.get("vision") and not capabilities.get("vision"):
        return False
    if requirements.get("max_tokens") and capabilities.get("max_tokens", 0) < requirements["max_tokens"]:
        return False
    return True

# Usage
provider, model = select_model_for_task({
    "tool_calling": True,
    "max_tokens": 2000
})
```

### Capability Overrides
```python
# Define ecosystem-specific overrides
ecosystem_overrides = [
    {
        "provider": "openai",
        "model": "gpt-4",
        "max_tokens": 8192,  # Increase token limit
        "custom_config": {
            "supports_json_mode": True,
            "supports_parallel_tool_calls": True
        }
    },
    {
        "provider": "anthropic",
        "model": "claude-3-sonnet",
        "temperature_max": 1.5,  # Increase max temperature
        "custom_config": {
            "supports_structured_output": True
        }
    }
]

# Apply overrides
updated_catalog = catalog.merge_overrides(ecosystem_overrides)

# Use updated capabilities
gpt4_caps = updated_catalog.find("openai", "gpt-4")
print(f"Updated max tokens: {gpt4_caps['max_tokens']}")  # 8192
```

### Dynamic Capability Discovery
```python
def discover_provider_capabilities(provider_client):
    """Discover capabilities from provider client."""
    try:
        models = provider_client.list_models()
        capabilities = []
        
        for model_info in models:
            model_name = model_info["name"]
            metadata = provider_client.get_model_metadata(model_name)
            
            capability = ProviderCapabilities(
                provider=provider_client.__class__.__name__.lower(),
                model=model_name,
                tool_calling=metadata.get("tool_calling", False),
                function_calling=metadata.get("function_calling", False),
                vision=metadata.get("vision", False),
                streaming=metadata.get("streaming", True),
                max_tokens=metadata.get("max_tokens"),
                context_window=metadata.get("context_window"),
                custom_config=metadata.get("custom_config", {})
            )
            capabilities.append(capability)
        
        return capabilities
        
    except Exception as e:
        logger.error(f"Failed to discover capabilities: {e}")
        return []

# Usage
openai_client = get_provider_client("openai", api_key="sk-...")
discovered_capabilities = discover_provider_capabilities(openai_client)

for capability in discovered_capabilities:
    catalog.add(capability)
```

## Integration with Provider System

### Provider Registration
Capabilities are integrated with provider registration:

```python
from modules.providers.registry import register_provider
from modules.providers.capabilities import ProviderCapabilities

# Register provider with capabilities
register_provider("openai", "modules.providers.openai:Client")

# Define and register capabilities
openai_capabilities = ProviderCapabilities(
    provider="openai",
    model="gpt-4",
    tool_calling=True,
    streaming=True
)
catalog.add(openai_capabilities)
```

### Capability Validation
```python
def validate_provider_capabilities(provider, model, required_capabilities):
    """Validate that provider supports required capabilities."""
    capabilities = catalog.find(provider, model)
    if not capabilities:
        raise ValueError(f"No capabilities found for {provider}/{model}")
    
    for capability, required in required_capabilities.items():
        if required and not capabilities.get(capability, False):
            raise ValueError(f"{provider}/{model} does not support {capability}")
    
    return True

# Usage
try:
    validate_provider_capabilities("openai", "gpt-4", {
        "tool_calling": True,
        "streaming": True
    })
    print("Provider capabilities validated")
except ValueError as e:
    print(f"Validation failed: {e}")
```

## Error Handling

### Capability Not Found
```python
capabilities = catalog.find("unknown_provider", "unknown_model")
if capabilities is None:
    print("Capabilities not found")
    # Handle missing capabilities
```

### Invalid Capability Data
```python
try:
    invalid_capability = ProviderCapabilities(
        provider="openai",
        model="gpt-4",
        temperature_min=2.0,  # Invalid: min > max
        temperature_max=1.0
    )
except ValidationError as e:
    print(f"Invalid capability data: {e}")
```

## Dependencies

- `pydantic.BaseModel`: Base class for data models
- `pydantic.Field`: Field configuration and validation
- `typing`: Type hints and annotations
