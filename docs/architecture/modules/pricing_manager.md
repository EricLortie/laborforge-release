# Pricing Manager

## Overview

The Pricing Manager module provides comprehensive pricing management for all providers with realistic fallback strategies. This module manages pricing data, handles provider-specific pricing logic, and provides fallback mechanisms when pricing data is unavailable.

## Key Features

- **Multi-Provider Support**: Support for OpenAI, Anthropic, Google Gemini, DeepSeek, and other providers
- **Fallback Strategies**: Realistic fallback strategies when pricing data is unavailable
- **Provider Configuration**: Comprehensive provider configuration and capabilities
- **Pricing Data Management**: Centralized management of pricing data
- **API Integration**: Integration with provider APIs for real-time pricing
- **Cost Calculation**: Provide pricing data for cost calculations

## Core Classes

### PricingManager

Main class for comprehensive pricing management.

#### Initialization

```python
def __init__(self):
    self.providers = {
        'openai': {
            'name': 'OpenAI',
            'pricing_url': 'https://openai.com/pricing',
            'api_base': 'https://api.openai.com/v1',
            'has_pricing_api': False,
            'has_usage_api': True,
            'has_billing_api': True
        },
        # ... other providers
    }
```

**Provider Configuration:**
- **OpenAI**: Pricing URL, API base, capabilities
- **Anthropic**: Pricing URL, API base, capabilities
- **Google Gemini**: Pricing URL, API base, capabilities
- **DeepSeek**: Pricing URL, API base, capabilities
- **Other Providers**: Additional provider configurations

#### Core Methods

##### `get_provider_pricing(provider: str) -> Dict[str, Any]`
Get pricing data for a specific provider.

**Parameters:**
- `provider` (str): Provider name (openai, anthropic, gemini, etc.)

**Returns:**
- `Dict[str, Any]`: Provider pricing data

**Example:**
```python
from modules.pricing_manager import PricingManager

manager = PricingManager()

# Get OpenAI pricing
openai_pricing = manager.get_provider_pricing("openai")
print(f"OpenAI models: {len(openai_pricing['models'])}")

# Get Anthropic pricing
anthropic_pricing = manager.get_provider_pricing("anthropic")
print(f"Anthropic models: {len(anthropic_pricing['models'])}")
```

**Provider Pricing Format:**
```python
{
    "provider": "openai",
    "name": "OpenAI",
    "models": [
        {
            "model": "gpt-4",
            "input_price_per_1k": 0.03,
            "output_price_per_1k": 0.06,
            "context_window": 8192,
            "capabilities": ["text", "chat", "completion"]
        },
        {
            "model": "gpt-3.5-turbo",
            "input_price_per_1k": 0.0015,
            "output_price_per_1k": 0.002,
            "context_window": 4096,
            "capabilities": ["text", "chat", "completion"]
        }
    ],
    "last_updated": "2024-01-01T10:00:00Z",
    "source": "api"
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

print(f"Total providers: {len(all_pricing['providers'])}")
print(f"Total models: {all_pricing['summary']['total_models']}")

# Display summary
for provider, data in all_pricing['providers'].items():
    print(f"{provider}: {len(data['models'])} models")
```

**All Pricing Format:**
```python
{
    "timestamp": "2024-01-01T10:00:00Z",
    "providers": {
        "openai": {
            "provider": "openai",
            "name": "OpenAI",
            "models": [...],
            "last_updated": "2024-01-01T10:00:00Z",
            "source": "api"
        },
        "anthropic": {
            "provider": "anthropic",
            "name": "Anthropic",
            "models": [...],
            "last_updated": "2024-01-01T10:00:00Z",
            "source": "api"
        }
    },
    "summary": {
        "total_providers": 4,
        "total_models": 15,
        "providers_with_data": 4,
        "errors": []
    }
}
```

##### `get_model_pricing(provider: str, model: str) -> Optional[Dict[str, Any]]`
Get pricing for a specific model.

**Parameters:**
- `provider` (str): Provider name
- `model` (str): Model name

**Returns:**
- `Optional[Dict[str, Any]]`: Model pricing data or None if not found

**Example:**
```python
# Get specific model pricing
gpt4_pricing = manager.get_model_pricing("openai", "gpt-4")

if gpt4_pricing:
    print(f"GPT-4 pricing:")
    print(f"  Input: ${gpt4_pricing['input_price_per_1k']:.4f} per 1K tokens")
    print(f"  Output: ${gpt4_pricing['output_price_per_1k']:.4f} per 1K tokens")
    print(f"  Context window: {gpt4_pricing['context_window']}")
else:
    print("GPT-4 pricing not found")
```

##### `calculate_cost(provider: str, model: str, input_tokens: int, output_tokens: int) -> float`
Calculate cost for a specific model usage.

**Parameters:**
- `provider` (str): Provider name
- `model` (str): Model name
- `input_tokens` (int): Number of input tokens
- `output_tokens` (int): Number of output tokens

**Returns:**
- `float`: Calculated cost

**Example:**
```python
# Calculate cost for model usage
cost = manager.calculate_cost(
    provider="openai",
    model="gpt-4",
    input_tokens=1000,
    output_tokens=500
)

print(f"Cost for 1000 input + 500 output tokens: ${cost:.4f}")
```

##### `get_fallback_pricing(provider: str) -> Dict[str, Any]`
Get fallback pricing data when API data is unavailable.

**Parameters:**
- `provider` (str): Provider name

**Returns:**
- `Dict[str, Any]`: Fallback pricing data

**Example:**
```python
# Get fallback pricing
fallback_pricing = manager.get_fallback_pricing("openai")

if fallback_pricing:
    print("Using fallback pricing for OpenAI")
    for model in fallback_pricing['models']:
        print(f"  {model['model']}: ${model['input_price_per_1k']:.4f} input")
else:
    print("No fallback pricing available")
```

## Usage Examples

### Basic Pricing Management
```python
from modules.pricing_manager import PricingManager

# Initialize manager
manager = PricingManager()

# Get pricing for specific provider
openai_pricing = manager.get_provider_pricing("openai")
print(f"OpenAI has {len(openai_pricing['models'])} models")

# Display model details
for model in openai_pricing['models']:
    print(f"  {model['model']}: ${model['input_price_per_1k']:.4f} input, ${model['output_price_per_1k']:.4f} output")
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
for provider, model, input_tokens, output_tokens in models:
    cost = manager.calculate_cost(provider, model, input_tokens, output_tokens)
    print(f"  {provider}/{model}: ${cost:.4f}")
```

### Provider Comparison
```python
# Compare providers
def compare_providers():
    """Compare pricing across providers."""
    all_pricing = manager.get_all_pricing()
    
    print("Provider comparison:")
    for provider, data in all_pricing['providers'].items():
        print(f"\n{data['name']}:")
        print(f"  Models: {len(data['models'])}")
        print(f"  Last updated: {data['last_updated']}")
        print(f"  Source: {data['source']}")
        
        # Show cheapest model
        if data['models']:
            cheapest = min(data['models'], key=lambda x: x['input_price_per_1k'])
            print(f"  Cheapest: {cheapest['model']} (${cheapest['input_price_per_1k']:.4f} input)")

compare_providers()
```

### Fallback Handling
```python
def get_pricing_with_fallback(provider: str):
    """Get pricing with fallback handling."""
    try:
        # Try to get live pricing
        pricing = manager.get_provider_pricing(provider)
        if pricing and pricing['models']:
            print(f"✅ Got live pricing for {provider}")
            return pricing
    except Exception as e:
        print(f"⚠️ Live pricing failed for {provider}: {e}")
    
    # Try fallback pricing
    try:
        fallback = manager.get_fallback_pricing(provider)
        if fallback and fallback['models']:
            print(f"🔄 Using fallback pricing for {provider}")
            return fallback
    except Exception as e:
        print(f"❌ Fallback pricing failed for {provider}: {e}")
    
    print(f"❌ No pricing available for {provider}")
    return None

# Get pricing with fallback
pricing = get_pricing_with_fallback("openai")
```

## Integration with LaborForge

### Cost Tracker Integration
```python
# The pricing manager provides data for cost tracking
from modules.cost_tracker import CostTracker

# Use pricing manager with cost tracker
def track_costs_with_pricing_manager():
    """Track costs using pricing manager data."""
    manager = PricingManager()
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
# Pricing data can be stored in database
from modules.database import SessionLocal
from modules.models import ModelPricingData

def store_pricing_data():
    """Store pricing data in database."""
    manager = PricingManager()
    all_pricing = manager.get_all_pricing()
    
    db = SessionLocal()
    try:
        for provider, data in all_pricing['providers'].items():
            for model in data['models']:
                pricing_record = ModelPricingData(
                    provider=provider,
                    model_name=model['model'],
                    input_price_per_1k=model['input_price_per_1k'],
                    output_price_per_1k=model['output_price_per_1k'],
                    context_window=model.get('context_window', 0),
                    capabilities=model.get('capabilities', []),
                    last_updated=datetime.utcnow(),
                    fetch_status="success"
                )
                db.add(pricing_record)
        
        db.commit()
        print("✅ Pricing data stored successfully")
    except Exception as e:
        print(f"❌ Failed to store pricing data: {e}")
        db.rollback()
    finally:
        db.close()
```

### API Integration
```python
# Use pricing manager in API endpoints
from fastapi import APIRouter

router = APIRouter()

@router.get("/api/pricing/{provider}")
def get_provider_pricing_api(provider: str):
    """Get pricing for a specific provider."""
    manager = PricingManager()
    pricing = manager.get_provider_pricing(provider)
    return pricing

@router.get("/api/pricing")
def get_all_pricing_api():
    """Get pricing for all providers."""
    manager = PricingManager()
    all_pricing = manager.get_all_pricing()
    return all_pricing
```

## Performance Considerations

### Pricing Data Caching
- **Memory Caching**: Cache pricing data in memory for fast access
- **Database Caching**: Store pricing data in database for persistence
- **Cache Invalidation**: Implement cache invalidation strategies
- **Update Frequency**: Balance between data freshness and performance

### API Efficiency
- **Batch Requests**: Batch API requests when possible
- **Rate Limiting**: Respect provider API rate limits
- **Error Handling**: Handle API failures gracefully
- **Fallback Strategies**: Implement robust fallback strategies

## Error Handling

### Provider Errors
```python
try:
    pricing = manager.get_provider_pricing("openai")
except Exception as e:
    logger.error(f"Failed to get OpenAI pricing: {e}")
    # Use fallback pricing
    pricing = manager.get_fallback_pricing("openai")
```

### Model Not Found
```python
def safe_get_model_pricing(provider: str, model: str):
    """Safely get model pricing with error handling."""
    try:
        pricing = manager.get_model_pricing(provider, model)
        if pricing:
            return pricing
        else:
            logger.warning(f"Model {model} not found for provider {provider}")
            return None
    except Exception as e:
        logger.error(f"Error getting model pricing: {e}")
        return None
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

- `logging`: Logging functionality
- `typing`: Type hints and annotations
- `datetime`: Date and time operations
- `modules.database.SessionLocal`: Database access
- `modules.models.ModelPricingData`: Database model
