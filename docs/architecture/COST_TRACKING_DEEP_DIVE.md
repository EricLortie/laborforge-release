# Cost Tracking & Analytics: Deep Dive Analysis

**Date**: 2025-10-12  
**Author**: Architecture Review  
**Status**: Analysis Complete

---

## Executive Summary

This document provides a comprehensive analysis of LaborForge's cost tracking and analytics system, covering LLM, video, audio, and image capabilities. We identify **strengths**, **weaknesses**, and **critical gaps** in the current implementation.

**Key Findings**:
- ✅ Strong foundation with unified data models
- ⚠️ Inconsistent pricing sources across modalities
- ❌ Critical gaps in video output pricing (ProviderModel table)
- ⚠️ LLM cost tracking currently returns 0.0 (disabled)
- ✅ Video cost tracking fully functional
- ⚠️ Missing cost tracking for audio synthesis and image generation

---

## Architecture Overview

### **Current State: Multi-Modal Cost Tracking**

```
┌─────────────────────────────────────────────────────────────┐
│                   COST TRACKING SYSTEM                      │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  LLM Costs                 Video Costs                      │
│  ├─ CostTracker            ├─ CostTracker (extended)       │
│  ├─ PricingManager         ├─ VideoGenerationCost table    │
│  ├─ ModelPricingData       ├─ MCP capability_metadata      │
│  └─ (CURRENTLY DISABLED)   └─ HeyGen check_credits API     │
│                                                             │
│  Audio Costs               Image Costs                      │
│  └─ NOT IMPLEMENTED        └─ NOT IMPLEMENTED              │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

---

## Modality-by-Modality Analysis

### **1. LLM Cost Tracking** 🔴 **Critical Issue**

#### **Architecture**
```python
# modules/cost_tracker.py
def calculate_message_cost(self, message: Message) -> float:
    # Return 0 for all costs to prevent infinite loops
    # Pricing data will be implemented later with proper scraping
    return 0.0  # ⚠️ DISABLED
```

#### **Strengths**
- ✅ Well-designed `CostTracker` class with proper separation of concerns
- ✅ `PricingManager` queries `ModelPricingData` and `ProviderModel` tables
- ✅ Supports input_tokens/output_tokens breakdown
- ✅ Has `DynamicPricingManager` for live API discovery
- ✅ Aggregation at message → conversation → ecosystem → platform levels

#### **Weaknesses**
- 🔴 **CRITICAL**: `calculate_message_cost()` returns 0.0 (disabled)
- 🔴 **CRITICAL**: `calculate_platform_cost()` returns all zeros
- ⚠️ No actual cost data flowing through the system for LLM usage
- ⚠️ Comments indicate "will be implemented later" but video costs work now
- ⚠️ `ModelPricingData` table marked as DEPRECATED in favor of `ProviderModel`

#### **Pricing Sources**
1. **Primary**: `ProviderModel.input_price_per_1k_tokens` / `output_price_per_1k_tokens`
2. **Fallback**: `ModelPricingData` (deprecated)
3. **Discovery**: `DynamicPricingManager` (queries provider APIs)
4. **Special Case**: Ollama = $0.00 (local/free)

#### **Data Flow**
```
Message created (tokens_used stored)
  ↓
CostTracker.calculate_message_cost(message)
  ↓
Returns 0.0 (DISABLED) ❌
  ↓
ConversationAnalytics.total_cost = 0.0 ❌
  ↓
Platform costs = $0.00 ❌
```

---

### **2. Video Cost Tracking** ✅ **Fully Functional**

#### **Architecture**
```python
# modules/cost_tracker.py (extended)
def calculate_video_cost(provider, duration_seconds, resolution) -> float:
    pricing = self._get_video_pricing(provider)
    return duration_seconds * pricing['cost_per_second']

def log_video_cost(ecosystem_id, video_result, ...):
    # Writes to VideoGenerationCost table
    cost_record = VideoGenerationCost(...)
    db.add(cost_record)
    db.commit()
```

#### **Strengths**
- ✅ **WORKING**: Fully functional cost tracking
- ✅ Separate `VideoGenerationCost` table with proper indexes
- ✅ HeyGen MCP `check_credits` integration for **actual** costs
- ✅ Differentiate estimated vs actual costs (`estimated_cost` boolean)
- ✅ Track credits for MCP providers (credits_used, credits_before, credits_after)
- ✅ Aggregation included in platform/ecosystem cost endpoints
- ✅ Pricing from `capability_metadata.cost_tracking.pricing_tiers`

#### **Weaknesses**
- ⚠️ Video pricing **NOT** in `ProviderModel` table (different source)
- ⚠️ `ProviderModel.video_input_price_per_minute` exists but NO `video_output_price`
- ⚠️ MCP pricing comes from YAML, traditional pricing from... where?
- ⚠️ No unit conversion: video uses `cost_per_second`, ProviderModel has `per_minute`
- ⚠️ `_get_traditional_video_pricing()` queries ProviderModel but field doesn't exist

#### **Pricing Sources**
1. **MCP Providers (HeyGen)**:
   - Actual: `check_credits` API → credits_used × $0.01
   - Estimated: `capability_metadata.cost_tracking.pricing_tiers[0].cost_per_second`
   - Fallback: `estimated_cost_per_unit`

2. **Traditional Providers (Google, Runway)**:
   - Queries `ProviderModel.pricing_data` (JSON field)
   - ⚠️ **BUT**: No `video_output_price` field in schema!

#### **Data Flow**
```
Video generation completes
  ↓
VideoGenerationExecutor._log_video_cost()
  ↓
(If MCP) Query HeyGen check_credits → actual cost
  ↓
CostTracker.calculate_video_cost() → estimated cost (fallback)
  ↓
CostTracker.log_video_cost() → VideoGenerationCost table ✅
  ↓
Analytics API aggregates: LLM + video ✅
```

---

### **3. Audio Cost Tracking** ❌ **NOT IMPLEMENTED**

#### **Current State**
- ❌ No `AudioGenerationCost` table
- ❌ No audio cost methods in `CostTracker`
- ⚠️ `ProviderModel` has `audio_input_price_per_minute` and `audio_output_price_per_minute`
- ⚠️ But nothing uses these fields

#### **Expected Implementation** (Not Built)
```python
# MISSING: modules/cost_tracker.py
def calculate_audio_cost(provider, duration_seconds, audio_type):
    # Query ProviderModel.audio_output_price_per_minute
    # Convert seconds → minutes
    # Return cost
    pass

def log_audio_cost(ecosystem_id, audio_result, ...):
    # MISSING: AudioGenerationCost table
    pass
```

#### **Pricing Schema Exists**
```python
# modules/models.py::ProviderModel
audio_input_price_per_minute = Column(DECIMAL(12, 8), nullable=True)
audio_output_price_per_minute = Column(DECIMAL(12, 8), nullable=True)
```

#### **Gap Analysis**
- ✅ Schema supports audio pricing
- ❌ No cost tracking table
- ❌ No cost calculation logic
- ❌ No API endpoints for audio costs
- ❌ Not aggregated in platform/ecosystem costs

---

### **4. Image Cost Tracking** ❌ **NOT IMPLEMENTED**

#### **Current State**
- ❌ No `ImageGenerationCost` table
- ❌ No image cost methods in `CostTracker`
- ⚠️ `ProviderModel` has `image_input_price` and `image_output_price`
- ⚠️ But nothing uses these fields

#### **Expected Implementation** (Not Built)
```python
# MISSING: modules/cost_tracker.py
def calculate_image_cost(provider, image_count, resolution):
    # Query ProviderModel.image_output_price
    # Multiply by count
    # Apply resolution multiplier
    pass

def log_image_cost(ecosystem_id, image_result, ...):
    # MISSING: ImageGenerationCost table
    pass
```

#### **Pricing Schema Exists**
```python
# modules/models.py::ProviderModel
image_input_price = Column(DECIMAL(12, 8), nullable=True)
image_output_price = Column(DECIMAL(12, 8), nullable=True)
```

#### **Gap Analysis**
- ✅ Schema supports image pricing
- ❌ No cost tracking table
- ❌ No cost calculation logic
- ❌ No API endpoints for image costs
- ❌ Not aggregated in platform/ecosystem costs

---

## Critical Issues & Inconsistencies

### **🔴 CRITICAL: LLM Costs Disabled**

**Issue**: The entire LLM cost tracking system returns `0.0`.

```python
def calculate_message_cost(self, message: Message) -> float:
    return 0.0  # ⚠️ Disabled to prevent infinite loops
```

**Impact**:
- Platform costs show $0.00 for all LLM usage
- Analytics dashboards show no LLM costs
- Ecosystem cost tracking is meaningless
- Only video costs work

**Root Cause**: Comment says "prevent infinite loops" and "will be implemented later"

**Inconsistency**: Video costs work perfectly, but LLM costs (the primary use case) are disabled.

---

### **⚠️ WARNING: Pricing Source Fragmentation**

**Problem**: Different modalities pull pricing from different sources:

| Modality | Pricing Source | Storage Location |
|----------|---------------|-----------------|
| **LLM** | `ProviderModel` table | `input_price_per_1k_tokens`, `output_price_per_1k_tokens` |
| **Video (MCP)** | YAML file | `imports/system/mcp_server_definitions.yaml` |
| **Video (Traditional)** | `ProviderModel.pricing_data` (JSON) | Queries `capability_type='video_generation'` |
| **Audio** | `ProviderModel` table | `audio_input_price_per_minute`, `audio_output_price_per_minute` |
| **Image** | `ProviderModel` table | `image_input_price`, `image_output_price` |

**Why This Is a Problem**:
1. **Maintenance Burden**: Updates required in 3 different places (database, YAML, JSON field)
2. **Inconsistency Risk**: YAML pricing might diverge from database pricing
3. **Discovery**: No single source of truth for "what does this cost?"
4. **Scalability**: Adding new modalities requires new patterns each time

---

### **⚠️ WARNING: Missing Video Output Pricing in ProviderModel**

**Issue**: `ProviderModel` has `video_input_price_per_minute` but NO `video_output_price`.

```python
# modules/models.py::ProviderModel
video_input_price_per_minute = Column(DECIMAL(12, 8), nullable=True)
# ❌ MISSING: video_output_price_per_minute
```

**Impact**:
- Traditional video providers (Google, Runway) have no standardized pricing field
- Must use JSON `pricing_data` field instead
- `_get_traditional_video_pricing()` queries this JSON field, but structure is undefined

**Inconsistency**:
- Audio has BOTH input/output pricing fields
- Image has BOTH input/output pricing fields
- Video only has INPUT pricing field

---

### **⚠️ WARNING: Unit Inconsistencies**

Different modalities use different units:

| Modality | Unit | Example |
|----------|------|---------|
| **LLM** | per 1k tokens | `$0.03 / 1k tokens` |
| **Video (MCP)** | per second | `$0.02 / second` |
| **Video (ProviderModel)** | per minute | `video_input_price_per_minute` |
| **Audio** | per minute | `audio_output_price_per_minute` |
| **Image** | per image | `image_output_price` |

**Problem**:
- Video pricing has **two different units** depending on source (MCP vs traditional)
- Conversion required when switching between sources
- Risk of calculation errors if conversion forgotten

---

### **⚠️ WARNING: Cost Tracking Table Proliferation**

**Current Approach**: Separate table per modality

```
VideoGenerationCost       ✅ Exists
AudioGenerationCost       ❌ Missing
ImageGenerationCost       ❌ Missing
LLMGenerationCost         ❌ Missing (uses Message table)
```

**Issues**:
1. **Schema Duplication**: Each table has same fields (ecosystem_id, agent_id, conversation_id, cost, created_at)
2. **Query Complexity**: Must JOIN multiple tables to get total costs
3. **Maintenance**: Adding new modality requires new migration
4. **Aggregation**: Each modality needs custom aggregation logic

**Alternative Approach** (Not Implemented):
```sql
-- Unified cost tracking table
CREATE TABLE generation_costs (
    id BIGSERIAL PRIMARY KEY,
    ecosystem_id INTEGER NOT NULL,
    agent_id INTEGER,
    conversation_id INTEGER,
    
    -- Unified fields
    generation_type VARCHAR(50) NOT NULL,  -- 'llm', 'video', 'audio', 'image'
    provider VARCHAR(100) NOT NULL,
    provider_type VARCHAR(20) NOT NULL,  -- 'mcp', 'traditional'
    
    cost FLOAT NOT NULL,
    estimated_cost BOOLEAN DEFAULT TRUE,
    
    -- Type-specific metadata (JSON)
    metadata JSON,  -- {duration_seconds, resolution, tokens, etc.}
    
    created_at TIMESTAMP NOT NULL
);
```

**Pros of Unified Table**:
- ✅ Single source for all costs
- ✅ Simple aggregation: `SUM(cost) GROUP BY generation_type`
- ✅ No schema changes for new modalities (add to metadata)
- ✅ Easier analytics queries

**Cons of Unified Table**:
- ⚠️ Less type safety (metadata is JSON)
- ⚠️ Harder to add modality-specific indexes
- ⚠️ Migration complexity (would need to consolidate existing tables)

---

## Pricing Data Flow Analysis

### **LLM Pricing Flow** (Broken)

```
1. Message created → tokens_used stored
   ↓
2. CostTracker.calculate_message_cost(message)
   ↓
3. Returns 0.0 ❌
   ↓
4. ConversationAnalytics.total_cost = 0.0 ❌
```

**Expected Flow** (Not Working):
```
1. Message created → tokens_used stored
   ↓
2. CostTracker.calculate_message_cost(message)
   ↓
3. PricingManager.get_pricing_for_model(provider, model)
   ↓
4. Query ProviderModel table for pricing
   ↓
5. Calculate: (input_tokens / 1000 × input_price) + (output_tokens / 1000 × output_price)
   ↓
6. Return cost (should work, but disabled)
```

---

### **Video Pricing Flow** (Working)

#### **MCP Provider (HeyGen)**
```
1. Video generation completes
   ↓
2. VideoGenerationExecutor._log_video_cost()
   ↓
3. Query HeyGen MCP check_credits tool
   ↓
4. Calculate: (credits_before - credits_after) × $0.01
   ↓
5. Log to VideoGenerationCost table ✅
```

**Fallback** (if `check_credits` fails):
```
1. CostTracker._get_mcp_video_pricing(provider)
   ↓
2. Parse provider_id: "mcp_123" → instance_id = 123
   ↓
3. Query MCPServerInstance table
   ↓
4. Extract: capability_metadata.cost_tracking.pricing_tiers[0]
   ↓
5. Get: cost_per_second = $0.02
   ↓
6. Calculate: duration_seconds × $0.02
   ↓
7. Set estimated_cost = True ✅
```

#### **Traditional Provider (Google, Runway)**
```
1. CostTracker._get_traditional_video_pricing(provider)
   ↓
2. Query ProviderModel.pricing_data (JSON field) ⚠️
   ↓
3. Extract: cost_per_second or cost_per_video
   ↓
4. Calculate: duration × cost_per_second
   ↓
5. Set estimated_cost = True ✅
```

**Issue**: `ProviderModel` doesn't have dedicated video output pricing field.

---

### **Audio Pricing Flow** (Not Implemented)

**Expected Flow**:
```
1. Audio generation completes
   ↓
2. AudioGenerationExecutor._log_audio_cost() ❌ Missing
   ↓
3. CostTracker._get_audio_pricing(provider) ❌ Missing
   ↓
4. Query ProviderModel.audio_output_price_per_minute ✅ Field exists
   ↓
5. Calculate: (duration_seconds / 60) × price_per_minute
   ↓
6. Log to AudioGenerationCost table ❌ Missing
```

---

### **Image Pricing Flow** (Not Implemented)

**Expected Flow**:
```
1. Image generation completes
   ↓
2. ImageGenerationExecutor._log_image_cost() ❌ Missing
   ↓
3. CostTracker._get_image_pricing(provider) ❌ Missing
   ↓
4. Query ProviderModel.image_output_price ✅ Field exists
   ↓
5. Calculate: image_count × price_per_image
   ↓
6. Log to ImageGenerationCost table ❌ Missing
```

---

## Aggregation Analysis

### **Platform-Level Aggregation**

```python
# modules/api/analytics.py::get_platform_costs()
def get_platform_costs(time_range):
    # 1. Get LLM costs (returns $0.00 currently) ❌
    llm_costs = cost_tracker.calculate_platform_cost(time_range)
    
    # 2. Get video costs ✅
    video_costs = cost_tracker.calculate_platform_cost_with_video(time_range)
    
    # 3. Audio costs? ❌ Missing
    # 4. Image costs? ❌ Missing
    
    return {
        "total_cost": llm_costs + video_costs,  # Only video costs work
        "llm_costs": llm_costs,  # Always $0.00
        "video_costs": video_costs,
        # "audio_costs": ❌ Missing
        # "image_costs": ❌ Missing
    }
```

**Issues**:
- 🔴 LLM costs always $0.00 (disabled)
- ✅ Video costs work
- ❌ Audio costs not aggregated
- ❌ Image costs not aggregated
- ⚠️ Platform costs show only partial picture

---

### **Ecosystem-Level Aggregation**

```python
# modules/api/analytics.py::get_ecosystem_costs()
def get_ecosystem_costs(ecosystem_id, time_range):
    # 1. Get LLM costs (returns $0.00) ❌
    llm_costs = cost_tracker.calculate_ecosystem_cost(ecosystem_id, time_range)
    
    # 2. Get video costs (manual query) ✅
    video_costs = db.query(VideoGenerationCost).filter(
        VideoGenerationCost.ecosystem_id == ecosystem_id,
        ...
    ).all()
    
    # 3. Aggregate video costs manually ✅
    total_video_cost = sum(vc.cost for vc in video_costs)
    
    return {
        "total_cost": llm_costs + total_video_cost,
        "llm_costs": llm_costs,  # Always $0.00
        "video_costs": total_video_cost,
    }
```

**Issues**:
- ⚠️ Video costs aggregated manually (not via `CostTracker`)
- ⚠️ Inconsistent with platform-level aggregation pattern
- ⚠️ Harder to extend to audio/image without duplicating logic

---

## Provider Type Handling

### **MCP Providers**

**Strengths**:
- ✅ HeyGen MCP integration works perfectly
- ✅ Actual costs from `check_credits` API
- ✅ Pricing from `capability_metadata` (YAML)
- ✅ Credit tracking (credits_used, credits_before, credits_after)
- ✅ Differentiates estimated vs actual costs

**Weaknesses**:
- ⚠️ Only works for video (no MCP LLM cost tracking)
- ⚠️ Pricing in YAML, not database (inconsistent with LLM)
- ⚠️ `check_credits` is HeyGen-specific (not standardized MCP feature)

**Question**: What happens when other MCP video providers are added?
- D-ID doesn't have MCP server (would need traditional provider)
- Runway doesn't have MCP server (would need traditional provider)
- Will they have `check_credits` equivalent?

---

### **Traditional Providers**

**Strengths**:
- ✅ LLM pricing from `ProviderModel` table (standardized)
- ✅ Schema supports audio, image, video pricing
- ✅ Can query pricing without MCP connection

**Weaknesses**:
- ⚠️ Video pricing in JSON `pricing_data` field (not standardized columns)
- ⚠️ No `video_output_price` column (unlike audio/image)
- ⚠️ LLM cost tracking disabled (even though pricing exists)
- ⚠️ Audio/image cost tracking not implemented (even though pricing exists)

---

## Model Type Handling

### **Text Models (LLM)**

**Pricing Unit**: `per 1k tokens`

**Cost Calculation**:
```python
cost = (input_tokens / 1000 × input_price) + (output_tokens / 1000 × output_price)
```

**Strengths**:
- ✅ Well-defined pricing schema in `ProviderModel`
- ✅ Separate input/output pricing (important for caching, etc.)
- ✅ `PricingManager` handles provider-specific logic

**Weaknesses**:
- 🔴 Disabled (`calculate_message_cost()` returns 0.0)
- ⚠️ No actual cost data flowing through system

---

### **Video Models**

**Pricing Unit**: `per second` (MCP) OR `per minute` (ProviderModel)

**Cost Calculation**:
```python
# MCP (HeyGen)
cost = duration_seconds × $0.02  # or actual credits

# Traditional (Google)
cost = duration_seconds × (price_per_minute / 60)  # Unit conversion needed
```

**Strengths**:
- ✅ Fully functional
- ✅ HeyGen actual costs via `check_credits`
- ✅ Separate table for video-specific metadata

**Weaknesses**:
- ⚠️ Unit inconsistency (seconds vs minutes)
- ⚠️ No `video_output_price` in `ProviderModel` schema
- ⚠️ Traditional provider pricing unclear (JSON field)

---

### **Audio Models**

**Pricing Unit**: `per minute`

**Cost Calculation** (Expected, Not Implemented):
```python
cost = (duration_seconds / 60) × audio_output_price_per_minute
```

**Strengths**:
- ✅ Schema fields exist in `ProviderModel`
- ✅ Separate input/output pricing (TTS vs STT)

**Weaknesses**:
- ❌ Not implemented
- ❌ No cost tracking table
- ❌ No cost calculation logic

---

### **Image Models**

**Pricing Unit**: `per image`

**Cost Calculation** (Expected, Not Implemented):
```python
cost = image_count × image_output_price
# Optional: Apply resolution multiplier
```

**Strengths**:
- ✅ Schema fields exist in `ProviderModel`
- ✅ Separate input/output pricing (analysis vs generation)

**Weaknesses**:
- ❌ Not implemented
- ❌ No cost tracking table
- ❌ No cost calculation logic
- ⚠️ No resolution-based pricing tiers

---

## Recommendations

### **🔴 CRITICAL: Fix LLM Cost Tracking**

**Issue**: LLM costs are disabled (returns 0.0)

**Action**:
1. Enable `calculate_message_cost()` method
2. Integrate with `PricingManager.get_pricing_for_model()`
3. Calculate actual costs from `input_tokens`, `output_tokens`
4. Remove "prevent infinite loops" workaround

**Code Fix**:
```python
# modules/cost_tracker.py
def calculate_message_cost(self, message: Message) -> float:
    """Calculate cost for a single message based on stored data."""
    if not message.tokens_used or not message.model_used:
        return 0.0
    
    # Get pricing
    pricing = self.pricing_manager.get_pricing_for_model(
        provider=message.provider_used or "unknown",
        model_name=message.model_used
    )
    
    if not pricing:
        return 0.0
    
    # Estimate input/output split (70/30 for now, improve later)
    total_tokens = message.tokens_used
    input_tokens = int(total_tokens * 0.7)
    output_tokens = total_tokens - input_tokens
    
    # Calculate cost
    input_cost = (input_tokens / 1000) * pricing.get("input_price_1k", 0)
    output_cost = (output_tokens / 1000) * pricing.get("output_price_1k", 0)
    
    return input_cost + output_cost
```

---

### **⚠️ HIGH PRIORITY: Standardize Video Pricing Schema**

**Issue**: `ProviderModel` missing `video_output_price` field

**Action**:
1. Add migration to add `video_output_price_per_minute` column
2. Update `_get_traditional_video_pricing()` to use standardized field
3. Migrate YAML pricing to database for consistency

**Migration**:
```python
# alembic/versions/add_video_output_price.py
def upgrade():
    op.add_column(
        'provider_models',
        sa.Column('video_output_price_per_minute', sa.DECIMAL(12, 8), nullable=True)
    )
```

---

### **⚠️ MEDIUM PRIORITY: Implement Audio Cost Tracking**

**Action**:
1. Create `AudioGenerationCost` table (mirror `VideoGenerationCost`)
2. Add `calculate_audio_cost()` to `CostTracker`
3. Add `_get_audio_pricing()` to query `ProviderModel.audio_output_price_per_minute`
4. Integrate into platform/ecosystem cost aggregation

---

### **⚠️ MEDIUM PRIORITY: Implement Image Cost Tracking**

**Action**:
1. Create `ImageGenerationCost` table (mirror `VideoGenerationCost`)
2. Add `calculate_image_cost()` to `CostTracker`
3. Add `_get_image_pricing()` to query `ProviderModel.image_output_price`
4. Integrate into platform/ecosystem cost aggregation

---

### **💡 FUTURE: Consider Unified Cost Table**

**Long-term Consideration**: Consolidate all cost tracking into single table

**Pros**:
- Single source for all costs
- Simpler aggregation queries
- No schema changes for new modalities

**Cons**:
- Major migration effort
- Less type safety
- Loses modality-specific indexes

**Decision**: Defer until more modalities are implemented. Current pattern (separate tables) is acceptable for MVP.

---

## Testing Recommendations

### **LLM Cost Tracking Tests** (High Priority)

```python
def test_calculate_llm_cost():
    """Test LLM cost calculation from message."""
    message = Message(
        tokens_used=2000,
        model_used="gpt-4",
        provider_used="openai"
    )
    
    cost = cost_tracker.calculate_message_cost(message)
    
    # Should NOT be 0.0 (currently is)
    assert cost > 0.0
    assert cost == pytest.approx(0.06)  # Estimated based on GPT-4 pricing

def test_platform_cost_includes_llm():
    """Test platform costs include LLM usage."""
    costs = cost_tracker.calculate_platform_cost_with_video("1w")
    
    # Should include LLM costs (currently doesn't)
    assert costs["llm_costs"]["total"] > 0.0
```

### **Cross-Modality Cost Tests**

```python
def test_total_cost_aggregation():
    """Test total costs = LLM + video + audio + image."""
    costs = cost_tracker.calculate_platform_cost_complete("1w")
    
    total = (
        costs["llm_costs"]["total"] +
        costs["video_costs"]["total"] +
        costs["audio_costs"]["total"] +
        costs["image_costs"]["total"]
    )
    
    assert costs["total_cost"] == pytest.approx(total)
```

---

## Conclusion

### **Strengths** ✅

1. **Video Cost Tracking**: Fully functional, well-designed, integrates with HeyGen MCP
2. **ProviderModel Schema**: Comprehensive fields for all modalities
3. **Aggregation API**: Clean endpoints for platform/ecosystem costs
4. **Separation of Concerns**: `CostTracker`, `PricingManager`, separate cost tables

### **Critical Weaknesses** 🔴

1. **LLM Costs Disabled**: Primary use case returns $0.00 (disabled)
2. **Missing Video Schema Field**: No `video_output_price` in `ProviderModel`
3. **Pricing Fragmentation**: LLM (database) vs Video (YAML/JSON) vs Audio/Image (not implemented)

### **Gaps** ❌

1. **Audio Cost Tracking**: Not implemented (schema exists)
2. **Image Cost Tracking**: Not implemented (schema exists)
3. **Unit Conversions**: Inconsistent units across modalities

### **Overall Assessment**

**Grade**: C+ (Needs Work)

**Reasoning**:
- Video cost tracking is A+ quality
- LLM cost tracking is F (disabled)
- Audio/Image cost tracking is incomplete
- Architecture is solid but execution is incomplete

**Next Steps**:
1. 🔴 Enable LLM cost tracking (critical)
2. ⚠️ Add `video_output_price` to `ProviderModel`
3. ⚠️ Implement audio/image cost tracking
4. 💡 Standardize pricing sources (database vs YAML)

---

**End of Analysis**



