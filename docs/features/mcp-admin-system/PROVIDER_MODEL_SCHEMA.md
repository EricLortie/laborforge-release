# Provider Model Database Schema

## Overview

A comprehensive database schema for storing complete model metadata including capabilities, pricing, performance characteristics, and verification information. This replaces the limited `ModelPricingData` table and integrates seamlessly with the cascading config system.

## Design Goals

1. **Scalability**: Handle thousands of models across dozens of providers
2. **Performance**: Fast lookups for conversation routing and analytics
3. **Maintainability**: Self-maintaining through MCP Admin Server + agent research
4. **Integration**: Works seamlessly with existing cascading config system
5. **Extensibility**: Easy to add new metadata fields as providers add features

## Database Schema

### Table: `provider_models`

**Purpose**: Single source of truth for all model metadata across all providers.

```sql
CREATE TABLE provider_models (
    -- Primary key
    id SERIAL PRIMARY KEY,
    
    -- Model identification (unique constraint)
    provider VARCHAR(100) NOT NULL,
    model_name VARCHAR(255) NOT NULL,
    model_id VARCHAR(255) NOT NULL,  -- Provider's internal ID (e.g., "gpt-4o", "gemini/gemini-2.0-flash")
    
    -- Display information
    display_name VARCHAR(255),
    description TEXT,
    model_family VARCHAR(100),  -- e.g., "GPT-4", "Gemini", "Claude"
    model_version VARCHAR(50),   -- e.g., "4.0", "2.0", "3.5"
    
    -- Capabilities (boolean flags for fast filtering)
    supports_function_calling BOOLEAN DEFAULT FALSE,
    supports_streaming BOOLEAN DEFAULT TRUE,
    supports_vision BOOLEAN DEFAULT FALSE,
    supports_audio_input BOOLEAN DEFAULT FALSE,
    supports_audio_output BOOLEAN DEFAULT FALSE,
    supports_video_input BOOLEAN DEFAULT FALSE,
    supports_video_output BOOLEAN DEFAULT FALSE,
    supports_image_generation BOOLEAN DEFAULT FALSE,
    supports_code_execution BOOLEAN DEFAULT FALSE,
    supports_web_browsing BOOLEAN DEFAULT FALSE,
    
    -- Technical specifications
    context_window INTEGER,           -- Max context length in tokens
    max_input_tokens INTEGER,         -- Max input tokens
    max_output_tokens INTEGER,        -- Max output tokens
    max_temperature FLOAT DEFAULT 2.0,
    min_temperature FLOAT DEFAULT 0.0,
    supports_top_p BOOLEAN DEFAULT TRUE,
    supports_top_k BOOLEAN DEFAULT FALSE,
    supports_frequency_penalty BOOLEAN DEFAULT FALSE,
    supports_presence_penalty BOOLEAN DEFAULT FALSE,
    
    -- Pricing (all prices in USD)
    input_price_per_1k_tokens DECIMAL(12, 8),   -- Input cost per 1K tokens
    output_price_per_1k_tokens DECIMAL(12, 8),  -- Output cost per 1K tokens
    input_price_per_1m_tokens DECIMAL(12, 6),   -- Input cost per 1M tokens (for cheaper models)
    output_price_per_1m_tokens DECIMAL(12, 6),  -- Output cost per 1M tokens
    image_input_price DECIMAL(12, 8),           -- Cost per image input
    image_output_price DECIMAL(12, 8),          -- Cost per image output
    audio_input_price_per_minute DECIMAL(12, 8), -- Audio input cost
    audio_output_price_per_minute DECIMAL(12, 8), -- Audio output cost
    video_input_price_per_minute DECIMAL(12, 8), -- Video input cost
    currency VARCHAR(3) DEFAULT 'USD',
    
    -- Performance characteristics
    avg_latency_ms INTEGER,           -- Average response latency
    avg_tokens_per_second FLOAT,      -- Streaming speed
    availability_percentage FLOAT,    -- Uptime percentage
    rate_limit_rpm INTEGER,           -- Requests per minute limit
    rate_limit_tpm INTEGER,           -- Tokens per minute limit
    
    -- Model status
    is_available BOOLEAN DEFAULT TRUE,
    is_deprecated BOOLEAN DEFAULT FALSE,
    is_beta BOOLEAN DEFAULT FALSE,
    is_preview BOOLEAN DEFAULT FALSE,
    deprecation_date TIMESTAMP,
    sunset_date TIMESTAMP,
    
    -- Data provenance and verification
    data_source VARCHAR(50) NOT NULL,  -- 'provider_api', 'agent_research', 'curated', 'manual'
    verification_url VARCHAR(500),     -- URL to official documentation
    verification_method VARCHAR(100),  -- 'api_discovery', 'web_research', 'manual_entry'
    last_verified TIMESTAMP,
    verified_by VARCHAR(255),          -- 'admin-agent', 'user:123', 'system'
    confidence_score FLOAT,            -- 0.0-1.0 confidence in data accuracy
    
    -- Metadata
    raw_api_response JSONB,            -- Full API response for debugging
    extended_metadata JSONB,           -- Provider-specific additional data
    tags TEXT[],                       -- Searchable tags: ['multimodal', 'fast', 'reasoning']
    
    -- Timestamps
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    
    -- Constraints
    UNIQUE(provider, model_name),
    CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0)
);

-- Indexes for performance
CREATE INDEX idx_provider_models_provider ON provider_models(provider);
CREATE INDEX idx_provider_models_lookup ON provider_models(provider, model_name);
CREATE INDEX idx_provider_models_capabilities ON provider_models(supports_function_calling, supports_streaming, supports_vision);
CREATE INDEX idx_provider_models_availability ON provider_models(is_available, is_deprecated);
CREATE INDEX idx_provider_models_verified ON provider_models(last_verified);
CREATE INDEX idx_provider_models_tags ON provider_models USING GIN(tags);
```

### Table: `provider_model_capability_history`

**Purpose**: Track changes to model capabilities over time for audit trail.

```sql
CREATE TABLE provider_model_capability_history (
    id SERIAL PRIMARY KEY,
    model_id INTEGER REFERENCES provider_models(id) ON DELETE CASCADE,
    
    -- What changed
    field_name VARCHAR(100) NOT NULL,
    old_value TEXT,
    new_value TEXT,
    
    -- Why it changed
    change_reason TEXT,
    data_source VARCHAR(50),
    verification_url VARCHAR(500),
    
    -- Who/what made the change
    changed_by VARCHAR(255),  -- 'admin-agent', 'user:123', 'system', 'scheduled_task'
    change_method VARCHAR(100),  -- 'mcp_tool', 'api_update', 'manual_edit'
    
    -- When
    changed_at TIMESTAMP DEFAULT NOW(),
    
    -- Metadata
    metadata JSONB
);

CREATE INDEX idx_capability_history_model ON provider_model_capability_history(model_id);
CREATE INDEX idx_capability_history_changed_at ON provider_model_capability_history(changed_at DESC);
```

## Integration with Cascading Config System

### How It Works Together

```
┌─────────────────────────────────────────────────────────────┐
│  ecosystems.settings (JSON)                                 │
│  ┌───────────────────────────────────────────────────────┐  │
│  │  "provider_configs": {                                │  │
│  │    "gemini": {                                        │  │
│  │      "client_class": "...",                          │  │
│  │      "is_enabled": true,                             │  │
│  │      "default_chat_model": "gemini-2.0-flash"        │  │
│  │    }                                                  │  │
│  │  }                                                    │  │
│  └───────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────┘
                        │
                        │ References model_name
                        ▼
┌─────────────────────────────────────────────────────────────┐
│  provider_models table                                      │
│  ┌───────────────────────────────────────────────────────┐  │
│  │  provider: "gemini"                                   │  │
│  │  model_name: "gemini-2.0-flash"                       │  │
│  │  supports_function_calling: true                      │  │
│  │  supports_streaming: true                             │  │
│  │  context_window: 1000000                              │  │
│  │  input_price_per_1m_tokens: 0.075                     │  │
│  │  output_price_per_1m_tokens: 0.30                     │  │
│  │  verification_url: "https://ai.google.dev/..."        │  │
│  │  last_verified: "2025-10-07T10:30:00Z"                │  │
│  │  verified_by: "admin-agent"                           │  │
│  └───────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────┘
```

### Lookup Flow

```python
# Step 1: Get provider config from cascading system (existing)
from modules.cascading_config import CascadingConfigManager
config_manager = CascadingConfigManager()
provider_config = config_manager.get_provider_config(ecosystem_id=1, provider_name="gemini")
# Returns: {"client_class": "...", "default_chat_model": "gemini-2.0-flash", ...}

# Step 2: Get full model metadata from database (new)
from modules.models import ProviderModel
from modules.database import SessionLocal

db = SessionLocal()
model = db.query(ProviderModel).filter(
    ProviderModel.provider == "gemini",
    ProviderModel.model_name == provider_config["default_chat_model"]
).first()

# Now you have:
# - provider_config: How to connect to the provider
# - model: Complete model metadata including capabilities, pricing, etc.
```

## MCP Admin Server Integration

### Tool Updates

The MCP Admin Server tools will now write to the database instead of YAML files:

```python
async def update_model_capabilities(
    provider: str,
    model_name: str,
    capabilities: Dict[str, Any],
    verification_url: str
) -> Dict[str, Any]:
    """Update model capabilities in the database."""
    from modules.models import ProviderModel, ProviderModelCapabilityHistory
    from modules.database import SessionLocal
    
    db = SessionLocal()
    
    try:
        # Find or create model record
        model = db.query(ProviderModel).filter(
            ProviderModel.provider == provider,
            ProviderModel.model_name == model_name
        ).first()
        
        if not model:
            # Create new model record
            model = ProviderModel(
                provider=provider,
                model_name=model_name,
                model_id=f"{provider}/{model_name}",
                data_source="agent_research"
            )
            db.add(model)
        
        # Track changes for audit
        changes = []
        for field, new_value in capabilities.items():
            old_value = getattr(model, f"supports_{field}", None)
            if old_value != new_value:
                changes.append(
                    ProviderModelCapabilityHistory(
                        model_id=model.id,
                        field_name=f"supports_{field}",
                        old_value=str(old_value),
                        new_value=str(new_value),
                        data_source="agent_research",
                        verification_url=verification_url,
                        changed_by="admin-agent",
                        change_method="mcp_tool"
                    )
                )
                setattr(model, f"supports_{field}", new_value)
        
        # Update verification metadata
        model.verification_url = verification_url
        model.last_verified = datetime.utcnow()
        model.verified_by = "admin-agent"
        model.data_source = "agent_research"
        model.confidence_score = 0.95  # High confidence from agent research
        
        # Save changes
        db.add_all(changes)
        db.commit()
        
        return {
            "success": True,
            "message": f"Updated capabilities for {provider}/{model_name}",
            "changes_tracked": len(changes)
        }
    
    except Exception as e:
        db.rollback()
        return {"success": False, "error": str(e)}
    finally:
        db.close()
```

## Usage Examples

### 1. Conversation Routing

```python
def should_use_native_streaming(provider: str, model_name: str, enabled_tools: List[str]) -> bool:
    """Decide streaming strategy based on model capabilities."""
    from modules.models import ProviderModel
    from modules.database import SessionLocal
    
    if not enabled_tools:
        return True
    
    db = SessionLocal()
    model = db.query(ProviderModel).filter(
        ProviderModel.provider == provider,
        ProviderModel.model_name == model_name
    ).first()
    db.close()
    
    if not model or not model.supports_function_calling:
        logger.info(f"{provider}/{model_name} doesn't support function calling; using native streaming")
        return True
    
    return False
```

### 2. Cost Estimation

```python
def estimate_conversation_cost(provider: str, model_name: str, input_tokens: int, output_tokens: int) -> float:
    """Calculate estimated cost for a conversation."""
    from modules.models import ProviderModel
    from modules.database import SessionLocal
    
    db = SessionLocal()
    model = db.query(ProviderModel).filter(
        ProviderModel.provider == provider,
        ProviderModel.model_name == model_name
    ).first()
    db.close()
    
    if not model:
        return 0.0
    
    input_cost = (input_tokens / 1_000_000) * float(model.input_price_per_1m_tokens or 0)
    output_cost = (output_tokens / 1_000_000) * float(model.output_price_per_1m_tokens or 0)
    
    return input_cost + output_cost
```

### 3. Model Selection UI

```python
@router.get("/providers/{provider}/models")
def get_provider_models(provider: str, capability_filter: Optional[str] = None):
    """Get all models for a provider with optional capability filtering."""
    from modules.models import ProviderModel
    from modules.database import SessionLocal
    
    db = SessionLocal()
    query = db.query(ProviderModel).filter(
        ProviderModel.provider == provider,
        ProviderModel.is_available == True,
        ProviderModel.is_deprecated == False
    )
    
    # Apply capability filters
    if capability_filter == "function_calling":
        query = query.filter(ProviderModel.supports_function_calling == True)
    elif capability_filter == "vision":
        query = query.filter(ProviderModel.supports_vision == True)
    elif capability_filter == "audio":
        query = query.filter(ProviderModel.supports_audio_input == True)
    
    models = query.order_by(ProviderModel.display_name).all()
    db.close()
    
    return [
        {
            "model_name": m.model_name,
            "display_name": m.display_name,
            "description": m.description,
            "capabilities": {
                "function_calling": m.supports_function_calling,
                "streaming": m.supports_streaming,
                "vision": m.supports_vision,
                "audio": m.supports_audio_input
            },
            "pricing": {
                "input_1m": float(m.input_price_per_1m_tokens or 0),
                "output_1m": float(m.output_price_per_1m_tokens or 0)
            },
            "context_window": m.context_window,
            "verified": m.last_verified.isoformat() if m.last_verified else None
        }
        for m in models
    ]
```

### 4. Analytics Dashboard

```python
@router.get("/analytics/model-usage")
def get_model_usage_analytics(ecosystem_id: int, days: int = 30):
    """Get model usage analytics with cost breakdown."""
    from modules.models import ProviderModel, ConversationMessage
    from sqlalchemy import func
    
    db = SessionLocal()
    
    # Join conversation data with model metadata
    results = db.query(
        ProviderModel.provider,
        ProviderModel.model_name,
        ProviderModel.display_name,
        func.count(ConversationMessage.id).label("message_count"),
        func.sum(ConversationMessage.input_tokens).label("total_input_tokens"),
        func.sum(ConversationMessage.output_tokens).label("total_output_tokens"),
        func.sum(
            (ConversationMessage.input_tokens / 1_000_000) * ProviderModel.input_price_per_1m_tokens +
            (ConversationMessage.output_tokens / 1_000_000) * ProviderModel.output_price_per_1m_tokens
        ).label("total_cost")
    ).join(
        ConversationMessage,
        # Join logic here
    ).filter(
        ConversationMessage.created_at >= datetime.utcnow() - timedelta(days=days)
    ).group_by(
        ProviderModel.provider,
        ProviderModel.model_name,
        ProviderModel.display_name
    ).all()
    
    db.close()
    
    return [
        {
            "provider": r.provider,
            "model": r.model_name,
            "display_name": r.display_name,
            "messages": r.message_count,
            "input_tokens": r.total_input_tokens,
            "output_tokens": r.total_output_tokens,
            "estimated_cost": round(float(r.total_cost or 0), 4)
        }
        for r in results
    ]
```

## Migration Strategy

### Phase 1: Create Tables
1. Add `ProviderModel` and `ProviderModelCapabilityHistory` to `modules/models.py`
2. Create Alembic migration (or update single migration for MVP)
3. Run migration to create tables

### Phase 2: Seed Initial Data
1. Convert YAML capability data to database rows
2. Fetch model lists from all enabled providers
3. Merge with curated data for initial population

### Phase 3: Update MCP Tools
1. Modify `update_model_capabilities()` to write to database
2. Update `sync_models_from_api()` to populate database
3. Update `validate_provider_config()` to check database

### Phase 4: Update Application Code
1. Replace `CapabilityDataManager` YAML lookups with database queries
2. Update conversation routing to use database
3. Update agent initialization to use database
4. Update frontend to fetch from database endpoints

### Phase 5: Deprecate YAML Files
1. Keep YAML files as seed data only
2. Remove runtime YAML reading from production code
3. Document YAML → Database flow for future reference

## Benefits

✅ **Scalability**: Database handles thousands of models efficiently  
✅ **Performance**: Indexed queries are faster than YAML parsing  
✅ **Integration**: Seamlessly works with cascading config system  
✅ **Analytics**: Join with usage data for cost/performance insights  
✅ **Audit Trail**: Complete history of all capability changes  
✅ **Flexibility**: Easy to add new fields without code changes  
✅ **Maintainability**: MCP Admin Server keeps data current  
✅ **Reliability**: Single source of truth in reliable database  

## Next Steps

1. Review and approve schema design
2. Implement `ProviderModel` in `modules/models.py`
3. Create migration script
4. Update MCP Admin Server tools
5. Update application code to use database
6. Test with existing providers
7. Document API endpoints for frontend integration
