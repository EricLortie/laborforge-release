# Desktop App — Remaining Work Roadmap

> **Canonical name: LaborForge Console.** The operator console for a LaborForge
> platform — it installs Docker, runs and audits the local stack, and opens the
> live site. Use "LaborForge Console" in UI, docs, and conversation (not "the
> shell" / "desktop app" / "control surface"). The Overview is its at-a-glance
> audit across three lenses: **Host** (machine + live load), **Activity**
> (behaviour), **Platform** (capabilities/health).

Companion to [DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md](DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md).
Legend: ✅ done · 🔨 in progress · ⏭ next · 🔒 needs a decision / external resource.

## ✅ Done
- Wails shell builds to `LaborForge.exe` (no CGO — Go WebView2 loader).
- `appservice`: detect → preflight → plan → disk, lifecycle (start/stop/restart),
  default-mode config — all unit-tested.
- Shell control surface (lands on shell; Open Site; lifecycle buttons; disk; toggle).
- Window starts maximized; Docker-in-GUI detection fixed.

## Phase A — In-app web features (WebView2 host integration)
The app shows the same web app in WebView2; a few browser features need the host
to cooperate.
- **A1 ✅ Return-to-shell chrome** — native menu + hotkey (`WindowReloadApp`) so the
  shell is always reachable after navigating to the site, plus the Console↔site
  control channel (`console_server.go`, "← Back to Console" in the site).
- **A2 ⏸ (deferred, UNTESTED) Mic/camera permissions** → voice-chat input. Relies on
  WebView2's default behavior, not verified (voice testing needs paid LLM/architecture
  the owner is deferring). If mic is silently denied, custom-handle via go-webview2.
- **A3 ⏭ New-window / external-link handling** → OAuth popups + external links open
  in the system browser instead of dead-ending in the webview.
- **A4 ⏭ Downloads** — handle the download event so exports save properly.

## Phase B — Streamed actions (the GUI *does*, not just shows)
- **B1 🔨 Logs viewer** — `Logs()` (last 200 lines) is bound and shown; streaming
  container logs via Wails events is still open (`app.go` TODO "logs viewer polish").
- **B2 ✅ Install Docker (bootstrap)** — `RunBootstrap` wired in Setup phase banner;
  streams `bootstrap` events to the Output console.
- **B3 ✅ Setup-by-intent** — Setup tab replaces the 16-profile grid: four primary
  intents (`local_ollama` default), Ollama preflight, advanced accordion, streamed
  reset via `RunReset`, optional post-reset core smoke.
- **B4 ✅ Disk cleanup actions** — `DiskPrune`/`DiskCompact` bound and wired in the
  shell alongside the disk report.

## Phase C — Distribution (make it installable)
- **C1 ✅ App icon + branding** (LaborForge hexagon mark).
- **C2 ✅ NSIS installer** (`wails build -nsis`) → `laborforge-desktop-amd64-installer.exe`,
  self-contained + bundles the WebView2 bootstrapper. Templates committed; needs
  NSIS on PATH to build.
- **C3 🔒 Compose/config for a distributed app** (no repo present) — ties to the
  fork below.
- **C4 🔒 Code signing** — needs a cert (procurement).
- **C5 🔒 Auto-update + CI/release workflow** (GoReleaser / GitHub Actions).

## Strategic fork (gates Phase C scope)
**Thin client (devs who have the repo)** vs **end-user installer (published
images)**. Today the app assumes the repo (compose files, build context). A true
end-user installer needs LaborForge images published to a registry so the app can
pull rather than build. *Recommendation: ship dev-facing now; design C3 toward
published images when we go end-user.*

## Execution order
A1 → B1 → A2 (empirical test) → B2/B3 (done) → A3/A4 → C1 → C2 → (decisions) C3 + C4/C5.

---

# Future versions / north star

## v1 (now) — developer self-deploy
Installs the app + Docker and runs a stack **from a local repo checkout**. Great
for anyone who has the repo. Lifecycle/logs/disk/ecosystems all work against the
running local stack.

## The gap to "anyone downloads and runs it"
On a **fresh machine with no repo**, the installed app can install Docker but has
**no stack to run** — no compose file, no `.env`, no images. `Start`/`Logs`
resolve against a repo that isn't present. Today's installer deploys the control
surface, not a runnable stack. Closing this is the v2 theme.

## v2 — lightweight end-user installer ("download only what's needed")
The installer stays small; **setup pulls what's needed on demand**:
1. Detect/install Docker (built).
2. Pick a profile (minimal / standard / full, or à-la-carte capabilities).
3. **Pull only the needed published images** from a registry — not build from source.
4. **Generate compose + config locally** (embedded templates + generated secrets) —
   no repo required.
5. Bring up + seed; open the site.

This is the "downloads only necessary components during setup" vision.

### The pivotal unlock (C3 fork)
**Publishing LaborForge images to a registry** is the gate. Until images are
published, the app is dev-facing; once they are, the lighter end-user flow is
buildable. The desktop app already has the orchestration (detect/preflight/
bootstrap/lifecycle) — it just needs something to pull instead of a local repo.

> **Full design:** [DESKTOP_APP_NO_REPO_DISTRIBUTION.md](DESKTOP_APP_NO_REPO_DISTRIBUTION.md)
> — concrete architecture (the four repo-dependencies and their substitutes),
> the "≈6 images, not 50" finding, dual-mode exe, install-size math, phasing,
> and decisions. Key insight: publishing images also fixes prod (which currently
> builds from source on the VM), so step 1 has standalone payoff.

## Modularity (the slim-bundle lever, realized)
A capability picker — voice, local image-gen, federation, specific MCP servers —
pulls only those images. The deferred "slim bundle" (Q2) becomes user-selected
components, giving the genuinely light footprint.

## Trust & distribution
Code-signed installer (no SmartScreen warning), winget / Microsoft Store listing,
and auto-update (app **and** images).

## "Yes-and" opportunities (where the architecture wants to go)
- **Chat-driven setup** — the original LLM-installer idea: "set me up for X" in
  natural language, the app does it (see INTERACTIVE_INSTALLER_PLAN.md).
- **Remote / multi-stack control** — the shell manages not just the local stack
  but remote instances (a prod VM, several machines) → a true control plane.
- **Shareable profiles** — export/import stack configs; a profile registry.
- **Cross-platform** — macOS / Linux desktop builds (Wails supports both).
- **Deeper ops surface** — native health / cost / monitoring / reset-by-profile
  in the shell, beyond deep-linking into the site.
