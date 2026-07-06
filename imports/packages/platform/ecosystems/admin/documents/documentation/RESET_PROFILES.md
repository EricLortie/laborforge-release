# Reset Profiles Guide

**Audience:** Operators  
**Status:** Shipped reference — June 2026  
**Note:** MCP server counts are **registry-dependent**; trust CLI reset summary over static fractions in older docs.

The reset system provides a complete platform rebuild with configurable seeding profiles.

## Reset vs Install

| Operation | Purpose | Preserves Data | Time |
|-----------|---------|----------------|------|
| `install` | First-time setup | N/A | ~5 min |
| `reset --profile X` | Full rebuild with seeding | Optional | 2-30 min |
| `rebuild` | Rebuild containers only | Yes | ~2 min |
| `restart` | Restart services | Yes | ~30 sec |

**When to Reset:**
- Testing end-to-end platform behavior
- Recovering from corrupted state
- Switching deployment profiles
- Development iteration with clean slate

## Reset Profiles

### Minimal (~2 minutes)

```bash
./laborforge tools run reset --profile minimal
```

**What it does:**
- Starts **core + infrastructure MCP** compose services only (see profile summary in CLI output — server count varies as registry grows)
- Skips all AI generation (avatars, branding)
- Skips document seeding
- Skips social features
- Skips federation setup

**MCP count:** Run `lf tools run reset --profile minimal` dry-run or check reset progress UI for `N/M servers` — do not rely on static doc numbers.

**Best for:** Quick functionality verification
**API Cost:** ~$0.00 (no LLM calls during seed)

### Dev (~5 minutes)

```bash
./laborforge tools run reset --profile dev
```

**What it does:**
- Broader MCP set than minimal; skips vision/browser when profile flags set
- Skips AI generation (avatars, branding)
- Limited documents (5 per ecosystem)
- Enables social features
- Skips federation
- Skips vision and browser capabilities (when `SkipVision` / `SkipBrowser` active)

**Best for:** Development iteration, CI testing
**API Cost:** ~$0.50-2.00

### Breadth (~8 minutes)

```bash
./laborforge tools run reset --profile breadth
```

**What it does:**
- Starts broad capability coverage without full-scale content volume
- Keeps limited documents (5 per ecosystem)
- Enables AI generation (avatars, branding, thumbnails)
- Enables vision, browser, social, voice, and video capabilities
- Skips federation for faster local validation

**Best for:** Capability breadth testing without full-scale seeding
**API Cost:** ~$2-5

### Standard (~15 minutes)

```bash
./laborforge tools run reset --profile standard
```

**What it does:**
- Starts all MCP servers **included by the standard profile** (registry-dependent; CLI shows count at reset time)
- Full AI generation (avatars, branding, thumbnails)
- Full document seeding
- All social features
- Federation enabled
- All capabilities enabled

**Best for:** Pre-release testing, staging
**API Cost:** ~$5-10

### Full (~30 minutes)

```bash
./laborforge tools run reset --profile full
```

**What it does:**
- Everything in Standard, plus:
- Runs unit tests after seeding
- Runs integration tests
- Executes platform simulations
- Full compliance audit

**Best for:** Release candidate validation
**API Cost:** ~$10-20

## MCP Server Profiles

Reset profiles control which MCP servers start:

### Always Started (28 servers)

**Core (14):**
- mcp-admin, mcp-memory, mcp-search, mcp-content
- mcp-workflow, mcp-skills, mcp-vector, mcp-communication
- mcp-human-interaction, mcp-media, mcp-diagnostics
- mcp-agent-control, mcp-registration, mcp-versioning

**Infrastructure (14):**
- mcp-analytics, mcp-simulation, mcp-security, mcp-reports
- mcp-calendar, mcp-seo, mcp-terminal, mcp-org-structure
- mcp-ontology, mcp-projects, mcp-management, mcp-donations
- mcp-ui-control, mcp-gateway

### Profile-Dependent (9 servers)

| Server | Skip Flag | Profiles Enabled |
|--------|-----------|------------------|
| mcp-vision | `SkipVision` | breadth, standard, full |
| mcp-browser | `SkipBrowser` | breadth, standard, full |
| mcp-social | `SkipSocial` | dev, breadth, standard, full |
| mcp-collaboration | `SkipSocial` | dev, breadth, standard, full |
| mcp-discovery | `SkipSocial` | dev, breadth, standard, full |
| mcp-federation | `SkipFederation` | standard, full |
| mcp-claude-code | `SkipClaudeCode` | breadth, standard, full |
| mcp-external-skills | `SkipExternalSkills` | dev, breadth, standard, full |
| mcp-runtime | Always | all profiles |

## Seeding Environment Variables

Reset profiles translate to environment variables that control seeding:

### AI Generation

| Variable | Effect | Profiles that Skip |
|----------|--------|-------------------|
| `ENABLE_ECOSYSTEM_BRANDING_SEEDING=false` | Skip logo/cover generation | minimal, dev |
| `ENABLE_AGENT_AVATAR_SEEDING=true` | Opt in to AI-generated agent avatars (default off) | standard, full, breadth, prod |
| `SKIP_THUMBNAIL_GENERATION=1` | Skip content thumbnails | minimal, dev |

### Content

| Variable | Effect | Profiles that Skip |
|----------|--------|-------------------|
| `SKIP_DOCUMENT_SEEDING=1` | Skip all documents | minimal |
| `LIMIT_DOCUMENT_SEEDING=1` | Limit to 5 docs/ecosystem | dev, breadth |
| `SKIP_RAG_TASKS=1` | Skip RAG task queuing | minimal |

### Features

| Variable | Effect | Profiles that Skip |
|----------|--------|-------------------|
| `SKIP_VOICE_SEEDING=1` | Skip ElevenLabs config | minimal, dev |
| `SKIP_VIDEO_CONFIG=1` | Skip video settings | minimal, dev |
| `SKIP_SOCIAL_FEATURES=1` | Skip reaction types | minimal |
| `SKIP_FEDERATION=1` | Skip ActivityPub setup | minimal, dev, breadth |
| `SKIP_VISION_CAPABILITIES=1` | Skip image analysis | minimal, dev |

### Testing

| Variable | Effect | Profiles that Enable |
|----------|--------|---------------------|
| `RUN_POST_SEED_TESTS=1` | Run tests after seed | full |
| `RUN_SIMULATIONS=1` | Run platform simulations | full |
| `MCP_COMPLIANCE_SKIP=1` | Skip MCP audit | minimal |

## The 14-Step Reset Execution

```
Step  1: Stop all containers
Step  2: Remove volumes (unless preserve_documents=true)
Step  3: Start database services (postgres, redis, chroma)
         └─ Wait for postgres healthy (pg_isready)
Step  4: Start API service
         └─ Wait for API healthy (GET /health)
Step  5: Run database migrations (alembic upgrade head)
Step  6: Start remaining services
         └─ Workers, frontend, celery-beat
         └─ MCP servers (filtered by profile)
         └─ Waits for API healthy before MCP startup
Step  7: Wait for Celery workers ready (celery inspect ping)
Step  8: Sign package manifests (signature verification)
Step  9: Execute seeding (run_seed.py with env vars)
Step 10: Health check (API /health endpoint)
Step 11: Activate ecosystems, set degradation grace period
Step 12: [Optional] Seed OpenClaw agents
Step 13: [Optional] Run post-seed tests
Step 14: [Optional] Run platform simulations
```

## Deployment Archetypes

Beyond profiles, archetypes configure the platform for specific use cases:

| Archetype | Time | Description |
|-----------|------|-------------|
| `personal_assistant` | ~3 min | Single-user, federation enabled |
| `creative_workstation` | ~10 min | Video/media production, vision |
| `research_node` | ~8 min | Browser, RAG, documents |
| `team_server` | ~15 min | Full collaboration features |
| `airgapped` | ~3 min | No external network |
| `federation_relay` | ~2 min | Routing only, minimal processing |

Use with:
```bash
./laborforge tools run reset --archetype personal_assistant
```

## Cost Breakdown

Typical dev reset API costs:

| Operation | Provider | Cost |
|-----------|----------|------|
| Seeding text generation | OpenRouter | $0.10-0.50 |
| Document embedding | OpenRouter | $0.20-0.80 |
| Agent avatar generation | Skipped | $0.00 |
| Branding generation | Skipped | $0.00 |
| **Total (dev profile)** | | **~$0.50-2.00** |

If AI generation is enabled (standard/full):

| Operation | Provider | Cost |
|-----------|----------|------|
| Avatar generation (per agent) | DALL-E/Flux | $0.10-0.20 |
| Branding generation (per ecosystem) | DALL-E/Flux | $0.20-0.50 |
| Thumbnail generation | DALL-E | $0.05-0.10 |
| **Additional cost** | | **~$3-8** |

## Custom Reset Options

Override specific options:

```bash
./laborforge tools run reset \
  --profile dev \
  --preserve-documents \
  --skip-tests \
  --no-simulations \
  --seed-openclaw
```

| Option | Effect |
|--------|--------|
| `--preserve-documents` | Keep existing documents/RAG |
| `--skip-tests` | Skip post-seed tests |
| `--no-simulations` | Skip platform simulations |
| `--seed-openclaw` | Seed OpenClaw agents if installed |
| `--run-tests` | Force test execution |
| `--run-simulations` | Force simulation execution |

## Recovery After Reset

If reset fails partway through:

```bash
# Check what state the platform is in
./laborforge detect

# Diagnose issues
./laborforge health diagnose

# Retry failed LLM-dependent tasks
./laborforge recover --force-check

# If completely stuck, try minimal reset
./laborforge tools run reset --profile minimal
```

## See Also

- `INSTALLATION_AND_DEPLOYMENT.md` - Installation paths
- `CLI_CAPABILITIES.md` - CLI modes
- `DEGRADATION_AND_RECOVERY.md` - Recovery from failures
- `MCP_SERVER_INTEGRATION.md` - MCP server details
