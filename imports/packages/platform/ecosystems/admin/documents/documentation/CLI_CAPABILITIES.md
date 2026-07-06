# CLI Capabilities Guide

The LaborForge CLI (`lf` or `laborforge`) operates in two distinct modes depending on whether the platform stack is running. This document explains what's available in each mode.

## Two LLM Modes

### Mode 1: Direct Provider (Pre-Stack)

**When**: Platform not installed or not running
**How it works**: CLI connects directly to LLM providers

```
┌─────────────────────────────────────────┐
│           DIRECT PROVIDER MODE          │
├─────────────────────────────────────────┤
│  CLI ──► OpenRouter/Anthropic/OpenAI    │
│                                         │
│  • No Docker required                   │
│  • API key configured in CLI            │
│  • 107 CLI tools available              │
│  • Session-only memory                  │
│  • No MCP server access                 │
└─────────────────────────────────────────┘
```

**Supported Providers:**
- `openrouter` - 200+ models via single API
- `anthropic` - Claude models directly
- `openai` - GPT models directly
- `ollama` - Local models, no API key needed

**Configuration:**
```bash
# Environment variable
export LABORFORGE_LLM_PROVIDER=openrouter
export OPENROUTER_API_KEY=sk-or-...

# Or via setup wizard
./laborforge
# Select "Reconfigure LLM"
```

### Mode 2: Platform API (Post-Stack)

**When**: Platform running and seeded
**How it works**: CLI connects to platform API, uses platform agents

```
┌─────────────────────────────────────────┐
│           PLATFORM API MODE             │
├─────────────────────────────────────────┤
│  CLI ──► Platform API ──► Admin Agent   │
│              │                          │
│              ▼                          │
│  • Full MCP access (profile-dependent server set)         │
│  • Tools via MCP (use get_platform_stats for current count) │
│  • Long-term memory                     │
│  • RAG/document search                  │
│  • Multi-agent orchestration            │
│  • Ecosystem-aware prompts              │
└─────────────────────────────────────────┘
```

**Auto-Selection:**
The CLI automatically tries Platform API first, falls back to direct provider:

```
1. Check if stack is running (GET /health)
2. If healthy → list agents → select admin agent
3. Use platform API for chat
4. If fails → fall back to direct provider
```

Log messages indicate which mode:
- `Using LaborForge API for chat` = Platform mode
- `falling back to direct provider` = Direct mode

## CLI Tools by Category

### Always Available (Pre-Install)

| Category | Tools | Purpose |
|----------|-------|---------|
| Docker | `docker_compose_up`, `docker_compose_down`, `docker_pull`, `docker_logs` | Container management |
| Health | `check_prerequisites`, `health_check_wait`, `status` | System checks |
| Config | `configure_provider`, `validate_api_key` | LLM configuration |
| Install | `install`, `uninstall` | Platform lifecycle |

### Post-Install Only

| Category | Tools | Purpose |
|----------|-------|---------|
| Lifecycle | `reset`, `rebuild`, `restart`, `recovery` | Platform operations |
| Database | `db_migrate`, `db_seed`, `db_backup` | Database management |
| MCP | `mcp_server_status`, `scan_mcp_tools` | MCP server control |
| Federation | `federation_status`, `federation_connect` | Cross-platform |
| Simulation | `simulation_run`, `simulation_list` | Platform testing |

### Platform API Exclusive (via Agents)

When using platform API mode, agents have access to:

| MCP Server | Tools | Capabilities |
|------------|-------|--------------|
| `admin` | 45+ | Model sync, stats, job scheduling |
| `memory` | 12 | Persist, recall, consolidate memories |
| `content` | 25+ | RAG search, document management |
| `workflow` | 15 | Execute and manage workflows |
| `social` | 20 | Posts, reactions, rooms |
| `diagnostics` | 18 | Health checks, integrity reports |
| ... | ... | See reset profile / `get_platform_stats` |

## CLI Entry Points

### Interactive Menu

```bash
./laborforge
```

Launches TUI with options:
- Chat with agents (if available)
- Status and health
- Installation and reset
- Configuration
- Cloud deployment

### Direct Chat

```bash
./laborforge --chat
```

Launches chat interface directly, auto-selects LLM mode.

### Tool Execution

```bash
# List available tools
./laborforge tools list

# Get tool info
./laborforge tools info reset

# Execute tool
./laborforge tools run reset --profile dev
```

### Specific Commands

```bash
./laborforge install --local    # Auto-optimized local install
./laborforge detect             # System capability detection
./laborforge status             # Platform status
./laborforge health             # Health check
./laborforge logs api           # View service logs
./laborforge start              # Start services
./laborforge stop               # Stop services
```

## Capability Matrix

| Capability | Pre-Install | Installed (Stopped) | Running | Seeded |
|------------|-------------|---------------------|---------|--------|
| CLI chat (direct) | Yes | Yes | Yes | Yes |
| CLI chat (platform) | No | No | No | Yes |
| Docker management | Yes | Yes | Yes | Yes |
| Web UI | No | No | Yes | Yes |
| Agent execution | No | No | No | Yes |
| MCP tools | No | No | Partial | Yes |
| RAG/Documents | No | No | No | Yes |
| Multi-agent | No | No | No | Yes |
| Federation | No | No | No | If enabled |
| Degradation system | No | No | No | Active |

## Configuration Sources

The CLI reads configuration from (in order):

1. **Command-line flags** (highest priority)
2. **Environment variables** (`LABORFORGE_*`)
3. **Config file** (`~/.laborforge/laborforge.yaml`)
4. **Backend config** (`config/api_keys.yaml`)
5. **Defaults**

Example config file:
```yaml
llm:
  provider: openrouter
  model: anthropic/claude-sonnet-4
  # api_key loaded from environment

server:
  api_port: 17000
  frontend_port: 17003

docker:
  compose_file: docker/docker-compose.dev.yml
```

## Ollama Integration

The reset menu has a **"Use Local Ollama Models"** toggle that swaps every
seeded agent onto a host-side Ollama instance for the next reset.

When toggled on:

1. The CLI runs an Ollama pre-flight before any destructive step (verifies the
   daemon is reachable at `localhost:11434` AND that all required models are
   pulled). If anything's missing, it prints the exact `ollama pull` commands
   and aborts.
2. The seeder (`modules/local_models_overlay.py`) rewrites admin's
   `model_config` so text → `qwen3:8b`, vision → `gemma3:4b`. Capabilities
   without a working local equivalent (image, audio, video, **embeddings**)
   are dropped from `model_config`. Embeddings specifically: the memory
   column is hard-typed `vector(1536)` and no common Ollama embedding
   model matches natively, so RAG indexing is skipped via
   `SKIP_RAG_TASKS=1`.
3. Every agent's explicit `provider`/`model` is force-cleared so the cascade
   picks up the local trio — applies to all agents, not just those without
   defaults.
4. An `EcosystemAPIKey` row is upserted on admin pointing at
   `host.docker.internal:11434`, so the provider factory's `custom_endpoint`
   resolves correctly. No API key needed for Ollama.

Pull the required models once before flipping the toggle:

```bash
ollama pull qwen3:8b
ollama pull gemma3:4b
```

The next non-local reset reverts every agent back to its YAML-declared cloud
model — the original YAML stays the source of truth.

Check Ollama status:
```bash
./laborforge detect --json | jq .ollama
```

## Debugging

### Check Which Mode CLI Is Using

Look for log messages:
```
Using LaborForge API for chat agent=admin  # Platform mode
falling back to direct provider            # Direct mode
```

### Force Direct Provider

```bash
export LABORFORGE_LLM_PROVIDER=openrouter
# Will skip platform API check
```

### View Tool Execution

```bash
./laborforge tools run status --verbose
```

## See Also

- `INSTALLATION_AND_DEPLOYMENT.md` - Installation paths
- `RESET_PROFILES.md` - Reset profile details
- `TROUBLESHOOTING_GUIDE.md` - Common issues
