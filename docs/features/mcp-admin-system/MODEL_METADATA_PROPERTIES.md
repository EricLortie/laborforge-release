# ProviderModel Schema - Complete Property Reference

**Last Updated**: 2025-09-30  
**Status**: ✅ Migration Complete - Table Exists in Database

---

## Overview

The `provider_models` table stores **comprehensive metadata** for all LLM models across all providers. It currently has **64 fields** organized into 10 logical categories.

---

## 📋 Complete Field List (64 Fields)

### 1️⃣ **Primary Key** (1 field)
| Field | Type | Description |
|-------|------|-------------|
| `id` | Integer | Auto-incrementing primary key |

---

### 2️⃣ **Model Identification** (3 fields)
| Field | Type | Indexed | Description |
|-------|------|---------|-------------|
| `provider` | String(100) | ✅ | Provider name (e.g., "openrouter", "openai") |
| `model_name` | String(255) | ✅ | Model name as used in configs (e.g., "openai/gpt-oss-120b") |
| `model_id` | String(255) | ❌ | Provider's internal model ID |

**Unique Constraint**: `(provider, model_name)` - prevents duplicates

---

### 3️⃣ **Display Information** (4 fields)
| Field | Type | Description |
|-------|------|-------------|
| `display_name` | String(255) | Human-readable name for UI (e.g., "GPT-OSS 120B") |
| `description` | Text | Model description/capabilities summary |
| `model_family` | String(100) | Model family (e.g., "gpt", "llama", "claude") |
| `model_version` | String(50) | Version identifier (e.g., "3.5", "4.0") |

---

### 4️⃣ **Capabilities - Boolean Flags** (10 fields)
| Field | Type | Indexed | Default | Description |
|-------|------|---------|---------|-------------|
| `supports_function_calling` | Boolean | ✅ | False | Native tool/function calling support |
| `supports_streaming` | Boolean | ❌ | True | SSE streaming support |
| `supports_vision` | Boolean | ✅ | False | Image input support |
| `supports_audio_input` | Boolean | ❌ | False | Audio/speech input support |
| `supports_audio_output` | Boolean | ❌ | False | Audio/speech output (TTS) |
| `supports_video_input` | Boolean | ❌ | False | Video input support |
| `supports_video_output` | Boolean | ❌ | False | Video generation support |
| `supports_image_generation` | Boolean | ❌ | False | Image generation (DALL-E, Flux, etc.) |
| `supports_code_execution` | Boolean | ❌ | False | Built-in code interpreter |
| `supports_web_browsing` | Boolean | ❌ | False | Built-in web browsing |

**Why These Matter**:
- **Fast filtering**: Indexed fields enable `WHERE supports_function_calling = true` queries
- **UI badges**: Display capability icons in model selectors
- **Auto-routing**: Route conversations to appropriate models based on needs

---

### 5️⃣ **Technical Specifications** (10 fields)
| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `context_window` | Integer | NULL | Total context window in tokens |
| `max_input_tokens` | Integer | NULL | Maximum input tokens |
| `max_output_tokens` | Integer | NULL | Maximum output tokens per request |
| `max_temperature` | Float | 2.0 | Maximum temperature value |
| `min_temperature` | Float | 0.0 | Minimum temperature value |
| `supports_top_p` | Boolean | True | Supports nucleus sampling |
| `supports_top_k` | Boolean | False | Supports top-k sampling |
| `supports_frequency_penalty` | Boolean | False | Supports frequency penalty parameter |
| `supports_presence_penalty` | Boolean | False | Supports presence penalty parameter |

**Why These Matter**:
- **Validation**: Prevent invalid parameter values in API calls
- **UI controls**: Show/hide parameter sliders based on support
- **Context management**: Track which models can handle large documents

---

### 6️⃣ **Pricing - USD** (10 fields)
| Field | Type | Precision | Description |
|-------|------|-----------|-------------|
| `input_price_per_1k_tokens` | DECIMAL | 12,8 | Input cost per 1,000 tokens |
| `output_price_per_1k_tokens` | DECIMAL | 12,8 | Output cost per 1,000 tokens |
| `input_price_per_1m_tokens` | DECIMAL | 12,6 | Input cost per 1 million tokens |
| `output_price_per_1m_tokens` | DECIMAL | 12,6 | Output cost per 1 million tokens |
| `image_input_price` | DECIMAL | 12,8 | Cost per image analyzed |
| `image_output_price` | DECIMAL | 12,8 | Cost per image generated |
| `audio_input_price_per_minute` | DECIMAL | 12,8 | Audio transcription cost per minute |
| `audio_output_price_per_minute` | DECIMAL | 12,8 | TTS cost per minute |
| `video_input_price_per_minute` | DECIMAL | 12,8 | Video analysis cost per minute |
| `currency` | String(3) | 'USD' | Currency code |

**Why These Matter**:
- **Cost tracking**: Calculate exact costs for conversations
- **Budget alerts**: Warn users when approaching limits
- **Model comparison**: Compare cost-effectiveness across providers
- **Free tier detection**: `input_price_per_1m_tokens = 0` indicates free models

**Precision Details**:
- `DECIMAL(12,8)` allows prices from $0.00000001 to $9,999.99999999
- `DECIMAL(12,6)` allows prices from $0.000001 to $999,999.999999
- Supports micro-pricing for cheap models and high-cost premium models

---

### 7️⃣ **Performance Characteristics** (5 fields)
| Field | Type | Description |
|-------|------|-------------|
| `avg_latency_ms` | Integer | Average response latency in milliseconds |
| `avg_tokens_per_second` | Float | Average generation speed |
| `availability_percentage` | Float | Uptime percentage (0-100) |
| `rate_limit_rpm` | Integer | Requests per minute limit |
| `rate_limit_tpm` | Integer | Tokens per minute limit |

**Why These Matter**:
- **User experience**: Route to faster models for real-time chat
- **Reliability**: Avoid models with poor uptime
- **Rate limiting**: Track and respect provider limits
- **Benchmarking**: Compare performance across models

---

### 8️⃣ **Model Status** (6 fields)
| Field | Type | Indexed | Default | Description |
|-------|------|---------|---------|-------------|
| `is_available` | Boolean | ✅ | True | Model is currently available via API |
| `is_deprecated` | Boolean | ✅ | False | Model marked for deprecation |
| `is_beta` | Boolean | ❌ | False | Beta/experimental status |
| `is_preview` | Boolean | ❌ | False | Preview/early access status |
| `deprecation_date` | TIMESTAMP | ❌ | NULL | When deprecation was announced |
| `sunset_date` | TIMESTAMP | ❌ | NULL | When model will be removed |

**Why These Matter**:
- **Auto-hiding**: Filter out deprecated models in UI
- **Migrations**: Alert users to switch before sunset date
- **Beta warnings**: Show warning badges for unstable models

---

### 9️⃣ **Data Provenance & Verification** (6 fields)
| Field | Type | Indexed | Description |
|-------|------|---------|-------------|
| `data_source` | String(50) | ❌ | How data was obtained: "provider_api", "agent_research", "curated", "manual" |
| `verification_url` | String(500) | ❌ | URL to official documentation |
| `verification_method` | String(100) | ❌ | How data was verified: "api_test", "doc_scrape", "manual_review" |
| `last_verified` | TIMESTAMP | ✅ | When data was last verified |
| `verified_by` | String(255) | ❌ | Who/what verified: "admin-agent", "user:email@example.com" |
| `confidence_score` | Float | ❌ | Confidence in data accuracy (0.0-1.0) |

**Why These Matter**:
- **Trust**: Know which data is official vs inferred
- **Staleness detection**: Flag models not verified in 90+ days
- **Audit trail**: Track who made changes and why
- **Quality scoring**: Prioritize high-confidence data

---

### 🔟 **Metadata & Timestamps** (5 fields)
| Field | Type | Description |
|-------|------|-------------|
| `raw_api_response` | JSON | Original API response from provider (for debugging) |
| `extended_metadata` | JSON | Additional provider-specific fields |
| `tags` | JSON | Array of tags (e.g., ["free", "vision", "recommended"]) |
| `created_at` | TIMESTAMP | When record was created |
| `updated_at` | TIMESTAMP | When record was last modified |

**Why These Matter**:
- **Debugging**: Compare database data with raw API response
- **Extensibility**: Store provider-specific fields without schema changes
- **Categorization**: Tag models for filtering ("free-tier", "production-ready")
- **Change tracking**: Know when data was last updated

---

## 🔍 What's Currently Captured

### ✅ **Already Tracked**
1. **Token Costs** - Both per 1K and per 1M tokens (input/output)
2. **Multimodal Pricing** - Image, audio, video costs
3. **Capabilities** - 10 boolean flags for major features
4. **Technical Specs** - Context window, token limits, parameter support
5. **Performance** - Latency, throughput, rate limits
6. **Status** - Availability, deprecation, beta/preview flags
7. **Provenance** - Source, verification, confidence

### ❌ **Not Yet Tracked** (Potential Additions)
1. **Training Cutoff Date** - When model's training data ends
2. **License Type** - Apache 2.0, proprietary, etc.
3. **Model Size** - Parameter count (7B, 70B, 405B)
4. **Quantization** - FP16, INT8, 4-bit, etc.
5. **Hosting Type** - Cloud, on-premise, hybrid
6. **Compliance Certifications** - SOC2, HIPAA, GDPR
7. **Language Support** - Multilingual capabilities
8. **Safety Ratings** - Content moderation scores

---

## 💰 Pricing Data: LiteLLM vs Agential Flow

### **Question**: Should we use LiteLLM for pricing data or our agent workflow?

### **Answer**: Use **BOTH** - They complement each other

---

### **LiteLLM Pricing Database**

**What It Provides**:
- ✅ Comprehensive pricing for **100+ providers**
- ✅ Regularly updated by LiteLLM team
- ✅ Structured JSON format
- ✅ Both per-token and per-request pricing
- ✅ Currency conversion support

**How to Access**:
```python
from litellm import get_model_cost_map

cost_map = get_model_cost_map()
# Returns:
# {
#   "gpt-4": {
#     "input_cost_per_token": 0.00003,
#     "output_cost_per_token": 0.00006,
#     ...
#   }
# }
```

**Pros**:
- 🟢 **Fast**: Pre-compiled data, no API calls needed
- 🟢 **Reliable**: Maintained by LiteLLM team
- 🟢 **Comprehensive**: Covers most major providers
- 🟢 **Versioned**: Can track pricing history

**Cons**:
- 🔴 **Static**: Only updated when LiteLLM releases
- 🔴 **Generic**: Doesn't track OpenRouter-specific free tier
- 🔴 **No real-time changes**: Misses flash sales, rate limit changes
- 🔴 **Limited metadata**: Just pricing, no capabilities

---

### **Agent Workflow (Web Search + Scraping)**

**What It Provides**:
- ✅ **Real-time pricing** from provider websites
- ✅ **Free tier detection** (OpenRouter, Together AI)
- ✅ **Promotional pricing** (temporary discounts)
- ✅ **Rate limit changes** (detected from docs)
- ✅ **Capability verification** (beyond just pricing)

**How It Works**:
```python
# Agent workflow:
1. Search: "OpenRouter gpt-oss-120b pricing"
2. Parse: Extract from https://openrouter.ai/models
3. Verify: Check official OpenAI docs
4. Store: upsert_model(db, {
     "input_price_per_1m_tokens": 0.0,  # FREE!
     "verification_url": "https://openrouter.ai/...",
     "last_verified": datetime.utcnow()
   })
```

**Pros**:
- 🟢 **Up-to-date**: Catches changes within days
- 🟢 **Free tier aware**: Detects OpenRouter free models
- 🟢 **Comprehensive**: Gets capabilities + pricing + performance
- 🟢 **Verified**: Links to official sources

**Cons**:
- 🔴 **Slower**: Requires web searches
- 🔴 **Error-prone**: Scraping can break if sites change
- 🔴 **Costs API calls**: Web search tool usage
- 🔴 **Needs verification**: AI might misread pricing

---

### **Recommended Hybrid Approach**

```python
# Initial Seeding (Phase 2.2)
def seed_provider_models(db):
    """Use LiteLLM for bulk seeding"""
    from litellm import model_cost
    
    for model_name, cost_data in model_cost.items():
        upsert_model(db, {
            "provider": extract_provider(model_name),
            "model_name": model_name,
            "input_price_per_1m_tokens": cost_data["input_cost_per_token"] * 1_000_000,
            "output_price_per_1m_tokens": cost_data["output_cost_per_token"] * 1_000_000,
            "data_source": "litellm",
            "verification_url": "https://github.com/BerriAI/litellm",
            "confidence_score": 0.85,  # High confidence, but not agent-verified
            "last_verified": datetime.utcnow()
        })

# Weekly Agent Research (Phase 4-6)
def agent_research_workflow(db):
    """Use agent for weekly updates + free tier detection"""
    
    # Step 1: Sync from OpenRouter API
    new_models = sync_models_from_api(provider="openrouter")
    
    # Step 2: Agent researches each new model
    for model in new_models:
        # Web search: "OpenRouter {model} pricing capabilities"
        search_results = web_search(f"OpenRouter {model} pricing")
        
        # Extract from OpenRouter page
        pricing = extract_pricing(search_results)
        capabilities = extract_capabilities(search_results)
        
        # Verify with official docs
        verification_url = find_official_docs(model)
        
        # Update database
        upsert_model(db, {
            **pricing,
            **capabilities,
            "data_source": "agent_research",
            "verification_url": verification_url,
            "confidence_score": 0.95,  # Agent-verified
            "verified_by": "admin-agent",
            "last_verified": datetime.utcnow()
        })
    
    # Step 3: Re-verify LiteLLM data for changes
    stale_models = get_models_not_verified_in_days(db, days=30)
    for model in stale_models:
        # Agent checks if pricing changed
        current_pricing = web_search_pricing(model)
        if current_pricing != model.pricing:
            track_capability_change(db, model.id, "pricing", 
                                   old=model.pricing, new=current_pricing)
```

---

### **Hybrid Strategy Benefits**

| Source | Use Case | Frequency | Confidence |
|--------|----------|-----------|------------|
| **LiteLLM** | Initial seeding | Once (startup) | 0.85 |
| **OpenRouter API** | Discover new models | Weekly | 0.90 |
| **Agent Web Search** | Verify capabilities | Weekly | 0.95 |
| **Agent Doc Scraping** | Official verification | Monthly | 0.98 |
| **Manual Override** | Critical corrections | As needed | 1.0 |

---

## 🎯 Recommendations

### **For Pricing**:
1. ✅ **Seed from LiteLLM** - Fast, comprehensive baseline
2. ✅ **Weekly agent updates** - Catch free tier changes
3. ✅ **Monthly re-verification** - Ensure accuracy
4. ✅ **Track changes in history table** - Audit trail

### **For Capabilities**:
1. ✅ **Agent-driven research** - Most reliable for capabilities
2. ✅ **Cross-reference LiteLLM** - Use as fallback
3. ✅ **Test-based verification** - Run actual API calls to confirm

### **For Free Tier Models**:
1. ✅ **Agent workflow is REQUIRED** - LiteLLM doesn't track this
2. ✅ **Weekly scans of OpenRouter** - Free tier changes frequently
3. ✅ **Auto-flag when models go paid** - Prevent surprise costs

---

## 📊 Current Implementation Status

### ✅ **Complete**
- Database schema (64 fields)
- Alembic migration
- Query helpers
- MCP tools for updates

### ⏸️ **Pending**
- LiteLLM seed integration
- Agent research workflow
- Weekly scheduler

### 📈 **Future Enhancements**
- Training cutoff tracking
- License type storage
- Model size/parameters
- Multilingual capability detection

---

## Summary

**Yes, token costs are fully captured** with:
- Per 1K and per 1M token pricing (both input and output)
- Multimodal pricing (images, audio, video)
- Currency support
- High precision (8 decimal places)

**Use both LiteLLM and agential flow**:
- **LiteLLM** for initial seeding (fast, comprehensive)
- **Agent workflow** for ongoing updates (free tier detection, real-time changes)
- **Combined approach** gives best of both worlds

The schema is **production-ready** and **future-proof** with 64 fields covering every aspect of model metadata you'll need. 🚀
