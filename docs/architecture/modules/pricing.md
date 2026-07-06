# Pricing System

## Overview

The Pricing System module handles fetching current pricing data from various providers and storing it in the database. This module provides a centralized way to manage pricing information across all LLM providers used by the LaborForge platform.

## Key Features

- **Multi-Provider Pricing**: Fetch pricing data from multiple LLM providers
- **Database Storage**: Store pricing data in the database for historical tracking
- **Real-time Updates**: Update pricing data from live sources
- **Fallback Strategies**: Graceful handling when pricing data is unavailable
- **Dynamic Pricing**: Integration with dynamic pricing system
- **Cost Calculation**: Provide pricing data for cost calculations

## Core Classes

### PricingDataFetcher

Main class for fetching and managing pricing data.

#### Initialization

```python
def __init__(self):
    self.session = None
    self._pricing_data_fetcher = None
```

**Dependencies:**
- `SessionLocal`: Database session for data access
- `ModelPricingData`: Database model for pricing data
- `dynamic_pricing_manager`: Dynamic pricing integration

#### Core Methods

##### `fetch_pricing_data() -> Dict[str, Any]`
Fetch pricing data from all available sources.

**Returns:**
- `Dict[str, Any]`: Comprehensive pricing data from all providers

**Example:**
```python
from modules.pricing import PricingDataFetcher

fetcher = PricingDataFetcher()
pricing_data = fetcher.fetch_pricing_data()

print(f"Fetched pricing for {pricing_data['summary']['providers_with_data']} providers")
print(f"Total models: {pricing_data['summary']['total_models']}")

# Access provider-specific data
for provider, models in pricing_data['providers'].items():
    print(f"{provider}: {len(models)} models")
```

**Pricing Data Format:**
```python
{
    "timestamp": "2024-01-01T10:00:00Z",
    "providers": {
        "openai": [
            {
                "model": "gpt-4",
                "input_price_per_1k": 0.03,
                "output_price_per_1k": 0.06,
                "last_updated": "2024-01-01T10:00:00Z",
                "source": "database"
            }
        ],
        "anthropic": [
            {
                "model": "claude-3-sonnet",
                "input_price_per_1k": 0.003,
                "output_price_per_1k": 0.015,
                "last_updated": "2024-01-01T10:00:00Z",
                "source": "api"
            }
        ]
    },
    "summary": {
        "total_models": 15,
        "providers_with_data": 3,
        "errors": []
    }
}
```

##### `fetch_from_database() -> Dict[str, Any]`
Fetch pricing data from the database.

**Returns:**
- `Dict[str, Any]`: Pricing data from database

**Example:**
```python
# Fetch from database
db_data = fetcher.fetch_from_database()

if db_data['providers']:
    print("Found pricing data in database")
    for provider, models in db_data['providers'].items():
        print(f"{provider}: {len(models)} models")
else:
    print("No pricing data found in database")
```

##### `fetch_from_api() -> Dict[str, Any]`
Fetch pricing data from provider APIs.

**Returns:**
- `Dict[str, Any]`: Pricing data from APIs

**Example:**
```python
# Fetch from APIs
api_data = fetcher.fetch_from_api()

if api_data['providers']:
    print("Successfully fetched from APIs")
    for provider, models in api_data['providers'].items():
        print(f"{provider}: {len(models)} models")
else:
    print("No data available from APIs")
```

##### `store_pricing_data(pricing_data: Dict[str, Any]) -> bool`
Store pricing data in the database.

**Parameters:**
- `pricing_data` (Dict[str, Any]): Pricing data to store

**Returns:**
- `bool`: True if stored successfully, False otherwise

**Example:**
```python
# Store pricing data
success = fetcher.store_pricing_data(pricing_data)

if success:
    print("Pricing data stored successfully")
else:
    print("Failed to store pricing data")
```

## Usage Examples

### Basic Pricing Data Fetching
```python
from modules.pricing import PricingDataFetcher

# Initialize fetcher
fetcher = PricingDataFetcher()

# Fetch all pricing data
pricing_data = fetcher.fetch_pricing_data()

# Display summary
summary = pricing_data['summary']
print(f"Fetched pricing for {summary['providers_with_data']} providers")
print(f"Total models: {summary['total_models']}")

# Display provider data
for provider, models in pricing_data['providers'].items():
    print(f"\n{provider.upper()}:")
    for model in models:
        print(f"  {model['model']}: ${model['input_price_per_1k']:.4f} input, ${model['output_price_per_1k']:.4f} output")
```

### Provider-Specific Pricing
```python
# Get pricing for specific providers
providers = ['openai', 'anthropic', 'gemini']

for provider in providers:
    if provider in pricing_data['providers']:
        models = pricing_data['providers'][provider]
        print(f"\n{provider.upper()} Models:")
        
        for model in models:
            print(f"  {model['model']}")
            print(f"    Input: ${model['input_price_per_1k']:.4f} per 1K tokens")
            print(f"    Output: ${model['output_price_per_1k']:.4f} per 1K tokens")
            print(f"    Last updated: {model['last_updated']}")
    else:
        print(f"\n{provider.upper()}: No pricing data available")
```

### Pricing Data Storage
```python
# Store pricing data in database
def update_pricing_data():
    """Update pricing data from all sources."""
    fetcher = PricingDataFetcher()
    
    # Fetch latest pricing data
    pricing_data = fetcher.fetch_pricing_data()
    
    # Store in database
    success = fetcher.store_pricing_data(pricing_data)
    
    if success:
        print("✅ Pricing data updated successfully")
        return True
    else:
        print("❌ Failed to update pricing data")
        return False

# Update pricing data
update_pricing_data()
```

### Error Handling
```python
def safe_fetch_pricing_data():
    """Safely fetch pricing data with error handling."""
    try:
        fetcher = PricingDataFetcher()
        pricing_data = fetcher.fetch_pricing_data()
        
        # Check for errors
        if pricing_data['summary']['errors']:
            print("⚠️ Some errors occurred during fetching:")
            for error in pricing_data['summary']['errors']:
                print(f"  - {error}")
        
        return pricing_data
        
    except Exception as e:
        print(f"❌ Failed to fetch pricing data: {e}")
        return None

# Safe fetching
pricing_data = safe_fetch_pricing_data()
if pricing_data:
    print("Pricing data fetched successfully")
else:
    print("Failed to fetch pricing data")
```

## Integration with LaborForge

### Dynamic Pricing Integration
```python
# The pricing system integrates with dynamic pricing
from modules.dynamic_pricing import dynamic_pricing_manager

# Use dynamic pricing manager
def get_latest_pricing():
    """Get latest pricing using dynamic pricing manager."""
    try:
        # Get pricing from dynamic pricing manager
        pricing_data = dynamic_pricing_manager.get_all_pricing()
        return pricing_data
    except Exception as e:
        print(f"Dynamic pricing failed: {e}")
        # Fallback to static pricing
        fetcher = PricingDataFetcher()
        return fetcher.fetch_pricing_data()
```

### Cost Tracker Integration
```python
# The pricing system provides data for cost tracking
from modules.cost_tracker import CostTracker

# Use pricing data for cost calculations
def calculate_message_cost(provider: str, model: str, input_tokens: int, output_tokens: int):
    """Calculate message cost using current pricing."""
    fetcher = PricingDataFetcher()
    pricing_data = fetcher.fetch_pricing_data()
    
    # Find pricing for specific model
    if provider in pricing_data['providers']:
        for model_data in pricing_data['providers'][provider]:
            if model_data['model'] == model:
                input_cost = (input_tokens / 1000) * model_data['input_price_per_1k']
                output_cost = (output_tokens / 1000) * model_data['output_price_per_1k']
                return input_cost + output_cost
    
    return 0.0  # Fallback if pricing not found
```

### Database Integration
```python
# Pricing data is stored in the database
from modules.models import ModelPricingData
from modules.database import SessionLocal

# Access stored pricing data
def get_stored_pricing_data():
    """Get pricing data from database."""
    db = SessionLocal()
    try:
        pricing_records = db.query(ModelPricingData).filter(
            ModelPricingData.fetch_status == "success"
        ).all()
        
        pricing_data = {}
        for record in pricing_records:
            provider = record.provider
            if provider not in pricing_data:
                pricing_data[provider] = []
            
            pricing_data[provider].append({
                "model": record.model_name,
                "input_price_per_1k": record.input_price_per_1k,
                "output_price_per_1k": record.output_price_per_1k,
                "last_updated": record.last_updated.isoformat(),
                "source": "database"
            })
        
        return pricing_data
    finally:
        db.close()

# Get stored pricing data
stored_data = get_stored_pricing_data()
print(f"Stored pricing data for {len(stored_data)} providers")
```

## Performance Considerations

### Data Fetching Efficiency
- **Caching**: Cache pricing data to avoid repeated API calls
- **Batch Processing**: Fetch data for multiple providers efficiently
- **Error Handling**: Handle API failures gracefully
- **Rate Limiting**: Respect API rate limits

### Database Operations
- **Batch Inserts**: Use batch inserts for storing pricing data
- **Indexing**: Ensure proper database indexing for pricing queries
- **Cleanup**: Implement cleanup for old pricing data

## Error Handling

### API Errors
```python
try:
    pricing_data = fetcher.fetch_pricing_data()
except Exception as e:
    logger.error(f"Failed to fetch pricing data: {e}")
    # Return cached data or fallback
    return get_cached_pricing_data()
```

### Database Errors
```python
try:
    success = fetcher.store_pricing_data(pricing_data)
except Exception as e:
    logger.error(f"Failed to store pricing data: {e}")
    return False
```

## Security Considerations

### API Security
- **Rate Limiting**: Implement rate limiting for API calls
- **Authentication**: Use proper authentication for API access
- **Error Handling**: Don't expose sensitive information in errors

### Data Privacy
- **Pricing Data**: Handle pricing data securely
- **Access Control**: Implement proper access controls for pricing data
- **Audit Logging**: Log pricing data access and updates

## Dependencies

- `logging`: Logging functionality
- `requests`: HTTP requests for API calls
- `json`: JSON data handling
- `datetime`: Date and time operations
- `typing`: Type hints and annotations
- `sqlalchemy.orm.Session`: Database session management
- `sqlalchemy.and_`: Database query functions
- `modules.database.SessionLocal`: Database access
- `modules.models.ModelPricingData`: Database model
- `modules.dynamic_pricing.dynamic_pricing_manager`: Dynamic pricing integration
