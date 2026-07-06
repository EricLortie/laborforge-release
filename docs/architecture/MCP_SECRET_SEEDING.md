# MCP Shared-Secret Seeding (External Docker MCP Servers)

Pattern for shipping an external MCP server that authenticates LaborForge
agents over shared-secret JWT. Both ends of the trust pair must hold the
same value:

- The **platform-side JWT minter** reads it from
  `MCPServerInstance.secrets` (the JSONB column on the instance row) and
  signs outgoing requests.
- The **external MCP container** reads it from its own env var
  (e.g. `LIMINAL_MCP_AUTH_SECRET`) via compose interpolation.

If the two values diverge, every tool call fails with a JWT signature
error and the platform marks the server degraded. This doc covers the
full seed → store → mint → verify loop.

---

## The four-store contract

| Where the value lives | Who writes | Who reads |
|---|---|---|
| `docker/.secrets.env` (cache file, gitignored) | CLI `ResolveManifestSecrets()` at reset/up time | CLI on subsequent runs (durability across resets) |
| Compose subprocess env | CLI cmd.Env = ApplyManifestSecretsToEnv(...) | Compose interpolation: both the api container and the external MCP container |
| `MCPServerInstance.secrets` (JSONB) | Python seeder `_resolve_external_secrets()` after `docker compose up` brings api healthy | JWT minter `SharedSecretJwtMinter._resolve_signing_secret()` |
| `ecosystem_secrets` (encrypted DB) | Python seeder, same call as above | Discovery filter `is_server_configured()` Pattern 5 |

Three independent stores, one value. The cache file is the CLI's
durability layer (survives DB wipes). The compose env is the at-startup
transport. The instance-secrets JSONB is the JWT minter's read path. The
ecosystem-secrets row is what the discovery filter consults so the
server isn't filtered out.

The Python seeder is the only writer that touches both DB stores; it
populates them in lockstep.

---

## Acquisition methods

Declared on each `required_secrets` entry in
`imports/packages/mcp_servers/<id>/manifest.json`:

```json
"required_secrets": [
  {
    "key": "LIMINAL_AUTH_SECRET",
    "description": "Shared JWT secret for agent authentication",
    "env_var": "LIMINAL_AUTH_SECRET",
    "acquisition_method": "generate"
  }
]
```

| Method | Behaviour |
|---|---|
| `environment` (default) | Seeder reads `os.environ[<env_var>]`. Operator supplies the value via shell, `.env`, or the CLI's resolver. Missing → secret unresolved → discovery filter marks server as missing-credentials. |
| `generate` | CLI mints a fresh URL-safe token on first reset, persists to `docker/.secrets.env`, exports to compose subprocess env. Seeder reads via env, mirrors to ecosystem_secrets + instance.secrets. Subsequent resets reuse the persisted value. Operator can override by setting the env var before reset (operator env wins). |
| `manual` | ecosystem_secrets is the only source; never auto-generate, never read env. Use when an external system (HashiCorp Vault, GCP Secret Manager) provides the value via API and the CLI/env path is inappropriate. |

The `key` field is the manifest's canonical identifier; `env_var` is the
env var name on both the api container and the external MCP container.
They typically match.

---

## How a request flows on a healthy stack

1. Agent in the polygone ecosystem calls a Liminal tool (e.g.
   `liminal_get_perception`).
2. Platform-side MCP client looks up the `MCPServerInstance` for
   `liminal-game` in the polygone ecosystem.
3. `SharedSecretJwtMinter` reads
   `MCPServerInstance.secrets["LIMINAL_AUTH_SECRET"]`, signs a JWT with
   `iss=laborforge-platform`, `aud=liminal-mcp`, `sub=laborforge:tenant:polygone`.
4. Request goes to `http://liminal-mcp:5000/` with `Authorization: Bearer <jwt>`.
5. Liminal container's JwtBearer middleware reads
   `LIMINAL_MCP_AUTH_SECRET` from its env, verifies the signature,
   passes the request through to the tool handler.
6. Tool result returns to the platform; the platform persists the
   `mcp_tool_call_logs` row with success=true, latency, action point
   cost.

---

## How tool surfacing works (discovery filter + jobs)

Even with a populated `instance.secrets`, the discovery filter must
agree the server is configured before tools are surfaced. Six lookup
patterns, in order:

1. Provider credentials (`*_API_KEY` shape)
2. Tool-specific API key
3. Provider `custom_config` (`*_PROJECT_ID`, `*_DOMAIN`)
4. `system:mcp:<key_lower>` system secret
5. `system:<server_namespace>:<key_lower>` system secret
6. **`instance.secrets[<key>]`** — added 2026-05-17. Pattern 6 is the
   defensive backstop for any seed path that writes to instance.secrets
   without mirroring into ecosystem_secrets. Today's seeder writes to
   both, so Pattern 5 catches the value; Pattern 6 is insurance.

Once the filter passes, the tools surface to agents whose **job assignments**
permit the MCP. For Liminal that's `liminal-game-orchestrator` (see
`imports/packages/jobs/liminal-game-orchestrator/job.yaml`) which:

- declares `required_capabilities: [game.control, game.match_management,
  game.observation, game.simulation]`
- declares `mcp_requirements` listing the `liminal-game` definition
- has `seed_installs: [polygone]` so only polygone gets the job
- has `seed_assignments` with `auto_capability_match: true` and
  `min_match_ratio: 0.3` so polygone agents whose capabilities overlap at
  ≥30% get auto-assigned

The four polygone game-* capabilities are declared on `apex`, `edge`,
`grid`, `node`, `prism`, `signal`, `vector`, `vertex`, `void` — the nine
POLYGONE agents. Each receives the job → each receives an
`agent_mcp_permissions` row pointing at the polygone liminal-game
instance → each sees the Liminal tool surface in their tool list.

---

## Capability naming convention

Platform-wide capability tags follow `category.action` shape (see
`imports/packages/platform/system/capability_taxonomy.yaml`). The
liminal-game manifest's `provides_capabilities` is normalised to that
shape:

```
game.control
game.match_management
game.observation
game.simulation
```

These match what the agents declare and what the job's
`required_capabilities` lists. The earlier mixed-noun form
(`gaming` / `simulation` / `agent_control`) was a drift from the
platform convention and never matched any agent's capability list.

---

## Adding a new external MCP server

1. **Build the external container** (separate codebase OK). Expose the
   MCP transport (sse or http), accept JWT bearer auth, document its
   issuer/audience/algorithm choices.

2. **Add a package** at `imports/packages/mcp_servers/<id>/` with
   `manifest.json` + `server.yaml`. Declare:
   - `auth_type: "shared_secret_jwt"`
   - `required_secrets: [{key: ..., env_var: ..., acquisition_method: "generate"}]`
     (or `environment` / `manual` per your operational shape)
   - `provides_capabilities: [<category.action>, ...]`
   - `target_ecosystems: [<slug>, ...]` (or omit for platform-wide)
   - `capability_metadata.auth_config.jwt.{issuer, audience, signing_secret_key, ...}`

3. **Add the compose service** to `docker/docker-compose.dev.yml` with:
   - `environment.<EXTERNAL_VAR>: ${<ENV_VAR>:-<dev-only-fallback>}`
     where `<ENV_VAR>` matches the manifest's `env_var`
   - `profiles: ["<profile>"]` if it should be opt-in

4. **Create a job package** at `imports/packages/jobs/<job-slug>/job.yaml`
   declaring `required_capabilities`, `mcp_requirements` listing your
   definition, `seed_installs` for the tenant(s), `seed_assignments` with
   `auto_capability_match: true`.

5. **Run reset.** On first reset the CLI's `ResolveManifestSecrets()`
   mints the secret if `acquisition_method: generate`, persists to
   `docker/.secrets.env`, exports to compose env. The container starts
   with the value. The api becomes healthy. The seeder reads the env
   var, writes to `ecosystem_secrets` + `instance.secrets`. Tool
   discovery surfaces the tools. Agents with matching capabilities get
   `agent_mcp_permissions` rows.

No code changes required for this flow.

---

## Operator overrides

- **Provide your own secret value** (e.g. matching a peer instance for
  federation tests): set the env var in your shell before
  `lf reset --confirm`. CLI's resolver prefers existing env over file
  over generated.
- **Rotate the secret**: delete `docker/.secrets.env`, then reset.
  CLI mints a fresh value and propagates everywhere. Existing JWTs
  signed with the old value are rejected after rotation; if you're
  running a long-lived peer instance, rotate both sides together.
- **Run against a vault**: set `acquisition_method: "manual"`, populate
  `ecosystem_secrets` via the platform's admin API or a vault sync
  job, run reset.

---

## Files

| Path | Role |
|---|---|
| `imports/packages/mcp_servers/<id>/manifest.json` | Declares `required_secrets` (with `acquisition_method`) and `provides_capabilities`. Single source of truth for the contract. |
| `cli/internal/tools/lifecycle/manifest_secrets.go` | Pre-compose hook: walk manifests, mint/load secrets, persist cache, export to env. |
| `cli/internal/tools/lifecycle/reset.go` | Calls `ResolveManifestSecrets()` and applies the resolved env to every `docker compose up` subprocess. |
| `docker/.secrets.env` | CLI durability cache. Gitignored, 0600. |
| `modules/seed_mcp_definitions.py` | Stores raw `required_secrets` dicts in `capability_metadata.secret_details` during definition seeding. |
| `modules/seed_mcp_instances.py` | `_resolve_external_secrets()` reads env / generates / mirrors to ecosystem_secrets; `_seed_external_docker_mcp_instances()` writes the result to `instance.secrets`. |
| `modules/mcp/auth_minters.py` | `SharedSecretJwtMinter._resolve_signing_secret()` reads from `instance.secrets`. |
| `modules/mcp/tool_discovery.py` | `is_server_configured()` Pattern 5 (ecosystem_secrets) + Pattern 6 (instance.secrets fallback). |
| `imports/packages/jobs/<job>/job.yaml` | Capability-matched tool surfacing. |

## Tests

| Test | Covers |
|---|---|
| `tests/unit/mcp/test_tool_discovery_instance_secrets_fallback.py` | Pattern 6: instance.secrets fallback. |
| `tests/unit/seed/test_resolve_external_secrets.py` | All three acquisition methods. |
| `cli/internal/tools/lifecycle/manifest_secrets_test.go` | CLI resolver: env override, generation, round-trip, ignore non-generate. |

## Historical context

This pattern shipped to close two filter-vs-store contract gaps surfaced
2026-05-17 while validating POLYGONE × Liminal:

1. The discovery filter only consulted `ecosystem_secrets`; the seeder
   only wrote to `instance.secrets`. The instance was fully usable for
   minting tokens but the filter rejected it as unconfigured, hiding
   every Liminal tool from every POLYGONE agent.
2. The dev compose hardcoded `LIMINAL_AUTH_SECRET=<dev-default>` and no
   `acquisition_method: generate` existed, so operators had to manually
   provision the secret in two places to get a working stack.

Today both ends use the same auto-generated value with no operator
setup, and the value survives reset cycles via the CLI cache + the
ecosystem_secrets durability.
