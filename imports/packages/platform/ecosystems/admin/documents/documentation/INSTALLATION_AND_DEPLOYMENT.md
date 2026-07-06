# Installation and Deployment Guide

This document covers all paths to get LaborForge running - from a fresh machine to a fully operational multi-tenant AI ecosystem.

## Platform State Machine

LaborForge progresses through well-defined states during installation:

```
StateFresh
    │
    ▼
StatePrerequisitesMissing ──► Install Docker Desktop
    │
    ▼
StateCloned ──► Repository exists, no config
    │
    ▼
StateConfigured ──► Compose files exist, no containers
    │
    ▼
StateBuilt ──► Containers built, not running
    │
    ▼
StateRunning ──► Containers up, database initializing
    │
    ▼
StateSeeded ──► Database populated, may need LLM config
    │
    ▼
StateOperational ──► Fully functional
    │
    └──► StateDegraded (if issues detected)
    └──► StateStopped (user stopped services)
```

The CLI auto-detects current state and recommends the appropriate next action.

## Installation Paths

### Path 1: Standard Install

For most users with 8GB+ RAM:

```bash
# Clone repository
git clone https://github.com/laborforge/laborforge.git
cd laborforge

# Run CLI
./cli/laborforge

# Follow interactive setup wizard
# Select "Install Standard"
```

**What happens:**
1. Docker images pulled (~5GB)
2. Containers started (API, workers, databases, frontend)
3. Database migrations applied
4. Basic seeding performed
5. Platform accessible at http://localhost:17003

### Path 2: Local Install (Auto-Optimized)

For laptops or resource-constrained machines:

```bash
./cli/laborforge install --local
```

**What happens:**
1. System hardware detected (RAM, CPU, disk)
2. Ollama detected and configured (if available)
3. Appropriate compose profile selected:
   - `< 3GB RAM` → ultra-low profile
   - `3-6GB RAM` → low profile
   - `6-12GB RAM` → standard profile
   - `≥12GB RAM` → full profile
4. LLM provider auto-configured (Ollama if available, else prompts for API key)

### Path 3: Dev Reset (End-to-End Test)

For developers testing the full stack:

```bash
./cli/laborforge tools run reset --profile dev
```

**What happens:**
1. All containers stopped and volumes removed
2. Fresh database created
3. MCP servers per profile (see CLI reset summary — count varies with registry)
4. Full seeding with limited document count
5. ~$0.50-2.00 in API costs (skips expensive AI generation)
6. Completes in ~5 minutes

### Path 4: Bundle Installation

For specific deployment scenarios:

```bash
# Core services only
./cli/laborforge install --bundle minimal

# Recommended setup (default)
./cli/laborforge install --bundle standard

# All features including optional services
./cli/laborforge install --bundle full
```

| Bundle | Services | MCP Servers | Use Case |
|--------|----------|-------------|----------|
| `minimal` | API, postgres, redis, chroma | 14 core | Quick testing |
| `standard` | + workers, frontend, celery-beat | Profile-dependent | Development |
| `full` | + optional MCP compose profiles | Profile-dependent | Production |

### Instance identity and federation tier

After install, set how this deployment presents to agents and peer instances in:

```
imports/packages/platform/system/instance_config.yaml
```

Key fields: `instance.type` (`dev` | `staging` | `prod`), `federation.tier` (`development` | `trusted` | `public`), capability flags. Injected into every agent prompt. See `INSTANCE_CONTEXT.md` and `PROTOCOL_STACK.md` in admin architecture docs.

### Open-source and slim operation

LaborForge is intended as self-hostable with operator-chosen depth:

- **Reset profiles**: `lf reset --profile minimal|dev|standard|full` — fewer MCP servers and seed scope
- **Install bundles**: `minimal` / `standard` / `full` (table above)
- **Package system**: Install only the agent/job/MCP packages needed

Protocol and external-agent wiring: `docs/architecture/PROTOCOL_STACK.md`.

## Memory Profiles

The platform automatically selects Docker Compose overlays based on available RAM:

| RAM | Profile | Compose Files | Footprint |
|-----|---------|---------------|-----------|
| < 3GB | ultra-low | `dev.yml + ultra-lowmem.yml` | ~512MB |
| 3-6GB | low | `dev.yml + lowmem.yml` | ~2GB |
| 6-12GB | standard | `dev.yml` | ~6GB |
| ≥12GB | full | `dev.yml` | ~8GB |

**ultra-lowmem**: API only, no MCP containers, single worker
**lowmem**: Core services, 14 MCP servers, reduced concurrency
**standard**: Full services, selective MCP servers
**full**: Full services; MCP set per install/reset profile (see RESET_PROFILES.md)

## Detect System Capabilities

Before installation, check what your system supports:

```bash
./cli/laborforge detect
```

Output includes:
- Hardware specs (RAM, CPU, disk)
- Docker/Compose availability
- Ollama status and available models
- Recommended installation profile
- Any warnings or prerequisites

## Post-Installation Verification

After installation completes:

```bash
# Check status
./cli/laborforge status

# Health check
./cli/laborforge health

# View logs
./cli/laborforge logs api

# Open web interface
# http://localhost:17003
# Login: admin@laborforge.io / admin
```

## Upgrading and Resetting

### Full Reset (Clean Slate)

```bash
# Interactive selection
./cli/laborforge
# Select "Reset" from menu

# Or direct command
./cli/laborforge tools run reset --profile dev
```

### Rebuild Specific Services

```bash
# Rebuild API container
./cli/laborforge tools run rebuild --service api

# Rebuild all containers
./cli/laborforge tools run rebuild --full
```

### Recovery from Degraded State

If the platform enters a degraded state:

```bash
# Diagnose issues
./cli/laborforge health diagnose

# Recover failed LLM tasks
./cli/laborforge recover --force-check

# Check degradation state
./cli/laborforge tools run degradation_status
```

## Environment Variables

Key variables for customizing installation:

| Variable | Purpose | Default |
|----------|---------|---------|
| `LABORFORGE_LLM_PROVIDER` | LLM provider | openrouter |
| `LABORFORGE_LLM_MODEL` | Default model | anthropic/claude-sonnet-4 |
| `CONCURRENCY_PROFILE` | Worker concurrency | standard |
| `LABORFORGE_ENV` | Environment mode | development |

## Next Steps

After installation:
1. **Configure LLM**: Add API keys via Settings → API Keys
2. **Explore Agents**: Visit Agents page to see available agents
3. **Try Chat**: Use sidebar launcher to chat with agents
4. **Read Documentation**: Platform documentation is RAG-indexed and searchable

For troubleshooting, see `TROUBLESHOOTING_GUIDE.md`.
