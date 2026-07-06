# Pricing Scraper

## Overview

The Pricing Scraper module fetches pricing information from provider websites and saves it locally. This module provides a way to scrape pricing data from provider websites when API access is not available or when more detailed pricing information is needed.

## Key Features

- **Web Scraping**: Scrape pricing data from provider websites
- **Multi-Provider Support**: Support for various LLM providers
- **Data Storage**: Save scraped data locally in structured formats
- **Error Handling**: Robust error handling for web scraping operations
- **Data Extraction**: Extract structured pricing data from HTML content
- **Caching**: Cache scraped data to avoid repeated requests

## Core Classes

### PricingScraper

Main class for scraping pricing data from provider websites.

#### Initialization

```python
def __init__(self):
    self.data_dir = "data/pricing"
    os.makedirs(self.data_dir, exist_ok=True)
```

**Data Directory Structure:**
- `data/pricing/`: Main directory for pricing data
- `data/pricing/*_pricing_raw.html`: Raw HTML content
- `data/pricing/*_pricing.json`: Structured JSON data

#### Core Methods

##### `fetch_gemini_pricing() -> Dict`
Fetch Gemini pricing data from Google's pricing page.

**Returns:**
- `Dict`: Gemini pricing data

**Example:**
```python
from modules.pricing_scraper import PricingScraper

scraper = PricingScraper()

# Fetch Gemini pricing
gemini_pricing = scraper.fetch_gemini_pricing()

if gemini_pricing:
    print(f"Fetched Gemini pricing: {len(gemini_pricing['models'])} models")
    for model in gemini_pricing['models']:
        print(f"  {model['model']}: ${model['input_price_per_1k']:.4f} input")
else:
    print("Failed to fetch Gemini pricing")
```

**Gemini Pricing Format:**
```python
{
    "provider": "gemini",
    "name": "Google Gemini",
    "models": [
        {
            "model": "gemini-pro",
            "input_price_per_1k": 0.0005,
            "output_price_per_1k": 0.0015,
            "context_window": 32768,
            "capabilities": ["text", "chat", "completion"]
        },
        {
            "model": "gemini-pro-vision",
            "input_price_per_1k": 0.0005,
            "output_price_per_1k": 0.0015,
            "context_window": 16384,
            "capabilities": ["text", "chat", "completion", "vision"]
        }
    ],
    "last_updated": "2024-01-01T10:00:00Z",
    "source": "scraped"
}
```

##### `fetch_openai_pricing() -> Dict`
Fetch OpenAI pricing data from their pricing page.

**Returns:**
- `Dict`: OpenAI pricing data

**Example:**
```python
# Fetch OpenAI pricing
openai_pricing = scraper.fetch_openai_pricing()

if openai_pricing:
    print(f"Fetched OpenAI pricing: {len(openai_pricing['models'])} models")
    for model in openai_pricing['models']:
        print(f"  {model['model']}: ${model['input_price_per_1k']:.4f} input")
else:
    print("Failed to fetch OpenAI pricing")
```

##### `fetch_anthropic_pricing() -> Dict`
Fetch Anthropic pricing data from their pricing page.

**Returns:**
- `Dict`: Anthropic pricing data

**Example:**
```python
# Fetch Anthropic pricing
anthropic_pricing = scraper.fetch_anthropic_pricing()

if anthropic_pricing:
    print(f"Fetched Anthropic pricing: {len(anthropic_pricing['models'])} models")
    for model in anthropic_pricing['models']:
        print(f"  {model['model']}: ${model['input_price_per_1k']:.4f} input")
else:
    print("Failed to fetch Anthropic pricing")
```

##### `fetch_all_pricing() -> Dict[str, Any]`
Fetch pricing data from all supported providers.

**Returns:**
- `Dict[str, Any]`: All provider pricing data

**Example:**
```python
# Fetch all pricing data
all_pricing = scraper.fetch_all_pricing()

print(f"Fetched pricing for {len(all_pricing['providers'])} providers")
for provider, data in all_pricing['providers'].items():
    print(f"  {provider}: {len(data['models'])} models")
```

**All Pricing Format:**
```python
{
    "timestamp": "2024-01-01T10:00:00Z",
    "providers": {
        "gemini": {
            "provider": "gemini",
            "name": "Google Gemini",
            "models": [...],
            "last_updated": "2024-01-01T10:00:00Z",
            "source": "scraped"
        },
        "openai": {
            "provider": "openai",
            "name": "OpenAI",
            "models": [...],
            "last_updated": "2024-01-01T10:00:00Z",
            "source": "scraped"
        }
    },
    "summary": {
        "total_providers": 3,
        "total_models": 12,
        "providers_with_data": 3,
        "errors": []
    }
}
```

##### `_extract_gemini_pricing(content: str) -> Dict`
Extract pricing data from Gemini HTML content.

**Parameters:**
- `content` (str): HTML content from Gemini pricing page

**Returns:**
- `Dict`: Extracted pricing data

**Example:**
```python
# Extract pricing from HTML content
with open("gemini_pricing_raw.html", "r") as f:
    html_content = f.read()

pricing_data = scraper._extract_gemini_pricing(html_content)
print(f"Extracted {len(pricing_data['models'])} models from HTML")
```

## Usage Examples

### Basic Pricing Scraping
```python
from modules.pricing_scraper import PricingScraper

# Initialize scraper
scraper = PricingScraper()

# Fetch pricing for specific provider
gemini_pricing = scraper.fetch_gemini_pricing()

if gemini_pricing:
    print("✅ Gemini pricing fetched successfully")
    for model in gemini_pricing['models']:
        print(f"  {model['model']}: ${model['input_price_per_1k']:.4f} input, ${model['output_price_per_1k']:.4f} output")
else:
    print("❌ Failed to fetch Gemini pricing")
```

### Scrape All Providers
```python
# Scrape pricing from all providers
all_pricing = scraper.fetch_all_pricing()

print(f"Scraped pricing for {len(all_pricing['providers'])} providers")
print(f"Total models: {all_pricing['summary']['total_models']}")

# Display results
for provider, data in all_pricing['providers'].items():
    print(f"\n{data['name']}:")
    print(f"  Models: {len(data['models'])}")
    print(f"  Last updated: {data['last_updated']}")
    
    # Show cheapest model
    if data['models']:
        cheapest = min(data['models'], key=lambda x: x['input_price_per_1k'])
        print(f"  Cheapest: {cheapest['model']} (${cheapest['input_price_per_1k']:.4f} input)")
```

### Error Handling
```python
def safe_scrape_pricing(provider: str):
    """Safely scrape pricing with error handling."""
    try:
        if provider == "gemini":
            return scraper.fetch_gemini_pricing()
        elif provider == "openai":
            return scraper.fetch_openai_pricing()
        elif provider == "anthropic":
            return scraper.fetch_anthropic_pricing()
        else:
            print(f"Unknown provider: {provider}")
            return None
    except Exception as e:
        print(f"❌ Failed to scrape {provider} pricing: {e}")
        return None

# Safe scraping
providers = ["gemini", "openai", "anthropic"]
for provider in providers:
    pricing = safe_scrape_pricing(provider)
    if pricing:
        print(f"✅ {provider}: {len(pricing['models'])} models")
    else:
        print(f"❌ {provider}: Failed")
```

### Data Storage and Retrieval
```python
def scrape_and_store_pricing():
    """Scrape pricing and store locally."""
    scraper = PricingScraper()
    
    # Fetch all pricing
    all_pricing = scraper.fetch_all_pricing()
    
    # Store in JSON format
    import json
    with open("data/pricing/all_pricing.json", "w") as f:
        json.dump(all_pricing, f, indent=2)
    
    print("✅ Pricing data stored locally")
    
    # Verify storage
    with open("data/pricing/all_pricing.json", "r") as f:
        stored_data = json.load(f)
    
    print(f"Stored data: {len(stored_data['providers'])} providers")
    return stored_data

# Scrape and store
stored_data = scrape_and_store_pricing()
```

## Integration with LaborForge

### Pricing Manager Integration
```python
# The scraper integrates with the pricing manager
from modules.pricing_manager import PricingManager

# Use scraper data with pricing manager
def update_pricing_with_scraper():
    """Update pricing using scraper data."""
    scraper = PricingScraper()
    manager = PricingManager()
    
    # Scrape latest pricing
    scraped_data = scraper.fetch_all_pricing()
    
    # Update pricing manager
    for provider, data in scraped_data['providers'].items():
        manager.update_provider_pricing(provider, data)
    
    print("✅ Pricing updated with scraped data")
```

### Database Integration
```python
# Store scraped data in database
from modules.database import SessionLocal
from modules.models import ModelPricingData

def store_scraped_pricing():
    """Store scraped pricing in database."""
    scraper = PricingScraper()
    all_pricing = scraper.fetch_all_pricing()
    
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
                    fetch_status="success",
                    source="scraped"
                )
                db.add(pricing_record)
        
        db.commit()
        print("✅ Scraped pricing stored in database")
    except Exception as e:
        print(f"❌ Failed to store scraped pricing: {e}")
        db.rollback()
    finally:
        db.close()
```

### API Integration
```python
# Use scraper in API endpoints
from fastapi import APIRouter

router = APIRouter()

@router.post("/api/pricing/scrape")
def scrape_pricing_api():
    """Scrape pricing from all providers."""
    scraper = PricingScraper()
    all_pricing = scraper.fetch_all_pricing()
    return all_pricing

@router.post("/api/pricing/scrape/{provider}")
def scrape_provider_pricing_api(provider: str):
    """Scrape pricing for a specific provider."""
    scraper = PricingScraper()
    
    if provider == "gemini":
        pricing = scraper.fetch_gemini_pricing()
    elif provider == "openai":
        pricing = scraper.fetch_openai_pricing()
    elif provider == "anthropic":
        pricing = scraper.fetch_anthropic_pricing()
    else:
        return {"error": "Unknown provider"}
    
    return pricing
```

## Performance Considerations

### Web Scraping Efficiency
- **Rate Limiting**: Implement rate limiting to avoid overwhelming target websites
- **Caching**: Cache scraped data to avoid repeated requests
- **Error Handling**: Handle network errors and timeouts gracefully
- **Concurrent Scraping**: Use concurrent scraping for multiple providers

### Data Processing
- **HTML Parsing**: Efficient HTML parsing for large documents
- **Data Extraction**: Optimize data extraction patterns
- **Storage**: Efficient storage of scraped data
- **Cleanup**: Clean up temporary files and data

## Error Handling

### Network Errors
```python
try:
    pricing = scraper.fetch_gemini_pricing()
except requests.exceptions.RequestException as e:
    logger.error(f"Network error fetching Gemini pricing: {e}")
    return None
except Exception as e:
    logger.error(f"Unexpected error: {e}")
    return None
```

### Parsing Errors
```python
try:
    pricing_data = scraper._extract_gemini_pricing(html_content)
except Exception as e:
    logger.error(f"Failed to parse Gemini pricing: {e}")
    return None
```

## Security Considerations

### Web Scraping Ethics
- **Respect robots.txt**: Check and respect robots.txt files
- **Rate Limiting**: Implement appropriate rate limiting
- **User Agent**: Use appropriate User-Agent headers
- **Terms of Service**: Respect website terms of service

### Data Security
- **Input Validation**: Validate scraped data before processing
- **Sanitization**: Sanitize scraped data to prevent injection attacks
- **Access Control**: Implement proper access controls for scraped data

## Dependencies

- `os`: Operating system interface
- `json`: JSON data handling
- `logging`: Logging functionality
- `requests`: HTTP requests for web scraping
- `datetime`: Date and time operations
- `typing`: Type hints and annotations
- `urllib.parse`: URL parsing utilities
- `re`: Regular expressions for data extraction
