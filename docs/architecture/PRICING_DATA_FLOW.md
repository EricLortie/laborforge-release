# How Pricing is Determined for Models

**Date**: 2025-10-12  
**Status**: Current Architecture

---

## TL;DR

**Question**: "How are you determining the costs for models?"

**Answer**: The system has **MULTIPLE pricing data sources** with a priority hierarchy:

1. **Primary Source**: Database tables (`ModelPricingData` / `ProviderModel`)
2. **Population Method 1**: Dynamic fetching from provider APIs (via `DynamicPricingManager`)
3. **Population Method 2**: Web scraping provider pricing pages (via `PricingScraper`)
4. **Fallback**: Hardcoded special cases (e.g., Ollama = $0.00 for local models)

**Current Issue**: Pricing data is **NOT automatically populated** - it must be manually triggered via scripts.

---

## Cost Calculation Flow

### **Step 1: Message Cost Calculation**

When a message is created with LLM usage:

```python
# modules/cost_tracker.py::calculate_message_cost()
def calculate_message_cost(message: Message) -> float:
    # 1. Extract message details
    provider = message.provider_used  # e.g., "openai"
    model_name = message.model_used   # e.g., "gpt-4"
    input_tokens = message.input_tokens  # e.g., 1500
    output_tokens = message.output_tokens  # e.g., 500
    
    # 2. Get pricing from PricingManager
    pricing = PricingManager().get_pricing_for_model(provider, model_name)
    # Returns: {"input_price_1k": 0.03, "output_price_1k": 0.06}
    
    # 3. Calculate cost
    input_cost = (1500 / 1000) * 0.03 = $0.045
    output_cost = (500 / 1000) * 0.06 = $0.030
    total_cost = $0.075
    
    return total_cost
```

---

## Pricing Data Sources (Priority Order)

### **Source 1: Database Tables** (Primary)

The system queries these tables in order:

#### **A. `ProviderModel` Table** (Preferred, New)

```python
# modules/models.py::ProviderModel
class ProviderModel(Base):
    provider = "openai"
    model_name = "gpt-4"
    
    # Pricing fields
    input_price_per_1k_tokens = 0.03    # $0.03 per 1k input tokens
    output_price_per_1k_tokens = 0.06   # $0.06 per 1k output tokens
    
    # Additional pricing for other modalities
    audio_input_price_per_minute = 0.006
    audio_output_price_per_minute = 0.015
    video_output_price_per_minute = 1.20  # NEW in Phase 1
    image_output_price = 0.04
```

**Status**: ✅ **Preferred** but ⚠️ **NOT AUTOMATICALLY POPULATED**

#### **B. `ModelPricingData` Table** (Fallback, Deprecated)

```python
# modules/models.py::ModelPricingData
class ModelPricingData(Base):
    provider = "openai"
    model_name = "gpt-4"
    input_token_price_1k = 0.03
    output_token_price_1k = 0.06
    fetch_source = "dynamic_pricing_manager"
    fetch_status = "success"
    last_updated = "2025-10-12T10:00:00"
```

**Status**: ⚠️ **DEPRECATED** in favor of `ProviderModel`, but still queried as fallback

---

### **Source 2: Dynamic Pricing Manager** (Auto-Discovery)

Queries provider APIs directly for pricing information.

```python
# modules/dynamic_pricing.py::DynamicPricingManager
class DynamicPricingManager:
    def discover_all_models_and_pricing(self):
        """Query provider APIs for current pricing."""
        # Example: OpenAI API
        response = requests.get("https://api.openai.com/v1/models")
        
        # Parse response for pricing
        for model in response.json()["data"]:
            pricing = self._extract_pricing(model)
            # Store in ModelPricingData table
            self._store_pricing(model, pricing)
```

**Providers Supported**:
- ✅ Gemini (via Google Generative AI API)
- ⚠️ OpenAI (no pricing in API, needs scraping)
- ⚠️ Anthropic (no pricing in API, needs scraping)
- ⚠️ Others (varies by provider)

**Issue**: Most providers **DON'T expose pricing via API** (only model lists).

**Status**: ⚠️ **PARTIALLY WORKING** (Gemini works, others need scraping)

---

### **Source 3: Web Scraping** (Fallback)

Scrapes provider pricing pages when API doesn't provide pricing.

```python
# modules/pricing_scraper.py::PricingScraper
class PricingScraper:
    def fetch_gemini_pricing(self):
        """Scrape Google's pricing page."""
        url = "https://ai.google.dev/gemini-api/docs/pricing"
        response = requests.get(url)
        
        # Parse HTML for pricing tables
        pricing_data = self._extract_gemini_pricing(response.text)
        
        # Store in database
        self._store_pricing(pricing_data)
```

**Providers Supported**:
- ⚠️ Gemini (HTML scraping)
- ⚠️ OpenAI (not implemented)
- ⚠️ Anthropic (not implemented)

**Issue**: **FRAGILE** - breaks when provider changes HTML structure.

**Status**: ⚠️ **NOT RELIABLE** (HTML changes break scraper)

---

### **Source 4: Hardcoded Fallbacks** (Special Cases)

For specific scenarios where pricing is known or irrelevant.

```python
# modules/pricing_manager.py::PricingManager
def get_pricing_for_model(provider, model_name):
    # Special case: Local models (free)
    if provider == 'ollama':
        return {
            "input_price_1k": 0.0,
            "output_price_1k": 0.0,
            "source": "local_free_model"
        }
```

**Special Cases**:
- ✅ Ollama (local models = $0.00)
- ⚠️ Other local models should be added here

**Status**: ✅ **WORKING** but limited scope

---

## How Pricing Data is Populated

### **Method 1: Manual Script Execution**

**Scripts Available**:

1. **`scripts/fetch_pricing_data.py`**:
   ```bash
   docker-compose -f docker/docker-compose.dev.yml exec api python scripts/fetch_pricing_data.py
   ```
   - Uses `PricingScraper` to scrape provider websites
   - Stores in `ModelPricingData` table
   - **Issue**: Fragile, breaks when HTML changes

2. **`modules/pricing.py::PricingDataFetcher`**:
   ```python
   from modules.pricing import PricingDataFetcher
   
   fetcher = PricingDataFetcher()
   results = fetcher.fetch_pricing_data()
   ```
   - Uses `DynamicPricingManager` for API-based discovery
   - Falls back to scraping if API doesn't provide pricing
   - Stores in `ModelPricingData` table

**Status**: ⚠️ **MANUAL** - must be run by user, not automatic

---

### **Method 2: Scheduled Agent Workflow** (Mentioned, Not Found)

From the deep dive analysis, there was mention of:

> "There's already a lot of price tracking code related to litellm and some custom stuff, and there's a scheduled agent workflow that's about going out and looking up prices."

**Expected Workflow**:
```python
# Hypothetical scheduled task
@scheduler.scheduled_job('cron', hour=2)  # Run daily at 2am
def update_pricing_data():
    """Scheduled task to update pricing from provider APIs."""
    fetcher = PricingDataFetcher()
    results = fetcher.fetch_pricing_data()
    
    # Log results
    logger.info(f"Updated pricing for {results['total_models']} models")
```

**Status**: ⚠️ **NOT FOUND IN CODEBASE** (may exist, needs verification)

---

### **Method 3: Manual Database Seeding** (Recommended for MVP)

For MVP/development, manually insert pricing data:

```sql
-- Insert OpenAI GPT-4 pricing
INSERT INTO provider_models (
    provider, model_name, model_id,
    input_price_per_1k_tokens, output_price_per_1k_tokens,
    data_source, is_available
) VALUES (
    'openai', 'gpt-4', 'gpt-4',
    0.03, 0.06,  -- Pricing as of Oct 2025
    'manual_seed', true
);

-- Insert Anthropic Claude pricing
INSERT INTO provider_models (
    provider, model_name, model_id,
    input_price_per_1k_tokens, output_price_per_1k_tokens,
    data_source, is_available
) VALUES (
    'anthropic', 'claude-3-5-sonnet', 'claude-3-5-sonnet-20241022',
    0.003, 0.015,  -- Pricing as of Oct 2025
    'manual_seed', true
);
```

**Status**: ⚠️ **RECOMMENDED** for immediate use, but not scalable

---

## Current Problems

### **Problem 1: No Automatic Pricing Updates** 🔴

**Issue**: Pricing data is **NOT automatically populated** or updated.

**Impact**:
- New models have no pricing data
- Pricing changes not reflected (e.g., OpenAI price drops)
- `calculate_message_cost()` returns $0.00 for most models

**Solution**: 
- Implement scheduled task to update pricing daily
- Use `PricingDataFetcher` to fetch from APIs + scraping
- Store in `ProviderModel` table (not deprecated `ModelPricingData`)

---

### **Problem 2: Fragmented Pricing Sources** ⚠️

**Issue**: Pricing data scattered across:
- `ProviderModel` table (preferred)
- `ModelPricingData` table (deprecated)
- YAML files (MCP servers only)
- Hardcoded fallbacks

**Impact**:
- Inconsistent pricing data
- Hard to maintain
- Video pricing in YAML, LLM pricing in database

**Solution** (Phase 5 of roadmap):
- Migrate all pricing to `ProviderModel` table
- Deprecate `ModelPricingData` and YAML pricing
- Single source of truth

---

### **Problem 3: Most Providers Don't Expose Pricing via API** ⚠️

**Issue**: Only Gemini exposes some pricing via API. OpenAI, Anthropic, etc. don't.

**Impact**:
- Must rely on fragile web scraping
- Pricing updates delayed or broken
- Manual work to keep pricing current

**Solutions**:
1. **Short-term**: Manual database seeding for common models
2. **Medium-term**: Web scraping with error handling and alerts
3. **Long-term**: Subscribe to provider pricing updates (email, RSS, etc.)

---

## Recommended Architecture (Phase 5)

### **Single Source of Truth: `ProviderModel` Table**

```python
# All pricing in ProviderModel, populated by multiple methods

class ProviderModel(Base):
    # LLM pricing
    input_price_per_1k_tokens = 0.03
    output_price_per_1k_tokens = 0.06
    
    # Video pricing (NEW)
    video_output_price_per_minute = 1.20
    
    # Audio pricing
    audio_output_price_per_minute = 0.015
    
    # Image pricing
    image_output_price = 0.04
    
    # Metadata
    pricing_last_updated = datetime
    pricing_source = "api" | "scraping" | "manual" | "mcp"
```

### **Multiple Population Methods** (Fallback Chain)

```python
def update_pricing_for_model(provider, model_name):
    """Update pricing using best available method."""
    
    # Method 1: Provider API (preferred)
    if provider_has_pricing_api(provider):
        pricing = fetch_from_api(provider, model_name)
        if pricing:
            store_pricing(pricing, source="api")
            return
    
    # Method 2: Web scraping (fallback)
    try:
        pricing = scrape_pricing_page(provider, model_name)
        if pricing:
            store_pricing(pricing, source="scraping")
            return
    except ScrapingError:
        logger.warning(f"Scraping failed for {provider}")
    
    # Method 3: Manual fallback (last resort)
    pricing = get_manual_pricing(provider, model_name)
    if pricing:
        store_pricing(pricing, source="manual")
    else:
        logger.error(f"No pricing available for {provider}/{model_name}")
```

### **Scheduled Updates**

```python
# Run daily at 2am
@scheduler.scheduled_job('cron', hour=2)
def update_all_pricing():
    """Update pricing for all providers."""
    providers = ["openai", "anthropic", "gemini", "deepseek", ...]
    
    for provider in providers:
        models = get_models_for_provider(provider)
        for model in models:
            try:
                update_pricing_for_model(provider, model)
            except Exception as e:
                logger.error(f"Failed to update {provider}/{model}: {e}")
    
    # Send notification if many failures
    if failures > threshold:
        send_alert("Pricing update failed for many models")
```

---

## How to Verify Pricing is Working

### **Check Database**

```sql
-- Check if pricing exists for a model
SELECT 
    provider,
    model_name,
    input_price_per_1k_tokens,
    output_price_per_1k_tokens,
    data_source,
    last_verified
FROM provider_models
WHERE provider = 'openai' AND model_name = 'gpt-4';
```

### **Check via API**

```bash
# Query pricing via PricingManager
docker-compose -f docker/docker-compose.dev.yml exec api python -c "
from modules.pricing_manager import PricingManager
pricing = PricingManager().get_pricing_for_model('openai', 'gpt-4')
print(pricing)
"
```

**Expected Output**:
```python
{
    'input_price_1k': 0.03,
    'output_price_1k': 0.06,
    'source': 'provider_model',
    'last_updated': '2025-10-12T10:00:00'
}
```

**If Returns `None`**:
- No pricing data in database
- Need to run pricing scripts or manually seed

---

## Immediate Action Items

### **For Production Readiness**

1. **Manually Seed Common Models** (1-2 hours):
   - Create SQL script with current pricing for top 20 models
   - OpenAI: GPT-4, GPT-4-Turbo, GPT-3.5
   - Anthropic: Claude 3.5 Sonnet, Claude 3 Opus
   - Google: Gemini 1.5 Pro, Gemini 1.5 Flash
   - Insert into `ProviderModel` table

2. **Test Cost Calculation** (30 minutes):
   - Send test messages with each provider
   - Query `/api/analytics/costs/platform`
   - Verify costs > $0.00 for LLM usage

3. **Set Up Pricing Update Script** (2-3 hours):
   - Create scheduled task to run `PricingDataFetcher`
   - Run daily at 2am
   - Send alerts if updates fail
   - Log pricing changes for audit

4. **Document Current Pricing** (1 hour):
   - Create `imports/system/model_pricing_seed.sql`
   - Document last update date
   - Document source (e.g., "OpenAI pricing page, Oct 12 2025")

---

## Summary

**How Pricing is Determined**:
1. **Database Query**: Check `ProviderModel` table first
2. **Fallback**: Check `ModelPricingData` table
3. **Special Cases**: Hardcoded (Ollama = $0.00)
4. **Missing**: Return `None`, log warning, cost = $0.00

**How Pricing is Populated**:
1. **Dynamic API Fetching**: `DynamicPricingManager` (Gemini works, others limited)
2. **Web Scraping**: `PricingScraper` (fragile, breaks often)
3. **Manual Seeding**: SQL inserts (recommended for MVP)
4. **Scheduled Updates**: Not implemented (planned)

**Current Status**:
- ⚠️ **No automatic pricing updates**
- ⚠️ **Most models have no pricing data**
- ⚠️ **`calculate_message_cost()` works but needs pricing data**
- ✅ **Infrastructure is ready** (just needs pricing data populated)

**Next Steps**:
1. Manually seed pricing for common models (IMMEDIATE)
2. Test cost calculation works (IMMEDIATE)
3. Set up scheduled pricing updates (SHORT-TERM)
4. Unify pricing sources (LONG-TERM, Phase 5)



