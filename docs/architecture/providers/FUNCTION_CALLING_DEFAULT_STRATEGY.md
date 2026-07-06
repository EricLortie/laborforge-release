# Function Calling Default Strategy

**Date**: 2025-11-13  
**Issue**: Conservative defaults break new frontier models  
**Status**: **CRITICAL** - Requires architectural fix

---

## The Problem

### **User Report**
```
Polaris Alpha does support function calling. It's a new frontier model from late 2025. 
The issue is that the platform is defaulting to thinking it doesn't support function calling.

Why shouldn't we default to saying models have function calling? 
At least now when it's in dev and I'm picking models that do.
```

### **Symptoms**
```
[2025-11-13 01:56:53] Function calling support check for openrouter/openrouter/polaris-alpha: 
  False (source: provider_models database)
[2025-11-13 01:56:53] 🔧 MODEL LIMITATION: openrouter/openrouter/polaris-alpha does not support 
  function calling; skipping tool schemas
[2025-11-13 01:56:53] 🚨 TOOL ENFORCEMENT: User message requires tools but agent didn't call any!
```

### **Impact**
1. Agents are told they can't use tools
2. Workflow requires tools (e.g., "call `recall_agent_memory`")
3. Agent responds without tools
4. Tool enforcement adds error message
5. **Infinite retry loop or workflow failure**

---

## Root Cause Analysis

### **Current Architecture: Conservative Defaults**

The system defaults to `supports_function_calling = False` in multiple places:

#### **1. LiteLLM Seeding** (`modules/seed_provider_models.py`)

```python
# Line 104 - Default to False if LiteLLM doesn't have data
supports_function_calling = cost_data.get("supports_function_calling", False)

# Line 119 - Fallback to False if not boolean
"supports_function_calling": supports_function_calling if isinstance(supports_function_calling, bool) else False,
```

**Problem**: LiteLLM's database is outdated. New models (2024-2025) get `False`.

#### **2. Capability Data Manager** (`modules/providers/capability_data/__init__.py`)

```python
# Line 93 - Curated data defaults to False
supports_function_calling=data.get("function_calling", False),

# Line 118 - Conservative defaults for unknown models
supports_function_calling=False,  # Conservative: assume no function calling

# Line 163 - Override rules default to False
supports_function_calling=pattern_rule.get("function_calling", False),
```

**Problem**: "Conservative" strategy made sense in 2022, NOT in 2025.

#### **3. Database Default** (`modules/models.py`)

```python
class ProviderModel(Base):
    supports_function_calling = Column(Boolean, default=False)
```

**Problem**: Schema-level default reinforces conservative approach.

---

## Why Conservative Defaults Are Wrong (2025)

### **Historical Context**
- **2022-2023**: Function calling was new, limited support
- **Conservative approach**: Don't send tool schemas unless proven safe
- **Rationale**: Avoid breaking models that don't support it

### **Current Reality (2024-2025)**
- **Function calling is standard** for all frontier models:
  - OpenAI: GPT-4, GPT-4 Turbo, GPT-3.5 Turbo
  - Anthropic: Claude 3 (Opus, Sonnet, Haiku), Claude 3.5
  - Google: Gemini 1.5 (Pro, Flash), Gemini 2.0
  - Meta: Llama 3, Llama 3.1, Llama 3.2, Llama 3.3
  - OpenRouter: All frontier models (Polaris Alpha, Qwen, DeepSeek, etc.)
  - Mistral: All models (Mistral Large, Mistral Medium, Codestral)
  
- **Provider resilience**: Sending tool schemas to models that don't support them is **harmless**
  - OpenRouter: Ignores `tools` parameter for non-function-calling models
  - OpenAI: Returns error (gracefully handled)
  - Anthropic: Ignores unknown parameters
  
- **Risk assessment**:
  - **Risk of FALSE POSITIVE** (saying model supports it when it doesn't): **LOW**
    - Provider ignores tools parameter
    - Model responds without tool calls
    - Workflow continues (degraded but functional)
  
  - **Risk of FALSE NEGATIVE** (saying model doesn't support it when it does): **HIGH**
    - Agent can't call tools
    - Workflow breaks
    - Tool enforcement infinite loop
    - **User workflow completely fails**

---

## Proposed Solution: Optimistic Defaults

### **New Strategy**
**Default to `True` for function calling support unless proven otherwise.**

### **Rationale**
1. **It's 2025**: Function calling is industry standard
2. **New models**: Released weekly, all support function calling
3. **Failure modes**:
   - False positive: Graceful degradation (model ignores tools)
   - False negative: Complete workflow failure (current issue)
4. **Training data lag**: Claude's training data is outdated for 2025 models
5. **Developer experience**: System works out-of-the-box for new models

### **Blacklist Approach**
Instead of whitelisting known models, **blacklist known non-function-calling models**:

```yaml
# modules/providers/capability_data/function_calling_blacklist.yaml
models_without_function_calling:
  # Legacy models (pre-2023)
  - "openai/text-davinci-003"
  - "openai/text-curie-001"
  - "anthropic/claude-instant-1.0"
  
  # Embedding models (never have function calling)
  - "**/text-embedding-*"
  - "**/embed-*"
  
  # Image generation models
  - "**/dall-e-*"
  - "**/stable-diffusion-*"
  
  # Audio models
  - "**/whisper-*"
  - "**/tts-*"
```

---

## Implementation Plan

### **Phase 1: Change Defaults** ✅ CRITICAL

#### **1.1. Update LiteLLM Seeding**
```python
# modules/seed_provider_models.py

# Line 104 - Default to TRUE for 2025+
supports_function_calling = cost_data.get("supports_function_calling", True)  # Changed from False

# Line 119 - Fallback to TRUE
"supports_function_calling": supports_function_calling if isinstance(supports_function_calling, bool) else True,  # Changed from False
```

#### **1.2. Update Capability Manager**
```python
# modules/providers/capability_data/__init__.py

# Line 93 - Curated data defaults to TRUE
supports_function_calling=data.get("function_calling", True),  # Changed from False

# Line 118 - Optimistic defaults for unknown models
supports_function_calling=True,  # Changed: function calling is now standard (2025)

# Line 163 - Override rules default to TRUE
supports_function_calling=pattern_rule.get("function_calling", True),  # Changed from False
```

#### **1.3. Update Database Migration**
```python
# alembic/versions/XXXX_update_function_calling_defaults.py

def upgrade():
    # Update existing NULL/False entries to True for models from 2023+
    op.execute("""
        UPDATE provider_models
        SET supports_function_calling = TRUE
        WHERE (
            supports_function_calling = FALSE 
            OR supports_function_calling IS NULL
        )
        AND created_at >= '2023-01-01'
        AND model_name NOT LIKE '%embed%'
        AND model_name NOT LIKE '%whisper%'
        AND model_name NOT LIKE '%dall-e%'
        AND model_name NOT LIKE '%tts%'
    """)
```

---

### **Phase 2: Add Blacklist System** ⚠️ IMPORTANT

Create explicit blacklist for models that DON'T support function calling:

```python
# modules/providers/capability_data/function_calling_blacklist.py

FUNCTION_CALLING_BLACKLIST = {
    # Legacy completion models
    "openai/text-*",
    "openai/code-*",
    
    # Embedding models (all providers)
    "*/text-embedding-*",
    "*/embed-*",
    "*-embed-*",
    
    # Image generation
    "*/dall-e-*",
    "*/stable-diffusion-*",
    "*/midjourney-*",
    
    # Audio models
    "*/whisper-*",
    "*/tts-*",
    
    # Legacy chat models (pre-2023)
    "anthropic/claude-instant-1.0",
    "anthropic/claude-1",
}

def is_blacklisted(provider: str, model_name: str) -> bool:
    """Check if model is explicitly blacklisted from function calling."""
    import fnmatch
    full_name = f"{provider}/{model_name}"
    
    for pattern in FUNCTION_CALLING_BLACKLIST:
        if fnmatch.fnmatch(full_name.lower(), pattern.lower()):
            return True
    return False
```

---

### **Phase 3: Update Model Metadata** 🔄 OPTIMIZATION

Add `supports_function_calling_checked_at` timestamp:

```python
# modules/models.py
class ProviderModel(Base):
    supports_function_calling = Column(Boolean, default=True)  # Changed from False
    function_calling_verified_at = Column(DateTime, nullable=True)
    function_calling_verification_method = Column(String(50), nullable=True)
```

This enables:
- Admin agent to verify capabilities via MCP tools
- Confidence scores for capability data
- Automatic staleness detection (re-check after 90 days)

---

## Migration Strategy

### **For Development** (Immediate)
1. Change defaults to `True` in all 5 locations
2. Restart API container
3. Re-seed provider models: `docker exec api-1 python modules/seed_provider_models.py`
4. Test with Polaris Alpha

### **For Production** (Safe Rollout)
1. Create database migration to update existing models
2. Add blacklist check before capability detection
3. Deploy with feature flag:
   ```python
   USE_OPTIMISTIC_FUNCTION_CALLING = os.getenv("OPTIMISTIC_FUNCTION_CALLING", "true")
   ```
4. Monitor for false positives (models receiving tools they don't support)
5. Add to blacklist if necessary

---

## Risk Assessment

### **Risks of Optimistic Approach**

| Risk | Likelihood | Impact | Mitigation |
|------|-----------|--------|------------|
| Model receives tool schemas it doesn't support | Low | Low | Provider ignores, model responds normally |
| Model errors on tool schemas | Very Low | Medium | Error handling catches it, retries without tools |
| Performance degradation (larger prompts) | Medium | Low | Tool schemas are small (~1-2KB) |

### **Risks of Conservative Approach** (Current)

| Risk | Likelihood | Impact | Mitigation |
|------|-----------|--------|------------|
| New model can't use tools | **High** | **Critical** | None - workflow completely fails |
| Tool enforcement infinite loop | **High** | **Critical** | None - system stuck |
| Developer frustration | **High** | **High** | Manual database updates (time-consuming) |
| Training data lag issues | **High** | **High** | None - Claude's data always outdated |

**Conclusion**: Optimistic approach has **lower risk** and **better failure modes**.

---

## Testing Plan

### **Test Case 1: Polaris Alpha (Known Good)**
```python
# Should return True
supports = supports_function_calling(db, "openrouter", "polaris-alpha")
assert supports == True
```

### **Test Case 2: New Frontier Model (Unknown)**
```python
# Should return True (optimistic default)
supports = supports_function_calling(db, "openrouter", "new-frontier-model-2025")
assert supports == True
```

### **Test Case 3: Embedding Model (Blacklisted)**
```python
# Should return False (blacklisted)
supports = supports_function_calling(db, "openai", "text-embedding-ada-002")
assert supports == False
```

### **Test Case 4: Legacy Model (Blacklisted)**
```python
# Should return False (blacklisted)
supports = supports_function_calling(db, "openai", "text-davinci-003")
assert supports == False
```

---

## Documentation Updates

### **For Developers**
- Update `.cursorrules` to reflect optimistic defaults
- Add note about training data lag
- Document blacklist system

### **For Users**
- Update settings page to show function calling status
- Add "Override Function Calling" toggle for specific models
- Show warning if model is blacklisted

---

## Long-Term Vision

### **Admin Agent Capability Verification**
1. Admin agent uses MCP tools to research model capabilities
2. Queries provider documentation
3. Updates `provider_models` table with verified data
4. Runs every 30 days or when new model is added

### **Community Contributions**
- Open API for capability data submissions
- Users can report incorrect capability data
- Voting system for capability verification

---

## Conclusion

**The conservative approach made sense in 2022. It doesn't in 2025.**

- Function calling is now standard
- New models release weekly
- Training data lag is permanent (Claude trained on 2024 data)
- False negatives break workflows; false positives don't

**Recommendation**: Implement Phase 1 immediately, Phase 2 within 1 sprint, Phase 3 as optimization.

**Impact**: Zero workflow failures for new models, graceful degradation for edge cases.

---

**Status**: Ready for implementation  
**Priority**: **CRITICAL** - Blocking user workflows  
**Effort**: 2 hours (5 file changes + migration + tests)

