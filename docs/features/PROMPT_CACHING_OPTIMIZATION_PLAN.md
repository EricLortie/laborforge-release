# Prompt Caching Optimization Plan

**Status**: Planned
**Priority**: High (Cost & Performance Impact)
**Created**: 2025-11-12

---

## 📊 **Current State Analysis**

### **What Happens Now (Every Turn)**

**File**: `modules/conversations/graph_factory.py` lines 286-461

On **every single message turn**, the system:
1. ✅ Loads system prompt from database (~500-2000 tokens)
2. ✅ Loads ecosystem prompt from database (~300-1000 tokens)
3. ✅ Loads agent instructions from database (~500-3000 tokens)
4. ✅ Searches and injects memories (~200-500 tokens)
5. ✅ Generates tool descriptions (~1000-5000 tokens)
6. ✅ Adds structured output instructions (~400-1500 tokens)
7. ✅ Combines all sections into full system message
8. ✅ Sends **entire prompt** to LLM provider

**Result**: **3,000-13,000 tokens** sent as system prompt on **EVERY message**.

### **Cost Impact Example**

**Claude Sonnet 3.5** (typical usage):
- Input: $3 per 1M tokens
- Without caching: 10,000 tokens/turn × 1,000 turns = 10M tokens = **$30**
- With caching (90% cache hit): 1M tokens = **$3** (10x reduction)

**GPT-4** (similar math):
- Input: $10 per 1M tokens
- Without caching: **$100** vs **$10** with optimization

---

## ✅ **Current Optimizations (Already Implemented)**

### **1. Token Budget Management** ✅
**File**: `modules/conversations/prompt_budget.py`

- Enforces token limits across sections
- Truncates tool descriptions if needed
- Uses concise templates (saves ~1,400 tokens)

### **2. Graph Structure Caching** ✅
**File**: `modules/conversations/graph_executor.py` lines 689-702

- LangGraph instances cached per conversation
- Avoids rebuilding graph structure

### **3. In-Memory Prompt Cache** ⚠️ **DISABLED**
**File**: `modules/conversations/prompt_cache.py`

**Status**: Implemented but commented out (lines 307-310)

```python
# cached_prompt = prompt_cache.get(agent.ecosystem_id, agent.id, toolset_hash)
# if cached_prompt:
#     logger.debug(f"Using cached prompt for agent {agent.name}")
#     return [{"role": "system", "content": cached_prompt}] + state["messages"]
```

**Why disabled**: Memory context changes frequently, reducing cache effectiveness.

**Issue**: This caches the **entire compiled prompt including memories**, which changes per message. We should cache the **static portions** separately.

---

## 🎯 **Optimization Opportunities**

### **1. Provider-Native Prompt Caching** (Highest Impact)

#### **A. Claude/Anthropic Prompt Caching**
**Capability**: Claude supports native prompt caching with 90%+ cost reduction.

**How it works**:
```python
messages = [
    {
        "role": "system",
        "content": [
            {
                "type": "text",
                "text": "System prompt here...",
                "cache_control": {"type": "ephemeral"}  # ← Claude caches this
            }
        ]
    },
    # ... user messages (not cached)
]
```

**Requirements**:
- Use Anthropic SDK or LiteLLM with `cache_control` support
- Mark cacheable sections with `cache_control` metadata
- Minimum 1024 tokens for caching (already met)
- Works for 5 minutes (perfect for conversations)

**Expected savings**:
- 90% reduction in prompt processing costs
- 85% reduction in latency for cached prompts
- Works for ~95% of turns in a conversation

#### **B. OpenAI Prompt Caching**
**Status**: Not yet available in OpenAI API
**Plan**: Monitor for future support

#### **C. Google Gemini Context Caching**
**Capability**: Gemini has experimental caching
**Plan**: Investigate after Claude implementation

---

### **2. Layered In-Memory Caching** (Medium Impact)

**Problem with current approach**: Caches entire prompt including dynamic memories.

**Solution**: Cache **static** and **dynamic** portions separately.

#### **Cache Structure**:
```python
# Layer 1: Static base (cache for 1 hour)
base_cache_key = f"eco:{ecosystem_id}:agent:{agent_id}:tools:{toolset_hash}"
cached_base = {
    "system_prompt": "...",      # Static
    "ecosystem_prompt": "...",   # Static
    "agent_instructions": "...", # Static
    "tool_descriptions": "..."   # Static (if tools unchanged)
}

# Layer 2: Dynamic context (generated per turn)
dynamic_context = {
    "memory_context": "...",              # Changes per message
    "structured_output_instructions": "..." # Usually static
}

# Combine on each turn
full_prompt = cached_base + dynamic_context
```

**Benefits**:
- Cache hit rate: ~80% (only memories change)
- Saves database queries for prompts
- Reduces prompt assembly time

---

### **3. LiteLLM Caching Features** (Low Impact)

**File**: `modules/providers/litellm_unified.py`

LiteLLM supports Redis caching:
```python
import litellm
litellm.cache = litellm.Cache(type="redis", host="redis", port=6379)

# Caches identical requests
response = completion(model="...", messages=[...], caching=True)
```

**Benefits**:
- Caches identical requests (rare in conversations)
- Useful for system prompts across different conversations
- Works with any provider

**Limitations**:
- Only exact matches are cached
- Conversations are rarely identical
- Lower impact than provider-native caching

---

### **4. Message History Optimization** (Medium Impact)

**Current**: Full history is trimmed but still sent every time.

**Optimization**: Use LangGraph's checkpointing to avoid resending history.

**How**:
```python
# LangGraph checkpoint includes full conversation state
# Only send NEW messages, not entire history
config = {
    "configurable": {
        "thread_id": conversation.langgraph_thread_id
    }
}

# LangGraph automatically loads history from checkpoint
# We only need to send the new user message
graph.invoke({"messages": [new_message]}, config=config)
```

**Benefits**:
- Reduces input tokens by 50-80%
- Faster API calls (less data to send)
- Already partially implemented (we use checkpointer)

---

## 🚀 **Implementation Plan**

### **Phase 1: Claude Prompt Caching** (Highest ROI)
**Estimated Impact**: 90% cost reduction for Claude conversations
**Estimated Time**: 2-3 days

#### **Tasks**:

1. **Update Anthropic Provider** (`modules/providers/anthropic.py`)
   ```python
   def chat(self, messages, **kwargs):
       # Convert system prompt to use cache_control
       if messages[0]["role"] == "system":
           messages[0] = {
               "role": "system",
               "content": [
                   {
                       "type": "text",
                       "text": messages[0]["content"],
                       "cache_control": {"type": "ephemeral"}
                   }
               ]
           }
   ```

2. **Update LiteLLM Provider** (`modules/providers/litellm_unified.py`)
   - Add `cache_control` support for Anthropic models
   - Detect provider and format accordingly

3. **Update Graph Factory** (`modules/conversations/graph_factory.py`)
   - Add metadata flag for cacheable sections
   - Pass through to provider

4. **Add Configuration** (`imports/ecosystems/admin/ecosystem.yaml`)
   ```yaml
   caching:
     enabled: true
     providers:
       anthropic:
         prompt_caching: true
         min_tokens: 1024
   ```

5. **Add Monitoring**
   - Log cache hits/misses
   - Track cost savings
   - Dashboard metrics

---

### **Phase 2: Layered In-Memory Caching** (Medium ROI)
**Estimated Impact**: 20-30% latency reduction, reduce DB queries
**Estimated Time**: 1-2 days

#### **Tasks**:

1. **Refactor Prompt Cache** (`modules/conversations/prompt_cache.py`)
   - Add `cache_static_portions()` method
   - Add `cache_dynamic_portions()` method
   - Separate cache keys for each layer

2. **Update Graph Factory** (`modules/conversations/graph_factory.py`)
   ```python
   def prepare_prompt_with_memory(state, *, store):
       # Try cache for static portions
       static_cache_key = prompt_cache.make_static_key(
           ecosystem_id, agent_id, toolset_hash
       )
       static_portions = prompt_cache.get_static(static_cache_key)
       
       if not static_portions:
           # Cache miss - load from DB
           static_portions = {
               "system_prompt": load_system_prompt(),
               "ecosystem_prompt": load_ecosystem_prompt(),
               "agent_instructions": agent.instructions,
               "tool_descriptions": build_tool_descriptions()
           }
           prompt_cache.set_static(static_cache_key, static_portions)
       
       # Always generate dynamic portions
       dynamic_portions = {
           "memory_context": search_and_format_memories()
       }
       
       # Combine
       return combine_prompt_sections(static_portions, dynamic_portions)
   ```

3. **Add TTL Management**
   - Static: 1 hour TTL
   - Invalidate on agent/ecosystem settings change

4. **Add Metrics**
   - Cache hit rate logging
   - Performance benchmarks

---

### **Phase 3: LiteLLM Redis Caching** (Low ROI)
**Estimated Impact**: 5-10% cost reduction for repeated queries
**Estimated Time**: 1 day

#### **Tasks**:

1. **Add Redis Configuration** (`docker-compose.dev.yml`)
   - Already have Redis container
   - Configure LiteLLM to use it

2. **Update LiteLLM Provider** (`modules/providers/litellm_unified.py`)
   ```python
   import litellm
   
   # Configure on module load
   if os.getenv("REDIS_HOST"):
       litellm.cache = litellm.Cache(
           type="redis",
           host=os.getenv("REDIS_HOST", "redis"),
           port=int(os.getenv("REDIS_PORT", 6379))
       )
   ```

3. **Add Cache Controls**
   - Configure per-model caching rules
   - Set TTL for different request types

---

### **Phase 4: Message History Optimization** (Medium ROI)
**Estimated Impact**: 50-80% reduction in history tokens
**Estimated Time**: 2-3 days

#### **Tasks**:

1. **Audit Checkpointer Usage** (`modules/conversations/checkpointer.py`)
   - Verify history is stored in checkpoints
   - Confirm LangGraph loads from checkpoint

2. **Update Graph Executor** (`modules/conversations/graph_executor.py`)
   - Reduce history trimming (LangGraph has it)
   - Only send new message + checkpoint reference

3. **Test History Continuity**
   - Ensure agent memory works correctly
   - Verify context window not exceeded
   - Test multi-turn conversations

4. **Add History Compression**
   - Summarize older messages (future enhancement)
   - Keep recent N messages verbatim

---

## 📊 **Expected Results**

### **Cost Savings (Annual Projection)**

Assuming:
- 10,000 conversations/month
- 10 turns/conversation avg
- 8,000 token avg prompt/turn
- 70% Claude, 30% GPT-4

**Current Costs**:
- Total input tokens/month: 10K × 10 × 8K = 800M tokens
- Claude: 560M × $3/1M = $1,680/month
- GPT-4: 240M × $10/1M = $2,400/month
- **Total**: $4,080/month = **$48,960/year**

**After Optimization**:
- Claude (90% cached): 560M × 10% × $3/1M = $168/month
- GPT-4 (no caching): $2,400/month
- **Total**: $2,568/month = **$30,816/year**
- **Savings**: $18,144/year (37% reduction)

### **Performance Improvements**

- **Latency**: 20-40% reduction (cached prompts process faster)
- **Database Load**: 50% reduction (fewer prompt queries)
- **API Throughput**: 30% increase (faster responses)

---

## 🧪 **Testing Strategy**

### **1. Unit Tests**
- Cache key generation
- Cache hit/miss logic
- TTL expiration
- Invalidation triggers

### **2. Integration Tests**
- Full conversation with caching
- Verify cache control metadata
- Test provider fallback (if caching unavailable)

### **3. Performance Tests**
- Benchmark prompt assembly time
- Measure API latency with/without cache
- Load test with cache enabled

### **4. Cost Monitoring**
- Track actual cost savings
- Log cache effectiveness per provider
- Alert on cache misses

---

## 🚨 **Risks & Mitigations**

### **Risk 1: Stale Cached Prompts**
**Impact**: Agent uses outdated system/ecosystem prompt
**Mitigation**:
- Invalidate cache on settings change
- Add TTL (1 hour for static portions)
- Log cache invalidation events

### **Risk 2: Cache Key Collisions**
**Impact**: Wrong prompt served to agent
**Mitigation**:
- Include all relevant IDs in cache key
- Hash toolset to detect changes
- Validate cached content before use

### **Risk 3: Provider API Changes**
**Impact**: Cache control format breaks
**Mitigation**:
- Graceful degradation (disable caching if format invalid)
- Version detection for provider APIs
- Monitor provider changelog

### **Risk 4: Memory Pressure**
**Impact**: In-memory cache grows too large
**Mitigation**:
- LRU eviction (already implemented)
- Monitor cache size metrics
- Tune max_size based on memory

---

## 📋 **Implementation Checklist**

### **Phase 1: Claude Prompt Caching**
- [ ] Update Anthropic provider with `cache_control`
- [ ] Update LiteLLM provider for Anthropic caching
- [ ] Add caching configuration to ecosystem settings
- [ ] Implement cache hit/miss logging
- [ ] Add cost tracking metrics
- [ ] Test with real conversations
- [ ] Monitor savings for 1 week
- [ ] Document usage in API docs

### **Phase 2: Layered In-Memory Caching**
- [ ] Refactor PromptCache for static/dynamic split
- [ ] Update graph factory to use layered caching
- [ ] Add cache invalidation on settings change
- [ ] Implement cache metrics
- [ ] Performance benchmark before/after
- [ ] Load test with cache enabled

### **Phase 3: LiteLLM Redis Caching**
- [ ] Configure LiteLLM with Redis
- [ ] Set cache TTL policies
- [ ] Test cache behavior across requests
- [ ] Monitor Redis memory usage
- [ ] Add cache analytics

### **Phase 4: Message History Optimization**
- [ ] Audit checkpointer history storage
- [ ] Reduce history in state
- [ ] Test multi-turn context continuity
- [ ] Benchmark token reduction

---

## 🔗 **Related Files**

### **Primary Files to Modify**:
1. `modules/conversations/graph_factory.py` - Prompt assembly
2. `modules/conversations/prompt_cache.py` - Cache implementation
3. `modules/providers/anthropic.py` - Claude caching
4. `modules/providers/litellm_unified.py` - LiteLLM caching
5. `modules/conversations/graph_executor.py` - History optimization

### **Configuration Files**:
1. `imports/ecosystems/admin/ecosystem.yaml` - Caching settings
2. `docker-compose.dev.yml` - Redis configuration

### **Documentation Files**:
1. `docs/architecture/modules/conversations/prompt_caching.md` - Technical docs
2. `docs/features/COST_OPTIMIZATION.md` - Cost analysis
3. `docs/development/PERFORMANCE_TUNING.md` - Performance guide

---

## 🎯 **Success Criteria**

### **Phase 1 (Claude Caching)**:
- ✅ 80%+ cache hit rate for Claude conversations
- ✅ 70%+ cost reduction for Claude API calls
- ✅ < 100ms overhead for cache control formatting
- ✅ Zero conversation quality regressions

### **Phase 2 (Layered Cache)**:
- ✅ 60%+ cache hit rate for static portions
- ✅ 30%+ reduction in prompt assembly time
- ✅ 50%+ reduction in database queries

### **Phase 3 (Redis Cache)**:
- ✅ 5%+ cost reduction from repeated queries
- ✅ < 10ms cache lookup latency

### **Phase 4 (History Optimization)**:
- ✅ 50%+ reduction in history tokens
- ✅ No loss of conversation context
- ✅ Faster API response times

---

## 📅 **Timeline**

**Total Estimated Time**: 6-9 days

- **Week 1**: Phase 1 (Claude caching) - 3 days
- **Week 2**: Phase 2 (Layered cache) - 2 days
- **Week 3**: Phase 3 (Redis cache) - 1 day
- **Week 4**: Phase 4 (History optimization) - 3 days
- **Week 5**: Testing, monitoring, documentation - 2 days

**Target Completion**: 3-4 weeks from start

---

## 🎉 **Conclusion**

This optimization plan will significantly reduce costs and improve performance while maintaining conversation quality. The layered approach allows incremental improvements with each phase delivering measurable value.

**Highest Priority**: Phase 1 (Claude caching) - 90% cost reduction for largest expense.

**Next Steps**: 
1. Review and approve plan
2. Prioritize phases based on current provider usage
3. Begin Phase 1 implementation
4. Monitor and iterate

