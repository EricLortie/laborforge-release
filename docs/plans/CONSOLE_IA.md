# LaborForge Console — Information Architecture

**Status:** Audit + target IA agreed 2026-06-30; reorg in progress.
**Scope:** The Wails desktop **Console** (`cli/desktop/`) — its sidebar, the
content of each tab, and how much of the `lf` capability surface it exposes.
**Canonical name:** "LaborForge Console" (the operator console — installs Docker,
runs/audits the local stack, opens the live site).

## Why this doc

A review of the Console found three problems: **slop** (a whole tab of redundant
site-shortcuts), **misplacement** (operate controls living in a browse tab; perf
tuning buried in app-settings), and a **coverage gap** (34 `lf` commands + 151
tools exist; the Console surfaces install/lifecycle/reset/disk/git/update/tuning
and little of the *runtime operations* an operator needs). This doc records the
current state, the findings, and the target structure.

## Current state (flat, 8 tabs)

| Tab | Holds | Issue |
|---|---|---|
| Overview | Activity / Generation Calls / Host; Bump | — (the real dashboard) |
| LaborForge | 13 site deep-links **+ degradation "Attempt recovery"** | recovery is **misplaced**; the 13 links are **slop** (duplicate the site nav) |
| Lifecycle | Start/Stop/Restart + console | thin |
| Reset | schema-driven reset | good |
| Logs | fetch logs + console | fine |
| Disk | df + Prune/Compact | good |
| Git | Pull/Rebuild + op panel | good (source installs only) |
| Settings | "open site by default" **+ Platform tuning** | tuning **misplaced** beside a trivial app pref |

**Naming collisions:** the Console "Overview" tab vs the LaborForge-tab
"Overview/Status/Stats" deep-links (which go to the *site's* `/dashboard`,
`/status`, `/stats`) — same words, different destinations.

## `lf` → Console coverage gap

Operator-relevant commands with **no** Console surface:

| `lf` | Surface? | Target home |
|---|---|---|
| `autonomy pause / resume / converge` | ❌ (only `trigger`/Bump) | Operate → Lifecycle (Autonomy card) |
| `recover` (retry failed LLM seeding) | ❌ | Operate → Health |
| `doctor` (diagnostics) | ❌ | Operate → Health |
| `backup` | ❌ | Maintain → Backup |
| `config` / `setup` (providers + keys) | ❌ | Configure → Settings (phase 2) |
| `image` (local image models) | ❌ | Configure → Performance (phase 2) |
| `instance`, `simulation`, `memory`, `agent provision` | ❌ | out of scope (advanced) |
| `analyze`, `package`, `prod-secret`, `migrate`, `stats` | ❌ | out of scope (dev/CI) |

## Target IA (grouped by intent)

```
MONITOR
  Overview        — live dashboard (Activity / Generation Calls / Host) + Bump
OPERATE
  Lifecycle       — Start/Stop/Restart + Autonomy (pause / resume / converge / bump)
  Reset           — schema-driven reset
  Health          — degradation recovery + retry failed seeding (lf recover) + diagnostics (lf doctor)
MAINTAIN
  Logs            — container logs
  Disk            — usage + prune/compact
  Backup          — lf backup (db + config + uploads + vectors)
  Update          — (was "Git") pull + rebuild core services
CONFIGURE
  Performance     — platform tuning (workers/concurrency/Ollama) [+ local image models, phase 2]
  Settings        — app preferences [+ providers & API keys, phase 2]
BROWSE
  LaborForge      — open the site + a few key deep-links (degradation recovery removed)
```

### What moves
- **Degradation recovery** → out of LaborForge, into **Operate → Health**.
- **Platform tuning** → out of Settings, into **Configure → Performance**.
- **Autonomy controls** (pause/resume/converge) → **Operate → Lifecycle** (Bump stays on Overview for quick access).
- **Git** tab → renamed **Update** (internal view key unchanged to limit churn; label only).
- **LaborForge** → slimmed; it's a *browse* surface, not an operate one.

### New operator surfaces (all via the established `lf` shell-out pattern)
`appservice` gains `Doctor`, `RecoverSeeding`, `Backup`, `AutonomyPause(full)`,
`AutonomyResume`, `Converge(force)` (shared `runLF` helper), each bound on `App`.
These mirror `TriggerAutonomy`/`Backlog`/`RunReset`: the Console drives the same
`lf` a script would, so logic stays single-sourced in the CLI.

## Phasing
- **Phase 1 (now):** the regroup + the moves + Health/Backup/Performance + the
  autonomy/recover/doctor/backup actions.
- **Phase 2 (next):** Providers & API keys (`config`/`setup`) and local image
  models (`image`) — each needs its own careful surface (secrets / model
  registry) and is scoped here as a follow-on, slotting into Configure.

## Principles
- **Group by intent**, not by underlying command. An operator thinks "I want to
  fix something" / "I want to free disk", not "I want the git tab".
- **Surface `lf`, don't reimplement it.** Every Console action shells the CLI so
  the behavior is identical to the terminal and tested once.
- **Browse ≠ Operate.** Site deep-links are convenience, not the product; operate
  controls never live behind a "browse the platform" label.
