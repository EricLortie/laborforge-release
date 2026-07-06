# Provider Pricing

## Overview

The Provider Pricing module fetches and manages real-time pricing data from LLM providers. This module provides a centralized way to get current pricing information from various providers and integrates with the cache manager for efficient data storage and retrieval.

## Key Features

- **Real-time Pricing**: Fetch current pricing data from provider APIs
- **Multi-Provider Support**: Support for OpenAI, Anthropic, Google Gemini, and other providers
- **Caching Integration**: Integration with cache manager for efficient data storage
- **Fallback Strategies**: Graceful handling when pricing data is unavailable
- **Cost Calculation**: Provide pricing data for cost calculations
- **Data Persistence**: Cache pricing data for offline access

## Core Classes

### ProviderPricingManager

Main class for managing real-time pricing data from LLM providers.

#### Initialization

```python
def __init__(self):
    from modules.cache_manager import cache_manager
    self.cache_manager = cache_manager
    self.pricing_cache = {}
    self.last_updated = {}
    self.cache_duration = timedelta(hours=24)  # Update pricing daily
```

**Dependencies:**
- `cache_manager`: Cache manager for data storage
- `timedelta`: Time duration for cache expiration

#### Core Methods

##### `get_openai_pricing() -> Dict`
Fetch current OpenAI pricing from their API or documentation.

**Returns:**
- `Dict`: OpenAI pricing data

**Example:**
```python
from modules.provider_pricing import ProviderPricingManager

manager = ProviderPricingManager()

# Get OpenAI pricing
openai_pricing = manager.get_openai_pricing()

if openai_pricing:
    print("OpenAI pricing:")
    for model, pricing in openai_pricing.items():
        print(f"  {model}: ${pricing['input']:.4f} input, ${pricing['output']:.4f} output")
else:
    print("Failed to get OpenAI pricing")
```

**OpenAI Pricing Format:**
```python
{
    "gpt-4": {"input": 0.03, "output": 0.06},
    "gpt-4-turbo": {"input": 0.01, "output": 0.03},
    "gpt-4o": {"input": 0.005, "output": 0.015},
    "gpt-3.5-turbo": {"input": 0.0015, "output": 0.002},
    "gpt-3.5-turbo-16k": {"input": 0.003, "output": 0.004}
}
```

##### `get_anthropic_pricing() -> Dict`
Fetch current Anthropic pricing.

**Returns:**
- `Dict`: Anthropic pricing data

**Example:**
```python
# Get Anthropic pricing
anthropic_pricing = manager.get_anthropic_pricing()

if anthropic_pricing:
    print("Anthropic pricing:")
    for model, pricing in anthropic_pricing.items():
        print(f"  {model}: ${pricing['input']:.4f} input, ${pricing['output']:.4f} output")
else:
    print("Failed to get Anthropic pricing")
```

**Anthropic Pricing Format:**
```python
{
    "claude-3-opus": {"input": 0.015, "output": 0.075},
    "claude-3-sonnet": {"input": 0.003, "output": 0.015},
    "claude-3-haiku": {"input": 0.00025, "output": 0.00125},
    "claude-2": {"input": 0.008, "output": 0.024}
}
```

##### `get_gemini_pricing() -> Dict`
Fetch current Google Gemini pricing.

**Returns:**
- `Dict`: Gemini pricing data

**Example:**
```python
# Get Gemini pricing
gemini_pricing = manager.get_gemini_pricing()

if gemini_pricing:
    print("Gemini pricing:")
    for model, pricing in gemini_pricing.items():
        print(f"  {model}: ${pricing['input']:.4f} input, ${pricing['output']:.4f} output")
else:
    print("Failed to get Gemini pricing")
```

**Gemini Pricing Format:**
```python
{
    "gemini-pro": {"input": 0.0005, "output": 0.0015},
    "gemini-pro-vision": {"input": 0.0005, "output": 0.0015},
    "gemini-ultra": {"input": 0.00125, "output": 0.005}
}
```

##### `get_all_pricing() -> Dict[str, Any]`
Get pricing data for all providers.

**Returns:**
- `Dict[str, Any]`: All provider pricing data

**Example:**
```python
# Get all pricing data
all_pricing = manager.get_all_pricing()

print(f"Pricing data for {len(all_pricing['providers'])} providers:")
for provider, data in all_pricing['providers'].items():
    print(f"  {provider}: {len(data['models'])} models")
```

**All Pricing Format:**
```python
{
    "timestamp": "2024-01-01T10:00:00Z",
    "providers": {
        "openai": {
            "provider": "openai",
            "name": "OpenAI",
            "models": {
                "gpt-4": {"input": 0.03, "output": 0.06},
                "gpt-3.5-turbo": {"input": 0.0015, "output": 0.002}
            },
            "last_updated": "2024-01-01T10:00:00Z"
        },
        "anthropic": {
            "provider": "anthropic",
            "name": "Anthropic",
            "models": {
                "claude-3-sonnet": {"input": 0.003, "output": 0.015},
                "claude-3-haiku": {"input": 0.00025, "output": 0.00125}
            },
            "last_updated": "2024-01-01T10:00:00Z"
        }
    },
    "summary": {
        "total_providers": 3,
        "total_models": 8,
        "providers_with_data": 3,
        "errors": []
    }
}
```

##### `get_cached_pricing(provider: str) -> Optional[Dict]`
Get cached pricing data for a provider.

**Parameters:**
- `provider` (str): Provider name

**Returns:**
- `Optional[Dict]`: Cached pricing data or None if not found

**Example:**
```python
# Get cached pricing
cached_pricing = manager.get_cached_pricing("openai")

if cached_pricing:
    print("Using cached OpenAI pricing")
    print(f"Last updated: {cached_pricing['last_updated']}")
else:
    print("No cached pricing available for OpenAI")
```

##### `update_pricing_cache(provider: str, pricing_data: Dict) -> None`
Update pricing cache for a provider.

**Parameters:**
- `provider` (str): Provider name
- `pricing_data` (Dict): Pricing data to cache

**Example:**
```python
# Update pricing cache
pricing_data = {
    "gpt-4": {"input": 0.03, "output": 0.06},
    "gpt-3.5-turbo": {"input": 0.0015, "output": 0.002}
}

manager.update_pricing_cache("openai", pricing_data)
print("OpenAI pricing cache updated")
```

## Usage Examples

### Basic Pricing Management
```python
from modules.provider_pricing import ProviderPricingManager

# Initialize manager
manager = ProviderPricingManager()

# Get pricing for specific provider
openai_pricing = manager.get_openai_pricing()
print(f"OpenAI models: {len(openai_pricing)}")

# Display pricing details
for model, pricing in openai_pricing.items():
    print(f"  {model}: ${pricing['input']:.4f} input, ${pricing['output']:.4f} output")
```

### Multi-Provider Pricing
```python
# Get pricing for all providers
all_pricing = manager.get_all_pricing()

print(f"Pricing data for {len(all_pricing['providers'])} providers:")
for provider, data in all_pricing['providers'].items():
    print(f"\n{data['name']}:")
    print(f"  Models: {len(data['models'])}")
    print(f"  Last updated: {data['last_updated']}")
    
    # Show cheapest model
    if data['models']:
        cheapest = min(data['models'].items(), key=lambda x: x[1]['input'])
        print(f"  Cheapest: {cheapest[0]} (${cheapest[1]['input']:.4f} input)")
```

### Caching and Performance
```python
def get_pricing_with_cache(provider: str):
    """Get pricing with caching."""
    # Check cache first
    cached = manager.get_cached_pricing(provider)
    if cached:
        print(f"Using cached pricing for {provider}")
        return cached
    
    # Fetch fresh data
    print(f"Fetching fresh pricing for {provider}")
    if provider == "openai":
        pricing = manager.get_openai_pricing()
    elif provider == "anthropic":
        pricing = manager.get_anthropic_pricing()
    elif provider == "gemini":
        pricing = manager.get_gemini_pricing()
    else:
        print(f"Unknown provider: {provider}")
        return None
    
    # Cache the data
    if pricing:
        manager.update_pricing_cache(provider, pricing)
        print(f"Cached pricing for {provider}")
    
    return pricing

# Use with caching
pricing = get_pricing_with_cache("openai")
```

### Cost Calculation
```python
def calculate_model_cost(provider: str, model: str, input_tokens: int, output_tokens: int):
    """Calculate cost for model usage."""
    # Get pricing data
    if provider == "openai":
        pricing = manager.get_openai_pricing()
    elif provider == "anthropic":
        pricing = manager.get_anthropic_pricing()
    elif provider == "gemini":
        pricing = manager.get_gemini_pricing()
    else:
        return 0.0
    
    if not pricing or model not in pricing:
        return 0.0
    
    # Calculate cost
    input_cost = (input_tokens / 1000) * pricing[model]['input']
    output_cost = (output_tokens / 1000) * pricing[model]['output']
    total_cost = input_cost + output_cost
    
    return total_cost

# Calculate costs
models = [
    ("openai", "gpt-4", 1000, 500),
    ("anthropic", "claude-3-sonnet", 1000, 500),
    ("gemini", "gemini-pro", 1000, 500)
]

print("Cost comparison for 1000 input + 500 output tokens:")
for provider, model, input_tokens, output_tokens in models:
    cost = calculate_model_cost(provider, model, input_tokens, output_tokens)
    print(f"  {provider}/{model}: ${cost:.4f}")
```

## Integration with LaborForge

### Cache Manager Integration
```python
# The provider pricing manager integrates with the cache manager
from modules.cache_manager import cache_manager

# Use cache manager for data storage
def store_pricing_in_cache(provider: str, pricing_data: Dict):
    """Store pricing data in cache."""
    cache_key = f"pricing_{provider}"
    cache_manager.set(cache_key, pricing_data, ttl=86400)  # 24 hours
    print(f"Stored {provider} pricing in cache")

def get_pricing_from_cache(provider: str) -> Optional[Dict]:
    """Get pricing data from cache."""
    cache_key = f"pricing_{provider}"
    return cache_manager.get(cache_key)
```

### Cost Tracker Integration
```python
# The provider pricing manager provides data for cost tracking
from modules.cost_tracker import CostTracker

# Use provider pricing with cost tracker
def track_costs_with_provider_pricing():
    """Track costs using provider pricing data."""
    manager = ProviderPricingManager()
    tracker = CostTracker()
    
    # Get current pricing
    all_pricing = manager.get_all_pricing()
    
    # Track message cost
    cost_info = tracker.track_message_cost(
        message_id=123,
        provider="openai",
        model="gpt-4",
        input_tokens=100,
        output_tokens=50,
        ecosystem_id=1
    )
    
    print(f"Message cost: ${cost_info['total_cost']:.4f}")
```

### Database Integration
```python
# Store pricing data in database
from modules.database import SessionLocal
from modules.models import ModelPricingData

def store_provider_pricing_in_db():
    """Store provider pricing in database."""
    manager = ProviderPricingManager()
    all_pricing = manager.get_all_pricing()
    
    db = SessionLocal()
    try:
        for provider, data in all_pricing['providers'].items():
            for model, pricing in data['models'].items():
                pricing_record = ModelPricingData(
                    provider=provider,
                    model_name=model,
                    input_price_per_1k=pricing['input'],
                    output_price_per_1k=pricing['output'],
                    last_updated=datetime.utcnow(),
                    fetch_status="success",
                    source="provider_api"
                )
                db.add(pricing_record)
        
        db.commit()
        print("✅ Provider pricing stored in database")
    except Exception as e:
        print(f"❌ Failed to store provider pricing: {e}")
        db.rollback()
    finally:
        db.close()
```

## Performance Considerations

### Caching Strategy
- **Cache Duration**: Set appropriate cache duration (24 hours for pricing)
- **Cache Invalidation**: Implement cache invalidation strategies
- **Memory Usage**: Monitor memory usage for cached data
- **Cache Hit Rate**: Monitor cache hit rate for performance optimization

### API Efficiency
- **Rate Limiting**: Respect provider API rate limits
- **Batch Requests**: Batch API requests when possible
- **Error Handling**: Handle API failures gracefully
- **Fallback Strategies**: Implement robust fallback strategies

## Error Handling

### Provider API Errors
```python
try:
    pricing = manager.get_openai_pricing()
except Exception as e:
    logger.error(f"Failed to get OpenAI pricing: {e}")
    # Use cached data or fallback
    pricing = manager.get_cached_pricing("openai")
    if not pricing:
        pricing = manager.get_fallback_pricing("openai")
```

### Cache Errors
```python
try:
    cached_pricing = manager.get_cached_pricing("openai")
except Exception as e:
    logger.error(f"Cache error: {e}")
    # Fetch fresh data
    pricing = manager.get_openai_pricing()
```

## Security Considerations

### API Security
- **Authentication**: Use proper authentication for API access
- **Rate Limiting**: Implement rate limiting for API calls
- **Error Handling**: Don't expose sensitive information in errors

### Data Privacy
- **Pricing Data**: Handle pricing data securely
- **Access Control**: Implement proper access controls for pricing data
- **Audit Logging**: Log pricing data access and updates

## Dependencies

- `os`: Operating system interface
- `logging`: Logging functionality
- `requests`: HTTP requests for API calls
- `typing`: Type hints and annotations
- `datetime`: Date and time operations
- `json`: JSON data handling
- `modules.cache_manager.cache_manager`: Cache manager integration
