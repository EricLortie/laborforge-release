# Dynamic Pricing System

## Overview

The Dynamic Pricing System discovers models and pricing from live APIs without hardcoded values. This module provides a flexible, provider-agnostic way to discover and manage pricing information from various LLM providers through their APIs.

## Key Features

- **Live API Discovery**: Discover models and pricing from live provider APIs
- **Provider-Agnostic**: Work with any provider that exposes pricing information
- **Dynamic Model Detection**: Automatically detect available models from providers
- **Real-time Updates**: Update pricing data in real-time from live sources
- **Fallback Strategies**: Graceful handling when APIs are unavailable
- **Configuration-Driven**: Use configuration to enable/disable providers

## Core Classes

### ModelPricing

Data class for dynamic model pricing information.

#### Fields

- **`model_id`** (str): Unique model identifier
- **`provider`** (str): Provider name
- **`input_price_per_1k`** (float): Input price per 1K tokens
- **`output_price_per_1k`** (float): Output price per 1K tokens
- **`last_updated`** (datetime): Last update timestamp
- **`source`** (str): Data source (api, cached, fallback)

**Example:**
```python
from modules.dynamic_pricing import ModelPricing
from datetime import datetime

pricing = ModelPricing(
    model_id="gpt-4",
    provider="openai",
    input_price_per_1k=0.03,
    output_price_per_1k=0.06,
    last_updated=datetime.utcnow(),
    source="api"
)

print(f"Model: {pricing.model_id}")
print(f"Provider: {pricing.provider}")
print(f"Input: ${pricing.input_price_per_1k:.4f} per 1K tokens")
print(f"Output: ${pricing.output_price_per_1k:.4f} per 1K tokens")
```

### DynamicPricingManager

Main class for discovering and managing pricing from live APIs.

#### Initialization

```python
def __init__(self):
    self.pricing_cache = {}
    self.models_cache = {}
    self.last_updated = {}
    self.cache_duration = timedelta(hours=6)  # Update every 6 hours
```

**Cache Management:**
- **Pricing Cache**: Cache pricing data for fast access
- **Models Cache**: Cache available models for each provider
- **Update Tracking**: Track last update time for each provider
- **Cache Duration**: 6-hour cache duration for pricing data

#### Core Methods

##### `discover_provider_models(provider: str) -> List[str]`
Discover available models for a provider.

**Parameters:**
- `provider` (str): Provider name

**Returns:**
- `List[str]`: List of available model IDs

**Example:**
```python
from modules.dynamic_pricing import DynamicPricingManager

manager = DynamicPricingManager()

# Discover models for OpenAI
openai_models = manager.discover_provider_models("openai")
print(f"OpenAI models: {openai_models}")

# Discover models for Anthropic
anthropic_models = manager.discover_provider_models("anthropic")
print(f"Anthropic models: {anthropic_models}")
```

##### `get_provider_pricing(provider: str) -> Dict[str, ModelPricing]`
Get pricing data for a specific provider.

**Parameters:**
- `provider` (str): Provider name

**Returns:**
- `Dict[str, ModelPricing]`: Pricing data for all models

**Example:**
```python
# Get pricing for OpenAI
openai_pricing = manager.get_provider_pricing("openai")

print(f"OpenAI pricing for {len(openai_pricing)} models:")
for model_id, pricing in openai_pricing.items():
    print(f"  {model_id}: ${pricing.input_price_per_1k:.4f} input, ${pricing.output_price_per_1k:.4f} output")
```

##### `get_all_pricing() -> Dict[str, Dict[str, ModelPricing]]`
Get pricing data for all providers.

**Returns:**
- `Dict[str, Dict[str, ModelPricing]]`: All provider pricing data

**Example:**
```python
# Get all pricing data
all_pricing = manager.get_all_pricing()

print(f"Pricing data for {len(all_pricing)} providers:")
for provider, models in all_pricing.items():
    print(f"  {provider}: {len(models)} models")
```

##### `update_pricing_data(provider: str) -> bool`
Update pricing data for a specific provider.

**Parameters:**
- `provider` (str): Provider name

**Returns:**
- `bool`: True if updated successfully, False otherwise

**Example:**
```python
# Update pricing for OpenAI
success = manager.update_pricing_data("openai")

if success:
    print("✅ OpenAI pricing updated successfully")
else:
    print("❌ Failed to update OpenAI pricing")
```

##### `get_model_pricing(provider: str, model_id: str) -> Optional[ModelPricing]`
Get pricing for a specific model.

**Parameters:**
- `provider` (str): Provider name
- `model_id` (str): Model identifier

**Returns:**
- `Optional[ModelPricing]`: Model pricing data or None if not found

**Example:**
```python
# Get specific model pricing
gpt4_pricing = manager.get_model_pricing("openai", "gpt-4")

if gpt4_pricing:
    print(f"GPT-4 pricing:")
    print(f"  Input: ${gpt4_pricing.input_price_per_1k:.4f} per 1K tokens")
    print(f"  Output: ${gpt4_pricing.output_price_per_1k:.4f} per 1K tokens")
    print(f"  Last updated: {gpt4_pricing.last_updated}")
else:
    print("GPT-4 pricing not found")
```

##### `calculate_model_cost(provider: str, model_id: str, input_tokens: int, output_tokens: int) -> float`
Calculate cost for model usage.

**Parameters:**
- `provider` (str): Provider name
- `model_id` (str): Model identifier
- `input_tokens` (int): Number of input tokens
- `output_tokens` (int): Number of output tokens

**Returns:**
- `float`: Calculated cost

**Example:**
```python
# Calculate cost for model usage
cost = manager.calculate_model_cost(
    provider="openai",
    model_id="gpt-4",
    input_tokens=1000,
    output_tokens=500
)

print(f"Cost for 1000 input + 500 output tokens: ${cost:.4f}")
```

## Usage Examples

### Basic Dynamic Pricing
```python
from modules.dynamic_pricing import DynamicPricingManager

# Initialize manager
manager = DynamicPricingManager()

# Discover models for a provider
models = manager.discover_provider_models("openai")
print(f"Discovered {len(models)} models for OpenAI")

# Get pricing for all models
pricing = manager.get_provider_pricing("openai")
print(f"Got pricing for {len(pricing)} models")

# Display pricing details
for model_id, model_pricing in pricing.items():
    print(f"  {model_id}: ${model_pricing.input_price_per_1k:.4f} input, ${model_pricing.output_price_per_1k:.4f} output")
```

### Multi-Provider Discovery
```python
# Discover models for all providers
providers = ["openai", "anthropic", "gemini"]

for provider in providers:
    try:
        models = manager.discover_provider_models(provider)
        print(f"✅ {provider}: {len(models)} models")
        
        # Get pricing for discovered models
        pricing = manager.get_provider_pricing(provider)
        print(f"   Pricing available for {len(pricing)} models")
        
    except Exception as e:
        print(f"❌ {provider}: Failed to discover models - {e}")
```

### Cost Calculation
```python
# Calculate costs for different models
models = [
    ("openai", "gpt-4", 1000, 500),
    ("openai", "gpt-3.5-turbo", 1000, 500),
    ("anthropic", "claude-3-sonnet", 1000, 500)
]

print("Cost comparison for 1000 input + 500 output tokens:")
for provider, model_id, input_tokens, output_tokens in models:
    try:
        cost = manager.calculate_model_cost(provider, model_id, input_tokens, output_tokens)
        print(f"  {provider}/{model_id}: ${cost:.4f}")
    except Exception as e:
        print(f"  {provider}/{model_id}: Error - {e}")
```

### Pricing Updates
```python
def update_all_pricing():
    """Update pricing for all providers."""
    providers = ["openai", "anthropic", "gemini"]
    updated = 0
    failed = 0
    
    for provider in providers:
        try:
            success = manager.update_pricing_data(provider)
            if success:
                updated += 1
                print(f"✅ {provider}: Updated successfully")
            else:
                failed += 1
                print(f"❌ {provider}: Update failed")
        except Exception as e:
            failed += 1
            print(f"❌ {provider}: Error - {e}")
    
    print(f"\nUpdate summary: {updated} successful, {failed} failed")
    return updated, failed

# Update all pricing
update_all_pricing()
```

### Caching and Performance
```python
def get_pricing_with_cache(provider: str, model_id: str):
    """Get pricing with caching."""
    # Check if data is fresh
    if provider in manager.last_updated:
        last_update = manager.last_updated[provider]
        if datetime.utcnow() - last_update < manager.cache_duration:
            print(f"Using cached pricing for {provider}")
            return manager.get_model_pricing(provider, model_id)
    
    # Update pricing data
    print(f"Updating pricing for {provider}")
    success = manager.update_pricing_data(provider)
    
    if success:
        return manager.get_model_pricing(provider, model_id)
    else:
        print(f"Failed to update pricing for {provider}")
        return None

# Use with caching
pricing = get_pricing_with_cache("openai", "gpt-4")
if pricing:
    print(f"GPT-4 pricing: ${pricing.input_price_per_1k:.4f} input")
```

## Integration with LaborForge

### Configuration Integration
```python
# The dynamic pricing manager checks provider configuration
def check_provider_configuration():
    """Check which providers are enabled."""
    providers = ["openai", "anthropic", "gemini", "deepseek"]
    
    for provider in providers:
        is_enabled = manager._is_provider_enabled(provider)
        status = "✅ Enabled" if is_enabled else "❌ Disabled"
        print(f"{provider}: {status}")

check_provider_configuration()
```

### Database Integration
```python
# Store dynamic pricing data in database
from modules.database import SessionLocal
from modules.models import ModelPricingData

def store_dynamic_pricing_in_db():
    """Store dynamic pricing data in database."""
    manager = DynamicPricingManager()
    all_pricing = manager.get_all_pricing()
    
    db = SessionLocal()
    try:
        for provider, models in all_pricing.items():
            for model_id, pricing in models.items():
                pricing_record = ModelPricingData(
                    provider=provider,
                    model_name=model_id,
                    input_price_per_1k=pricing.input_price_per_1k,
                    output_price_per_1k=pricing.output_price_per_1k,
                    last_updated=pricing.last_updated,
                    fetch_status="success",
                    source=pricing.source
                )
                db.add(pricing_record)
        
        db.commit()
        print("✅ Dynamic pricing stored in database")
    except Exception as e:
        print(f"❌ Failed to store dynamic pricing: {e}")
        db.rollback()
    finally:
        db.close()
```

### Cost Tracker Integration
```python
# Use dynamic pricing with cost tracker
from modules.cost_tracker import CostTracker

def track_costs_with_dynamic_pricing():
    """Track costs using dynamic pricing data."""
    manager = DynamicPricingManager()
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

## Performance Considerations

### API Efficiency
- **Rate Limiting**: Respect provider API rate limits
- **Caching**: Cache pricing data to avoid repeated API calls
- **Batch Requests**: Batch API requests when possible
- **Error Handling**: Handle API failures gracefully

### Memory Management
- **Cache Size**: Monitor cache size and implement cleanup
- **Data Retention**: Implement data retention policies
- **Memory Usage**: Monitor memory usage during operations

## Error Handling

### Provider API Errors
```python
try:
    models = manager.discover_provider_models("openai")
except Exception as e:
    logger.error(f"Failed to discover OpenAI models: {e}")
    # Use cached data or fallback
    models = manager.get_cached_models("openai")
```

### Configuration Errors
```python
try:
    is_enabled = manager._is_provider_enabled("openai")
except Exception as e:
    logger.error(f"Failed to check provider configuration: {e}")
    # Default to enabled
    is_enabled = True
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
- `json`: JSON data handling
- `typing`: Type hints and annotations
- `datetime`: Date and time operations
- `dataclasses.dataclass`: Data class definitions
- `sqlalchemy.and_`: Database query functions
