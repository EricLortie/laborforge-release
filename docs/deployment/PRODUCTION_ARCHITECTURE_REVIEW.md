# Production Architecture Review — June 2026

**Scope.** Pre-relaunch review of the production deployment architecture, with emphasis on
tenant scaling, cost, hosting, and security. Grounded in live measurements from the dev
stack (which mirrors the prod compose topology), the actual GCP project state (read-only
inspection), and code-level audit of the deploy tooling, security gates, and scaling
internals. Prod has been offline for months; nothing in it needs to be preserved, which
makes this the cheapest moment for structural changes that will ever exist.

**Verdict.** Keep the current shape — Docker Compose on a single VM is the right
architecture for this stage. Do **not** replatform to Kubernetes or Cloud Run. Three
targeted changes are worth making (one before launch, one at launch, one as documented
triggers), and the relaunch window allows several free wins (region move, disk, tuning
parity) that would cost real migration effort later.

---

## 1. Grounding data

Measured 2026-06-11 on the dev stack (same service topology as prod compose) and the GCP
project (read-only `gcloud`).

### Runtime footprint (dev stack, 60 containers)

| Component | Memory | Notes |
|---|---|---|
| MCP fleet (~44 containers) | **~7.7 GB** | ~174 MB each — near-identical idle Python/FastAPI processes from one shared image |
| worker-low | 2.7 GB | Celery, concurrency 8 (dev-tuned) |
| worker | 1.75 GB | Celery, concurrency 4 (dev-tuned) |
| postgres | 0.83 GB | DB size 2.3 GB after weeks of dev use |
| api | 0.72 GB | Single uvicorn process |
| everything else | ~1.5 GB | beat, chroma, redis, voice, nginx, frontend |
| **Total working set** | **~15–16 GB** | Fits e2-standard-8 (32 GB); does **not** fit 16 GB |

Disk: images 41 GB (34 GB reclaimable), build cache 21.8 GB. The api/worker/beat images
are 4.48 GB each (shared layers); the MCP image is 2.47 GB shared across the fleet.

### GCP state (live)

- VM `laborforge` — us-central1-a, e2-standard-8, **TERMINATED**, static IP, **50 GB pd-standard disk** (undersized and slow for the current stack)
- Global LB intact: static IP, managed cert for the production domain **ACTIVE**
- Firewall: `:80`/`:443` open to `0.0.0.0/0` on the VM tag (direct-to-VM, bypassing the LB); SSH locked to one home IP; LB health-check ranges allowed
- One idle reserved static IP in us-east4 billing ~$7/mo for nothing

### Per-tenant ambient load (from the beat schedule + job system)

- 172 beat entries, ~680 task dispatches/hour platform-wide
- Adding one tenant (ecosystem) adds roughly **~1,400 scheduled task executions/day** and
  **~100–200 ambient LLM calls/day** with zero user activity
- With the background-tier defaults (PR #742), most ambient LLM work runs on the economy
  tier (~4.4× cheaper than the working tier)

---

## 2. Security findings (ordered)

### 2.1 The entire prod security posture hangs on one env var — make it fail-closed

Every dangerous dev convenience gates on string-matching the `ENVIRONMENT` variable, and
the accepted values are inconsistent across modules:

- `modules/api/auth.py` — `AUTH_SECRET` falls back to a hardcoded dev secret unless
  `ENVIRONMENT` says production
- `modules/encryption.py` — `APP_SECRET` (encryption-at-rest for **all stored provider
  keys**) falls back to a hardcoded dev key; accepts `production|prod|live`
- `modules/api/internal_auth.py` — `INTERNAL_SERVICE_JWT_SECRET` falls back to
  `dev-secret-change-in-production`; accepts only the exact string `production`
- `modules/dev/local_auth.py` — the superadmin login bypass requires four gates
  (env=development + local host + sentinel env var + marker file), which is good
  defense-in-depth, but has **no explicit production deny**

If `ENVIRONMENT` is unset or typo'd on the prod VM, the platform boots *looking* healthy
while signing JWTs and encrypting provider keys with publicly-known constants. The compose
`:?required` guards catch missing *secrets*, but nothing asserts the *environment* itself.

**Recommendation (pre-launch, small):** a boot-time production assertion — one module run
at api/worker startup that hard-fails the process if any of: `ENVIRONMENT` is not a
recognized production value while the deployment fingerprint says prod (e.g.
`LABORFORGE_ENV=prod`), any known dev-fallback secret value is active, any required secret
is shorter than 16 bytes, or `SECRETS_PROVIDER=gcp` is configured but the GCP Secret
Manager client fails to import (today it silently falls back —
`modules/providers/secrets/factory.py`). Also add the explicit production deny to
`local_auth._is_enabled()`. This converts "secure iff one env var is right" into
"won't boot unless provably in production mode."

### 2.2 ops-runner: root-equivalent surface behind a single shared secret

`docker/ops_runner/ops_runner.py` mounts the Docker socket, can hold a git deploy key, and
exposes `POST /v1/shell_exec` running arbitrary commands with `shell=True`, authenticated
by one static header secret. It is internal-network only (not port-published), so the
exposure path is SSRF-from-api or a compromised container — but the blast radius is the
host.

**Recommendation:** disable the generic `shell_exec` endpoint in production (keep the
narrow verbs the updater actually needs: git pull, compose build/up, status); require the
shared secret to be ≥32 random bytes (the secrets tool should generate it — see §4); keep
it off the published-ports list permanently.

### 2.3 Tenant isolation is single-layer for almost everything

RLS coverage measured live: **8 tables** have row security (the memory subsystem —
`agent_memories`, scratchpads, links, etc.), while **25+ tenant-scoped tables do not**,
including `conversations`, `content`, `agents`, `tasks`, `summaries`, `files`,
`notifications`, `workflow_executions`. For those, isolation = every query remembering its
ORM `ecosystem_id` filter. One missed filter anywhere in 139 routers = cross-tenant leak.

This is acceptable to relaunch with (no tenants yet), but it is **the** gap between
"multi-tenant by convention" and "multi-tenant by enforcement," and it matters directly
for the public-infrastructure/compliance trajectory (PIPEDA-grade data residency and
isolation claims want a database-level enforcement story).

**Recommendation (post-launch roadmap, phased):** extend the proven memory-RLS pattern
(ORM filter + RLS policy + fail-closed no-tenant-context) to the highest-sensitivity
tables first: `conversations`/`messages`, `content`, `files`, `summaries`. Each phase is a
migration + the session-role plumbing that already exists (`laborforge_app` vs
`laborforge_admin`).

### 2.4 Smaller items

- **Firewall:** remove the direct-to-VM `0.0.0.0/0 :80/:443` rules (the `:443` rule is
  dead weight — prod nginx only listens on 80) and let ingress flow through the LB ranges
  already allowed. Eliminates the TLS-bypass path and halves the ingress surface.
- **External tools gateway** (`/api/external/tools/execute`): verify per-tool scope
  enforcement against the token's allowed-tools before execution; the review could not
  confirm it is checked at the execution boundary.
- **Federation request signing:** 5-minute replay window with no nonce dedup. Fine for
  launch; add nonce tracking when federation traffic becomes real.
- **Secrets at rest:** prod secrets live in `docker/.env` on the VM disk. Acceptable for a
  single-VM launch (chmod 600, exclude from backups); the GCP Secret Manager provider
  already exists in code when the dependency is installed — wire it when there are real
  tenants.

---

## 3. Scaling findings

### 3.1 The 47-MCP-container topology is the structural tax

~7.7 GB of RAM for ~44 nearly-identical idle processes, ~44 extra SQLAlchemy engines that
can each open connections against Postgres, 44 log streams, and a compose file where every
service repeats its config by hand (the dev file uses YAML anchors; prod doesn't, and that
divergence has already caused config-drift bugs before).

Consolidation is **highly feasible and cheap** (verified at code level):

- Each container already selects its server via `MCP_SERVER` env var through one shared
  entrypoint (`modules/mcp_servers/_framework/mcp_entrypoint.py`); the base framework has
  no global state that prevents co-hosting; no MCP server needs process isolation
  (no privileged ops, shared requirements.txt, API-wrapper-thin)
- Discovery is fully config-driven: instance URLs live in the
  `mcp_server_instances` table seeded by `modules/seed_mcp_instances.py` — pooling is a
  URL change, not a client change
- The Node `mcp-runtime` gateway already proves the multiplex pattern in this codebase

The change: teach the entrypoint to accept `MCP_SERVERS` (a list) and mount each server's
app on a path prefix (~200 lines), update the instance seeder to emit pooled URLs, and
collapse the compose to 4–6 pool containers (e.g. core / content / social / infra /
admin). Expected effect: **–~6 GB RAM, –40 containers, DB connection budget back to sane,
faster cold start and rebuild**. Failure isolation coarsens from per-server to per-pool,
which is acceptable — today's per-server isolation mostly isolates identical idle copies
of the same code.

### 3.2 Prod tuning is stale relative to what dev already learned

These are parity fixes, not designs:

| Setting | Prod today | Should be | Why |
|---|---|---|---|
| API workers | 1 uvicorn process (no `--workers`) | `--workers 4` | One core serves all HTTP+SSE; no crash resilience |
| Postgres `max_connections` | 200 default | 350+ **or** pgbouncer (moot if MCP consolidated) | api+workers alone ≈ 300 worst case |
| worker / worker-low concurrency | 2 / 2 | 4 / 8 | dev raised these to fix low-queue starvation (June tuning) |
| Chroma in prod | present | drop | prod default vector store is pgvector; one less stateful service |
| Boot disk | 50 GB pd-standard | 150 GB pd-balanced | image set + build cache alone exceed 50 GB |

### 3.3 What actually limits tenant count on one VM

Ambient agent work is I/O-bound on LLM calls, not CPU — so the realistic ceilings are
(in order): worker throughput (4 → 12 concurrency after parity fixes), Postgres
connections (fixed by consolidation), provider rate limits, and only then VM CPU/RAM.
A tuned e2-standard-8 should comfortably carry **dozens of tenants** of ambient load; the
marginal cost of a tenant is almost purely LLM spend.

Multi-VM is **not** launch-relevant and has real prerequisites (celery-beat is a
singleton, SSE streams need LB affinity, in-memory caches assume one api process, file
uploads already solved via GCS). Documented as triggers in §5.

---

## 4. Deploy tooling gaps (from the readiness audit, summarized)

The `lf` GCP tooling (`cli/internal/tools/cloud/gcp/`) works but predates current reality:

1. Default instance name `laborforge-prod` ≠ actual VM `laborforge` — defaults would
   **create a second VM**; pass the name explicitly or fix the default
2. `gcp_configure_secrets` generates 7 secrets; prod compose now hard-requires ~10 — it
   doesn't know about `AUTH_SECRET`, `PGVECTOR_PASSWORD`, `CLOUD_OPS_RUNNER_SHARED_SECRET`
3. The deploy flow has **no code-sync or image-build step** (start VM → secrets → migrate →
   seed); pull+build is manual SSH or ops-runner — and the full source build of the image
   set on a pd-standard disk will be the long pole of the relaunch
4. `docker/env.template` doesn't document the `CLOUD_OPS_*` family at all

Each is a small Go/template change; (1) and (2) should be fixed before the next deploy is
attempted, or worked around knowingly.

---

## 5. Cost model

### Infrastructure floor (24/7)

| Item | $/mo (approx) |
|---|---|
| e2-standard-8 us-central1 (sustained-use) | ~137–195 |
| 150 GB pd-balanced | ~17 |
| Global LB + forwarding rules + static IPs | ~25 |
| Egress (low traffic) | ~5–15 |
| **Floor** | **~$185–250/mo** |

Immediate housekeeping: delete the idle us-east4 reserved IP (~$7/mo for nothing). If MCP
consolidation lands, the stack fits an e2-standard-4 / e2-highmem-4 (–$70–100/mo) — worth
taking only after the consolidation has soaked.

A note on posture: the VM has been kept TERMINATED between uses, which is the correct
cost behavior for a stack with no tenants — compute billing stops, only disk (~$2–17/mo)
and LB/IP reservations continue.

### Per-tenant marginal cost

Infra cost is a step function (one VM until saturation); the marginal cost of a tenant is
LLM spend. At ~100–200 ambient calls/day with background-tier defaults, an idle tenant
costs roughly **$1–5/mo** in inference; content-heavy cadences (publishing, research
cycles, summarization backfills) dominate beyond that and scale with configuration, not
headcount. This is the lever the model-tier work (#737/#738/#740/#742) was built to
control — tier assignments in job YAML are now the tenant cost-tuning surface.

### Scaling ladder with explicit triggers (do nothing until a trigger fires)

| Trigger | Move | New cost |
|---|---|---|
| First tenant whose data must survive a VM loss | Postgres → Cloud SQL (PITR, backups); Redis → Memorystore | +$60–150/mo |
| Sustained worker saturation or >50 tenants | Second app VM behind the LB: sticky SSE, beat leader-lock, pgbouncer | +~$140/mo |
| Real multi-region / compliance contracts | Revisit GKE / managed runtime | step change |

---

## 6. Hosting & sovereignty

The VM is in **us-central1 (Iowa)**. The platform's strategic trajectory (Canadian public
infrastructure, PIPEDA/ITSG-33 alignment, data residency) wants Canadian regions:
`northamerica-northeast1` (Montréal) or `northamerica-northeast2` (Toronto). Both offer
e2-standard-8 at ~5–10% above us-central1 pricing; both are full-service for everything
this stack uses (GCE, GCS, Cloud SQL later).

**Recommendation:** since prod is being rebuilt from scratch anyway, **relaunch in a
Canadian region**. The global LB and managed cert are region-independent; the work is
"create the VM there instead of here" plus a backend-group swap — near-zero incremental
effort now, a real migration project later. Move the GCS bucket default location at the
same time (data residency follows storage, not just compute).

---

## 7. Rearchitecture stance — what to do and what to refuse

**Refuse (for now):**
- **Kubernetes/GKE** — 3-node cost floor, operational surface the team doesn't need, and
  nothing in the current bottleneck list that k8s fixes
- **Cloud Run / serverless decomposition** — SSE streaming, Celery long-runners, and beat
  scheduling all fight the model; 50 services × cold starts is a worse ops story than one VM
- **Microservice split of the API** — the monolith + MCP-sidecar shape is correct for the
  team size and the multi-tenant-by-config product

**Do:**

1. **Pre-launch (small, high leverage):** production boot assertion (§2.1) +
   ops-runner `shell_exec` disabled in prod (§2.2) + deploy-tooling fixes (§4) + prod
   compose parity (§3.2 table) + firewall tightening (§2.4)
2. **At launch (free now, expensive later):** Canadian region + 150 GB pd-balanced disk +
   GCS bucket residency (§6); delete the idle reserved IP
3. **First structural change after launch (or during, if the soak window allows):** MCP
   consolidation 47 → 4–6 pools (§3.1) — the single biggest simplification available,
   ~200 lines of code plus config
4. **Documented triggers, no action now:** Cloud SQL/Memorystore on first
   can't-lose-it tenant; second VM playbook; RLS extension to conversations/content/files
   as the tenant-trust roadmap (§2.3)

---

## 8. Launch-blocking checklist (condensed)

- [ ] Fix or work around CLI instance-name default (`laborforge` not `laborforge-prod`)
- [ ] Resize disk to 150 GB before pulling/building
- [ ] Secrets: run the tool, then hand-set `AUTH_SECRET`, `PGVECTOR_PASSWORD`,
      `CLOUD_OPS_RUNNER_SHARED_SECRET` (or extend the tool first)
- [ ] `ENVIRONMENT=production` + boot assertion in place
- [ ] Refresh `config/api_keys.yaml` on the VM (seed-time-only; current seed expects the
      openrouter-primary provider set); confirm provider credits **before** seeding —
      prod seed runs agent onboarding unconditionally
- [ ] Fresh volumes (`down -v`) so Postgres first-boot creates RLS roles with prod passwords
- [ ] `alembic upgrade head` (single head verified: 180 migrations, no fork)
- [ ] Seed `SEED_PROFILE=prod_launch`, branding image-gen off
- [ ] No-LLM smoke suite green; LB backend healthy; domain serves
- [ ] Firewall: drop direct `:80/:443`-to-world rules
- [ ] Delete idle us-east4 reserved IP
