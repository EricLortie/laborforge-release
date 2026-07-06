# LaborForge Instances — current inventory & how to reach them

> ⚠️ **This is a point-in-time snapshot (2026-06-22), not a fixed roster.**
> LaborForge is **multi-instance by design** — there is no canonical "set of three."
> The instances below are simply what happened to be running when this was written,
> and the IDs / ports / container counts **will drift**. The platform is built to run
> an arbitrary number of instances:
>
> - **Local:** `lf instance` spins up any number of stacks side by side — each with its
>   own compose project, uniformly offset host ports, isolated volumes, and its own
>   federation identity. Two today; ten tomorrow if you want them.
> - **Federation:** the trust graph can hold **many** peers — any LaborForge instance
>   that serves a signed Instance Card can be recognized. Two links are wired here;
>   the design scales to a mesh.
> - **Cloud:** `prod` is one deployment. Staging, regional, or per-tenant deployments
>   are equally possible and would each be their own instance.
>
> Re-derive the live picture with the commands in [Verifying the current state](#verifying-the-current-state)
> rather than trusting the tables below verbatim.

---

## Current instances (2026-06-22)

| | **dev** | **fed** | **prod** |
|---|---|---|---|
| **Kind** | Local Docker stack | Local Docker stack | Cloud deployment |
| **Where** | This machine | Same machine | GCP VM `laborforge`, Toronto (project `laborforge-499217`) |
| **Public/API entry** | `127.0.0.1:17000` | `127.0.0.1:18000` | `https://laborforge.io` |
| **Containers** | `laborforge-dev-*` (~58 up) | `laborforge-fed-*` (~45 up) | `laborforge-*` (e.g. `laborforge-api-1`) |
| **LLM backbone** | Cloud models (OpenRouter) | **Local Ollama** (free) — `host.docker.internal:11434` | Cloud models |
| **Instance id** | `65d1102a-566f-449f-…` | `325f7668-729e-477f-…` | `ccfcd0c7-cd6f-…` |
| **Code source** | bind-mounts `C:\Dev\Code\laborforge` | **same checkout** | deployed image on the VM |

Both local stacks run from the **one shared checkout**, so editing a module under
`C:\Dev\Code\laborforge\modules\…` changes what *both* `dev` and `fed` run after a
restart. (Worktree-per-instance is a planned option but not the current default.)

**Local host→container port map** (current offsets — `dev` at 17xxx, `fed` at 18xxx):

| Service | dev | fed | container port |
|---|---|---|---|
| API | 17000 | 18000 | 8000 |
| Frontend | 17003 | 18003 | 3000 |
| Postgres | 17432 | 18432 | 5432 |
| Redis | 17379 | 18379 | 6379 |
| ChromaDB | 17001 | 18001 | 8000 |

`dev`'s frontend is also served at `http://laborforge.localhost`.

---

## Federation topology (current)

- **dev ⇄ fed** — mutual `trusted` peers (each holds the other's signed Instance Card
  + Ed25519 key). This is the rig the federation / quota hardening work ran on.
- **dev → prod** — `dev` holds a `trusted` peer row for `laborforge.io`, but **prod
  holds none for the local stacks**: prod's outbound recognition is stateless (a card
  fetch leaves no footprint), so the relationship is one-way and read-safe.
- **prod → (local)** — prod does not reach back into local stacks.

This is *a* configuration, not *the* configuration: a peer is any instance with a
reachable, signed `/api/public/instance` card, and trust is per-row
(`unknown → verified → trusted → blocked`). Adding a fourth or fifth instance to the
mesh is a registration + trust decision, not a code change.

---

## How to interact with each

### Local (`dev` & `fed`) — full control

- **Shell / DB / Python:** `docker exec laborforge-dev-api-1 …` (or `-fed-`). This is the
  primary way to run queries, tests, and one-off scripts.
- **HTTP:** from the host, `127.0.0.1:17000` / `:18000`; from inside another container,
  `host.docker.internal:17000` / `:18000`.
- **Federation A2A:** signed JSON-RPC `POST :PORT/a2a/v1/` (`SendMessage`,
  `ContentSearch`, `ContentRead`, …); instance card at `/api/public/instance`; public
  skills at `/a2a/v1/skills`.
- **External-agent gateway:** `/api/external/tools/execute` with an `lf_ext_` token (the
  dev-only Local Coding Agent integration, `config/local_agent_access.json`).
- **Rebuild / restart:**
  `docker compose -f docker/docker-compose.dev.yml build api && … up -d api worker …`,
  or a quick `docker restart laborforge-<stack>-api-1` to reload bind-mounted code.

### `prod` — public surface + SSH only

- **Public HTTPS:** `laborforge.io` — `/discover`, `/api/public/*`,
  `/api/public/instance`, and the federation `/a2a/v1/` endpoints. Reachable anytime,
  read-mostly.
- **Shell:** `gcloud compute ssh laborforge` (project `laborforge-499217`) → then
  `docker exec laborforge-api-1 …`. There is **no** direct `docker exec` into prod
  without the SSH hop.
- **Authenticated external agent:** provision a least-privilege `ExternalAgentAccess`
  row with `lf agent provision` (scopes `read,agent,workflow`); the token goes in
  gitignored `config/prod_agent_access.json` or `LABORFORGE_PROD_AGENT_TOKEN` and is
  consumed at `/api/external/tools/*`. Provision one before testing prod *as* an
  external agent.

---

## Spinning up more — the `lf instance` model

Local multi-instance is the CLI's job (Go CLI under `cli/`):

```bash
lf instance create <name>     # register a new stack (name, port offset, profile)
lf instance up <name>         # bring it up (add --federated to wire A2A identity)
lf instance ls                # list registered instances
lf instance env <name>        # print its resolved env (ports, BASE_URL, secrets)
lf instance down <name> / rm  # stop / remove
```

Each instance gets a uniform **port offset** (stride 1000) and its own compose project
(`laborforge-<name>-*`), so any number of them coexist without colliding with the
primary stack. The registry persists to `~/.laborforge/instances.json`.

> **Snapshot caveat:** as of writing, `~/.laborforge/instances.json` is empty — the
> running `fed` stack was brought up directly and isn't registered, so `lf instance ls`
> would not list it even though its containers are up. Don't infer the running set from
> the registry alone; cross-check with Docker (below).

---

## Verifying the current state

Because this document is a snapshot, re-derive the live picture instead of trusting it:

```bash
# Running stacks (group by the laborforge-<name>- prefix)
docker ps --format '{{.Names}}  {{.Ports}}' | grep laborforge

# A stack's own identity + its federation peers + trust levels
docker exec laborforge-dev-api-1 python - <<'PY'
import asyncio, httpx
from modules.database import SessionLocal
from modules.models import FederatedPeer
async def card():
    async with httpx.AsyncClient(timeout=10) as c:
        d = (await c.get("http://localhost:8000/api/public/instance")).json()
        print("OWN:", d.get("instance_id") or (d.get("instance") or {}).get("instance_id"))
asyncio.run(card())
db = SessionLocal()
for p in db.query(FederatedPeer).all():
    print("PEER", p.instance_id[:13], p.trust_level)
db.close()
PY
```

Related: [FEDERATION_HARDENING_LOG.md](FEDERATION_HARDENING_LOG.md) (federation/multi-stack
hardening findings), and the `lf instance` concurrent-stacks guide.
