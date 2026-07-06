# Docker - CLAUDE.md

Container configuration for LaborForge development and production environments.

## Quick Reference

```bash
# Development
docker compose -f docker/docker-compose.dev.yml up -d
docker compose -f docker/docker-compose.dev.yml down

# Production
docker compose -f docker/docker-compose.yml up -d

# Rebuild specific service
docker compose -f docker/docker-compose.dev.yml build api
docker compose -f docker/docker-compose.dev.yml up -d api

# Rebuild MCP servers (shared image)
docker compose -f docker/docker-compose.dev.yml build mcp-admin
docker compose -f docker/docker-compose.dev.yml up -d mcp-admin mcp-content mcp-social ...
```

## Compose Files

| File | Environment | Purpose |
|------|-------------|---------|
| `docker-compose.dev.yml` | Development | Hot reload, localhost ports, debug |
| `docker-compose.yml` | Production | Optimized, internal only ports |

## Container Names

Pattern: `laborforge-dev-{service}-1`

### Core Services

| Service | Container | Port (dev) |
|---------|-----------|------------|
| api | `laborforge-dev-api-1` | 8000 |
| frontend | `laborforge-dev-frontend-1` | 3000 |
| postgres | `laborforge-dev-postgres-1` | 5432 |
| redis | `laborforge-dev-redis-1` | 6379 |
| chroma | `laborforge-dev-chroma-1` | 8001 |
| worker | `laborforge-dev-worker-1` | - |
| worker-low | `laborforge-dev-worker-low-1` | - |
| celery-beat | `laborforge-dev-celery-beat-1` | - |
| nginx | `laborforge-dev-nginx-1` | 80/443 |
| phoenix | `laborforge-dev-phoenix-1` | 17006 (UI) |

### MCP Servers (37 containers)

All MCP servers use the shared `laborforge-mcp:latest` image with different `MCP_SERVER` env vars.

| Category | Servers |
|----------|---------|
| **Core** | admin, content, memory, workflow, skills |
| **Communication** | social, communication, collaboration, human-interaction |
| **Infrastructure** | analytics, diagnostics, discovery, security, reports |
| **External** | browser, calendar, media, search, seo, terminal, vision |
| **Platform** | federation, registration, ontology, vector, projects |
| **Organization** | org-structure, jobs, mcp-management |
| **Specialized** | versioning, simulation, donations, external-skills |
| **Integration** | webmcp-gateway, mcp-runtime, ui-control, agent-control |

Port range: 17100-17150 (localhost only in dev)

#### MCP Profile-Based Startup

The CLI reset tool selectively starts MCP servers based on reset profile:

| Category | Always Started | Skip Flag |
|----------|----------------|-----------|
| Core (14) | ✓ | - |
| Infrastructure (14) | ✓ | - |
| Vision | - | `SkipVision` |
| Browser | - | `SkipBrowser` |
| Social (3) | - | `SkipSocial` |
| Federation | - | `SkipFederation` |
| Claude Code | - | `SkipClaudeCode` |
| External Skills | - | `SkipExternalSkills` |

**Profile MCP counts:**
- `minimal`: 28/37 servers
- `dev`: 31/37 servers
- `standard`/`full`: 37/37 servers

See `cli/internal/tools/lifecycle/mcp_profiles.go` for the full mapping.

#### MCP Seeding Environment Profiles

Database seeding also respects environment profiles (`LABORFORGE_ENV`):

| Environment | Instances | Description |
|-------------|-----------|-------------|
| `local` | 40 | Full capabilities including local software (OBS, DaVinci) |
| `dev` | 34 | Core + infrastructure (no local integrations) |
| `prod` | 35 | Production-safe (includes vision, federation) |

**Dev vs Prod compose differences:**
Services in dev but NOT prod (intentionally dev-only):
- `mcp-computer-control` - Local screen access
- `mcp-video-editing` - Local video software
- `mcp-vm-provisioning` - VM spawning (security consideration)
- `mcp-terminal` / `mcp-browser` - dev/local seed profiles only; prod
  manifest disables terminal (no shell access in production)
- `mcp-import-security`, `mcp-ecosystem-ui` - dev-profile servers with no
  prod compose service yet (see DEV_SERVERS comments)

Both composes run `mcp-pool-platform`, which co-hosts
`seo,donations,versioning,simulation,ui-compose` (the signed packages point
those servers' URLs at the pool). Both also run `mcp-runtime` (stdio MCP
gateway infrastructure), `mcp-scratchpad`, and `mcp-campaigns` (CORE
servers, seeded in every environment).

Services that live in opt-in overlay files (NOT in either default compose):
- `claude-code` + `mcp-claude-code` → `docker-compose.claude-code.yml`
- `ollama` → `docker-compose.ollama.yml`
- `localai` (local image generation, dev-only) → `docker-compose.localai.yml`
  (see [docs/architecture/LOCAL_IMAGE_GENERATION.md](../docs/architecture/LOCAL_IMAGE_GENERATION.md))
- `diffusers` (2nd local image engine for hardening, dev-only) →
  `docker-compose.diffusers.yml` (HF `diffusers` lib; native `POST /generate`;
  see [LOCAL_IMAGE_GENERATION.md §13](../docs/architecture/LOCAL_IMAGE_GENERATION.md))

Set `LABORFORGE_ENV` before seeding to match your deployment target.

### Voice Services

| Service | Container | Port |
|---------|-----------|------|
| livekit | `laborforge-dev-livekit-1` | 7880 |
| livekit-agents | `laborforge-dev-livekit-agents-1` | - |
| voice | `laborforge-dev-voice-1` | 8090 |

## Service Dependencies

```
api ─────────────> postgres, redis, chroma
worker ──────────> api (for health), redis
worker-low ──────> api, redis
celery-beat ─────> api, redis
frontend ────────> api
mcp-* ───────────> api, postgres, redis
livekit-agents ──> api, livekit
voice ───────────> api
```

## Profiles

Optional services requiring external dependencies use profiles. Some live in
overlay files so they don't sit in the default compose graph (saves rebuild
time when compose builds profile-gated services regardless of activation):

```bash
# Enable Claude Code integration (requires Claude Code CLI installed).
# Lives in its own overlay file so it isn't built by default.
docker compose -f docker/docker-compose.dev.yml \
               -f docker/docker-compose.claude-code.yml \
               --profile claude-code up -d

# Enable video production (OBS Studio integration)
docker compose -f docker/docker-compose.dev.yml --profile video-production up -d

# Enable OpenClaw external agent runtime
docker compose -f docker/docker-compose.dev.yml --profile openclaw up -d

# Multiple profiles
docker compose -f docker/docker-compose.dev.yml --profile video-production --profile openclaw up -d
```

**Stopping a profiled stack** — when you bring the stack down, pass either the same `--profile` flags you used on `up`, OR `--remove-orphans`. Otherwise compose ignores the profile-gated containers (claude-code, openclaw, obs-proxy, etc.) and they survive as exited orphans:

```bash
# Either match the profiles you started with…
docker compose -f docker/docker-compose.dev.yml --profile claude-code --profile openclaw down

# …or sweep anything not in the current selection
docker compose -f docker/docker-compose.dev.yml down --remove-orphans
```

### Video Production Profile

The `video-production` profile enables OBS Studio integration for live streaming control:

| Service | Container | Port | Description |
|---------|-----------|------|-------------|
| obs-proxy | `laborforge-dev-obs-proxy-1` | 8889 | MCP HTTP proxy to OBS WebSocket |

**Prerequisites:**
1. OBS Studio running on host with WebSocket server enabled
   - OBS: Tools > WebSocket Server Settings > Enable WebSocket Server (port 4455)
2. Configure ecosystem access in `config/api_keys.yaml`:
   ```yaml
   ecosystems:
     laborforge:
       local_mcp_servers:
         obs_studio:
           host: "host.docker.internal"
           port: "4455"
           password: ""  # Optional
   ```

**Available profile aliases:**
- `video-production` - Full video production stack
- `obs` - Just OBS proxy
- `local-software` - All local software integrations

## Resource Limits

MCP servers have tiered resource limits:

| Tier | Memory | CPU | Servers |
|------|--------|-----|---------|
| Heavy | 384m | 0.5 | admin, content, memory, diagnostics, mcp-management |
| Medium | 256m | 0.25 | skills, discovery, workflow, projects |
| Light | 192m | 0.25 | All others |

## Volumes

| Volume | Purpose | Persist |
|--------|---------|---------|
| `postgres_data` | Database | Yes |
| `redis_data` | Cache/broker | Yes |
| `chroma_data` | Vector store | Yes |
| `./logs` | Application logs | Yes |
| `./uploads` | File storage | Yes |

## Environment Files

- `docker/.env` - Docker-specific variables
- Root `.env` - Application config (loaded by api)

## Key Directories

```
docker/
├── docker-compose.dev.yml     # Development compose (~2200 lines)
├── docker-compose.yml         # Production compose
├── Dockerfile.api             # Python API image
├── Dockerfile.mcp             # MCP server image (shared)
├── Dockerfile.frontend        # Frontend (Node dev server)
├── Dockerfile.web             # Frontend production (nginx)
├── requirements.txt           # Python dependencies
├── nginx-prod.conf            # Production nginx config
├── scripts/
│   ├── entrypoint.sh          # API container entrypoint
│   └── claude-code-entrypoint.sh  # Claude Code container
└── .env                       # Docker environment
```

## Rebuilding After Changes

| Changed | Rebuild |
|---------|---------|
| `modules/**/*.py` | api, worker, worker-low, celery-beat, ALL mcp-* |
| `modules/mcp_servers/**/*.py` | Affected mcp-* containers |
| `frontend/**/*` | frontend |
| `docker/requirements.txt` | api (full rebuild) |
| `imports/**/*.yaml` | (reseed only, no rebuild) |

**MCP Server Staleness**: When you modify Python modules that MCP servers import, the MCP containers must be rebuilt. Symptoms: MCP tool calls fail, old behavior persists.

```bash
# Rebuild all MCP servers (they share the same image)
docker compose -f docker/docker-compose.dev.yml build mcp-admin
docker compose -f docker/docker-compose.dev.yml up -d
```

## Health Checks

All services have health checks:

```bash
# Check health
docker inspect --format '{{.State.Health.Status}}' laborforge-dev-api-1

# Wait for healthy
docker compose -f docker/docker-compose.dev.yml up -d --wait

# Check all container health
docker compose -f docker/docker-compose.dev.yml ps
```

## Gotchas

1. **Don't modify running containers** - Changes lost on restart
2. **Volume data persists** - Use `docker compose down -v` to wipe
3. **Port conflicts** - Check nothing else using 3000, 5432, 6379, 8000
4. **Build cache** - Use `--no-cache` if dependencies changed
5. **Network isolation** - Services communicate via `laborforge_network`
6. **MCP container staleness** - After code changes, rebuild MCP image and restart affected containers
7. **37+ containers** - Full stack uses ~6-8GB RAM; ensure adequate resources

## CLI Integration

The Go CLI (`lf`) handles Docker operations including reset, seed, and deployment:

```bash
# Interactive reset (recommended) - launches TUI menu
./cli/laborforge
# Then select "Reset (Full)" or "Reset (Dev)" from menu

# Direct reset with profile
./cli/laborforge --chat
> Use the reset tool with profile=dev confirm=true
```

### Reset Profiles

| Profile | MCP Servers | Features | Est. Time |
|---------|-------------|----------|-----------|
| `minimal` | 28/37 | Core only, no AI generation | ~2 min |
| `dev` | 31/37 | Limited docs, skip AI/vision | ~5 min |
| `standard` | 37/37 | Full features | ~15 min |
| `full` | 37/37 | + tests & simulations | ~30 min |
| `local_ollama` | minimal | Minimal + every agent on host Ollama, no cloud credits | ~2 min |

The CLI manages selective MCP server startup based on profile options.

### Local Ollama + Concurrent Local Stacks

- `lf reset --profile local_ollama` runs the leanest fully-local stack against a
  host Ollama (configurable model; one `ollama pull` needed).
- `lf instance create|up|ls|down|rm` runs **additional** local stacks alongside
  the primary dev stack, each isolated on its own compose project
  (`laborforge-<name>`) and host-port offset (`index * 1000`).

Full guide: [docs/development/LOCAL_OLLAMA_AND_INSTANCES.md](../docs/development/LOCAL_OLLAMA_AND_INSTANCES.md).
