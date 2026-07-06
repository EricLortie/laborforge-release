# LaborForge Console

The **LaborForge Console** — the operator shell for a local LaborForge platform.
It is the intended Claude/ChatGPT-style "double-click and it works" front door:
detect the host → install Docker if missing → run and audit the stack → open the
live site in an embedded webview. It wraps the existing `lf` install/maintenance
logic (`cli/internal/appservice`) in a Wails + WebView2 window.

> **Naming:** use **LaborForge Console** in UI, docs, and conversation — not
> "desktop app", "Wails shell", or "control surface". See
> [`docs/plans/DESKTOP_APP_ROADMAP.md`](../../docs/plans/DESKTOP_APP_ROADMAP.md).

**Status: functional beta.** The Go backend contract (`internal/appservice`) is
built and tested, and the Console drives the full setup journey (bootstrap →
reset → smoke → handoff; see "What's wired" below). It has **not** been built in
CI yet — it needs the Wails toolchain + WebView2, which aren't part of the
standard `lf` build — and hasn't been validated on a clean Windows VM.

## Getting the Console

- **Today: build it yourself** — see [Building](#building-requires-the-wails-toolchain)
  below. Requires Go + the Wails CLI; takes a few minutes.
- **Once the repo is hosted:** the [`console-build` workflow](../../.github/workflows/console-build.yml)
  (manual dispatch, or push a `console-v*` tag) builds `LaborForge.exe` on
  `windows-latest` and uploads it as a downloadable artifact (30-day retention).
  The workflow is committed as scaffolding and activates when the repo lands on
  a GitHub host.
- **Honest caveat: the exe is unsigned.** Windows SmartScreen will warn on
  first run — click **More info → Run anyway**. This stays true until code
  signing is procured (see the roadmap); the workflow carries the TODO for
  signing + the NSIS installer.

## Architecture

```
cli/desktop/                     (this module — separate go.mod)
  main.go        Wails app boot (the only file that imports wails)
  app.go         App struct bound to the frontend (window.go.main.App.*)
  frontend/dist/ Console UI (vanilla ES modules — see layout below)
  wails.json     Wails project config
        │ binds
        ▼
cli/internal/appservice          (in the main `lf` module — built + tested)
  Status() / Disk()  → JSON view-models + lifecycle Phase
        │ wraps
        ▼
cli/internal/{detect,bootstrap,diskcleanup}   (shipped)
```

**Why a separate module:** Wails pulls in CGO + WebView2 + a large dependency
tree. Keeping it out of the main `cli` module means the lean `lf` binary and its
CI never carry GUI deps. The `replace github.com/laborforge/cli => ../` in
`go.mod` lets this module import `internal/appservice` (allowed because this
module's path is under `.../cli/`).

**Why vanilla frontend:** the Console must work *before and without* the stack
(Docker down, DB unseeded, mid-reset) — so it cannot depend on the React
GameTheme library the stack serves. It instead ports GameTheme's **design
tokens and data-display conventions** natively. Once the stack is healthy,
`main.js` can navigate the webview to `frontend_url` for the full product.

### Frontend layout (`frontend/dist/` — hand-authored source, NO build step)

`wails.json` has empty `frontend:install`/`frontend:build` on purpose: `dist/`
IS the source, embedded via `//go:embed all:frontend/dist`. `package.json`
there is only an ESM marker for node tooling — not a build config.

```
frontend/dist/
  index.html            static shell (sidebar nav, #view container)
  main.js               entry: boot, status refresh, router, version footer
  lib/
    app.js              Wails-binding access (getApp, feature-detected calls)
    state.js            the ONLY cross-view mutable state + late-bound shell hooks
    status.js           phase semantics, site navigation, re-poll schedulers
    async.js            withTimeout / parallelCall / caches / Poller (liveness rules)
    dom.js              esc() escaping + raw() marker + event delegation
    fmt.js              typed formatters (durations, USD, counts, bytes, rel-time)
    console.js          session transcript for streamed ops (survives re-renders)
    ops.js              streamed-op machinery (reload-safe OpStatus polling)
  ui/
    layout.js           element helpers (cards, flows, action rows) — legacy, verbatim
    components.js       g-* GameTheme primitives (statusPill, metricTile, badge,
                        dataTable, …) — escape-safe, emit data-game-component
  theme/
    game-tokens.css     resolved GameTheme "forge" preset (--game-* custom props)
  style.css             legacy vars aliased onto game tokens + g-* component styles
  views/                one module per sidebar tab:
                        default export { id, title, render(container, gen), teardown? }
```

### Launcher stages

The shell derives ONE **stage** from `Status()` (`lib/stage.js`) and projects
it onto everything: which nav items exist (irrelevant ones are hidden, empty
groups collapse), where the app lands on boot, which nav item carries the
next-step `.nav-cta` accent, and the footer status pill.

| Stage | Meaning | Landing |
|---|---|---|
| `welcome` | deps missing / blocked (or no status) | Get Started hero — install journey |
| `docker_wait` | Docker starting | Get Started (waiting, auto-advances) |
| `stack_down` | installed, not running | Get Started — start CTA |
| `unseeded` | running, platform not seeded | Setup |
| `ready` / `degraded` | operational | Overview |

Boot shows a branded splash (`#boot` in index.html) until the first status
read resolves; a failed first read keeps the splash and auto-retries. Stage
transitions only force navigation when the user's current view just became
hidden — otherwise the user stays where they are.

**Dev stage preview:** `Ctrl+Alt+1..6` forces a stage
(welcome/docker_wait/stack_down/unseeded/ready/degraded); `Ctrl+Alt+0`
clears. Chrome + the welcome sub-stage are faked; views still read real
data. For UI work and screenshots without touching the running stack.

House rules (enforced by review, not tooling):

- **Escape by default.** Every backend/API-derived string interpolated into
  innerHTML goes through `esc()`; intentional trusted HTML is wrapped in
  `raw()` so it greps. The g-* components escape their inputs internally.
- **No view-owned globals.** Cross-view state lives on `lib/state.js`'s
  `shared` object; infra reaches the router/refresh via its late-bound `hooks`
  (installed at boot) — never by importing `main.js`.
- **Liveness discipline.** Panels poll via `Poller` (in-flight-guarded, torn
  down by the router calling each view's `teardown()`); heavy reads use the
  non-blocking caches in `lib/async.js`; every parallel status call is
  timeout-guarded so a hung binding can never stick a "Loading…" state.
- **Feature-detect bindings.** `const app = getApp(); if (app && app.X) …` —
  a Console build may run against an older Go backend; a missing method is a
  hidden panel, never a throw.
- **Automation contract.** Components emit the same `data-game-component` /
  `data-severity` / `data-agent-*` attributes as the web GameTheme, so agent
  tooling grips both surfaces identically.

## Building (requires the Wails toolchain)

```bash
# one-time
go install github.com/wailsapp/wails/v2/cmd/wails@latest
# from cli/desktop/
go mod tidy        # resolves wails + the local replace
wails dev          # hot-reload dev window
wails build        # produces build/bin/LaborForge.exe
```

WebView2 ships with Windows 11. On older Windows, Wails prompts to install it.

### Verifying / driving the UI — this Console IS the canonical UI

The desktop Console is the optimal, first-class surface for looking at and
operating the stack (setup, reset, tuning, health, lifecycle). When you — or a
coding agent helping you — need to see or drive it, use the **real Console**, not
a hand-rolled HTML mock.

`wails dev` is the way to do that against the running stack:

```bash
# from cli/desktop/ — real Go bindings + the real dist/ served from disk
wails dev              # opens the native window AND a browser bridge
```

It prints `Using DevServer URL: http://localhost:34115`. Open that URL (or point
a browser-automation tool at it) and you get the **actual Console** — real
`ResolveSetup`/`SeedInventory`/`Status` bindings bridged to a live Go process
(`/wails/runtime.js` + `/wails/ipc.js`), talking to the real API at `:17000`,
with hot-reload on `frontend/dist/` edits.

Do **not** verify frontend changes with a standalone static-server harness: it
has no `window.go.*` bindings and no real data, so it can only show CSS on mock
markup — a different thing than the app. Static harnesses are a last resort for a
single isolated component's styling; `wails dev` (or the built `LaborForge.exe`)
is the real check.

For a coding agent specifically: a freshly-`wails build`'d `LaborForge.exe` is not
Start-menu-registered, so OS-level computer-use grants can't target it — drive the
`:34115` browser bridge with a DOM tool instead (it's the same code + real
bindings). Register a Start-menu shortcut only if you need to drive the native
window directly.

### Windows installer (`LaborForge-Setup`)

```bash
# one-time: install NSIS and put makensis on PATH
winget install -e --id NSIS.NSIS          # makensis lands in "C:\Program Files (x86)\NSIS"
# from cli/desktop/ (with makensis on PATH)
wails build -nsis
```

Produces `build/bin/laborforge-desktop-amd64-installer.exe` — a self-contained
installer that also bundles the WebView2 bootstrapper (auto-installs the runtime
on machines that lack it). The NSIS templates under `build/windows/installer/`
(`project.nsi`, `wails_tools.nsh`) are committed; the downloaded WebView2
bootstrapper under `installer/tmp/` is regenerated and gitignored.

Code signing (a cert) and auto-update are not wired yet — see the roadmap.

## Three update axes (don't conflate them)

The Console can update three separate things; only one is wired to the in-app
"Update" button today:

1. **The site** (React frontend) — what the webview shows. Refreshed by vite (dev)
   or a frontend image rebuild.
2. **The stack** (api / worker / celery, docker) — **this is what the in-app
   "Update" does**: `git pull --ff-only` + `docker compose build` of the core
   services (source installs only; see `appservice.UpdateStack`).
3. **The Console binary itself** (`LaborForge.exe`) — **never self-updates today**.
   `Relaunch` only restarts the *existing* exe.

`App.Version()` now reports axis 3 separately (`desktop_build` +
`desktop_update_available`, from the `main.desktopBuild` ldflags stamp — `"dev"`
when unstamped), and `App.UpdateDesktopApp()` is the single **seam** for replacing
the binary. It is an honest stub: a running `.exe` can't overwrite itself in place
(it needs a staged swap + `Relaunch` — `spawnRelaunch` already does the restart
half), and a shipped Console carries no build toolchain. Delivering a new binary
(download a published build → stage → swap → `Relaunch`) is the no-repo
distribution / auto-updater work, which plugs into that seam. Until then nothing
pretends the stack "Update" also updates the exe.

## What's wired vs. TODO

- **Wired:** lifecycle phase detection, preflight, Docker bootstrap (`RunBootstrap`
  with streamed `bootstrap` events), stack start/stop/restart, disk report,
  **Setup tab** (intent picker, local Ollama preflight, advanced toggles,
  `RunReset` with optional core smoke), `RunSmoke` verification, Overview audit.
- **Auto-handoff:** when `phase == ready` and default mode is `site`, the webview
  navigates to the running frontend (skipped while unseeded).
- **TODO:** real-machine validation on a clean Windows VM; packaging/signing;
  staged Console binary auto-update (`UpdateDesktopApp` seam).

See [../../docs/plans/DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md](../../docs/plans/DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md).
