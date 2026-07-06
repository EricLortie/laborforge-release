# Architecture Streamlining Implementation Plan

## Overview

This document provides a step-by-step plan to implement **Option 1: Minimal Streamlining** to reduce code complexity by ~15% while maintaining all functionality.

**Estimated Effort**: 1-2 days  
**Risk Level**: Low  
**Code Reduction**: ~800 lines  
**Dependency Reduction**: 1-2 packages

---

## Phase 1: Switch to LangChain Core (2-3 hours)

### Current State
```python
# requirements.txt
langchain==0.1.0  # Full package (~50MB)
```

### Target State
```python
# requirements.txt
langchain-core==0.1.0  # Core only (~10MB)
langchain-community==0.1.0  # Only if needed for specific tools
```

### Implementation Steps

1. **Audit LangChain Usage**
   ```bash
   grep -r "from langchain" modules/ frontend/ --include="*.py"
   ```

2. **Identify Required Imports**
   ```python
   # Keep (from langchain-core):
   from langchain_core.messages import HumanMessage, AIMessage, SystemMessage
   from langchain_core.tools import BaseTool
   from langchain_core.language_models import BaseLanguageModel
   from langchain_core.runnables import Runnable
   
   # Remove (unused from full langchain):
   from langchain.chains import LLMChain  # Not used
   from langchain.agents import AgentExecutor  # Using LangGraph instead
   from langchain.memory import ConversationBufferMemory  # Using LangGraph state
   ```

3. **Update Import Statements**
   ```bash
   # Find all langchain imports
   find modules -name "*.py" -exec sed -i 's/from langchain\./from langchain_core\./g' {} \;
   ```

4. **Test Changes**
   ```bash
   # Run in Docker
   docker exec laborforge-dev-api-1 pytest tests/unit/test_langchain_compatibility.py
   ```

5. **Update Documentation**
   - Update `requirements.txt`
   - Update Docker build files
   - Update `ARCHITECTURE_LAYER_ANALYSIS.md`

**Expected Savings**: 40MB dependencies, clearer imports

---

## Phase 2: Remove Gemini Direct Implementation (3-4 hours)

### Current State
```python
# modules/providers/factory.py
elif provider == "gemini":
    from modules.providers.gemini_direct import Client as GeminiClient
    return GeminiClient(api_key=api_key)  # Custom implementation
```

### Target State
```python
# modules/providers/factory.py
# Gemini handled by LiteLLM automatically
# No custom implementation needed
```

### Implementation Steps

1. **Verify LiteLLM Gemini Support**
   ```python
   # Test script
   from litellm import completion
   
   response = completion(
       model="gemini/gemini-pro",
       messages=[{"role": "user", "content": "test"}],
       api_key=gemini_api_key
   )
   print(response)
   ```

2. **Remove Custom Gemini Client**
   ```bash
   # Backup first
   cp modules/providers/gemini_direct.py modules/providers/gemini_direct.py.backup
   
   # Remove from factory
   # Edit modules/providers/factory.py - remove gemini elif block
   ```

3. **Update _should_use_litellm Function**
   ```python
   # modules/providers/factory.py
   def _should_use_litellm(provider: str) -> bool:
       """Determine if provider should use LiteLLM."""
       litellm_providers = {
           "openai", "anthropic", "gemini",  # Gemini now uses LiteLLM
           "ollama", "openrouter", "huggingface", 
           "mistral", "cohere", "together", 
           "perplexity", "groq", "deepseek"
       }
       return provider in litellm_providers
   ```

4. **Migrate Gemini-Specific Features**
   ```python
   # Check if custom client had unique features
   # modules/providers/gemini_direct.py
   
   # If custom features exist:
   # - Model metadata → Move to provider registry
   # - Custom headers → Add to LiteLLM config
   # - Timeout logic → Use LiteLLM params
   ```

5. **Test Gemini Functionality**
   ```python
   # Test in Docker
   docker exec laborforge-dev-api-1 python -c "
   from modules.providers.factory import get_llm_client
   from modules.cascading_config import CascadingConfigManager
   
   cfg = CascadingConfigManager().get_all_settings_for_ecosystem(1)
   client = get_llm_client('gemini', cfg, ecosystem_id=1)
   print(f'Client type: {type(client)}')
   print(f'LiteLLM: {hasattr(client, \"litellm_config\")}')
   "
   ```

6. **Update Tests**
   ```python
   # tests/unit/providers/test_gemini.py
   # Update to test LiteLLM version instead of custom
   
   def test_gemini_llm_client():
       client = get_llm_client("gemini", cfg, ecosystem_id=1)
       assert isinstance(client, LiteLLMUnifiedProvider)
       assert client.provider == "gemini"
   ```

**Expected Savings**: ~400 lines, 1 dependency (google-generativeai SDK if direct)

---

## Phase 3: Merge Model Resolution Logic (2-3 hours)

### Current Problem
```python
# Model resolution happens in TWO places:

# 1. LaborForge Factory (modules/providers/unified_model_resolver.py)
class UnifiedModelResolver:
    def resolve_model(self, scope: ModelResolutionScope):
        # Resolves: ecosystem → agent → default model
        
# 2. LiteLLM (internal resolution)
# LiteLLM also resolves model names internally
```

### Target State
```python
# Single source of truth: LaborForge Factory
# LiteLLM receives fully-resolved model name
```

### Implementation Steps

1. **Audit Model Resolution**
   ```bash
   grep -r "resolve_model\|get_model\|default_model" modules/providers/
   ```

2. **Identify Duplicate Logic**
   ```python
   # modules/providers/unified_model_resolver.py - LINE ~50-100
   # vs
   # modules/providers/litellm_config_manager.py - LINE ~30-80
   ```

3. **Consolidate Resolution**
   ```python
   # modules/providers/factory.py
   def get_llm_client(provider: str, cfg: Dict[str, Any], 
                      ecosystem_id: int = 1, agent_id: Optional[int] = None) -> BaseLLMClient:
       
       # Step 1: Resolve model ONCE using UnifiedModelResolver
       scope = ModelResolutionScope(
           ecosystem_id=ecosystem_id,
           agent_id=agent_id,
           capability="text_generation",
           provider=provider
       )
       resolved_model = UnifiedModelResolver().resolve_model(scope)
       
       # Step 2: Pass resolved model to LiteLLM (no further resolution)
       if use_litellm and _should_use_litellm(provider):
           return LiteLLMUnifiedProvider(
               provider=provider,
               model=resolved_model.litellm_model,  # Fully resolved
               ecosystem_id=ecosystem_id
           )
   ```

4. **Update LiteLLM Provider**
   ```python
   # modules/providers/litellm_unified.py
   class LiteLLMUnifiedProvider:
       def __init__(self, provider: str, model: str, ecosystem_id: int):
           self.provider = provider
           self.model = model  # Already resolved, use as-is
           # Remove internal resolution logic
   ```

5. **Remove Duplicate Code**
   ```python
   # modules/providers/litellm_config_manager.py
   # Remove model resolution methods (if any)
   ```

**Expected Savings**: ~150 lines, clearer separation of concerns

---

## Phase 4: Consolidate Tool Systems (3-4 hours)

### Current Problem
```python
# Tools registered in MULTIPLE places:

# 1. LangChain BaseTool implementations
# modules/tools/langchain_adapter.py - wraps custom tools

# 2. Custom tool registry
# modules/tools/registry.py - native tool definitions

# 3. Workflow node tools
# modules/tools/workflow_nodes.py - workflow-specific tools
```

### Target State
```python
# Single tool registry that:
# 1. Defines tools natively
# 2. Provides LangChain adapter when needed
# 3. Workflow nodes reference registry
```

### Implementation Steps

1. **Audit Tool Definitions**
   ```bash
   find modules/tools -name "*.py" -exec grep -l "class.*Tool\|def.*tool" {} \;
   ```

2. **Create Unified Registry**
   ```python
   # modules/tools/unified_registry.py
   from typing import Dict, Callable, List
   from langchain_core.tools import BaseTool
   
   class UnifiedToolRegistry:
       """Single source of truth for all tools."""
       
       def __init__(self):
           self._native_tools: Dict[str, Callable] = {}
           self._langchain_cache: Dict[str, BaseTool] = {}
       
       def register_tool(self, name: str, func: Callable, 
                        description: str, schema: Dict):
           """Register a tool in native format."""
           self._native_tools[name] = {
               'func': func,
               'description': description,
               'schema': schema
           }
       
       def get_langchain_tool(self, name: str) -> BaseTool:
           """Get LangChain-wrapped version (for LangGraph)."""
           if name not in self._langchain_cache:
               native = self._native_tools[name]
               self._langchain_cache[name] = self._wrap_as_langchain(native)
           return self._langchain_cache[name]
       
       def get_native_tool(self, name: str) -> Callable:
           """Get native tool (for workflows)."""
           return self._native_tools[name]['func']
   ```

3. **Migrate Tool Definitions**
   ```python
   # Before: Multiple files with duplicates
   # modules/tools/web_search.py
   # modules/tools/langchain_adapter.py (wraps web_search)
   # modules/tools/workflow_nodes.py (another web_search reference)
   
   # After: Single definition
   # modules/tools/unified_registry.py
   registry = UnifiedToolRegistry()
   
   registry.register_tool(
       name="web_search",
       func=web_search_implementation,
       description="Search the web for information",
       schema={"query": "string", "num_results": "integer"}
   )
   ```

4. **Update Tool Consumers**
   ```python
   # modules/agents/unified_agent.py
   from modules.tools.unified_registry import tool_registry
   
   # Get LangChain tools for LangGraph
   tools = [tool_registry.get_langchain_tool(name) for name in enabled_tools]
   
   # modules/workflows/executor.py
   from modules.tools.unified_registry import tool_registry
   
   # Get native tools for workflow execution
   tool_func = tool_registry.get_native_tool(node.tool_name)
   ```

5. **Remove Duplicate Definitions**
   ```bash
   # Remove old adapter files
   # (After verifying all tools migrated)
   ```

**Expected Savings**: ~200 lines, single source of truth for tools

---

## Phase 5: Documentation and Cleanup (1-2 hours)

### Tasks

1. **Update Architecture Documentation**
   ```markdown
   # docs/architecture/ARCHITECTURE_LAYER_ANALYSIS.md
   - Add "Streamlined" section
   - Update layer diagrams
   - Note removed components
   ```

2. **Update Development Guide**
   ```markdown
   # docs/development/DEVELOPMENT_GUIDE.md
   - Update provider setup instructions
   - Update tool creation guide
   - Remove references to removed components
   ```

3. **Update Dependencies**
   ```dockerfile
   # Dockerfile
   # Update to use langchain-core instead of full langchain
   
   # requirements.txt
   # Remove gemini-direct dependencies
   ```

4. **Create Migration Notes**
   ```markdown
   # docs/development/STREAMLINING_MIGRATION_NOTES.md
   - List removed components
   - Provide migration path for custom code
   - Document breaking changes (if any)
   ```

5. **Update CHANGELOG**
   ```markdown
   ## [0.9.6] - 2025-MM-DD
   
   ### Changed
   - Streamlined architecture by removing redundant layers
   - Switched to LangChain Core (reduced dependencies by 40MB)
   - Removed Gemini Direct implementation (use LiteLLM)
   - Consolidated model resolution logic
   - Unified tool registry system
   
   ### Removed
   - modules/providers/gemini_direct.py (use LiteLLM instead)
   - Duplicate model resolution in LiteLLM config manager
   - Redundant tool adapter implementations
   
   Files: -400 lines gemini, -150 lines model resolution, -200 lines tools
   ```

---

## Testing Plan

### Unit Tests
```bash
# Test each provider still works
pytest tests/unit/providers/test_openai.py
pytest tests/unit/providers/test_anthropic.py
pytest tests/unit/providers/test_gemini.py  # Now using LiteLLM
pytest tests/unit/providers/test_ollama.py

# Test tool system
pytest tests/unit/tools/test_unified_registry.py
pytest tests/unit/tools/test_langchain_adapter.py

# Test model resolution
pytest tests/unit/providers/test_model_resolver.py
```

### Integration Tests
```bash
# Test conversations with various providers
pytest tests/integration/test_conversations.py

# Test multi-agent workflows
pytest tests/integration/test_multi_agent.py

# Test tool execution in workflows
pytest tests/integration/test_workflow_tools.py
```

### Manual Testing Checklist
- [ ] Create conversation with Gemini (via LiteLLM)
- [ ] Create conversation with OpenRouter
- [ ] Test multi-agent conversation
- [ ] Execute workflow with tools
- [ ] Verify per-ecosystem API keys work
- [ ] Test custom endpoint (self-hosted model)
- [ ] Verify cost tracking still works
- [ ] Test voice features (Deepgram, ElevenLabs)
- [ ] Test vector search (Chroma)
- [ ] Test file upload (S3)

---

## Rollback Plan

If issues arise, rollback is straightforward:

1. **Git Revert**
   ```bash
   git revert <streamlining-commit-sha>
   ```

2. **Restore Files**
   ```bash
   # Gemini Direct
   cp modules/providers/gemini_direct.py.backup modules/providers/gemini_direct.py
   
   # Factory changes
   git checkout HEAD~1 modules/providers/factory.py
   ```

3. **Revert Dependencies**
   ```bash
   # requirements.txt
   git checkout HEAD~1 requirements.txt
   pip install -r requirements.txt
   ```

---

## Success Metrics

### Quantitative
- [ ] Code reduction: ~800 lines (-15%)
- [ ] Dependency reduction: -40MB (langchain-core vs full)
- [ ] Build time: -10-15 seconds
- [ ] Docker image size: -50MB

### Qualitative
- [ ] Clearer layer boundaries
- [ ] Easier to understand for new developers
- [ ] Reduced maintenance surface
- [ ] No loss of functionality

---

## Timeline

| Phase | Duration | Effort | Risk |
|-------|----------|--------|------|
| 1. LangChain Core | 2-3 hours | Low | Low |
| 2. Remove Gemini Direct | 3-4 hours | Medium | Low |
| 3. Merge Model Resolution | 2-3 hours | Medium | Medium |
| 4. Consolidate Tools | 3-4 hours | Medium | Low |
| 5. Documentation | 1-2 hours | Low | None |
| **Total** | **11-16 hours** | **1-2 days** | **Low** |

---

## Post-Implementation

### Monitoring
- Monitor error rates for 1 week
- Check provider success rates
- Verify cost tracking accuracy
- Monitor performance metrics

### Follow-Up
- Gather developer feedback
- Update onboarding documentation
- Consider Phase 2 (moderate streamlining) if Phase 1 successful

---

## Conclusion

This streamlining plan provides:
- ✅ 15% code reduction
- ✅ Clearer architecture
- ✅ Easier maintenance
- ✅ No functionality loss
- ✅ Low risk
- ✅ 1-2 day effort

**Recommendation**: Implement during a low-traffic period with full testing.
