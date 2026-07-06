# Local Installation Guide

**Audience:** Operators + contributors  
**Status:** Shipped reference  
**Last Updated:** June 2026

This guide covers running LaborForge entirely on your local machine, including using Ollama for local LLM inference with zero cloud API costs.

## Prerequisites

### Required
- **Docker Desktop** (Windows/Mac) or Docker Engine (Linux)
- **4GB+ RAM** (8GB+ recommended)
- **10GB+ disk space** (for Docker images)

### Optional (for local LLM)
- **Ollama** - https://ollama.ai
- **16GB+ RAM** recommended for local models

## Quick Start

### Auto-Optimized Installation

```bash
./laborforge install --local
```

This command:
1. Detects your system hardware (RAM, CPU, disk)
2. Checks for Ollama and available models
3. Selects appropriate memory profile
4. Configures LLM provider automatically
5. Starts the platform with optimized settings

### Manual Detection First

```bash
# See what will be configured
./laborforge detect

# Review output, then install
./laborforge install --local
```

## Hardware Detection

The `detect` command analyzes:

```
┌─────────────────────────────────────────┐
│           SYSTEM DETECTION              │
├─────────────────────────────────────────┤
│  Hardware                               │
│  • Platform: windows/darwin/linux       │
│  • Architecture: amd64/arm64            │
│  • CPU Cores: X                         │
│  • Total RAM: X MB                      │
│  • Available RAM: X MB                  │
│  • Free Disk: X MB                      │
├─────────────────────────────────────────┤
│  Ollama                                 │
│  • Status: Available/Not detected       │
│  • Version: X.X.X                       │
│  • Models: X installed                  │
│  • Suggested: qwen3:8b                  │
├─────────────────────────────────────────┤
│  Recommended Profile                    │
│  • Profile: ultra-low/low/standard/full │
│  • Compose: dev.yml + overlay           │
│  • LLM: ollama/openrouter               │
└─────────────────────────────────────────┘
```

## Memory Profiles

Based on detected RAM, the installer selects:

| RAM | Profile | Compose Files | Services | MCP Servers |
|-----|---------|---------------|----------|-------------|
| < 3GB | ultra-low | `dev.yml + ultra-lowmem.yml` | API, postgres, redis | 0 (API only) |
| 3-6GB | low | `dev.yml + lowmem.yml` | Core + 1 worker | 14 core |
| 6-12GB | standard | `dev.yml` | Full stack | 31 selective |
| ≥12GB | full | `dev.yml` | Full stack | 37 all |

### Ultra-Low Memory Mode

For systems with < 3GB RAM:
- Single API process
- No MCP server containers (tools run in-process)
- Minimal worker concurrency
- ~512MB Docker footprint

### Low Memory Mode

For systems with 3-6GB RAM:
- Reduced container memory limits
- Single worker process
- Core MCP servers only
- ~2GB Docker footprint

## Ollama Setup

### Installation

**macOS/Linux:**
```bash
curl -fsSL https://ollama.ai/install.sh | sh
```

**Windows:**
Download from https://ollama.ai/download

### Pull the Required Models

The platform's local-models mode targets two models that fit an 8 GB
VRAM gaming laptop:

```bash
ollama pull qwen3:8b    # text generation (~5 GB) — fully VRAM-resident on 8 GB, fast, <think> forced off
ollama pull gemma3:4b   # vision analysis (~3.3 GB) — multimodal, 128K context
```

Embeddings are intentionally NOT swapped to a local model. The memory
column is hard-typed `vector(1536)` and no common Ollama embedding model
produces 1536 dims natively. Local-models mode drops the `embedding`
capability and sets `SKIP_RAG_TASKS=1` so workers don't churn on jobs
that can't succeed. Trade-off: in local mode RAG document search is
degraded and memory writes that need embeddings fail loudly.

If you have less or more VRAM, see the comments at the top of
`modules/local_models_overlay.py` for the rationale and edit the override map
to suit your hardware (e.g. `qwen3:14b` if you have ≥12 GB VRAM,
`qwen3:4b` if you have ≤6 GB).

### Verify Ollama

```bash
# Check Ollama is running
curl http://localhost:11434/api/version

# List available models
ollama list
```

### Toggle Local Models for a Reset

The fastest path to running the platform fully local:

```bash
./laborforge
# Select Reset (Dev) or Custom
# Toggle "Use Local Ollama Models" → ON
# Confirm
```

The CLI runs a pre-flight that fails fast if any of the three models
above are missing, with the exact `ollama pull` commands needed.

The next non-local reset reverts every agent back to its YAML-declared
cloud model — local-mode is a runtime overlay, not a YAML mutation.

### LaborForge Detection

When you run `./laborforge detect`, it checks:
1. Ollama API at `localhost:11434`
2. Lists available models
3. Reports back hardware + model availability
4. Auto-configures if installing with `--local`

## Configuration

### Automatic (Recommended)

The `--local` flag handles everything:
```bash
./laborforge install --local
```

### Manual Configuration

Set environment variables:
```bash
export LABORFORGE_LLM_PROVIDER=ollama
export LABORFORGE_LLM_MODEL=qwen3:8b
export LABORFORGE_LLM_BASE_URL=http://localhost:11434
```

Or create `~/.laborforge/laborforge.yaml`:
```yaml
llm:
  provider: ollama
  model: qwen3:8b
  base_url: http://localhost:11434
```

## Docker Compose Overlays

The local installer uses compose file overlays:

```bash
# Standard (auto-selected for 6-12GB)
docker compose -f docker/docker-compose.dev.yml up -d

# Low memory (auto-selected for 3-6GB)
docker compose -f docker/docker-compose.dev.yml \
               -f docker/docker-compose.lowmem.yml up -d

# Ultra-low memory (auto-selected for < 3GB)
docker compose -f docker/docker-compose.dev.yml \
               -f docker/docker-compose.ultra-lowmem.yml up -d
```

## Ollama in Docker

If Ollama runs in Docker alongside LaborForge:

```yaml
# In docker-compose.dev.yml, the ollama service uses:
environment:
  OLLAMA_HOST: "0.0.0.0:11434"

# API container connects via:
OLLAMA_BASE_URL: "http://host.docker.internal:11434"
```

For Docker-to-Docker communication, use the service name:
```
http://ollama:11434
```

## Performance Tuning

### Ollama Settings

```bash
# Limit parallel requests
export OLLAMA_NUM_PARALLEL=1

# Limit loaded models
export OLLAMA_MAX_LOADED_MODELS=1

# Keep models loaded longer
export OLLAMA_KEEP_ALIVE=10m
```

### Docker Resource Limits

The lowmem profiles set:
```yaml
services:
  api:
    mem_limit: 512m
  worker:
    mem_limit: 256m
  postgres:
    mem_limit: 256m
    shm_size: 64m
```

## Troubleshooting

### Ollama Not Detected

```bash
# Check if Ollama is running
curl http://localhost:11434/api/version

# Start Ollama
ollama serve

# Check firewall isn't blocking port 11434
```

### Out of Memory

1. Use a smaller model: `ollama pull phi3`
2. Switch to low/ultra-low profile
3. Reduce MCP servers: `--profile minimal`
4. Increase Docker memory in Docker Desktop settings

### Slow Response Times

Local LLM inference is CPU-intensive. Options:
1. Use smaller model (phi3 vs llama3.1:70b)
2. Enable GPU acceleration (if available)
3. Reduce concurrent requests
4. Use cloud provider for complex tasks

### Model Not Found

```bash
# List installed models
ollama list

# Pull the model
ollama pull llama3.2

# Verify
./laborforge detect --json | jq .ollama.models
```

## Hybrid Mode

Run Ollama locally for simple tasks, cloud for complex:

```yaml
# In ecosystem settings or agent config
model_config:
  text_generation:
    provider: ollama
    model: llama3.2
  # Complex tasks use cloud
  reasoning:
    provider: openrouter
    model: anthropic/claude-sonnet-4
```

## Offline Operation

For completely offline operation:

1. Pull models while online: `ollama pull llama3.2`
2. Pull Docker images: `docker compose pull`
3. Use `--profile minimal` or `--archetype airgapped`
4. Skip federation: `SKIP_FEDERATION=1`

## Resource Requirements Summary

| Setup | RAM | Disk | Network |
|-------|-----|------|---------|
| Ultra-low + Ollama phi3 | 4GB | 15GB | Optional |
| Low + Ollama llama3.2 | 8GB | 20GB | Optional |
| Standard + Ollama | 12GB | 25GB | Optional |
| Standard + Cloud LLM | 8GB | 15GB | Required |
| Full + Ollama llama3.1:70b | 32GB+ | 60GB | Optional |

## See Also

- `INSTALLATION_AND_DEPLOYMENT.md` - All installation paths
- `CLI_CAPABILITIES.md` - CLI modes and tools
- `RESET_PROFILES.md` - Reset and seeding profiles
