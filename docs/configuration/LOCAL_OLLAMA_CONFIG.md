# Local Ollama Configuration Guide

This guide explains how to configure LaborForge for optimal performance when running with local Ollama instead of cloud LLM providers.

## Quick Start

1. **Enable Local Mode**: Add to your `docker/.env` file:
   ```env
   LOCAL_OLLAMA_MODE=true
   LOCAL_CONCURRENCY_PROFILE=conservative
   ```

2. **Configure Host Ollama**: On your host machine (not Docker):
   ```bash
   export OLLAMA_NUM_PARALLEL=1
   export OLLAMA_MAX_LOADED_MODELS=2
   export OLLAMA_MAX_QUEUE=32
   export OLLAMA_KEEP_ALIVE=10m
   ollama serve
   ```

3. **Restart the stack**:
   ```bash
   docker compose -f docker/docker-compose.dev.yml down
   docker compose -f docker/docker-compose.dev.yml up -d
   ```

## Concurrency Profiles

Choose a profile based on your hardware and model sizes:

| Profile | LLM Sem | LangGraph | Conversations | Embeddings | Scheduler | Best For |
|---------|---------|-----------|---------------|------------|-----------|----------|
| **conservative** | 1 | 2 | 2 | 1 | 4 | 32B+ models, 8GB VRAM (RTX 4070) |
| **balanced** | 2 | 4 | 3 | 1 | 8 | 13-30B models, 24GB VRAM |
| **aggressive** | 4 | 8 | 4 | 2 | 16 | 7-8B models, abundant VRAM |
| **cloud** | 10 | 10 | 5 | 4 | 40 | Cloud providers (default) |

### Conservative Profile (Recommended for RTX 4070)

For laptops with 8GB VRAM running large models (32B+):

```env
LOCAL_OLLAMA_MODE=true
LOCAL_CONCURRENCY_PROFILE=conservative
```

This ensures:
- Only 1 LLM call at a time (prevents VRAM thrashing)
- Only 2 parallel LangGraph nodes (prevents context explosion)
- Only 2 simultaneous conversations
- Sequential embedding generation (BGE-M3 is memory-heavy)
- Only 4 background scheduler jobs

### Individual Overrides

Override specific settings while keeping the profile baseline:

```env
LOCAL_OLLAMA_MODE=true
LOCAL_CONCURRENCY_PROFILE=conservative

# Override just the LLM semaphore
LLM_SEMAPHORE_LIMIT=2

# Override just the scheduler
SCHEDULER_MAX_CONCURRENT_JOBS=8
```

## Environment Variables Reference

### Docker Container Settings (docker/.env)

| Variable | Default | Description |
|----------|---------|-------------|
| `LOCAL_OLLAMA_MODE` | `false` | Enable local Ollama optimizations |
| `LOCAL_CONCURRENCY_PROFILE` | `conservative` | Profile to use (when local mode is true) |
| `LLM_SEMAPHORE_LIMIT` | (from profile) | Max concurrent LLM API calls |
| `LANGGRAPH_MAX_CONCURRENCY` | (from profile) | Max parallel LangGraph nodes |
| `CONVERSATION_MAX_CONCURRENT` | (from profile) | Max simultaneous conversations |
| `EMBEDDING_MAX_CONCURRENT` | (from profile) | Max concurrent embeddings |
| `SCHEDULER_MAX_CONCURRENT_JOBS` | (from profile) | Max background jobs |

### Host Ollama Settings

These environment variables control the Ollama server running on your host:

| Variable | Recommended | Description |
|----------|-------------|-------------|
| `OLLAMA_NUM_PARALLEL` | `1` (conservative) | Max parallel requests per model |
| `OLLAMA_MAX_LOADED_MODELS` | `2` | Max models in memory simultaneously |
| `OLLAMA_MAX_QUEUE` | `32` | Max queued requests before rejection |
| `OLLAMA_KEEP_ALIVE` | `10m` | How long to keep models loaded |
| `OLLAMA_MAX_VRAM` | `8GB` | VRAM limit (optional, for sharing with other apps) |

## Hardware-Specific Recommendations

### NVIDIA RTX 4070 Laptop (8GB VRAM, 60GB RAM)

```env
# Docker settings
LOCAL_OLLAMA_MODE=true
LOCAL_CONCURRENCY_PROFILE=conservative
SCHEDULER_MAX_CONCURRENT_JOBS=4
```

```bash
# Host Ollama settings
export OLLAMA_NUM_PARALLEL=1
export OLLAMA_MAX_LOADED_MODELS=2  # chat model (GPU) + embedder (CPU) — see below
export OLLAMA_KEEP_ALIVE=10m
```

**Notes:**
- 32B models will spill to RAM (expect ~30GB RAM usage)
- `OLLAMA_MAX_LOADED_MODELS=2` is correct even on 8 GB: the embedder
  (BGE-M3) is pinned to **CPU** automatically (see [Embedding model
  co-residency](#embedding-model-co-residency-required-on-a-single-gpu)), so
  only the chat model occupies VRAM. Setting it to `1` is the classic
  mistake — it makes the chat model and embedder evict each other and stalls
  all embeddings.
- Consider using `qwen3-8b` for faster interactive chat

### NVIDIA RTX 4090 (24GB VRAM)

```env
LOCAL_OLLAMA_MODE=true
LOCAL_CONCURRENCY_PROFILE=balanced
```

```bash
export OLLAMA_NUM_PARALLEL=2
export OLLAMA_MAX_LOADED_MODELS=2
```

### Multiple Small Models (7B-8B)

```env
LOCAL_OLLAMA_MODE=true
LOCAL_CONCURRENCY_PROFILE=aggressive
```

```bash
export OLLAMA_NUM_PARALLEL=4
export OLLAMA_MAX_LOADED_MODELS=4
```

## Embedding model co-residency (required on a single GPU)

Local mode runs **two** models concurrently: an interactive **chat** model and
a background **embedding** model (BGE-M3, feeding agent memory + RAG). On a
single consumer GPU they cannot both live in VRAM, and they have opposite
performance profiles:

| Model | Latency profile | Where it should run |
|-------|-----------------|---------------------|
| Chat (qwen3:8b, …) | Interactive — every token is user-visible | **GPU** |
| Embedding (bge-m3) | Background — feeds memory/RAG, latency-tolerant | **CPU** |

So the gold-standard layout is: **chat owns the GPU; embeddings run on CPU.**
LaborForge wires this automatically — the local-models overlay pins every
Ollama embedding call to CPU and keeps it warm:

- `num_gpu=0` → the embedder loads with `size_vram=0` (zero GPU layers), so it
  never evicts the chat model. (`apply_to_ollama_embedding_params` in
  `modules/local_models_overlay.py`.)
- `keep_alive=30m` → the embedder stays warm between calls (measured: cold load
  ~3.8 s vs warm ~0.2 s on an RTX 4070 Laptop).

**The daemon half you must set yourself:** pinning to CPU is necessary but not
sufficient. Ollama keeps only **one** model resident by default under VRAM
pressure (it computes `OLLAMA_MAX_LOADED_MODELS=1` on ~8 GB), so loading the
CPU embedder *still* evicts the GPU chat model — the single model slot is the
real limit, not VRAM. Set:

```bash
export OLLAMA_MAX_LOADED_MODELS=2   # hold chat (GPU) + embedder (CPU) together
export OLLAMA_NUM_PARALLEL=1
# then restart Ollama
```

Verified on an RTX 4070 Laptop (8 GB): with both in place, `ollama ps` shows
the chat model on GPU **and** bge-m3 on CPU (`size_vram=0`) simultaneously, and
embeddings complete in ~0.2 s warm while chat keeps running. Without
`MAX_LOADED_MODELS=2`, embedding calls hang and memory/RAG silently degrade to
"memory hit rate 0%". The `lf reset` / `lf launch` pre-flight emits a warning
when the setting is missing.

### Tuning the embedder placement

| Variable | Default | Description |
|----------|---------|-------------|
| `LF_LOCAL_MODELS_EMBED_NUM_GPU` | `0` | GPU layers for the embedder. `0` = CPU-only (recommended on a shared GPU). On a large-VRAM box that genuinely wants GPU embeddings, set a high layer count. |
| `LF_LOCAL_MODELS_EMBED_KEEP_ALIVE` | `30m` | How long to keep the embedder warm. `-1` pins it resident forever. |

## Monitoring Performance

### Check LLM Concurrency Metrics

```python
from modules.providers.llm_concurrency import get_llm_concurrency_metrics
print(get_llm_concurrency_metrics())
```

Output:
```json
{
  "max_concurrent": 1,
  "total_calls": 42,
  "active_calls": 1,
  "queued_calls": 2,
  "avg_wait_time_ms": 150.5,
  "max_wait_time_ms": 2500.0
}
```

### Check Concurrency Config

```python
from modules.concurrency_config import get_concurrency_config
config = get_concurrency_config()
print(config)
```

## Troubleshooting

### High Latency / Timeouts

**Symptoms:** Requests timing out, very slow responses

**Causes:**
- VRAM thrashing (model doesn't fit)
- Too many concurrent requests

**Solutions:**
1. Lower `LLM_SEMAPHORE_LIMIT` to 1
2. Lower `OLLAMA_NUM_PARALLEL` to 1
3. Use smaller models for interactive chat
4. Increase timeouts if swap usage is expected

### Out of Memory (OOM)

**Symptoms:** Ollama crashes, Docker containers killed

**Solutions:**
1. Use a smaller chat model (the chat model is what occupies VRAM; the
   embedder is CPU-pinned and doesn't). Do **not** drop
   `OLLAMA_MAX_LOADED_MODELS` to `1` to save VRAM — it doesn't (the second
   slot is a CPU model) and it breaks embeddings.
2. Use `OLLAMA_KEEP_ALIVE=5m` to unload models faster
3. Reduce Docker container `mem_limit` values
4. Lower the concurrency profile (`conservative`)

### Embeddings hang / "memory hit rate 0%" degradation

**Symptoms:** A platform degradation reads *"memory hit rate critically low:
0.00%"*; agent memories have `with_embedding=0`; `/api/embeddings` calls hang
for 90-120 s while chat is active.

**Cause:** `OLLAMA_MAX_LOADED_MODELS` is unset or `1`, so the daemon keeps only
one model resident. The chat model and the embedder evict each other on every
call, and the embedding request stalls behind the reload war.

**Solution:** Set `OLLAMA_MAX_LOADED_MODELS=2` (`setx OLLAMA_MAX_LOADED_MODELS 2`
on Windows) and **restart Ollama**. See [Embedding model
co-residency](#embedding-model-co-residency-required-on-a-single-gpu). The
`lf reset` / `lf launch` pre-flight warns when this isn't set.

### Queue Building Up

**Symptoms:** Requests queued, increasing latency over time

**Solutions:**
1. Ensure `LLM_SEMAPHORE_LIMIT` matches `OLLAMA_NUM_PARALLEL`
2. Increase `OLLAMA_MAX_QUEUE` for bursty workloads
3. Consider the `balanced` or `aggressive` profile

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                    LaborForge Docker Stack                       │
├─────────────────────────────────────────────────────────────────┤
│  ┌─────────────┐   ┌──────────────┐   ┌─────────────────────┐  │
│  │    API      │   │   Workers    │   │   MCP Servers       │  │
│  │ (FastAPI)   │   │   (Celery)   │   │ (LLM-calling)       │  │
│  └──────┬──────┘   └──────┬───────┘   └──────────┬──────────┘  │
│         │                 │                      │              │
│         └─────────────────┼──────────────────────┘              │
│                           │                                      │
│                    ┌──────▼──────┐                              │
│                    │ LLM Semaphore│ ◄── LLM_SEMAPHORE_LIMIT    │
│                    │  (Python)    │                             │
│                    └──────┬──────┘                              │
├───────────────────────────┼─────────────────────────────────────┤
│                           │ HTTP (host.docker.internal:11434)   │
└───────────────────────────┼─────────────────────────────────────┘
                            │
┌───────────────────────────▼─────────────────────────────────────┐
│                      Host Ollama Server                          │
│                                                                  │
│  OLLAMA_NUM_PARALLEL=1    OLLAMA_MAX_LOADED_MODELS=2            │
│  OLLAMA_MAX_QUEUE=32      OLLAMA_KEEP_ALIVE=10m                 │
│                                                                  │
│  ┌─────────────┐          ┌─────────────┐                       │
│  │ qwen3:8b    │ ◄─ GPU   │  bge-m3     │ ◄─ CPU (num_gpu=0)    │
│  │  (chat)     │   VRAM   │ (embedding) │    system RAM         │
│  └─────────────┘          └─────────────┘                       │
│   two loaded models (MAX_LOADED_MODELS=2): chat on GPU,         │
│   embedder on CPU — they coexist, never evict each other.       │
└─────────────────────────────────────────────────────────────────┘
```

## Related Documentation

- [LangGraph Concurrency](https://langchain-ai.github.io/langgraph/concepts/)
- [Ollama Documentation](https://github.com/ollama/ollama/blob/main/docs/faq.md)
- [LiteLLM Concurrency](https://docs.litellm.ai/docs/routing)


