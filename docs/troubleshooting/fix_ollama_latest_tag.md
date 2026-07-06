# Ollama `:latest` Tag Issue - Diagnostic & Fix

## Problem Summary
1. Ollama models with `:latest` tag (e.g., `aliafshar/gemma3-it-qat-tools:latest`) are losing the tag
2. Agent responds with wrong model (`gpt-4-1106-preview` instead of Ollama model)

## Root Cause
The frontend and backend correctly preserve multiple colons using `.split(':', 1)` and `.slice(1).join(':')`,
BUT the issue is likely in **how the model is being retrieved from the database or resolved at runtime**.

## Diagnostic Steps

### 1. Check what Ollama actually returns:
```bash
docker exec -it ollama-1 ollama list
```

Expected output should show EXACT tag names like:
```
NAME                                      ID              SIZE      MODIFIED
aliafshar/gemma3-it-qat-tools:latest      abc123          4.1 GB    2 hours ago
```

### 2. Check what's stored in the database:
```bash
docker exec -it api-1 python debug_ollama_model.py
```

Should show:
```
provider: 'ollama'
model: 'aliafshar/gemma3-it-qat-tools:latest'  <-- MUST include :latest
```

### 3. Check model resolution in UnifiedModelResolver:
Look at logs when agent starts to see what model is resolved.

## The Real Issue: Wrong Model Response

The `{"model": "gpt-4-1106-preview"}` in your screenshot is **NOT coming from your Ollama config**.
This suggests:
1. A fallback default is being used
2. The model resolution is failing silently
3. OR there's a different agent/conversation being shown

## Fix Strategy

### Option 1: Ensure `:latest` is in Database
If `ollama list` shows `:latest` but database doesn't have it:

```sql
-- Update the Admin Agent to include :latest
UPDATE agents 
SET model = 'aliafshar/gemma3-it-qat-tools:latest'
WHERE slug = 'admin-agent' AND provider = 'ollama';
```

### Option 2: Fix Model Resolution
The UnifiedModelResolver at line 98-134 needs to preserve the FULL model name including :latest.

Check this file: `modules/providers/unified_model_resolver.py` line 136-160

The agent model retrieval MUST return the exact string from `agent.model` column without modification.

### Option 3: Verify Agent Config in Runtime
When UnifiedAgent initializes (line 150-184 of `unified_agent.py`), it should log:
```
Creating LiteLLM with model='ollama/aliafshar/gemma3-it-qat-tools:latest'
```

NOT:
```
Creating LiteLLM with model='ollama/aliafshar/gemma3-it-qat-tools'  <-- Missing :latest!
```

## Ollama Best Practices (from Ollama docs)

1. **Always use EXACT model names** as returned by `ollama list`
2. **Tags are part of the model name** - they're not optional suffixes
3. **`:latest` is the default tag** but MUST be explicit when multiple versions exist
4. **Don't strip or normalize Ollama tags** - use them verbatim

## Code Locations to Check

1. **Frontend save** (working correctly):
   - `frontend/src/pages/AgentEditPage.tsx` lines 120-132 ✅

2. **Backend save** (working correctly):
   - `modules/api/agents.py` lines 322-324 ✅

3. **Model resolution** (check here):
   - `modules/providers/unified_model_resolver.py` lines 136-160 ⚠️
   - Must return `agent.model` EXACTLY as stored

4. **Runtime call spec** (check here):
   - `modules/providers/runtime_call_spec.py` lines 156-210 ⚠️
   - The `_normalize_native_model` at line 182-185 should NOT modify Ollama names

5. **LiteLLM initialization** (check here):
   - `modules/providers/litellm_unified.py` lines 52-69 ⚠️
   - Should preserve full model name including :latest

## Testing

After any fixes, verify:

```python
# Test script
from modules.database import SessionLocal, Agent
from modules.providers.unified_model_resolver import get_unified_resolver, ModelResolutionScope

db = SessionLocal()
admin_agent = db.query(Agent).filter(Agent.slug == 'admin-agent').first()

print(f"Database model: {admin_agent.model}")  # Should show :latest

resolver = get_unified_resolver()
scope = ModelResolutionScope(
    ecosystem_id=1,
    agent_id=admin_agent.id,
    capability="text_generation",
    provider="ollama"
)
spec = resolver.resolve_model(scope)

print(f"Resolved LiteLLM model: {spec.litellm_model}")  # Should be ollama/model:latest
```

## Immediate Action Items

1. Run `docker exec -it ollama-1 ollama list` - confirm exact model name
2. Run `debug_ollama_model.py` - confirm database has :latest
3. Check logs when agent starts - look for model resolution
4. If :latest is missing from database, re-save the agent in UI
5. If still failing, check UnifiedModelResolver._get_agent_model()


