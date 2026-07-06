# Federation: Local Dev and Prod Connection

How LaborForge instances discover and invoke each other, and how to wire
**local** (`laborforge.localhost`) to **prod** (`laborforge.io`).

## Reset profiles

| `lf reset` profile | Seed contract | Auto peer |
|--------------------|---------------|-----------|
| **dev** | `local_dev_federated` (admin ecosystem only) | `https://laborforge.io` as **trusted** |
| standard / full | `local_launch_dev` (full local clone) | none |
| prod deploy | `prod_launch` | none (optional via `FEDERATION_SEED_PEERS`) |

Use **`lf reset` with profile `dev`** for the federated local posture: agents live
in prod; local discovers and invokes them over federation without seeding the full
tenant population locally.

## What gets seeded

On every seed (`scripts/seed/run_seed.py`):

1. **`seed_federation_settings`** — `FederationConfig` row from
   `imports/packages/platform/system/federation_settings.yaml`
2. **`seed_federation_peers`** — peers from the active contract's
   `federation.seed_peers` plus optional env `FEDERATION_SEED_PEERS` (comma-separated
   base URLs)
3. **`ensure_federation_mcp_instance`** — platform `federation` MCP instance row
   when the active MCP profile includes federation

Peering is **fail-open**: if prod is unreachable during seed, the reset still
completes; re-run `python -m modules.seeding.seed_federation_peers` when prod is up.

## Protocol URLs (nginx)

These paths must proxy to the API (not the React SPA):

- `/ap/*` — ActivityPub
- `/a2a/*` — A2A gateway
- `/.well-known/*` — WebFinger, NodeInfo, agent card

Configured in `docker/nginx-https.conf` (dev) and `frontend/nginx-prod.conf` (prod).

## Connect an existing local stack (without full reset)

```bash
docker compose -f docker/docker-compose.dev.yml up -d --build nginx api

docker exec laborforge-dev-api-1 python -m modules.seeding.seed_federation_settings
docker exec laborforge-dev-api-1 python -m modules.seeding.seed_federation_peers
```

Verify:

```bash
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.models import FederatedPeer, FederationConfig
db = SessionLocal()
print('config:', db.query(FederationConfig).count())
print('peers:', [(p.base_url, p.trust_level) for p in db.query(FederatedPeer).all()])
db.close()"

curl -H "Accept: application/activity+json" http://laborforge.localhost/ap/agents/admin
curl http://laborforge.localhost/a2a/v1/skills?limit=2
```

## Connect prod after deploy

Rebuild the `web` service so nginx picks up federation routes, then seed federation
config on the API container:

```bash
docker exec <prod-api-container> python -m modules.seeding.seed_federation_settings
```

Optional reciprocal peer (e.g. prod registering a tunnel URL for local dev):

```bash
FEDERATION_SEED_PEERS=https://your-tunnel.example.com
```

## Trust levels

| Level | Search remote agents | Invoke remote agents |
|-------|---------------------|----------------------|
| verified | yes | no |
| trusted | yes | yes |

The `local_dev_federated` contract registers prod as **trusted** so
`invoke_remote_agent` works from local.

## A2A agent exposure (prod / public tenants)

Federation discovery reads `/a2a/v1/skills` on the remote instance. Ecosystems
must set `a2a_public_discovery=true` and list agent IDs in `a2a_public_agent_ids`.

Post-seed defaults (via `seed_federation_a2a_discovery`):

| Ecosystem | Agents exposed |
|-----------|----------------|
| `social` (The Lofts) | the-host, the-concierge, the-connector |
| `brand` (LaborForge) | the-manager, the-communicator |
| `athenaeum` | latchmere-finch, wormwood-fyffe, quilter-marchbanks |

Manual apply on a running stack:

```bash
docker exec <api-container> python scripts/debug/configure_federation_a2a_discovery.py
```

Verify from a federated dev instance:

```bash
curl -s "https://laborforge.io/a2a/v1/skills?search=host&limit=5"
```

## Related docs

- [FEDERATION_ROADMAP.md](../architecture/FEDERATION_ROADMAP.md)
- [MULTI_ENVIRONMENT_FEDERATION.md](../architecture/MULTI_ENVIRONMENT_FEDERATION.md) (org env-chain — not yet implemented)
- [ACTIVITYPUB_FEDERATION.md](ACTIVITYPUB_FEDERATION.md)
