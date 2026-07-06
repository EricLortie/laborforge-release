# Tenant External Integration

How a tenant ecosystem integrates an external system its agents drive, with inline UI rendering in chat — **without writing any platform code**.

> Reference implementation: **POLYGONE × The Liminal**. Tenant artifacts live under `imports/packages/platform/ecosystems/polygone/ui-assets/` and in the [APEX agent manifest](../../imports/packages/agents/apex/manifest.json). Zero POLYGONE code in the platform tree.

## The model

Tenants ship **data**. The platform ships **mechanism**. Three pieces, generic across every tenant:

| Concern | Platform mechanism | Tenant input |
|---|---|---|
| External tool access | Existing MCP server packages + `liminal-game`-style external server registration | YAML/JSON manifest under `imports/packages/mcp_servers/<external-name>/` |
| Inline UI rendering | Platform `ecosystem-ui` MCP server serves `ui://ecosystem-ui/<slug>/<component>` from filesystem | HTML / Remote-DOM files under `imports/packages/platform/ecosystems/<slug>/ui-assets/` |
| Tool result → UI binding | Frontend post-processor reads agent's `ui_components.triggers` and synthesizes `_meta.ui` for matching tool calls | Declaration in agent manifest's `ui_components` |

No platform release per tenant. New tenants follow the recipe with their own slug, their own assets, their own manifest declarations.

## The three levels (unchanged)

| Level | Example | Scope |
|---|---|---|
| **L1** Tenant-managed external service | POLYGONE owns The Liminal | External MCP server + tenant UI assets + agent manifest declarations |
| **L2** Tenant-curated platform service | POLYGONE skins `vm_provisioning` for game servers | Tenant UI assets + agent manifest declarations only |
| **L3** Platform-universal tool | `memory`, `social`, `content` | Platform-shipped assets; tenants inherit |

## Architecture in one diagram

```
   Tenant agent (e.g. APEX in POLYGONE)
                │
                │ calls external MCP tool directly
                ▼
   liminal-game MCP server (external, hovergame repo)
                │
                │ returns raw JSON
                ▼
   Frontend chat surface receives tool result
                │
                ▼
   MessageRenderer reads agent's ui_components.triggers
                │
                │ trigger matches (mcp_server=liminal-game, tool_name=GetSimulationSurface)
                ▼
   Synthesizes _meta.ui.resourceUri = ui://ecosystem-ui/polygone/simulation-surface
                │
                ▼
   UIResourceRenderer fetches resource through MCP client session
                │
                ▼
   ecosystem-ui server serves
   imports/packages/platform/ecosystems/polygone/ui-assets/simulation-surface.html
                │
                ▼
   Sandboxed iframe renders inline alongside the JSON
```

The same `ecosystem-ui` server, the same `MessageRenderer`, the same `UIResourceRenderer`. POLYGONE only contributes the HTML file + the manifest declaration.

## Recipe — 4 steps

### 1. Register the external MCP server (if any)

Same as before for L1 integrations: drop a server package under `imports/packages/mcp_servers/<external-name>/` with `manifest.json` + `server.yaml` declaring transport, auth, target ecosystems, and tool surface. Example: [`imports/packages/mcp_servers/liminal-game/`](../../imports/packages/mcp_servers/liminal-game/). L2 (platform service skinning) and L3 (universal tool) skip this step.

**Authentication** (also tenant-agnostic): the recommended path for tenant-owned external services is shared-secret JWT — declare `auth_type: shared_secret_jwt` plus an `auth_config.jwt` block + a single entry in `required_secrets`, and the platform mints HS256 JWTs per outbound call with no per-tenant Python. The shared secret needs to land on the api container's env (one line in `docker/docker-compose.dev.yml`) so seed can read it into the instance row. Full manifest contract, claims contract, and the candidate-integration roadmap are in [MCP_AUTH_TYPES.md](MCP_AUTH_TYPES.md).

**Local-dev auto-install** (optional, tenant-agnostic): if the external MCP server lives in a sibling git repo that should be cloned + built as part of `lf reset --install-external-deps`, declare it in the package manifest's `external_repo` block:

```json
"external_repo": {
  "url": "https://github.com/your-org/your-external-mcp.git",
  "branch": "main",
  "target_dir": "../your-external-mcp",
  "post_clone_commands": [],
  "auto_install": true
}
```

The platform's `mcp_external_deps` CLI tool scans every MCP server package's manifest for this block and (when `auto_install: true`) clones the repo to `target_dir` (relative to the laborforge repo root). Post-clone commands run inside the cloned directory — useful for `pip install -r requirements.txt`, `dotnet build`, etc. Existing examples: [`davinci-resolve`](../../imports/packages/mcp_servers/davinci-resolve/manifest.json), [`obs-studio`](../../imports/packages/mcp_servers/obs-studio/manifest.json), [`liminal-game`](../../imports/packages/mcp_servers/liminal-game/manifest.json).

For production-only servers (third-party Docker images, hosted SaaS) leave `external_repo` out of the manifest — the local-dev clone is purely for sibling-repo development workflows. The Docker compose file for dev can still reference the cloned path via a `build.context` directive so the gaming-style profile builds from the cloned source.

### 2. Drop UI assets into your ecosystem package

Place self-contained HTML or Remote-DOM files at:

```
imports/packages/platform/ecosystems/<your-slug>/ui-assets/<component-name>.html
imports/packages/platform/ecosystems/<your-slug>/ui-assets/<component-name>.js   ← Remote-DOM
```

Each file becomes available at `ui://ecosystem-ui/<your-slug>/<component-name>` automatically — no registration, no code path, no platform release.

**Authoring conventions:**

- Self-contained: no external CDN, no external fonts (sandboxed iframe).
- Use `var(--mcp-*)` CSS vars for host theme; layer tenant brand variables on top.
- Hook the MCP Apps SDK that the framework auto-injects: `window.mcpApp.ontoolresult = render` for incoming data, `window.mcpApp.updateModelContext` for outbound actions.
- Handle the upstream `success: false` envelopes explicitly (graceful "not connected" states are better than crashes).

Example file structure for POLYGONE:

```
imports/packages/platform/ecosystems/polygone/ui-assets/
├── simulation-surface.html
├── event-feed.html
└── topology-overview.html
```

Files committed in the tenant's package directory are seeded as the default UI surface for that ecosystem. Agents can also create / update / delete assets at runtime via the `ecosystem-ui` MCP server's CRUD tools — same filesystem, same URIs.

### 3. Declare the trigger in your agent manifest

In each agent that should render these UIs, declare `ui_components` with a `triggers.tool_results_matching` block that names the external tool whose output the component renders:

```json
"required_mcp_servers": [
  "content", "memory", "social",
  "liminal-game",
  "ecosystem-ui"
],
"ui_components": [
  {
    "name": "simulation-surface",
    "description": "Live simulation dashboard for The Liminal matches.",
    "mcp_server": "ecosystem-ui",
    "resource_uri": "ui://ecosystem-ui/polygone/simulation-surface",
    "mime_type": "text/html",
    "surfaces": ["chat"],
    "triggers": {
      "tool_results_matching": {
        "mcp_server": "liminal-game",
        "tool_name": "GetSimulationSurface"
      }
    }
  }
],
"ui_action_policy": {
  "allow_tool_calls": [
    "GetSimulationSurface", "GetEventFeed", "GetTopology"
  ],
  "allow_prompts": true,
  "require_confirmation": [],
  "allow_synthetic_turns": true
}
```

What this gives you:

- **Automatic binding**: when the agent calls `liminal-game.GetSimulationSurface`, the platform post-processor synthesizes `_meta.ui.resourceUri = ui://ecosystem-ui/polygone/simulation-surface` and the chat surface renders the asset inline alongside the JSON.
- **Resource gate**: the chat surface refuses to render `ui://` URIs that aren't declared in this list (security closure from PR #207).
- **Dispatch policy gate**: actions emitted by the rendered UI (buttons, form submits) are gated against `ui_action_policy.allow_tool_calls`.

The `triggers` block is optional. Components without a trigger can still be rendered explicitly by tools that emit their own `_meta.ui`, or by agent skills that synthesize one.

### 4. (Optional) Coordinate with the external service

If the external system is in a separate repo (Liminal in hovergame is), drop a coordination doc into that repo so its maintainer can standardize on the contract. Reference: [`LABORFORGE_INTEGRATION_REQUIREMENTS.md` in hovergame](https://github.com/hovergame/liminal/blob/main/LABORFORGE_INTEGRATION_REQUIREMENTS.md) (9 numbered asks R1–R9 covering envelopes, schemas, native `_meta.ui` emission, scoped auth, etc.). Asks landing on the external side make the renderers thinner; nothing in this recipe depends on them.

## Authoring UI at runtime

Agents (or operators) can author UI assets directly using the `ecosystem-ui` MCP server's tools — no manifest change, no platform release, no code commit. The CRUD surface:

| Tool | Purpose |
|---|---|
| `list_ui_assets()` | Discover what UI assets the calling ecosystem already has |
| `get_ui_asset(component_name)` | Inspect existing markup before authoring something similar |
| `create_ui_asset(component_name, content, mime_type?)` | Add a new asset (refuses to overwrite) |
| `update_ui_asset(component_name, content, mime_type?)` | Replace an existing asset |
| `delete_ui_asset(component_name)` | Remove an asset (idempotent) |

The ecosystem boundary is enforced from the MCP call's `ecosystem_id`: tools only operate on the calling tenant's `ui-assets/` directory. Cross-tenant access (e.g., Sonder reading POLYGONE's assets) is refused.

Once an asset exists, an agent can declare a binding by updating its own `ui_components` block — there is no separate "register" step. The platform reads `ui_components` from the agent's `settings.ui_surface` (populated at seed time from the manifest) on every chat turn.

## Security & performance

- **Tenant boundary** is enforced at the asset-server tool level (every call resolves the caller's ecosystem from MCP context, refuses cross-tenant writes) and at the URI resolver level (filenames slug-validated, no path traversal escapes the `ui-assets/` dir).
- **Sandboxing**: every `ui://` resource renders in a sandboxed iframe via `UIResourceRenderer`. Remote-DOM components run in a Worker-in-iframe with the `laborforgeMuiLibrary` allowlist enforcing what host components can be instantiated. No host-scope JS execution.
- **Resource gate**: the chat refuses to fetch `ui://` URIs the calling agent didn't declare in `ui_components`. Even if a tool emits a `_meta.ui` pointing at an undeclared URI, it shows a "blocked by policy" placeholder.
- **Action gate**: actions emitted by the rendered UI (buttons, form submits) consult `ui_action_policy`. Tool calls not in `allow_tool_calls` show a reason via toast, never reach `sendMessage`.
- **Asset size cap**: 512 KiB per asset. Larger UIs should be served as `text/uri-list` to external resources rather than inline.
- **Cache**: UI resources are cached per-URI on the frontend (`mcpResourceClient`). Author-authored updates invalidate the cache via the existing MCP resource-change notification path.

## Open architectural questions

Carry these forward as separate PRs when they become priority:

1. **Object-storage-backed assets**: filesystem works for dev/staging and small prod; large tenants will want S3/GCS backing for `ui-assets/` with the same URI scheme. Resolver becomes pluggable.
2. **Cross-tenant `ui://` references with explicit grants**: today each tenant owns its namespace. Federation use cases (Sonder-hosted renderer used by Athenaeum) need a grant model.
3. **Versioning / preview**: today the live asset is the served asset. A staged-preview / canary flow would help agents iterate without breaking production renders.
4. **WebMCP / external-agent surface enforcement**: today `ui_components` gates apply to in-platform chat; the WebMCP browser surface has its own model.

## Checklist for a new tenant integration

```
External system exposes MCP tools (precondition)? — yes for L1, n/a for L2/L3

[ ] Register external MCP server (L1 only):
    [ ] imports/packages/mcp_servers/<external-name>/manifest.json
    [ ] imports/packages/mcp_servers/<external-name>/server.yaml
    [ ] target_ecosystems declared
    [ ] auth_type + auth_config.jwt block (see MCP_AUTH_TYPES.md) for tenant-owned services
    [ ] required_secrets entry naming the shared signing secret
    [ ] api container env in docker-compose.dev.yml carries the same secret name
    [ ] (optional) external_repo block for sibling-repo local-dev auto-install
    [ ] (optional) docker compose entry under a named profile if dev uses a built container

[ ] Drop UI assets:
    [ ] imports/packages/platform/ecosystems/<your-slug>/ui-assets/<component>.html
    [ ] Files use mcp-* CSS vars + window.mcpApp.ontoolresult
    [ ] Each file handles upstream error / unavailable envelope

[ ] Update one or more agent manifests:
    [ ] required_mcp_servers includes external + ecosystem-ui
    [ ] ui_components declares each renderer with triggers.tool_results_matching
    [ ] ui_action_policy whitelists the tools the agent + UI can dispatch

[ ] (Optional) Drop coordination doc in external repo

[ ] No Python committed under modules/ for this tenant
[ ] No tenant slug appears in platform code or docs (other than as an example)
[ ] Tests:
    [ ] Catalog consistency: declared resource_uris resolve to files on disk
    [ ] Trigger resolver: agent's triggers match the external tool's signatures
```

The "no Python committed" line is the architectural contract. Tenant-specific platform code is a scalability bug.
