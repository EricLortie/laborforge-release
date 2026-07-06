# Distribution & Runtime Footprint — Architecture Direction

Captured 2026-06-28. The north-star objectives that guide packaging, install, and
runtime-footprint decisions, the current state, and the path toward them. This is a
**direction** doc — it records what we optimize for and how open questions get
sequenced, not a finished design.

## Objectives (the decision criteria)

1. **Configurability** across varied installs.
2. **Performance** across varied installs.
3. **Self-contained to Docker** at runtime.
4. **North star — a single distributable artifact:** the **LaborForge Console**
   (Wails `.exe` at `cli/desktop/`) becomes the one thing an end-user runs; it
   manages Docker and the whole stack.

Standing tradeoff: **complexity is acceptable when agents or build tooling absorb
it.** Don't reject an approach for being complex if it can be automated away.

## Framing: name the layer and the audience

Most "is our setup inconsistent?" questions dissolve once you separate the **layer**
the concern lives in from the **audience** it affects:

| Layer | Today | End-user (install) | Developer (on source) |
|---|---|---|---|
| **Runtime** | 100% Docker | Docker, managed by the exe | Docker |
| **Build-time** | host Go (CLI), host Node (FE tests) | none — prebuilt | host toolchains, by choice |
| **Distribution** | release binaries + desktop scaffold | the single artifact (exe) | clone + build |

"Docker-first, never touch the host" is a **runtime** rule. Host Go/Node are
**build-time developer conveniences** — they don't contradict it, and the single
artifact makes them irrelevant for end-users.

## Stream A — Distribution: toward the single artifact

Vehicle: the **LaborForge Console** (`cli/desktop/`); see
[`docs/plans/DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md`](../plans/DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md)
and [`docs/plans/DESKTOP_APP_ROADMAP.md`](../plans/DESKTOP_APP_ROADMAP.md).

- **Phase 0 (done):** cross-platform CLI release binaries (`.github/workflows/release.yml`);
  Console scaffold that detects the host and bootstraps Docker.
- **Phase 1:** the Console is the primary installer — code-signed, ships the CLI,
  drives reset / launch. End-users stop needing a Go toolchain.
- **Phase 2:** the exe bundles or pulls the stack (compose + images) so an end-user
  runs **one thing** with no host dependencies. This is "the whole stack in a single
  thing."

Implication: the build-time host toolchains never need to be containerized **for
end-users** — the exe absorbs install. Developers keep host build tools (faster inner
loop → serves objective 2).

## Stream B — Runtime footprint (the "D6" question)

Current: ~50 containers, ~8 GB RAM floor; ~37 MCP tool servers, each its own container
sharing one image (`laborforge-mcp:latest`).

**Already configurable (meets objective 1, partly 2):** env / reset profiles start a
SUBSET — `minimal` 28 / `dev` 31 / `full` 37 MCP servers — and
`docker-compose.lowmem.yml` / `docker-compose.ultra-lowmem.yml` trim further. Footprint
already scales with install size.

**Remaining gap:** the idle **floor** even on small installs (each MCP is a live
process), startup time, and the rebuild-one-server DX (editing a shared module requires
that container rebuilt — the staleness gotcha).

**Options (the real tradeoff is isolation vs footprint):**

| Option | Footprint win | Keeps per-server isolation? | Cost |
|---|---|---|---|
| Status quo + lean profiles *(done)* | scales with profile | yes | floor stays |
| **Lazy / on-demand MCP start** (start a server on first use, idle-stop) | cuts the idle floor | yes | a small activation layer; cold-start on first call |
| **Multiplex** many MCP mounts into few processes | biggest floor + boot win | no (group crash blast radius) | one-time MCP-runtime refactor |

**Measured (2026-06-28, full local stack, 59 containers, idle):**
- Total container RAM **18.4 GiB** — **MCP 8.1 GiB (44%)**, Celery workers 6.1 GiB
  (33%: `worker-low` 3.8 + `worker` 2.3), LocalAI 1.6 GiB, rest ~2.6 GiB.
- **44 MCP containers ≈ 189 MiB each**, tightly clustered ~175–220 MiB. The Node
  gateway (`mcp-runtime`) is only **47 MiB**, so the ~175 MiB is largely **fixed Python
  interpreter + framework tax, not workload.**
- Idle CPU churn worth a separate look: `phoenix` ~53%, `mcp-memory` ~53%,
  `liminal-mcp` ~27% at rest.

**Recommendation (updated by the measurement):** footprint-by-profile already meets the
configurability objective, so don't big-bang. But because the MCP cost is dominated by
*fixed per-process overhead*, the levers reorder:

1. Profiles — **done** (footprint scales with install size).
2. **Worker memory — root-caused (2026-06-28).** The ~6 GiB is the **prefork** pool:
   `worker-low --concurrency=8` + `worker --concurrency=4` fork that many children, each
   loading the full app (~400 MiB). The low_priority work is **I/O-bound** (logs show LLM /
   embedding calls), so a **thread / gevent pool gives the same concurrency in ONE process**
   — est. **~5 GiB reclaim**. Two coupled problems: (a) pool + concurrency are **hardcoded in
   the compose `command:`** (`docker-compose.dev.yml` L481/L656), bypassing the
   `CONCURRENCY_PROFILE` config that already exists — so worker footprint does NOT scale per
   install (a small box gets concurrency=8 too); (b) prefork is the wrong pool for I/O work.
   Fix: drive pool + concurrency from the concurrency-profile config and default I/O queues
   to threads. **Clear first: task thread-safety** (prefork was chosen for isolation). Note:
   can't A/B this with an ad-hoc compose override — the stack's secrets are CLI-injected, not
   in `docker/.env` — so wire it as config and validate via a reset.
3. **Multiplex the MCP fleet** (group-by-risk: keep a few isolated, mount the rest in a
   few shared processes) — the highest-leverage lever, since ~175 MiB × 44 is interpreter
   tax, not work; reclaims most of the 8 GiB. These are first-party trusted servers, so
   the crash-isolation loss is acceptable. Lazy-start helps the never-touched long tail
   but not the working-set floor, so it's complementary, not the headline.
4. The idle-CPU churn (phoenix / mcp-memory) is probably a polling bug — worth a separate
   look; idle CPU is heat + battery on a laptop install.

## Host-exception resolution (the "D5" question)

- **Runtime:** Docker — done.
- **Frontend tests:** run in the container (`docker exec laborforge-dev-frontend-1 npm
  test`) for a no-host-Node dev path; CI stays on host Node (faster → objective 2).
  Documented in the README "Common operations".
- **CLI build:** host Go for devs/CI; end-users get the release binary / the exe.
