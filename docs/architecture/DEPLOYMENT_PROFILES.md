# Deployment Profiles & Manifest-Driven MCP Registry

Reset profiles let the same codebase ship as wildly different stacks — the
full dev sandbox, a tenant-customised seed, a minimal admin-only test pair —
without forking compose files or maintaining per-deployment Go branches.

This doc explains:
- What each profile produces.
- How the manifest-driven MCP registry works (single source of truth).
- How to add a new MCP server.
- How to add a new deployment profile.

---

## The profiles

**Primary (Console Setup intents):**

| Profile | Containers | Seeded ecosystems | Federation | Use case |
|---|---|---|---|---|
| `local_ollama` | local engines + core MCPs | minimal contract | off | **$0 local dev** (default) |
| `quiet` | standard minus activity | full, idle | off | stable workspace |
| `standard` | all | full | on | full demo |
| `minimal` | core MCPs only | admin | off | smoke / CI |

**Secondary:**

| Profile | Containers | Seeded ecosystems | Federation | Use case |
|---|---|---|---|---|
| `dev` | dev set (optional lean MCP) | `local_dev_federated` | on (prod peer) | federated local dev |
| `triad` | reduced cadence | admin + brand + social | off | triad slice |
| `solo_agent` | minimal admin | admin + one agent | off | solo agent |
| `full` | all + verify | full | on | reset + tests |
| `creative_workstation` | dev + media | media tenants | off | creative workstation |
| `research_node` | dev + browser/RAG | research-tagged | off | research node |

**Removed (2026-07):** `dev_federated`, `admin_only`, `federation_relay`,
`breadth`, `personal_assistant`, `team_server`, `airgapped` — use the profiles
above instead. Federation-test footprint: `dev` + **`lean_mcp` toggle**
(`lf reset --profile dev` with `lean_mcp=true`, or enable in Console Setup →
Advanced). Sets `LABORFORGE_ENV=admin_only` and `IncludeOnlyMCP` allowlist.

Run federation-test lean MCP:

```bash
lf tools call reset --param profile=dev --param lean_mcp=true --param confirm=true
```

Or in the Console: Setup → Federated dev → Advanced → **Lean MCP**.

---

## Manifest-driven MCP registry

Each MCP server package at `imports/packages/mcp_servers/<id>/manifest.json`
carries a `runtime` block declaring its deployment role:

```json
{
  "package_id": "federation",
  "package_type": "mcp_server",
  "server_name": "federation",
  ...
  "runtime": {
    "compose_service_name": "mcp-federation",
    "port": 17112,
    "category": "federation",
    "env_profiles": ["dev", "local", "prod"],
    "skip_flag": "SkipFederation"
  }
}
```

**Fields:**

| Field | Purpose | Required |
|---|---|---|
| `compose_service_name` | docker service name | optional, defaults to `mcp-<package_id>` |
| `port` | localhost port (-1 = internal only) | required |
| `category` | `core` / `vision` / `browser` / `social` / `federation` / `claude-code` / `external` / `infrastructure` / `gaming` | required |
| `compose_profile` | docker profile gate (e.g. `gaming`) | optional |
| `overlay_file` | opt-in overlay path (skipped from default reset) | optional |
| `requires_sibling_dir` | sibling-repo build context (e.g. `../hovergame`) | optional |
| `skip_flag` | which `Skip*` toggle in reset_options.go gates this | optional |
| `env_profiles` | which Python env profiles seed it: `core`/`dev`/`local`/`prod`/`minimal`/`admin_only` | required |

Packages without a `runtime` block are **not** part of the platform startup
set — user-scoped (`obs-studio`, `unity-mcp`, …), credential-gated
(`browserbase`, `firecrawl`), or legacy.

**Two consumers read this:**

1. **Go CLI** (`cli/internal/tools/lifecycle/mcp_manifest_loader.go`) — walks
   the imports tree on first call and synthesises `MCPServerInfo` entries.
   Replaces the hand-maintained `AllMCPServers()` registry; the historical
   list survives only as a safety-net fallback for callers running outside
   the repo. Drift between the two is caught by
   `TestMCPManifestLoaderMatchesFallback`.

2. **Python seeder** (`modules/mcp_environment_profiles.py`) — env-profile
   sets (`CORE_SERVERS`, `DEV_SERVERS`, `ADMIN_ONLY_SERVERS`, …) currently
   stay hand-maintained but the manifest's `env_profiles` field is the
   declarative authority. A follow-up will replace the hand-maintained sets
   with a walk over the manifest tree.

---

## Adding a new MCP server

1. Create `imports/packages/mcp_servers/<id>/manifest.json` with a `runtime`
   block.
2. Add the service to `docker/docker-compose.dev.yml` with the same
   `compose_service_name`.
3. Add it to the corresponding Python env-profile set(s) in
   `modules/mcp_environment_profiles.py`.
4. Run the invariant tests:

   ```bash
   cd cli && go test ./internal/tools/lifecycle/ -run 'TestMCPManifest|TestCompose|TestAdminOnly' -v
   ```

These tests catch every flavour of the historical drift class
(`mcp-scratchpad`, `mcp-ecosystem-ui`, `mcp-ui-compose`, `mcp-import-security`,
`mcp-campaigns`): compose has it, registry doesn't, reset silently drops it.

---

## Adding a new deployment profile

1. Define the `ResetProfile` constant in
   `cli/internal/tools/lifecycle/reset_options.go`.
2. Add the constructor function (`MyProfile()`).
3. Wire into `GetProfileOptions`, `ParseProfile`, `Describe`,
   `ValidArchetypes`.
4. For a tightly-curated MCP set, populate `IncludeOnlyMCP` with the compose
   service names (overrides category-based gating).
5. If the profile needs a different `LABORFORGE_ENV`, add a case to
   `envOverridesForProfile` in
   `cli/internal/tools/lifecycle/profile_env.go` and ensure the matching
   Python env-profile exists in
   `modules/mcp_environment_profiles.py::ENVIRONMENT_PROFILES`.
6. Add an entry to `TestAllArchetypesParseRoundTrip` (it walks
   `AllProfiles()` so this is automatic).
7. If the profile has a custom MCP set, add a coherence test mirroring
   `TestLeanMCPProfileProducesCoherentSet`.

---

## Federation test recipe

Two instances on the same host:

```bash
# Instance A
cd ~/instances/a && git pull
lf tools call reset --param profile=dev --param lean_mcp=true --param confirm=true

# Instance B
cd ~/instances/b && git pull
lf tools call reset --param profile=dev --param lean_mcp=true --param confirm=true

# Then via federation MCP tools (each side):
#   add_federation_peer(url="https://b.local", ...)
#   discover_remote_agents()
#   invoke_remote_agent(...)
```

The admin-only stack brings up exactly the surfaces federation needs:

- `mcp-admin` for platform operations
- `mcp-federation` for the ActivityPub-style protocol
- `mcp-platform-gateway` for cross-ecosystem aggregation
- `mcp-memory`, `mcp-content`, `mcp-workflow`, `mcp-vector` for the live
  knowledge surface federation traverses
- `mcp-human-interaction`, `mcp-communication` for human-loop
- `mcp-ecosystem-ui`, `mcp-ui-compose` for tenant UI bridging

No tenant social rooms, no media/vision/voice, no browser automation, no
external integrations — minimum federation-ready footprint.
