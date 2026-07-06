# Prompt Caching Architecture

**Version**: 0.1.0 (Planned)
**Status**: Implementation Pending
**Related**: `docs/features/PROMPT_CACHING_OPTIMIZATION_PLAN.md`

---

## Overview

LaborForge's prompt caching system uses a multi-layered approach to reduce costs and improve performance:

1. **Provider-Native Caching** - Claude/Anthropic cache_control (90% cost reduction)
2. **Layered In-Memory Cache** - Redis/LRU for static prompt portions (30% latency reduction)
3. **LiteLLM Caching** - Cross-request deduplication (5-10% savings)
4. **History Optimization** - LangGraph checkpointing (50% token reduction)

---

## Architecture Diagram

```
┌─────────────────────────────────────────────────────────────┐
│                    User Message Arrives                      │
└──────────────────────┬──────────────────────────────────────┘
                       │
                       ▼
┌─────────────────────────────────────────────────────────────┐
│              Layered Prompt Assembly                         │
│  ┌────────────────────────────────────────────────────┐     │
│  │ Layer 1: Static Portions (In-Memory Cache)         │     │
│  │  - System Prompt (admin ecosystem)                 │     │
│  │  - Ecosystem Prompt                                │     │
│  │  - Agent Instructions                              │     │
│  │  - Tool Descriptions (if tools unchanged)          │     │
│  │  Cache Key: eco:{id}:agent:{id}:tools:{hash}      │     │
│  │  TTL: 1 hour, invalidate on settings change       │     │
│  └────────────────────────────────────────────────────┘     │
│  ┌────────────────────────────────────────────────────┐     │
│  │ Layer 2: Dynamic Portions (Generated per turn)     │     │
│  │  - Memory Context (searched from user message)     │     │
│  │  - Structured Output Instructions (if enabled)     │     │
│  └────────────────────────────────────────────────────┘     │
└──────────────────────┬──────────────────────────────────────┘
                       │
                       ▼
┌─────────────────────────────────────────────────────────────┐
│         Format for Provider-Native Caching                   │
│  ┌────────────────────────────────────────────────────┐     │
│  │ Anthropic/Claude: Add cache_control metadata       │     │
│  │ {                                                   │     │
│  │   "role": "system",                                │     │
│  │   "content": [                                     │     │
│  │     {                                              │     │
│  │       "type": "text",                             │     │
│  │       "text": "<full_prompt>",                    │     │
│  │       "cache_control": {"type": "ephemeral"}      │     │
│  │     }                                              │     │
│  │   ]                                                │     │
│  │ }                                                   │     │
│  └────────────────────────────────────────────────────┘     │
└──────────────────────┬──────────────────────────────────────┘
                       │
                       ▼
┌─────────────────────────────────────────────────────────────┐
│              LiteLLM Request Caching                         │
│  Check Redis: hash(model, messages, params)                 │
│  If cached (rare): Return without API call                  │
│  Else: Forward to provider                                  │
└──────────────────────┬──────────────────────────────────────┘
                       │
                       ▼
┌─────────────────────────────────────────────────────────────┐
│                   Provider API Call                          │
│  - Claude: Processes with cache (5 min TTL)                 │
│  - OpenAI: Full processing (no caching yet)                 │
│  - Other: Full processing                                   │
└─────────────────────────────────────────────────────────────┘
```

---

## Layer 1: Provider-Native Caching (Claude)

### How Claude Prompt Caching Works

Claude caches specific portions of the prompt marked with `cache_control` metadata. Cached content is reused for ~5 minutes, saving 90% of processing costs.

**Requirements**:
- Minimum 1024 tokens (we exceed this)
- Use `cache_control: {"type": "ephemeral"}` metadata
- Works with Claude 3.5 Sonnet and later

### Implementation

**File**: `modules/providers/anthropic.py`

```python
from anthropic import Anthropic
import logging

logger = logging.getLogger(__name__)

class Client:
    def __init__(self, api_key: str, model: str = "claude-3-5-sonnet-20241022", **kwargs):
        self.client = Anthropic(api_key=api_key)
        self.model = model
        self.enable_caching = kwargs.get("enable_prompt_caching", True)
    
    def chat(self, messages: List[Dict[str, str]], **kwargs) -> str:
        """
        Chat with Claude, using prompt caching for system messages.
        """
        # Convert to Anthropic format with prompt caching
        formatted_messages = self._format_messages_with_caching(messages)
        
        response = self.client.messages.create(
            model=self.model,
            messages=formatted_messages,
            max_tokens=kwargs.get("max_tokens", 4096),
            temperature=kwargs.get("temperature", 0.7)
        )
        
        # Log cache usage
        usage = response.usage
        if hasattr(usage, 'cache_read_input_tokens'):
            cache_hit_tokens = usage.cache_read_input_tokens
            cache_miss_tokens = usage.cache_creation_input_tokens
            logger.info(
                f"Claude cache: {cache_hit_tokens} hit, "
                f"{cache_miss_tokens} miss "
                f"({cache_hit_tokens/(cache_hit_tokens+cache_miss_tokens)*100:.1f}% hit rate)"
            )
        
        return response.content[0].text
    
    def _format_messages_with_caching(
        self, 
        messages: List[Dict[str, str]]
    ) -> List[Dict[str, Any]]:
        """
        Convert standard messages to Anthropic format with cache_control.
        
        Only the system message is cached, as it's static across turns.
        """
        formatted = []
        
        for i, msg in enumerate(messages):
            if msg["role"] == "system" and self.enable_caching and i == 0:
                # First system message - enable caching
                # Only cache if > 1024 tokens (Claude requirement)
                token_count = len(msg["content"]) // 4  # Rough estimate
                
                if token_count >= 1024:
                    formatted.append({
                        "role": "system",
                        "content": [
                            {
                                "type": "text",
                                "text": msg["content"],
                                "cache_control": {"type": "ephemeral"}
                            }
                        ]
                    })
                    logger.debug(f"Enabled prompt caching for system message ({token_count} est. tokens)")
                else:
                    # Too short to cache
                    formatted.append({
                        "role": "system",
                        "content": msg["content"]
                    })
            else:
                # User/assistant messages - standard format
                formatted.append({
                    "role": msg["role"],
                    "content": msg["content"]
                })
        
        return formatted
```

### LiteLLM Integration

**File**: `modules/providers/litellm_unified.py`

```python
def chat(self, messages: List[Dict[str, str]], **kwargs) -> str:
    """
    Chat completion with provider-native caching support.
    """
    from litellm import completion
    
    # Check if provider supports prompt caching
    enable_caching = self._should_enable_prompt_caching()
    
    if enable_caching and self.provider == "anthropic":
        # Format messages for Claude prompt caching
        messages = self._format_for_anthropic_caching(messages)
        logger.info("Enabled Claude prompt caching")
    
    # Standard LiteLLM call
    litellm_params = {
        "model": self.model,
        "messages": messages,
        "temperature": kwargs.get("temperature", 0.7),
        "max_tokens": kwargs.get("max_tokens", 4096)
    }
    
    response = completion(**litellm_params)
    
    # Log cache usage if available
    if hasattr(response, 'usage'):
        self._log_cache_usage(response.usage)
    
    return response.choices[0].message.content

def _should_enable_prompt_caching(self) -> bool:
    """
    Check if provider supports and enables prompt caching.
    """
    # Check ecosystem settings
    from modules.cascading_config import CascadingConfigManager
    config_manager = CascadingConfigManager()
    
    caching_config = config_manager.get_config(
        self.ecosystem_id,
        "caching",
        default={"enabled": True}
    )
    
    if not caching_config.get("enabled"):
        return False
    
    # Check provider support
    provider_config = caching_config.get("providers", {}).get(self.provider, {})
    return provider_config.get("prompt_caching", False)

def _format_for_anthropic_caching(
    self, 
    messages: List[Dict[str, str]]
) -> List[Dict[str, Any]]:
    """
    Format messages for Anthropic/Claude prompt caching.
    """
    formatted = []
    
    for i, msg in enumerate(messages):
        if msg["role"] == "system" and i == 0:
            # First system message - add cache_control
            formatted.append({
                "role": "system",
                "content": [
                    {
                        "type": "text",
                        "text": msg["content"],
                        "cache_control": {"type": "ephemeral"}
                    }
                ]
            })
        else:
            formatted.append(msg)
    
    return formatted

def _log_cache_usage(self, usage):
    """Log cache hit/miss statistics."""
    if not hasattr(usage, 'cache_read_input_tokens'):
        return
    
    cache_hit = getattr(usage, 'cache_read_input_tokens', 0)
    cache_miss = getattr(usage, 'cache_creation_input_tokens', 0)
    total = cache_hit + cache_miss
    
    if total > 0:
        hit_rate = (cache_hit / total) * 100
        logger.info(
            f"Prompt cache: {cache_hit}/{total} tokens ({hit_rate:.1f}% hit rate)"
        )
```

---

## Layer 2: Layered In-Memory Cache

### Architecture

Separates **static** (rarely changes) from **dynamic** (changes per message) prompt portions.

**Static Portions** (cached for 1 hour):
- System prompt (from admin ecosystem)
- Ecosystem prompt
- Agent instructions
- Tool descriptions (if toolset unchanged)

**Dynamic Portions** (generated per turn):
- Memory context (searched based on user message)
- Structured output instructions (if enabled)

### Implementation

**File**: `modules/conversations/prompt_cache.py`

```python
class LayeredPromptCache:
    """
    Layered cache for prompt sections.
    
    Separates static (system/ecosystem/agent) from dynamic (memories)
    to maximize cache hit rate.
    """
    
    def __init__(self, max_size: int = 1000, ttl_seconds: int = 3600):
        self.static_cache: OrderedDict[str, CachedStaticPrompt] = OrderedDict()
        self.max_size = max_size
        self.ttl_seconds = ttl_seconds
        
        # Statistics
        self.static_hits = 0
        self.static_misses = 0
    
    def get_static_portions(
        self,
        ecosystem_id: int,
        agent_id: int,
        toolset_hash: str
    ) -> Optional[Dict[str, str]]:
        """
        Get cached static prompt portions.
        
        Returns:
            Dict with keys: system_prompt, ecosystem_prompt, 
                           agent_instructions, tool_descriptions
        """
        cache_key = self._make_static_key(ecosystem_id, agent_id, toolset_hash)
        
        if cache_key not in self.static_cache:
            self.static_misses += 1
            logger.debug(f"Static cache MISS: {cache_key}")
            return None
        
        entry = self.static_cache[cache_key]
        
        # Check TTL
        if time.time() - entry.created_at > self.ttl_seconds:
            logger.debug(f"Static cache expired: {cache_key}")
            del self.static_cache[cache_key]
            self.static_misses += 1
            return None
        
        # Cache hit
        self.static_cache.move_to_end(cache_key)
        entry.hit_count += 1
        self.static_hits += 1
        
        logger.debug(
            f"Static cache HIT: {cache_key} "
            f"(hits: {entry.hit_count}, "
            f"age: {time.time() - entry.created_at:.1f}s)"
        )
        
        return {
            "system_prompt": entry.system_prompt,
            "ecosystem_prompt": entry.ecosystem_prompt,
            "agent_instructions": entry.agent_instructions,
            "tool_descriptions": entry.tool_descriptions
        }
    
    def set_static_portions(
        self,
        ecosystem_id: int,
        agent_id: int,
        toolset_hash: str,
        system_prompt: str,
        ecosystem_prompt: str,
        agent_instructions: str,
        tool_descriptions: str
    ) -> None:
        """Cache static prompt portions."""
        cache_key = self._make_static_key(ecosystem_id, agent_id, toolset_hash)
        
        # LRU eviction
        if len(self.static_cache) >= self.max_size:
            evicted_key, _ = self.static_cache.popitem(last=False)
            logger.debug(f"Evicted static cache: {evicted_key}")
        
        entry = CachedStaticPrompt(
            system_prompt=system_prompt,
            ecosystem_prompt=ecosystem_prompt,
            agent_instructions=agent_instructions,
            tool_descriptions=tool_descriptions,
            created_at=time.time()
        )
        
        self.static_cache[cache_key] = entry
        self.static_cache.move_to_end(cache_key)
        
        logger.debug(f"Static cache SET: {cache_key}")
    
    def invalidate_agent(self, agent_id: int) -> int:
        """Invalidate all cache entries for an agent."""
        keys_to_remove = [
            key for key, entry in self.static_cache.items()
            if entry.agent_id == agent_id
        ]
        
        for key in keys_to_remove:
            del self.static_cache[key]
        
        logger.info(f"Invalidated {len(keys_to_remove)} static cache entries for agent {agent_id}")
        return len(keys_to_remove)
    
    def get_stats(self) -> Dict[str, Any]:
        """Get cache statistics."""
        total = self.static_hits + self.static_misses
        hit_rate = (self.static_hits / total * 100) if total > 0 else 0.0
        
        return {
            "static_size": len(self.static_cache),
            "static_hits": self.static_hits,
            "static_misses": self.static_misses,
            "static_hit_rate": hit_rate
        }

@dataclass
class CachedStaticPrompt:
    """Cached static prompt sections."""
    system_prompt: str
    ecosystem_prompt: str
    agent_instructions: str
    tool_descriptions: str
    agent_id: int
    created_at: float
    hit_count: int = 0
```

### Graph Factory Integration

**File**: `modules/conversations/graph_factory.py`

```python
def prepare_prompt_with_memory(state, *, store: BaseStore):
    """
    Prepare prompt with layered caching.
    
    Static portions (system, ecosystem, agent, tools) are cached.
    Dynamic portions (memories) are generated per turn.
    """
    user_message = state["messages"][-1].content if state["messages"] else ""
    
    # Try cache for static portions
    toolset_hash = prompt_cache.compute_toolset_hash(all_tools)
    
    static_portions = prompt_cache.get_static_portions(
        ecosystem_id=agent.ecosystem_id,
        agent_id=agent.id,
        toolset_hash=toolset_hash
    )
    
    if not static_portions:
        # Cache miss - load from database
        logger.debug("Static cache miss - loading from database")
        
        # Load system and ecosystem prompts
        system_prompt = ""
        ecosystem_prompt = ""
        try:
            from modules.models import Ecosystem
            ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.id == agent.ecosystem_id
            ).first()
            if ecosystem:
                system_prompt = ecosystem.system_prompt or ""
                ecosystem_prompt = ecosystem.ecosystem_prompt or ""
        except Exception as e:
            logger.warning(f"Error loading ecosystem prompts: {e}")
        
        # Load agent instructions
        base_prompt = agent.instructions or agent.persona or ""
        
        # Generate tool descriptions
        tool_descriptions = budget_manager.summarize_tools(
            all_tools,
            max_tokens=budget_manager.config.tool_descriptions,
            conversation_context=user_message
        )
        
        # Cache static portions
        prompt_cache.set_static_portions(
            ecosystem_id=agent.ecosystem_id,
            agent_id=agent.id,
            toolset_hash=toolset_hash,
            system_prompt=system_prompt,
            ecosystem_prompt=ecosystem_prompt,
            agent_instructions=base_prompt,
            tool_descriptions=tool_descriptions
        )
        
        static_portions = {
            "system_prompt": system_prompt,
            "ecosystem_prompt": ecosystem_prompt,
            "agent_instructions": base_prompt,
            "tool_descriptions": tool_descriptions
        }
    
    # Always generate dynamic portions (memories change per message)
    memory_context = ""
    if hasattr(state, 'get'):
        ecosystem_id = state.get("ecosystem_id")
        user_id = state.get("user_id")
        
        if ecosystem_id and user_id:
            try:
                namespace = (ecosystem_id, "user", user_id, "general")
                memories = store.search(namespace, query=user_message, limit=3)
                
                if memories:
                    memory_context = "\n\n## What I Remember About You\n"
                    for mem in memories:
                        memory_context += f"- {mem['text']}\n"
                    
                    memory_context += get_memory_aware_prompt_instructions(
                        agent.name, concise=True
                    )
            except Exception as e:
                logger.warning(f"Error searching memories: {e}")
    
    # Structured output instructions (usually static, but can change)
    structured_output_instructions = ""
    if use_structured_output:
        from modules.conversations.prompt_templates import CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS
        structured_output_instructions = CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS
    
    # Combine cached static + generated dynamic
    budgeted = budget_manager.enforce_budget(
        system_prompt=static_portions["system_prompt"],
        ecosystem_prompt=static_portions["ecosystem_prompt"],
        agent_instructions=static_portions["agent_instructions"],
        memory_context=memory_context,
        tool_descriptions=static_portions["tool_descriptions"],
        structured_output_instructions=structured_output_instructions
    )
    
    # Assemble final prompt
    full_prompt_parts = []
    for section in ["system_prompt", "ecosystem_prompt", "agent_instructions",
                     "memory_context", "tool_descriptions", "structured_output_instructions"]:
        if budgeted.get(section):
            full_prompt_parts.append(budgeted[section])
    
    full_prompt = "\n\n".join(full_prompt_parts)
    
    logger.info(
        f"Prompt assembled: {budgeted['total_tokens']} tokens "
        f"({budgeted['budget_used_pct']:.1f}% of budget) "
        f"[static cached: {static_portions is not None}]"
    )
    
    return [{"role": "system", "content": full_prompt}] + state["messages"]
```

---

## Layer 3: LiteLLM Redis Caching

### Configuration

**File**: `runtime/api.py` (startup)

```python
import os
import litellm
from modules.providers.redis_cache_manager import setup_litellm_cache

@app.on_event("startup")
async def configure_litellm_cache():
    """Configure LiteLLM to use Redis for caching."""
    if os.getenv("ENABLE_LITELLM_CACHE", "true").lower() == "true":
        redis_host = os.getenv("REDIS_HOST", "redis")
        redis_port = int(os.getenv("REDIS_PORT", 6379))
        
        litellm.cache = litellm.Cache(
            type="redis",
            host=redis_host,
            port=redis_port,
            ttl=3600  # 1 hour cache
        )
        
        logger.info(f"LiteLLM Redis cache enabled: {redis_host}:{redis_port}")
```

### Usage

LiteLLM automatically caches identical requests. No code changes needed in providers - it's transparent.

**Cache Key**: `hash(model, messages, temperature, max_tokens, ...)`

**When it helps**:
- Repeated identical queries (rare in conversations)
- System agents with same prompt across conversations
- Batch processing with duplicate requests

---

## Layer 4: Message History Optimization

### Current State

**File**: `modules/conversations/graph_executor.py` lines 127-178

```python
# Get conversation history for context
history_messages = db.query(Message).filter(
    Message.conversation_id == conversation.id
).order_by(Message.created_at.asc()).all()

# Convert to dict format for LangGraph
history = [
    {
        "role": msg.role,
        "content": msg.content
    }
    for msg in history_messages
]

# Apply memory scope filtering
from modules.conversations.memory_scope import filter_messages_by_scope
filtered_history = filter_messages_by_scope(
    history, 
    agent.memory_scope, 
    user_id=user.id if user else -1,
    agent_id=conversation.agent_id
)

# Trim history to token budget
trimmed_history = budget_manager.trim_history(
    filtered_history,
    max_tokens=budget_manager.config.history_tokens
)
```

### Problem

Even with trimming, we're sending the full history with every message. LangGraph's checkpointer already stores this!

### Optimization

**File**: `modules/conversations/graph_executor.py`

```python
# Use LangGraph's checkpoint - don't resend full history
# Only send new message + thread_id

input_state = {
    "messages": [
        {"role": "user", "content": user_message}
    ],
    # Don't send full history - LangGraph loads from checkpoint
    # "history": trimmed_history,  # ← REMOVE THIS
    
    "ecosystem_id": conversation.ecosystem_id,
    "user_id": user.id if user else -1,
    "agent_id": conversation.agent_id,
    "conversation_id": conversation.id
}

# LangGraph automatically loads history from checkpoint
config = {
    "configurable": {
        "thread_id": conversation.langgraph_thread_id,
        # Checkpoint includes full conversation state
    }
}

# Execute with checkpoint (includes history)
async for event in graph.astream(input_state, config=config, stream_mode="values"):
    yield event
```

**Benefits**:
- Reduces input by 50-80% (no duplicate history)
- Faster API calls (less data to send)
- Lower costs (fewer tokens)

---

## Configuration

### Ecosystem Settings

**File**: `imports/ecosystems/admin/ecosystem.yaml`

```yaml
# Prompt caching configuration
caching:
  enabled: true
  
  # Provider-specific settings
  providers:
    anthropic:
      prompt_caching: true  # Claude native caching
      min_tokens: 1024      # Minimum for caching
      ttl_minutes: 5        # Claude cache TTL
    
    openai:
      prompt_caching: false  # Not yet supported
    
    gemini:
      prompt_caching: false  # Experimental
  
  # In-memory cache settings
  in_memory:
    enabled: true
    max_size: 1000          # Max cached prompts
    ttl_seconds: 3600       # 1 hour TTL
    
    # What to cache
    static_portions: true   # System/ecosystem/agent/tools
    dynamic_portions: false # Memories (changes too often)
  
  # LiteLLM Redis cache
  litellm_cache:
    enabled: true
    ttl_seconds: 3600       # 1 hour TTL
```

---

## Monitoring

### Metrics to Track

1. **Cache Hit Rates**
   - Static cache hit rate (target: 60%+)
   - Provider cache hit rate (target: 80%+ for Claude)
   - LiteLLM cache hit rate (target: 5-10%)

2. **Cost Savings**
   - Input tokens before/after caching
   - Actual cost reduction per provider
   - ROI calculation

3. **Performance**
   - Prompt assembly time (target: < 50ms)
   - API latency with/without cache
   - Database query reduction

### Logging

**File**: `modules/conversations/prompt_cache.py`

```python
# Log cache statistics every 100 requests
if self.static_hits + self.static_misses % 100 == 0:
    stats = self.get_stats()
    logger.info(
        f"Prompt cache stats: "
        f"hit_rate={stats['static_hit_rate']:.1f}% "
        f"size={stats['static_size']}/{self.max_size} "
        f"hits={stats['static_hits']} "
        f"misses={stats['static_misses']}"
    )
```

### API Endpoint

**File**: `modules/api/monitoring.py`

```python
@router.get("/cache/stats")
async def get_cache_stats(
    current_user: User = Depends(current_active_user)
):
    """Get prompt cache statistics."""
    from modules.conversations.prompt_cache import get_prompt_cache
    
    cache = get_prompt_cache()
    stats = cache.get_stats()
    
    return {
        "static_cache": stats,
        "timestamp": datetime.now().isoformat()
    }
```

---

## Testing

### Unit Tests

**File**: `tests/unit/test_prompt_caching.py`

```python
def test_static_cache_hit():
    """Test static cache returns cached content."""
    cache = LayeredPromptCache()
    
    # Cache static portions
    cache.set_static_portions(
        ecosystem_id=1,
        agent_id=5,
        toolset_hash="abc123",
        system_prompt="System...",
        ecosystem_prompt="Ecosystem...",
        agent_instructions="Instructions...",
        tool_descriptions="Tools..."
    )
    
    # Retrieve from cache
    cached = cache.get_static_portions(1, 5, "abc123")
    
    assert cached is not None
    assert cached["system_prompt"] == "System..."
    assert cache.static_hits == 1
    assert cache.static_misses == 0

def test_cache_invalidation_on_agent_update():
    """Test cache is invalidated when agent settings change."""
    cache = LayeredPromptCache()
    
    # Cache for agent 5
    cache.set_static_portions(1, 5, "abc123", "...", "...", "...", "...")
    
    # Update agent settings (simulate)
    cache.invalidate_agent(5)
    
    # Cache should miss
    cached = cache.get_static_portions(1, 5, "abc123")
    assert cached is None
    assert cache.static_misses == 1
```

### Integration Tests

**File**: `tests/integration/test_claude_caching.py`

```python
@pytest.mark.asyncio
async def test_claude_prompt_caching():
    """Test Claude native prompt caching works."""
    from modules.providers.anthropic import Client
    
    client = Client(
        api_key=os.getenv("ANTHROPIC_API_KEY"),
        enable_prompt_caching=True
    )
    
    messages = [
        {
            "role": "system",
            "content": "A" * 5000  # Large system prompt (> 1024 tokens)
        },
        {
            "role": "user",
            "content": "Hello!"
        }
    ]
    
    # First call - cache miss
    response1 = client.chat(messages)
    assert response1 is not None
    
    # Second call with same system prompt - cache hit
    messages[1]["content"] = "How are you?"
    response2 = client.chat(messages)
    assert response2 is not None
    
    # Check cache usage was logged
    # (would need to capture logs or check metrics)
```

---

## Migration Plan

### Phase 1: Enable Claude Caching
1. Update `modules/providers/anthropic.py`
2. Add `enable_prompt_caching` config to ecosystem
3. Test with admin ecosystem
4. Monitor for 1 week
5. Roll out to all ecosystems

### Phase 2: Enable Layered Cache
1. Deploy `LayeredPromptCache` class
2. Update `graph_factory.py` to use layered cache
3. Add cache invalidation on agent/ecosystem updates
4. Monitor hit rates and tune TTL

### Phase 3: Enable LiteLLM Cache
1. Configure Redis connection
2. Enable `litellm.cache` on startup
3. Monitor cache effectiveness

### Phase 4: Optimize History
1. Remove duplicate history from input state
2. Rely on LangGraph checkpointer
3. Test conversation continuity
4. Measure token reduction

---

## Troubleshooting

### Issue: Low Cache Hit Rate

**Symptoms**: Static cache hit rate < 40%

**Causes**:
- TTL too short
- Frequent agent/ecosystem updates
- Toolset changing often

**Solutions**:
- Increase TTL to 2 hours
- Reduce update frequency
- Review tool registration logic

### Issue: Stale Prompts

**Symptoms**: Agent uses outdated instructions

**Causes**:
- Cache not invalidated on update
- TTL too long

**Solutions**:
- Add cache invalidation to agent update API
- Reduce TTL to 30 minutes
- Add version tracking to cache keys

### Issue: Claude Cache Not Working

**Symptoms**: `cache_read_input_tokens` always 0

**Causes**:
- System prompt < 1024 tokens
- Wrong message format
- Caching disabled in config

**Solutions**:
- Check token count (must be ≥ 1024)
- Verify `cache_control` metadata format
- Enable in ecosystem config

---

## References

- [Claude Prompt Caching Docs](https://docs.anthropic.com/claude/docs/prompt-caching)
- [LiteLLM Caching Guide](https://docs.litellm.ai/docs/caching)
- [LangGraph Checkpointing](https://langchain-ai.github.io/langgraph/how-tos/persistence/)

---

## Changelog

- **2025-11-12**: Initial architecture document created
- **TBD**: Phase 1 implementation

