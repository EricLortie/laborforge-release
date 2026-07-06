# MCP Server Auth Types

How LaborForge authenticates to external MCP servers. This is the
**platform-generic mechanism** that any tenant integration can adopt by
declaring two manifest fields — no per-tenant Python.

## Why this exists

Tenants want to ship MCP servers (their own service, or a third-party
service they curate) that LaborForge agents call. The platform needs to
prove to that server which tenant + which agent is calling, in a way the
server can verify cheaply. Different services expect different
credential shapes, so we have a small taxonomy plus a registry of
"minters" that build the right HTTP headers for each shape.

The platform code path is one dispatch — adding a new auth type means
registering one new minter. Each tenant declares which auth type they
need in their MCP server manifest.

## Auth-type taxonomy

| `auth_type`         | When to use | Headers emitted | Config block |
|---------------------|-------------|-----------------|--------------|
| `none` / `static`   | Server enforces auth out-of-band (network policy, mTLS at the proxy), or it's an internal platform server | _none_ | _none_ |
| `oauth`             | Server speaks OAuth2 and the platform has gone through the authorization flow with it | `Authorization: Bearer <access_token>` | (handled by the OAuth subsystem) |
| `shared_secret_jwt` | Server verifies HS256/384/512 JWTs signed with a symmetric secret known to both sides. The recommended default for tenant-owned external services | `Authorization: Bearer <jwt>` | `auth_config.jwt` |
| `api_key`           | **Alias for `shared_secret_jwt`** kept for legacy manifests; prefer the explicit name | (same) | (same) |

When you need a new shape (per-request HMAC, static `X-API-Key`, mTLS
client cert reference, …) add a minter class to
`modules/mcp/auth_minters.py`, register it in `_MINTERS`, document it
here. The rest of the platform won't change.

## Shared-secret JWT contract

This is the path POLYGONE × The Liminal uses (the reference Level-1
external integration), and it's the path future tenant integrations
should default to.

### What you declare in the manifest

```yaml
# imports/packages/mcp_servers/<your-server>/server.yaml

auth_type: shared_secret_jwt

capability_metadata:
  mcp_connection:
    url: "http://your-service:5000"
    transport: http
    timeout: 30

  auth_config:
    jwt:
      issuer: laborforge-platform                    # required → JWT `iss`
      audience: your-service                         # required → JWT `aud`
      algorithm: HS256                               # default HS256 (HS384/HS512 also OK)
      lifetime_seconds: 300                          # default 300; per-call mint, no caching
      signing_secret_key: YOUR_SERVICE_AUTH_SECRET   # secret name in `required_secrets`
      sub_template: "laborforge:tenant:{ecosystem_slug}"  # default; {ecosystem_slug} substitutes
      scopes: [your.read, your.write]                # optional → JWT `scopes` claim

  allowed_ecosystems: [tenant-slug, admin]

  required_secrets:
    - name: YOUR_SERVICE_AUTH_SECRET
      env_var: YOUR_SERVICE_AUTH_SECRET
      description: "Shared HS256 signing secret"
      required: true
      acquisition_method: environment
```

### What the platform does at seed time

The API container reads `YOUR_SERVICE_AUTH_SECRET` from its environment
and stores it on the `MCPServerInstance.secrets` JSONB column. To make
that env var available, add it to the api container's `environment:` in
`docker/docker-compose.dev.yml`:

```yaml
- YOUR_SERVICE_AUTH_SECRET=${YOUR_SERVICE_AUTH_SECRET:-laborforge-yourservice-dev-secret-change-in-prod}
```

The same fallback should be reused on the upstream service so both
sides agree in dev without operator setup. Real deployments override
via `.env` on both ends.

### What the platform sends per call

Every outbound MCP HTTP/SSE request to that server now carries:

```
Authorization: Bearer <jwt>
```

Where the JWT payload is:

```json
{
  "iss": "laborforge-platform",
  "aud": "your-service",
  "sub": "laborforge:tenant:<ecosystem_slug>",
  "tenant": "<ecosystem_slug>",
  "scopes": ["your.read", "your.write"],
  "iat": 1715456789,
  "exp": 1715457089
}
```

The token is minted per call (HS256 sign is sub-millisecond), not
cached. Lifetime is short so a leaked token has a small blast radius.

### What the upstream service must do

Verify the JWT with the same secret and check:
- `iss == "laborforge-platform"`
- `aud == "<your audience>"`
- `exp > now`

Optionally use the `tenant` claim to scope rate limits / data access.
Use `scopes` to gate operator-only vs agent-facing tools.

For The Liminal's reference implementation see
`hovergame/docs/INTEGRATION_FOR_LABORFORGE.md` (env vars
`LIMINAL_MCP_AUTH_*`). The exact `iss` / `aud` strings are negotiated
out-of-band — pick stable names and document them on both sides.

## What's NOT included yet

- **Agent-level identity in `sub`.** Today the `sub` claim names the
  tenant (`laborforge:tenant:<slug>`), not the calling agent. The MCP
  client call site doesn't currently propagate agent identity into
  `get_mcp_auth_headers`. When that plumbing lands, `sub_template` will
  gain `{agent_slug}` and tenant servers can rate-limit per agent. Until
  then, use the `tenant` claim and lean on LaborForge's own per-agent
  rate limits.
- **Token caching.** Per-call mint is fine for HS256 (cheap) but if we
  later support RS256 with HSM-backed keys, the minter abstraction is
  the right place to add per-instance token caching. Not needed yet.
- **`X-API-Key` static-header path.** Some third-party MCP servers want
  a raw API key in a header. Easy to add — new `StaticApiKeyMinter`
  reading `auth_config.api_key.{header_name, secret_key}`. Add it when
  there's a concrete consumer.

## Candidate integrations on the roadmap

This pattern is designed so each of these can land **without platform
code changes** — just a manifest + a secret in the api container env.
Listed here as the test set we'll validate the mechanism against:

1. **POLYGONE × The Liminal** — landed alongside this doc. Reference
   implementation.
2. **Sonder × voice-archive** *(planned)* — Sonder's external audio
   archive MCP. `audience: sonder-voice-archive`,
   `required_secrets.SONDER_AUTH_SECRET`. Validates the pattern with a
   second tenant on the same platform code.
3. **Athenaeum × research-archive** *(planned)* — Athenaeum's external
   document archive. `audience: athenaeum-research-archive`. Validates
   that two tenants can each ship an integration in the same release
   without code conflicts.
4. **Hipster Energy Club × civic-data** *(speculative)* — exposing a
   community data service via MCP. Tests the pattern against a more
   public/anonymous service surface where scope claims matter most.

If any of these turn out to need an auth shape we don't already cover,
that's the signal to add a new minter — and the new minter should be
generic enough that the next four tenants can use it without
modification.

## Files

- `modules/mcp/auth_minters.py` — minter registry + `SharedSecretJwtMinter`
- `modules/mcp/client_manager.py` — `get_mcp_auth_headers` dispatches via the registry
- `imports/packages/mcp_servers/liminal-game/server.yaml` — reference manifest
- `docker/docker-compose.dev.yml` — `LIMINAL_AUTH_SECRET` on api container
- `tests/unit/mcp/test_auth_minters.py` — coverage
