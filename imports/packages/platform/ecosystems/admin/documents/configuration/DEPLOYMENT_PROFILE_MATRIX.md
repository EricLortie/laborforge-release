# Deployment Profile Matrix

> **Status: v1 / first pass.** This captures the deployment archetypes that exist
> in the CLI today (`cli/internal/tools/lifecycle/reset_options.go`) and maps them
> to the capability axes that distinguish them. It is deliberately a *starting
> point* — see "Known gaps" at the end for what it does not yet capture.

## How to read this

LaborForge is a **monolithic engine, not modular code**. Every profile boots the
same platform — the full service graph, API surface, and migration set all load
regardless of which profile you pick. A "profile" therefore is **not a subset of
the code**; it is a point along four independent levers:

1. **Infra weight** — which MCP server *containers* actually start.
2. **Population** — which ecosystems / agents / jobs / substrate get *seeded*.
3. **Feature gates** — which runtime capabilities are *enabled* (federation,
   social, media, RAG, external integrations…).
4. **Model tier** — local host models (Ollama, $0) vs configured cloud providers.

There are two *layers* of profile that compose:

- **Granularity profiles** (`minimal` → `dev` → `standard` → `full`): *how much*
  gets seeded and verified. These map to seed contracts
  (`imports/packages/platform/system/seed_contracts.yaml`): `minimal`→`oss_minimal`
  (admin only), `dev`/`standard`→`local_launch_dev` (admin + public), `production`
  →`prod_launch`.
- **Deployment archetypes** (`personal_assistant`, `research_node`, …): a
  *shape* of deployment. Each picks a granularity base and then toggles
  capability gates on/off for an intended use case.

One thing is **constant across every profile**: the **org governance engine**
(multi-agent population, org roles, the job/assignment/scheduling spine,
integrity/degradation gating). That is LaborForge's identity — see
"LaborForge vs a single agent" below.

## Capability axes

| Axis | What it controls | Low ↔ High |
|---|---|---|
| **Ecosystem breadth** | tenants seeded | `admin` only ↔ admin + public + brand + social + … |
| **Substrate / activity** | what agents act on | none ↔ social rooms, content corpus, campaigns, projects |
| **Model tier** | inference source/cost | local Ollama ($0, capped tools, resident) ↔ cloud frontier (full 358-tool surface) |
| **External reach** | network surfaces | none ↔ federation + social + messaging/voice |
| **Media** | vision / browser / video / voice | off ↔ all on |
| **RAG / documents** | knowledge ingest + retrieval | off ↔ full document seeding + RAG |
| **External integrations** | OpenClaw / Claude-Code / external skills / external deps | off ↔ on |
| **MCP infra weight** | running server containers | curated allowlist (~22) ↔ full set (~54) |
| **Org governance** | agents, roles, jobs, integrity | **always full** |
| **Cadence** *(local)* | autonomous tempo | `cadence_multiplier` dials cyclic scheduled work |
| **Per-turn tool budget** *(local)* | tools bound per turn | capped (~8 on 8 GB) ↔ full grant |

## The matrix

Capability columns: ● on · ○ off · ◐ limited.

| Profile | Granularity base | Ecosystems | Models | Fed | Social | Media | RAG/Docs | Ext integ. | MCP set | Primary use case |
|---|---|---|---|:--:|:--:|:--:|:--:|:--:|---|---|
| `minimal` | minimal | admin | cloud | ○ | ○ | ○ | ○ | ○ | lean | quick testing / base layer |
| `dev` | development | admin+public | cloud | ○ | ◐ | ○ | ◐ | ○ | most | fast iteration, skip AI-gen |
| `standard` | standard | admin+public | cloud | ● | ● | ● | ● | ◐ | full | normal full-feature reset |
| `full` | full + tests/sims | admin+public | cloud | ● | ● | ● | ● | ● | full | release verification |
| `personal_assistant` | minimal | admin | cloud | ● (outbound) | ○ | ○ | ◐ | ○ | lean | single-user local assistant that federates out for specialist help |
| `research_node` | development | admin+public | cloud | ○ | ○ | browser ● | ● full | ○ | most | deep research: web + docs + RAG |
| `creative_workstation` | development | admin+public | cloud | ○ | ○ | vision+video ● | ● | external deps ● (DaVinci/OBS) | most | media production |
| `team_server` | standard | admin+public | cloud | ● | ● | ● | ● | OpenClaw ○ | full | multi-user collaboration |
| `airgapped` | minimal | admin | local¹ | ○ | ○ | ○ | ● | ○ | lean | secure offline / no external network |
| `admin_only` | minimal | admin | cloud | ● | ○ | ○ | ◐ | ○ | curated (~22) | small federated test network (2–3 instances) |
| `dev_federated` | dev-federated | admin (+prod peer) | none² | ● | ○ | ○ | ◐ | curated (~22) | cheap dev body; agents live in prod, dev federates to them |
| `local_ollama` | minimal | admin | **local Ollama** | ○ | ○ | ○ | ○ | lean | leanest fully-local, $0 credits, laptop-resident |

¹ `airgapped` skips all network features but does **not** currently flip
`UseLocalModels` — see Known gaps. ² `dev_federated` hosts ~no local inference;
it invokes the production agents over federation.

### `local_ollama` detail (current "lean local" profile)

This is the profile the stats snapshot reflects. On top of the minimal/admin base
it adds the 8 GB-first local posture:

- **Models:** `qwen3:8b` (standard + heavy tier), `qwen3:4b` (economy), `bge-m3`
  (embeddings) on host Ollama — resident on 8 GB, $0.
- **Per-turn tool budget:** the granted surface (~830 for admin) is capped to ~8
  tools per turn at 16384 ctx, with discovery preserved so agents still reach the
  full set on demand (`_cap_local_tool_grant`).
- **Admin self-work** *(via the `oss_minimal` contract)*: `project-manager`
  (fires `on_startup` + daily/weekly) and `security-monitor` (every-6h sweep) give
  the admin-only ecosystem recurring agent work without tenant substrate.
- **Tempo:** `scheduling.cadence_multiplier` dials cyclic cadence for the hardware
  (e.g. `2.0` halves the autonomous load; `security-monitor` 6h → 12h).

## Spectrum position (lean → rich)

Roughly, by total capability surface activated:

```
local_ollama  <  airgapped ≈ personal_assistant ≈ admin_only ≈ dev_federated
              <  minimal  <  research_node ≈ creative_workstation ≈ dev
              <  standard ≈ team_server  <  full  <  prod_launch (multi-tenant)
```

But "lean ↔ rich" is not one slider — the archetypes specialise on *different*
axes at similar total weight (e.g. `research_node` maximises RAG/browser while
`creative_workstation` maximises media; both sit on the `dev` base). Treat the
axes table above as the real coordinate system; this ordering is a convenience.

## LaborForge vs a single agent (OpenClaw / Hermes)

A useful external reference point: an **OpenClaw / Hermes-style agent** is *one
autonomous agent* — an LLM + a tool loop + maybe memory; a few thousand lines.

Even LaborForge's **leanest** profile (`local_ollama`) is a different *category*,
not just a smaller size:

| | Single agent (OpenClaw / Hermes) | LaborForge — leanest profile |
|---|---|---|
| Unit | one agent | a 16-agent **governed organisation** |
| Governance | none | org roles, job/assignment spine, integrity/degradation gating |
| Tools | a fixed toolset | 358-tool MCP fabric, selected/capped per turn |
| Memory | optional | embeddings + ontology + tiered memory |
| Coordination | n/a | multi-agent + scheduled autonomous work |
| Footprint | ~thousands of LOC | the full ~1.5M-LOC platform engine |

So LaborForge-minimal is **"the smallest autonomous *organisation*"** — a tiny
agency that happens to have little to do yet — not "a small agent." Its profile
spectrum runs **upward from that floor** (more ecosystems → more substrate →
cloud models → external reach → federation). It cannot meaningfully shrink to a
single-agent SKU without gutting the org engine — and that engine *is* the
product. The honest framing: *OpenClaw is an agent; this is an agency — and the
same agency runs $0 on a laptop.*

## Known gaps (to close in later passes)

1. **`airgapped` should imply local models.** It disables network features but
   does not set `UseLocalModels`; truly offline needs the Ollama posture too.
2. **Substrate vs capability are conflated in the table.** "Social ●" means the
   *feature* is enabled, but activity also needs *seeded substrate* (rooms,
   content, campaigns). A profile can have a capability on with nothing to act on
   (today's `local_ollama` had social-capable agents but no rooms).
3. **Per-archetype cadence + tool-budget are not yet first-class.** Only
   `local_ollama` documents a tool cap + `cadence_multiplier`; these should be
   explicit per-profile dials in the configurable-seed surface.
4. **Granularity ↔ archetype ↔ seed-contract mapping is implicit.** The CLI
   archetype → `SeedingStrategy` → seed-contract-profile chain should be a single
   declarative table (ideally machine-readable for the install picker).
5. **No "exercised modules" column yet.** Mapping each profile to the concrete
   subsystems it activates (and which stay dormant) would make the picker
   self-documenting.
6. **OSS install picker.** This matrix is the input to a future "select your
   profile" install flow; the named archetypes are the candidate menu.
