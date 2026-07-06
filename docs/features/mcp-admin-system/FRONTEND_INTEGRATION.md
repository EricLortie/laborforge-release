# Frontend Integration with Provider Models Database

## Overview

This document shows exactly how the frontend model selection components (used in `/settings` Model Configuration and Agent Edit forms) will integrate with the new `provider_models` database table.

## Current Flow (Before Database Integration)

### Step 1: Frontend Component Renders
```tsx
// In CapabilityModelSelector.tsx or ModelSelector.tsx
<CapabilityModelSelector
  capability="text_generation"
  value="gemini:gemini-2.0-flash"
  onChange={handleChange}
/>
```

### Step 2: Frontend Fetches Providers
```tsx
// CapabilityModelSelector.tsx:83
const response = await api.get(`/api/settings/capabilities/${capability}`)
// Returns: List of providers that support this capability
```

### Step 3: Frontend Fetches Models for Selected Provider
```tsx
// CapabilityModelSelector.tsx:253
const response = await api.get(
  `/api/settings/capabilities/${capability}/providers/${selectedProvider}/models`
)
// Returns: List of models from provider's API with capabilities
```

### Step 4: Backend Calls Provider API
```python
# modules/api/settings.py:1439
@router.get("/providers/{provider_name}/models")
def get_models_for_provider(provider_name: str, ecosystem_id: int, ...):
    # Get provider client
    client = get_llm_client(provider_name, cfg, ecosystem_id)
    
    # Call provider's list_models() method
    models = client.list_models()  # <-- Calls Google/OpenAI/etc API
    
    # Returns raw model list with capabilities from provider
    return {"provider": provider_name, "models": models, "count": len(models)}
```

### Issues with Current Flow:
- ❌ **Slow**: Every page load calls provider APIs (Google, OpenAI, etc.)
- ❌ **Unreliable**: If provider API is down, UI is broken
- ❌ **Incomplete**: Provider APIs don't always return accurate capability data
- ❌ **No pricing**: Can't show cost estimates in UI
- ❌ **No verification**: No way to know if capabilities are accurate

---

## New Flow (With Database Integration)

### Step 1: Frontend Component (Unchanged)
```tsx
// Same component code - NO CHANGES NEEDED
<CapabilityModelSelector
  capability="text_generation"
  value="gemini:gemini-2.0-flash"
  onChange={handleChange}
/>
```

### Step 2: Frontend Fetches Providers (Unchanged)
```tsx
// Same API call - NO CHANGES NEEDED
const response = await api.get(`/api/settings/capabilities/${capability}`)
```

### Step 3: Frontend Fetches Models (Unchanged)
```tsx
// Same API call - NO CHANGES NEEDED
const response = await api.get(
  `/api/settings/capabilities/${capability}/providers/${selectedProvider}/models`
)

// BUT: Response now includes MORE data from database
// {
//   models: [
//     {
//       name: "gemini-2.0-flash",
//       display_name: "Gemini 2.0 Flash",
//       capabilities: ["text_generation", "function_calling", "vision"],
//       pricing: {
//         input_per_1m: 0.075,
//         output_per_1m: 0.30
//       },
//       context_window: 1000000,
//       verified: "2025-10-07T10:30:00Z",
//       verified_by: "admin-agent"
//     }
//   ]
// }
```

### Step 4: Backend Queries Database (Updated)
```python
# modules/api/settings.py:1439 (UPDATED)
@router.get("/providers/{provider_name}/models")
def get_models_for_provider(
    provider_name: str,
    ecosystem_id: int,
    capability_filter: Optional[str] = None,  # NEW: Optional capability filter
    db: Session = Depends(get_db)
):
    """Get available models for a provider from database."""
    from modules.models import ProviderModel
    
    # Query database instead of calling provider API
    query = db.query(ProviderModel).filter(
        ProviderModel.provider == provider_name,
        ProviderModel.is_available == True,
        ProviderModel.is_deprecated == False
    )
    
    # Apply capability filter if requested
    if capability_filter == "text_generation":
        query = query.filter(ProviderModel.supports_streaming == True)
    elif capability_filter == "function_calling":
        query = query.filter(ProviderModel.supports_function_calling == True)
    elif capability_filter == "vision":
        query = query.filter(ProviderModel.supports_vision == True)
    elif capability_filter == "audio_generation":
        query = query.filter(ProviderModel.supports_audio_output == True)
    elif capability_filter == "audio_transcription":
        query = query.filter(ProviderModel.supports_audio_input == True)
    elif capability_filter == "embedding":
        # Embedding models might not be in provider_models yet
        # Fall back to provider API for now
        pass
    
    models = query.order_by(ProviderModel.display_name).all()
    
    # Convert to frontend-compatible format
    model_list = [
        {
            "name": model.model_name,
            "display_name": model.display_name or model.model_name,
            "description": model.description,
            "capabilities": _extract_capability_list(model),
            "pricing": {
                "input_per_1m": float(model.input_price_per_1m_tokens or 0),
                "output_per_1m": float(model.output_price_per_1m_tokens or 0),
                "currency": model.currency
            },
            "context_window": model.context_window,
            "max_output_tokens": model.max_output_tokens,
            "verified": model.last_verified.isoformat() if model.last_verified else None,
            "verified_by": model.verified_by,
            "is_beta": model.is_beta,
            "is_preview": model.is_preview
        }
        for model in models
    ]
    
    return {
        "provider": provider_name,
        "models": model_list,
        "count": len(model_list),
        "source": "database"  # NEW: Indicates data came from DB
    }

def _extract_capability_list(model: ProviderModel) -> List[str]:
    """Convert boolean capability flags to capability list."""
    capabilities = []
    
    if model.supports_streaming:
        capabilities.append("text_generation")
        capabilities.append("streaming")
    
    if model.supports_function_calling:
        capabilities.append("function_calling")
        capabilities.append("tool_calling")
    
    if model.supports_vision:
        capabilities.append("vision")
        capabilities.append("image_analysis")
        capabilities.append("multimodal")
    
    if model.supports_audio_input:
        capabilities.append("audio_input")
        capabilities.append("audio_transcription")
    
    if model.supports_audio_output:
        capabilities.append("audio_output")
        capabilities.append("audio_generation")
        capabilities.append("tts")
    
    if model.supports_video_input:
        capabilities.append("video_input")
        capabilities.append("video_analysis")
    
    if model.supports_image_generation:
        capabilities.append("image_generation")
    
    if model.supports_code_execution:
        capabilities.append("code_execution")
        capabilities.append("code_generation")
    
    return capabilities
```

### Benefits of Database-Backed Approach:

✅ **Fast**: Database query (~5ms) vs API call (~500ms+)  
✅ **Reliable**: Works even if provider API is down  
✅ **Complete**: Shows pricing, context window, verification status  
✅ **Accurate**: Capabilities verified by admin agent  
✅ **Rich UI**: Can display badges, warnings, pricing estimates  

---

## Enhanced UI Components

### Frontend Can Now Display More Information

**Before** (limited data from provider API):
```tsx
<MenuItem value={model.name}>
  {model.display_name}
  {model.capabilities.includes('function_calling') && <Chip label="Tools" />}
</MenuItem>
```

**After** (rich data from database):
```tsx
<MenuItem value={model.name}>
  <Box sx={{ display: 'flex', flexDirection: 'column', width: '100%' }}>
    {/* Model name */}
    <Typography variant="body1">
      {model.display_name}
      {model.is_beta && <Chip label="Beta" size="small" color="warning" />}
      {model.is_preview && <Chip label="Preview" size="small" color="info" />}
    </Typography>
    
    {/* Description */}
    <Typography variant="caption" color="text.secondary">
      {model.description}
    </Typography>
    
    {/* Capabilities */}
    <Box sx={{ display: 'flex', gap: 0.5, mt: 0.5 }}>
      {model.capabilities.includes('function_calling') && 
        <Chip label="Tools" size="small" variant="outlined" />
      }
      {model.capabilities.includes('vision') && 
        <Chip label="Vision" size="small" variant="outlined" />
      }
      {model.capabilities.includes('audio_input') && 
        <Chip label="Audio" size="small" variant="outlined" />
      }
    </Box>
    
    {/* Pricing and specs */}
    <Box sx={{ display: 'flex', gap: 2, mt: 0.5 }}>
      <Typography variant="caption" color="text.secondary">
        ${model.pricing.input_per_1m}/1M in • ${model.pricing.output_per_1m}/1M out
      </Typography>
      <Typography variant="caption" color="text.secondary">
        {(model.context_window / 1000000).toFixed(1)}M context
      </Typography>
    </Box>
    
    {/* Verification status */}
    {model.verified && (
      <Tooltip title={`Verified by ${model.verified_by} on ${new Date(model.verified).toLocaleDateString()}`}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, mt: 0.5 }}>
          <CheckCircleIcon sx={{ fontSize: 14, color: 'success.main' }} />
          <Typography variant="caption" color="success.main">
            Verified
          </Typography>
        </Box>
      </Tooltip>
    )}
  </Box>
</MenuItem>
```

---

## API Endpoint Updates

### 1. Get Models for Provider (Updated)

**Endpoint**: `GET /api/settings/providers/{provider_name}/models`

**Query Parameters**:
- `capability` (optional): Filter by capability (e.g., `text_generation`, `vision`)
- `include_beta` (optional): Include beta/preview models (default: true)
- `sort_by` (optional): Sort by `name`, `price`, `context_window` (default: `name`)

**Response** (enhanced with database data):
```json
{
  "provider": "gemini",
  "models": [
    {
      "name": "gemini-2.0-flash",
      "display_name": "Gemini 2.0 Flash",
      "description": "Fast multimodal model with function calling",
      "capabilities": ["text_generation", "function_calling", "vision", "audio"],
      "pricing": {
        "input_per_1m": 0.075,
        "output_per_1m": 0.30,
        "currency": "USD"
      },
      "context_window": 1000000,
      "max_output_tokens": 8192,
      "verified": "2025-10-07T10:30:00Z",
      "verified_by": "admin-agent",
      "is_beta": false,
      "is_preview": false
    }
  ],
  "count": 1,
  "source": "database"
}
```

### 2. Get Capability Providers (Updated)

**Endpoint**: `GET /api/settings/capabilities/{capability}/providers/{provider_name}/models`

**Already works!** Just returns filtered results from database:
```python
# This endpoint already exists, just update backend implementation
# to query database with capability filter
models = db.query(ProviderModel).filter(
    ProviderModel.provider == provider_name,
    ProviderModel.supports_function_calling == True  # Filter by capability
).all()
```

### 3. New Endpoint: Model Details

**Endpoint**: `GET /api/settings/providers/{provider_name}/models/{model_name}`

**Purpose**: Get complete details for a single model (for tooltips, detail views, etc.)

**Response**:
```json
{
  "provider": "gemini",
  "model_name": "gemini-2.0-flash",
  "display_name": "Gemini 2.0 Flash",
  "description": "Fast multimodal model...",
  "capabilities": {
    "function_calling": true,
    "streaming": true,
    "vision": true,
    "audio_input": true,
    "audio_output": true,
    "video_input": false,
    "image_generation": false
  },
  "technical_specs": {
    "context_window": 1000000,
    "max_input_tokens": 1000000,
    "max_output_tokens": 8192,
    "max_temperature": 2.0,
    "supports_top_p": true
  },
  "pricing": {
    "input_per_1m_tokens": 0.075,
    "output_per_1m_tokens": 0.30,
    "currency": "USD"
  },
  "performance": {
    "avg_latency_ms": 250,
    "avg_tokens_per_second": 80.0,
    "availability_percentage": 99.9
  },
  "verification": {
    "verified": "2025-10-07T10:30:00Z",
    "verified_by": "admin-agent",
    "verification_url": "https://ai.google.dev/gemini-api/docs/models/gemini-2.0",
    "confidence_score": 0.95
  },
  "status": {
    "is_available": true,
    "is_deprecated": false,
    "is_beta": false,
    "is_preview": false
  }
}
```

---

## Example: Model Configuration Page Flow

### User Journey on `/settings` → Model Configuration

**Step 1**: User selects "Text Generation" capability
```tsx
// Frontend loads capability selector
<CapabilityModelSelector capability="text_generation" />

// Fetches: GET /api/settings/capabilities/text_generation
// Returns: Providers that support text generation (from database)
```

**Step 2**: User selects "Gemini" provider
```tsx
// Frontend loads models for Gemini
// Fetches: GET /api/settings/capabilities/text_generation/providers/gemini/models
// Returns: All Gemini models that support text generation (from database)

// UI shows dropdown with enhanced model cards:
[
  {
    name: "Gemini 2.0 Flash",
    badges: ["Tools", "Vision", "Audio"],
    pricing: "$0.075/1M in • $0.30/1M out",
    context: "1M context",
    verified: "✓ Verified by admin-agent"
  },
  {
    name: "Gemini 2.5 Pro",
    badges: ["Tools", "Vision", "Audio"],
    pricing: "$1.25/1M in • $5.00/1M out",
    context: "2M context",
    verified: "✓ Verified by admin-agent"
  }
]
```

**Step 3**: User hovers over a model
```tsx
// Frontend shows tooltip with full details
// Fetches: GET /api/settings/providers/gemini/models/gemini-2.0-flash
// Shows:
- Full description
- All capabilities with badges
- Complete pricing breakdown
- Performance stats (latency, tokens/sec)
- Verification details with link to docs
- Technical specs (context window, temperature range)
```

**Step 4**: User selects model and saves
```tsx
// Frontend saves: "gemini:gemini-2.0-flash" to ecosystem settings
// Saves to: ecosystems.settings -> capability_models -> text_generation
```

---

## Example: Agent Edit Form Flow

### User Journey on `/agents/{slug}/edit`

**Step 1**: User opens agent edit form
```tsx
// Form loads current agent configuration
const agent = await api.get(`/api/agents/${slug}`)
// Shows current model: "gemini:gemini-2.0-flash"
```

**Step 2**: User clicks "Change Model"
```tsx
// Opens StaticModelSelector or CapabilityModelSelector
<StaticModelSelector
  value="gemini:gemini-2.0-flash"
  onChange={handleModelChange}
  forcedProvider="gemini"  // Can lock to specific provider
/>

// Fetches: GET /api/settings/providers/gemini/models
// Shows all Gemini models with capabilities from database
```

**Step 3**: User filters by "Supports Tools"
```tsx
// Frontend filters locally (already has all data from database)
const modelsWithTools = models.filter(m => 
  m.capabilities.includes('function_calling')
)

// OR: Fetches with filter
// GET /api/settings/providers/gemini/models?capability=function_calling
```

**Step 4**: User sees warning for incompatible model
```tsx
// If user selects a model without function calling capability:
{agent.tools.length > 0 && !selectedModel.capabilities.includes('function_calling') && (
  <Alert severity="warning">
    <AlertTitle>Tools Not Supported</AlertTitle>
    This model doesn't support function calling. 
    Your agent's {agent.tools.length} configured tools will be disabled.
    <br />
    <Link href={selectedModel.verification_url}>View model capabilities</Link>
  </Alert>
)}
```

---

## Migration Checklist

### Backend Updates (Required)

- [ ] Add `ProviderModel` to `modules/models.py`
- [ ] Add `ProviderModelCapabilityHistory` to `modules/models.py`
- [ ] Create/update Alembic migration
- [ ] Seed initial model data into database
- [ ] Update `GET /api/settings/providers/{provider}/models` to query database
- [ ] Update `GET /api/settings/capabilities/{capability}/providers/{provider}/models` to query database
- [ ] Add `GET /api/settings/providers/{provider}/models/{model}` for model details
- [ ] Update MCP Admin Server tools to write to database
- [ ] Add helper functions for capability list conversion

### Frontend Updates (Optional Enhancements)

- [ ] Add pricing display to model cards
- [ ] Add verification status badges
- [ ] Add context window display
- [ ] Add beta/preview badges
- [ ] Add model details tooltip
- [ ] Add capability warnings (e.g., "No function calling support")
- [ ] Add cost estimation preview
- [ ] Add "Last verified" timestamp

### No Breaking Changes

✅ **Frontend components work as-is** (API response format stays compatible)  
✅ **Existing API endpoints** just return richer data  
✅ **UI enhancements are progressive** (can be added incrementally)  

---

## Summary

**Q: Will the database integrate with model selection dropdowns?**  
**A: Yes! Seamlessly.**

The frontend components (`CapabilityModelSelector`, `StaticModelSelector`) will **continue to work without changes**, but will receive **richer data** from the database:

| Data Point | Before (Provider API) | After (Database) |
|------------|----------------------|------------------|
| Model name | ✅ | ✅ |
| Display name | ✅ | ✅ |
| Capabilities | ⚠️ (sometimes incomplete) | ✅ (verified) |
| Pricing | ❌ | ✅ |
| Context window | ⚠️ (sometimes) | ✅ |
| Verification | ❌ | ✅ |
| Beta status | ❌ | ✅ |
| Performance | ❌ | ✅ |

The UI can then **progressively enhance** to show this additional information, making model selection more informed and user-friendly.

**Users will see**:
- Verified capability badges
- Pricing estimates before selecting
- Context window sizes
- Performance characteristics
- Verification timestamps
- Warning when selecting incompatible models

**All powered by the self-maintaining MCP Admin System running in the background!**
