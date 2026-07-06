# Desktop App + Dependency Bootstrap

**Status:** Functional beta — bootstrap/preflight/cleanup CLI shipped; Console drives the full setup journey (bootstrap → reset → smoke); remaining: real-machine validation + packaging/signing
**Date:** 2026-06-26
**Parent:** [INTERACTIVE_INSTALLER_PLAN.md](INTERACTIVE_INSTALLER_PLAN.md)
**Owner:** TBD

## Progress

- **Shipped (merged):** `lf bootstrap` (plan + preflight + execute + reboot-resume
  + `--launch` chain), `lf cleanup` (disk reclaim), Docker-engine decisions
  (winget). The whole install/maintenance backend, reachable via CLI.
- **This branch:** `internal/appservice` — the GUI-agnostic contract
  (lifecycle `Phase` + `StatusView`/`DiskView`, pure + unit-tested) — and
  `cli/desktop/`, the **Wails shell scaffold** that binds it (separate Go module
  so Wails/CGO never touches the lean CLI; vanilla setup screen that hands off to
  the GameTheme product once `phase==ready`).
- **Shipped since:** the action methods (`RunBootstrap`, `RunReset`, `RunSmoke`,
  stack lifecycle, disk prune/compact) streaming progress via Wails events — the
  Console drives the install end-to-end.
- **Next:** real-machine validation on a clean Windows VM; packaging +
  code-signing; Console binary auto-update (`UpdateDesktopApp` seam).
  See [cli/desktop/README.md](../../cli/desktop/README.md).

## Why this doc exists

[INTERACTIVE_INSTALLER_PLAN.md](INTERACTIVE_INSTALLER_PLAN.md) specifies the
orchestration brain — a Go binary with an LLM + tool registry that can stand the
stack up across Docker / Kubernetes / cloud / air-gapped. The shipped `lf` CLI
(`lf launch`, `lf detect`, `lf doctor`, the lifecycle reset tools) is the partial
realization of it.

That plan has two deliberate boundaries that this document is here to cross:

1. **It is a terminal experience (bubbletea TUI), not a GUI app.** Everything
   renders in a shell.
2. **It detects dependencies; it does not install them.** Every prerequisite
   check assumes Docker is already present (see "What exists today").

The intent here is **an app the way ChatGPT and Claude ship apps** — you
double-click an icon, a native window opens, and the thing works — **except this
stack is heavier and the app must be able to install its own host dependencies
(chiefly Docker) rather than assuming a developer-configured machine.**

This is an *extension* of the existing CLI, not a parallel rewrite. The Go tool
layer is the backend; we add a GUI shell and a dependency-bootstrapper on top.

## Decisions log

| # | Decision | Date | Rationale |
|---|---|---|---|
| Q1 | **Docker Desktop via winget** (signed installer fallback) is the v1 Windows engine. | 2026-06-26 | Easiest path for the most users: bundles its own engine + WSL2 integration + Compose, one-line install. Once the stack is up it self-configures the rest (see [PLATFORM_SELF_INSTALLATION.md](../roadmap/PLATFORM_SELF_INSTALLATION.md)), so the bootstrapper only has to land Docker + bring the stack up. |
| Q2 | **No slim bundle in v1** — ship the full footprint. | 2026-06-26 | v1 prioritizes working over lean; slimming the MCP sidecars is an explicit future refinement. The bootstrap command still *informs* when RAM < 16 GB. |
| Q3 | **Wails v2** for the shell. | 2026-06-26 | Mature/stable line. The embedded-webview-of-the-frontend model is single-window, so v3's multi-window API buys nothing yet. v3 is the migration target when the multi-window "operations center" vision (launcher-evolution roadmap) actually arrives. |

Q4 (Docker Desktop licensing guidance for org users) and Q5 are tracked in
"Open questions" below.

## Scope of the desktop app

The app is a **local control surface for a self-hosted LaborForge stack on the
user's own machine.** It is not a thin client to a hosted service. Concretely:

- Install host prerequisites (Docker Engine/Desktop + Compose) if missing.
- Pull/build images and bring up a (slimmed) local stack via the existing
  lifecycle tools.
- Embed a webview that, once the stack is healthy, shows the LaborForge
  frontend — so the user just sees the product, exactly like opening the Claude
  app.
- Surface lifecycle controls (start/stop/reset/logs/health) that already exist
  as CLI tools, in a GUI.

Non-goals are listed at the end.

## What exists today (reuse, do not rebuild)

Grounded in the current tree so this layers cleanly:

| Capability | Where | Notes |
|---|---|---|
| Guided multi-screen installer (env → features → services → ecosystems → confirm), with saved one-click replay profiles | [cli/internal/cli/launch.go](../../cli/internal/cli/launch.go) | `lf launch` / `lf deploy`. The screen state machine and profile replay are the model the GUI should mirror, not replace. |
| System + prerequisite detection | [cli/internal/cli/detect.go](../../cli/internal/cli/detect.go) + `cli/internal/detect` | `SystemState` already reports `Prerequisites.{DockerInstalled,DockerRunning,ComposeAvailable,GitInstalled}`, hardware (CPU/RAM/disk), Ollama, and a recommended local profile. **This is the input the bootstrapper acts on — it currently only reports.** |
| Prerequisite diagnosis | [cli/internal/cli/doctor.go](../../cli/internal/cli/doctor.go) | `lf doctor` checks Docker daemon, compose, containers, API/frontend health, RLS roles. |
| Lifecycle tools (reset, MCP profiles, seed) | `cli/internal/tools/lifecycle/` | `lf launch` already calls these. The GUI calls the same tools. |
| Two LLM modes (direct providers pre-install, platform API post-install) | `cli/internal/llm/`, `internal/app/app.go` | See [cli/CLAUDE.md](../../cli/CLAUDE.md). The GUI inherits both modes unchanged. |
| Cross-platform Windows `.exe` build | [cli/Makefile](../../cli/Makefile) `build-windows`, `.goreleaser.yaml` | Already produces signed Windows binaries; Scoop/winget distribution is configured-but-disabled. |

**The single most important reuse point:** `internal/detect` already produces a
structured `SystemState`. The bootstrapper consumes that and adds the *install*
verbs that today are missing. We are not adding a second detection path.

## The two gaps to close

### Gap 1 — A GUI shell instead of a TUI

The Claude/ChatGPT apps are native windows wrapping a webview. We need the same:
a window, a progress/setup view during install, then the embedded product.

### Gap 2 — Dependency installation (the genuinely hard part)

The current tool tables (`check_system`, `check_prerequisites`, `docker_check`)
**verify** Docker. There is no `install_docker`-class capability anywhere. On a
clean Windows machine, "just serve the stack" is blocked at step zero. Closing
this is OS-specific, requires privilege elevation, and on Windows may require a
reboot. Detailed below.

## Architecture decision: Wails (Go) for the shell

**Decision: [Wails v2](https://wails.io) (Go + system webview)** — see Q3 in the
decisions log. v3 is the future migration target, not the v1 choice.

Rationale, weighed against the realistic alternatives:

| Option | Fit | Verdict |
|---|---|---|
| **Wails (Go)** | Go backend = **the existing `lf` tool layer becomes the app backend directly**, no IPC bridge to a foreign runtime. Ships the OS-native webview (WebView2 on Windows), so binaries stay small (~10–20MB vs Electron's ~100MB+). | **Chosen.** Lowest-friction reuse of what's built. |
| Tauri (Rust) | Small binaries, good security story, but backend is Rust — we'd reimplement or FFI-bridge the Go tool layer. | Rejected: throws away the Go reuse that is the whole point. |
| Electron | Mature, but heavy, and still needs a bridge to the Go binary (spawn `lf` as a subprocess). | Rejected: weight + bridge with no upside over Wails. |
| "Just ship the TUI in a terminal emulator window" | Cheapest, but is not an app-like experience and doesn't solve dependency install. | Rejected: doesn't meet the intent. |

If the team later wants the frontend and the shell to share a component
toolkit, note the product frontend already standardizes on GameTheme — the
shell's *setup* screens are separate from the embedded product and can be plain.

**Reuse boundary:** the Wails Go backend imports `internal/detect`,
`internal/tools/lifecycle`, and the compose helpers as libraries. The setup UI
calls bound Go methods (`Detect()`, `EnsureDocker()`, `BringUpStack()`,
`StackHealth()`); once healthy it navigates the webview to the local frontend.

## Component design

```
┌──────────────────────────────────────────────────────────────┐
│  Wails window                                                  │
│  ┌────────────────────────────────────────────────────────┐  │
│  │  Setup view (only while not-ready)                       │  │
│  │   detect → bootstrap deps → bring up stack → health      │  │
│  └────────────────────────────────────────────────────────┘  │
│  ┌────────────────────────────────────────────────────────┐  │
│  │  Embedded webview → http://localhost:<frontend>          │  │
│  │  (shown once StackHealth == ready)                       │  │
│  └────────────────────────────────────────────────────────┘  │
│            │ bound Go methods                                   │
└────────────┼───────────────────────────────────────────────────┘
             ▼
   internal/detect      → SystemState (exists)
   internal/bootstrap   → dependency installers (NEW)
   internal/tools/...    → lifecycle / compose (exists)
```

### 1. App lifecycle state machine

A single source-of-truth state the UI renders, derived from `SystemState` +
stack health:

```
UNKNOWN
  → DEPS_MISSING        (Docker absent/!running)        → bootstrap
  → DEPS_INSTALLING     (installer running, maybe reboot pending)
  → DEPS_REBOOT_PENDING (Windows WSL2 feature enable)
  → STACK_DOWN          (deps ok, containers not up)     → bring up
  → STACK_STARTING      (compose up / migrate / seed)
  → READY               (frontend healthy)               → show webview
  → DEGRADED            (some containers unhealthy)       → doctor view
```

This mirrors `detect.State*` (`StateNotInstalled/Installed/Running/Degraded`) —
extend that enum rather than inventing a second one.

### 2. Dependency bootstrapper (`internal/bootstrap`) — the new package

Per-OS implementations behind one interface:

```go
type Bootstrapper interface {
    // Plan inspects SystemState and returns the ordered steps needed to reach
    // a Docker-capable host, each annotated with whether it needs elevation
    // and whether it may force a reboot.
    Plan(state *detect.SystemState) ([]Step, error)
    // Execute runs a step, streaming progress; returns RebootRequired when the
    // host must restart before the next step can run.
    Execute(ctx context.Context, step Step, progress chan<- Progress) (StepResult, error)
}
```

`Step` carries `{ID, Title, NeedsElevation, MayReboot, Method}`. The UI renders
the plan up-front (honest about UAC + reboot) before doing anything.

### 3. Embedded webview handoff

On `READY`, navigate the webview to the frontend URL the detector/compose layer
already knows. No new server; the existing stack serves the UI.

### 4. Preflight (system-requirements gate)

Before planning execution, `internal/bootstrap` runs a **preflight** that grades
the host on RAM, disk, CPU arch, Windows build (WSL2 needs 10.0.19041+),
virtualization, administrator rights, winget presence, and connectivity. Each
check is `pass` / `warn` / `block` with a remediation hint, and the subprocess
probes go through the same injectable `Runner` so the whole thing is
unit-tested. `lf bootstrap` prints the report, and `--execute` **refuses to run
when any check blocks** (override with `--force`). Elevation and winget are only
checked when the plan actually needs them. This is the "best-practice polish"
that keeps a fresh install from faceplanting on a too-small or mis-configured
host — see `cli/internal/bootstrap/preflight.go`.

## The Windows Docker bootstrap flow (the fiddly part)

This is where most of the new risk and effort lives. Be explicit, because the
UX promise ("just works") collides with OS reality.

**Constraints to design around:**

- Docker Desktop requires **WSL2** (preferred) or Hyper-V. Enabling the WSL2
  Windows feature typically needs a **reboot**.
- Installation needs **UAC elevation**. The app cannot silently install Docker.
- **Docker Desktop licensing** is free for personal/small use but paid for
  larger orgs — a distribution concern, not just a technical one.
- The full dev stack is **heavy** (see "Resource reality"). The bootstrapper
  must pair with a slim bundle or it will install Docker only to thrash a
  laptop.

**Recommended flow (happy path):**

1. `detect` → `DockerInstalled == false`.
2. Show the plan: "We'll enable WSL2 (needs a restart) and install Docker
   Desktop (needs your approval)." No surprises.
3. Ensure WSL2: run `wsl --install` / enable the `Microsoft-Windows-Subsystem-
   Linux` + `VirtualMachinePlatform` features (elevated). If a reboot is
   required → state `DEPS_REBOOT_PENDING`; persist progress; **resume after
   restart** (register a lightweight resume marker so re-launch continues, not
   restarts).
4. Install Docker Desktop. Two methods, pick by availability:
   - `winget install Docker.DockerDesktop` (preferred when winget present), or
   - download the official installer and run with `install --quiet`.
5. Start Docker Desktop, wait for the daemon (`docker_check` loops until the
   engine answers).
6. Transition to `STACK_DOWN` → bring up the slim bundle via existing lifecycle
   tools.

**Decision (Q1):** v1 uses **Docker Desktop via winget**. The alternatives below
were considered and deferred — they may return if Docker Desktop licensing
(Q4) becomes a blocker for org users:

- **WSL2 + Docker CE inside the distro** (no Docker Desktop) — sidesteps Docker
  Desktop licensing, but more setup surface and networking quirks.
- **Rancher Desktop / Podman Desktop** — open-source engines; compose-compat
  would need validation against our compose files and the MCP container fan-out.

**Honest UX ceiling on Windows:** the best achievable is *"click → approve UAC →
reboot once → done,"* not friction-free. The design should make that one reboot
a first-class, resumable state rather than pretend it won't happen.

## macOS / Linux notes

- **macOS:** Docker Desktop via `brew install --cask docker` or the signed `.dmg`;
  no reboot, but still an app launch + first-run privilege grant. Apple Silicon
  vs Intel already handled by the universal binary build.
- **Linux:** Docker Engine via the distro package path; rootless vs rootful is a
  decision. Often the user already has Docker — detection short-circuits the
  whole bootstrap.

Windows is the hard case and should drive the v1 design; macOS/Linux are
lighter specializations of the same `Bootstrapper` interface.

## Resource reality (do not skip)

The dev stack runs **~37 MCP containers** plus postgres/redis/chroma/api/
frontend/workers. The installer plan's "minimal (16 agents)" bundle reduces
*agents*, but **container count is the real cost on a laptop**, not agent count.

**v1 decision (Q2): ship the full footprint.** Slimming is deferred — v1
prioritizes a working app over a lean one, and the bootstrap command already
*informs* the user when RAM is under 16 GB rather than silently thrashing.

The eventual lever (a future refinement, not v1): a credible "personal desktop"
bundle would **collapse the MCP sidecars** (in-process, or a handful of grouped
containers). The reset system already has MCP-profile filtering
([cli/CLAUDE.md](../../cli/CLAUDE.md) "MCP Server Profiles") — a new `desktop`
profile that trims sidecars is where that work would land.

## Phased plan

**Phase 0 — Decisions & spike (this doc + answers to open questions).**
Choose Wails, choose the Windows Docker method, define the `desktop` bundle
shape. Spike a Wails window that calls the existing `Detect()` and renders
`SystemState`. Proves the reuse boundary with near-zero new logic.

**CLI end-to-end (shipped):** `lf bootstrap --launch` chains into `lf launch`
once Docker is ready, so the terminal flow is detect → preflight → install Docker
→ stand up the stack without a manual handoff. The GUI shell below wraps this
same chain.

**Phase 1 — GUI over the existing stack (assumes Docker present).**
Wails shell with setup view → bring up stack via lifecycle tools → embed webview
on `READY`. No dependency install yet. Delivers the app-feel for users who
already have Docker; de-risks the shell independently of the bootstrapper.

**Phase 2 — `internal/bootstrap` for Windows.**
Implement the `Bootstrapper` interface + Windows WSL2/Docker flow, including the
resumable reboot state. This is the headline capability.

**Phase 3 — Slim `desktop` bundle.**
New reset/compose profile that collapses MCP sidecars to a laptop-sane set.
Required before any wide distribution.

**Phase 4 — macOS + Linux bootstrappers.**
Specialize the interface; mostly lighter than Windows.

**Phase 5 — Distribution & packaging.**
Enable the already-configured GoReleaser Scoop/winget paths; signed installers;
self-update. (The CLI's `.goreleaser.yaml` is ~90% there.)

## Open questions

Resolved (see decisions log): **Q1** Docker engine (Docker Desktop/winget),
**Q2** slim bundle (deferred — full footprint in v1), **Q3** Wails v2.

Still open:

4. **Distribution licensing:** with Docker Desktop, what's the guidance for org
   users who fall outside its free tier? (Could reopen Q1 toward WSL2+CE.)
5. **Reboot resume mechanism:** the bootstrapper persists a resume marker so a
   re-launch after the WSL2 reboot continues rather than restarts. Open: should
   re-launch be automatic (scheduled task / run-key) or user-initiated? v1 is
   user-initiated (re-run the command/app after restart).

## Non-goals

- Not a hosted/thin client — the stack runs on the user's machine.
- Not a Kubernetes/cloud GUI — those targets stay in the CLI (`lf launch`).
- Not a replacement for `lf` — the CLI remains the power-user and CI surface;
  the app wraps the same tool layer.
- Not a rewrite of detection, lifecycle, or seeding — those are reused as-is.

## Related

- [INTERACTIVE_INSTALLER_PLAN.md](INTERACTIVE_INSTALLER_PLAN.md) — the
  orchestration-brain parent plan.
- [../roadmap/PLATFORM_SELF_INSTALLATION.md](../roadmap/PLATFORM_SELF_INSTALLATION.md)
  — how the platform self-configures post-bootstrap.
- [../future-projects/roadmaps/launcher-evolution/README.md](../future-projects/roadmaps/launcher-evolution/README.md)
  — the longer-horizon "operations center" vision (web dashboard, desktop apps,
  voice). This doc is the concrete first slice of that "Desktop Applications"
  line item.
- [cli/CLAUDE.md](../../cli/CLAUDE.md) — CLI architecture, tool registry, build.
