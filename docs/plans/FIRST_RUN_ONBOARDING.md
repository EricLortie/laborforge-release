# First-Run & Empty-State Onboarding — Audit

Companion to [ECOSYSTEM_AGENT_CREATION.md](ECOSYSTEM_AGENT_CREATION.md). That doc
covers *creating entities once the platform is seeded*. This one covers the phase
**before** that: a fresh install with an **empty database** — no admin ecosystem,
no agents, no superuser. "Can a human (or the Console) get from `docker compose
up` to a usable, seeded platform, through supported UI/forms, with any confidence
it works?"

Short answer: **the platform has a real, mounted first-run path (the
`SetupWizard`); the Console now detects the empty state and defers to it; the
UI and CLI seed paths are converged on a shared contract-aware entry; but there
is still no automated fresh-install smoke test.** This is the recurring theme —
*machinery exists, confidence is improving incrementally, E2E gate still open.*

---

## 0. Executive summary

| Surface | Empty-state behavior today | Verdict |
|---|---|---|
| **Platform (web)** | `LandingPage` calls `useSetupStatus`→`GET /api/setup/needs-setup`; if unseeded it renders `SetupWizard.tsx` → `POST /api/setup/bootstrap` → migrations + seed + admin superuser + LLM provider + settings. **Router is mounted, no-auth** (`runtime/api.py:1405`). | 🟢 **Exists & reachable** — but untested |
| **Console (desktop)** | `PhaseUnseeded` probes `needs-setup`; Overview shows **Set up platform** card; auto-handoff gated on `isSeededStack()`; sidebar shows **setup needed** when unseeded. | 🟢 **Detects & defers** |
| **Seed convergence** | UI bootstrap calls `run_contract_aware_yaml_seed()` — same contract selection as `run_seed.py`. Post-seed orchestration (API keys, scheduled tasks, MCP perms) still differs. | 🟡 **Core YAML path converged** |
| **Tests** | No test drives install→seed→usable. `test_reset_smoke.py` *assumes* already-seeded. Column-default + ORM-checker tests added for entity convergence. | 🔴 **No fresh-install E2E gate** |

**Recommendation (matches the user's instinct):** the platform already owns a
working first-run wizard, so **the Console should not reimplement seeding**. It
should *detect* the not-seeded state and **defer to the platform** — a "Set up
platform" button that opens the `SetupWizard` — then switch to its normal
operate/monitor views once `needs-setup` flips false. Console owns *detection and
routing*; the platform owns *the forms*.

---

## 1. The platform's first-run path (verified, mounted)

The web app **does** handle the empty state end-to-end:

1. **Detection** — `frontend/src/hooks/useSetupStatus.ts` queries
   `GET /api/setup/needs-setup` (queryKey `['setup','needs-setup']`).
   `frontend/src/pages/LandingPage.tsx` gates the wizard on it.
2. **Wizard** — `frontend/src/pages/setup/SetupWizard.tsx` collects LLM
   credentials + admin email/password.
3. **Bootstrap** — posts to the `/api/setup` router
   (`modules/api/platform_setup.py`), which exposes:
   - `GET  /api/setup/status` (`:221`) — `PlatformSetupStatus`
   - `GET  /api/setup/needs-setup` (`:310`)
   - `POST /api/setup/providers/{provider}/models` (`:328`) — validate a key, list models
   - `POST /api/setup/bootstrap/start` (`:611`) — **async** job, returns `operation_id`
   - `GET  /api/setup/bootstrap/{operation_id}` (`:674`) — poll progress
   - `POST /api/setup/bootstrap` (`:696`) — **sync** bootstrap
4. **Service** — `modules/services/platform_bootstrap_service.py` runs ordered
   steps: `MIGRATIONS` (`_run_migrations` `:307`) → `CORE_SEEDING`
   (`_run_core_seeding` `:346`) → `ADMIN_USER` (`_setup_admin_user`) → LLM
   provider → settings. It **detects already-seeded** (checks for an existing
   admin, `force_reseed` to override `:354`) so re-runs are safe.
5. **Mount** — `runtime/api.py:117` imports the router;
   `runtime/api.py:1405` `app.include_router(platform_setup_router,
   prefix="/api/setup")  # no auth required`. So the whole path is **live on a
   fresh boot** — the one surface where an unauthenticated caller is allowed,
   because on an empty DB nobody can log in yet.

> **Note on the earlier audit split:** an initial exploration pass concluded
> "no HTTP seed endpoint — CLI only." That was wrong; it found `onboarding.py`
> (draft-ecosystem stubs) and missed `platform_setup.py`. The mounted
> `/api/setup/bootstrap` path above is authoritative.

**Gaps in the platform path (real, but smaller):**
- Admin is resolved **by slug**, not `id=1` — fine as long as the seed contract's
  admin slug is stable; brittle if a contract renames it.
- On a truly empty DB nobody can log in, so **the only way to observe a failed
  bootstrap is the wizard's own progress UI** — there's no fallback operator view.
- **No UI to create *additional* ecosystems** post-bootstrap (same gap as
  [ECOSYSTEM_AGENT_CREATION.md](ECOSYSTEM_AGENT_CREATION.md) P1 #11).

---

## 2. The Console's empty-state handling (updated 2026-07-01)

> ✅ **P0 #1–#2 done.** The Console no longer silently hands off to an empty
> dashboard.

- **`PhaseUnseeded`** (`setup_status.go`) — stack up + `GET /api/setup/needs-setup`
  true → distinct phase with `needs_setup` / `setup_state` on `StatusView`.
- **`main.js`** — `setupPlatformCard` (wizard primary, Reset tab secondary);
  auto-handoff gated on `isSeededStack()`; 5s poll while unseeded.
- **`formatPhaseLabel`** — sidebar shows **setup needed** (+ platform setup state)
  when unseeded; **operational** when ready (P2 #8).
- **`RunBootstrap`** still only installs Docker — seeding remains the platform
  wizard or `lf reset`, not the Console shell (Bootstrap/Launch TODO per
  `cli/desktop/README.md`).

---

## 3. 🟡 Two seed paths that don't converge

Both bootstrap routes ultimately construct `modules.yaml_seeder.YAMLSeeder`, but
with **different orchestration**, and nothing verifies they produce the same DB:

| | CLI path (`lf reset`) | UI-bootstrap path (`SetupWizard`) |
|---|---|---|
| Entry | `cli/internal/cli/instance.go:332` → `scripts/seed/run_seed.py` | `platform_bootstrap_service._run_core_seeding` |
| Seeder call | `YAMLSeeder(...).seed_all(...)` with contract filters (`run_seed.py:616`) | `run_contract_aware_yaml_seed()` (`modules/seeding/contract_aware_yaml_seed.py`) — **same contract resolution** |
| Seed **contract** | `get_active_seed_contract(...)` | same helper |
| Environment gating | yes (`environment=seeding_environment`) | same |
| Orchestration | ~600 lines: users check, ecosystems dir, `org_roles`, `__main__` guard, memory-window fix (`:549`) | thin wrapper + post-seed steps (API keys, scheduled tasks, MCP perms) |

**Remaining risk:** post-`seed_all()` orchestration still differs (CLI runs more
gates and follow-on steps). Core YAML import is now contract-aligned; a
fresh-install smoke test (P0 #3, deferred) would still catch any residual drift.

---

## 4. 🔴 No fresh-install → seed → usable test

- `tests/unit/system/test_reset_smoke.py` **assumes** an already-seeded DB — it
  does not exercise the empty→seeded transition.
- The `/api/setup/bootstrap` path has **no test**; the only matches under
  `tests/` are `test_agent_mcp_permissions*.py` (tangential).
- `docs/plans/FRESH_INSTALL_TEST_ROADMAP.md` is a *hand-log of walls hit on real
  clones*, not an automated gate.

So every claim in §1 ("the wizard works") is **untested**. This is the concrete
form of the recurring problem: the code exists and looks complete, but nothing
proves a fresh clone reaches a usable state through it.

---

## 5. First-run onboarding roadmap

### P0 — make the empty state honest and navigable
1. **Console: detect not-seeded.** Add an `unseeded` phase to `DerivePhase`
   (`view.go`) — stack up + `GET /api/setup/needs-setup` true (or zero
   ecosystems). Reuse the existing appservice HTTP helper; no new machinery.
   > ✅ **Backend slice (2026-07-01):** `PhaseUnseeded`, `fetchNeedsSetup` +
   > `probeSetupIfReady` in `cli/internal/appservice/setup_status.go`; wired from
   > `Service.Status()`. `StatusView` exposes `needs_setup` + `setup_state`.
   > Console UI + handoff gating still open (item 2).
2. **Console: defer to the platform wizard.** When `unseeded`, replace the empty
   Overview with a single **"Set up platform"** card that opens the web
   `SetupWizard` (and a secondary "Seed via CLI" that runs `lf reset` for the
   headless case). Gate the auto-handoff (`main.js:118-122`) on "has data."
   > ✅ **Done (2026-07-01):** `main.js` gates `GetDefaultMode() === "site"`
   > handoff on `isSeededStack()`; Overview shows `setupPlatformCard` with
   > primary → `gotoRoute("/")` (SetupWizard) and secondary → Reset tab;
   > polls every 5s while unseeded.
3. **One fresh-install smoke test.** Automate empty-volume → bootstrap →
   assert admin ecosystem + admin superuser + ≥1 agent + login works. Run it
   against **both** `/api/setup/bootstrap` and `lf reset` so §3 divergence
   surfaces as a failure, not a surprise.
   > **Deferred** — not run yet; user requested login/setup workflow work first.

### P1 — converge the two paths & harden
4. **Unify seeding.** Have `platform_bootstrap_service._run_core_seeding` use the
   same contract selection as `run_seed.py` (or call a shared entry), so
   UI-seeded == CLI-seeded. Kill the raw `seed_all()` divergence.
   > ✅ **Done (2026-07-01):** `modules/seeding/contract_aware_yaml_seed.py`;
   > bootstrap calls `run_contract_aware_yaml_seed()`. Post-seed orchestration
   > still differs (see §3).
5. **Bootstrap-failure visibility.** Since nobody can log in pre-seed, persist
   bootstrap step results somewhere the wizard (and `lf doctor`) can read back,
   not just in-memory job state.
6. **Stabilize admin resolution.** Resolve the admin ecosystem by a contract
   constant rather than slug string-match.
   > ✅ **Partial (2026-07-01):** `platform_bootstrap_service` uses
   > `ADMIN_ECOSYSTEM_SLUG` / `ADMIN_AGENT_SLUG` from `modules/constants.py`.

### P2 — self-service polish
7. **Post-bootstrap "create ecosystem" UI** (shared with
   [ECOSYSTEM_AGENT_CREATION.md](ECOSYSTEM_AGENT_CREATION.md) P1 #11).
   > **Partial:** `SuperadminEcosystemOnboardingPage` linked from Settings sidebar
   > (superadmin → Create Ecosystem).
8. **Console mirrors setup status** in its header so an operator always knows
   whether they're looking at an unseeded, seeding, or live platform.
   > ✅ **Done (2026-07-01):** sidebar `phase` shows setup needed / operational.

---

## Appendix — key file map
- Platform detection: `frontend/src/hooks/useSetupStatus.ts`,
  `frontend/src/pages/LandingPage.tsx`.
- Platform wizard: `frontend/src/pages/setup/SetupWizard.tsx`.
- Setup API: `modules/api/platform_setup.py` (`/status:221`, `/needs-setup:310`,
  `/bootstrap/start:611`, `/bootstrap/{op}:674`, `/bootstrap:696`).
- Bootstrap service: `modules/services/platform_bootstrap_service.py`
  (`_run_core_seeding:346`, seeder call `:42-47`).
- Router mount: `runtime/api.py:117` (import), `runtime/api.py:1405` (include, no-auth).
- CLI seed path: `cli/internal/cli/instance.go:332` → `scripts/seed/run_seed.py`
  (`YAMLSeeder:616`, contract `:593`).
- Console phase logic: `cli/internal/appservice/view.go:49-74` (`DerivePhase`);
  handoff `cli/desktop/frontend/dist/main.js:118-122`.
- Tests: `tests/unit/system/test_reset_smoke.py` (assumes seeded); no
  bootstrap-path test.
