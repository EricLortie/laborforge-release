# Fresh-Install Test Roadmap

**Status:** Phase 0 implemented (env-bootstrap fix landed on `claude/sad-germain-956bf0`);
Phases 1–3 (the actual fresh-install / from-zero test) to be run in a clean clone.
**Date:** 2026-06-30
**Author:** Claude (pickup of an earlier clone-to-fresh-folder migration attempt)
**Context:** A fresh clone (`C:/Dev/Code/laborforge-clonetest`) was stood up to confirm the
platform is functional from a clean pull, to polish the install/distribution story for
launch. This doc is the grounded roadmap of *what is broken on a fresh clone today*, the
*recommended architecture* to fix it for launch, and the *ordered things to test* — for
both humans and agents.

> **Why this exists:** the documented fresh-clone path does **not** work as written. Both
> the prior attempt and this one hit the same wall. The cause is a real
> architecture/documentation gap, not a one-off environment issue. The goal is to make the
> clone → seed path *solidly architected and honestly documented* before launch.

---

## 1. Current state — what actually happens on a fresh clone

Verified on this machine (Windows 11, Docker Desktop, images already built from the prior
attempt):

| Step | Documented path | Actual result on fresh clone |
|---|---|---|
| `docker compose -f docker/docker-compose.dev.yml up -d` | README (old) Quick Start | **Fails**: `INTERNAL_SERVICE_JWT_SECRET is missing a value: required - set in docker/.env` |
| `lf start` | `services.go` → `app.Start()` → `docker_compose_up` | **Fails**: same interpolation error |
| `lf reset` (the *documented* dev cold-start) | README (new) Quick start | **Fails the same way** — `reset` runs `docker compose down/up` internally and inherits only `os.Environ()` + manifest secrets + profile env; **none of those provide `INTERNAL_SERVICE_JWT_SECRET`**. |

### Root cause

`docker/.env` is **gitignored** (a generated artifact) and **nothing on a fresh clone
generates it**. The dev compose file (`docker-compose.dev.yml`) interpolates:

- `APP_SECRET`, `AUTH_SECRET`, `LIMINAL_AUTH_SECRET` → **have dev fallbacks** (`${VAR:-dev-default}`)
- `INTERNAL_SERVICE_JWT_SECRET` → **`${VAR:?required - set in docker/.env}` with NO default**

So the stack face-plants on the *one* secret that has no dev default — and it is the
*least* sensitive of the three (a shared service-to-service JWT signing key), while the
*master* encryption key (`APP_SECRET`) ships a publicly-known dev fallback. The inconsistency
is the bug.

Code evidence:
- Dev fallbacks present: `docker/docker-compose.dev.yml` (APP_SECRET/AUTH_SECRET lines ~249, 502, 602, 677…).
- Hard requirement, no default: same file, lines ~84, 329, 552, 720, 906.
- No generator anywhere in the CLI: the only writer of `INTERNAL_SERVICE_JWT_SECRET` into an
  env is `cli/internal/instance/instance.go:177`, and `ComposeEnv` **explicitly errors for the
  primary/default instance** ("the primary stack is managed by `lf reset`"). `lf reset`
  (`cli/internal/tools/lifecycle/reset.go`) never sets it; it is not a manifest secret
  (`manifest_secrets.go` only resolves package-declared secrets like `LIMINAL_AUTH_SECRET`).
- Prod compose (`docker-compose.yml`) correctly uses `:?Required` everywhere — **leave prod
  strict**; this is only a dev-path gap.

### Documentation contradiction

The new README (cut over from `README.DRAFT.md`) states at the Quick start:

> **Prod only:** `docker/.env` (copy from `docker/env.template`) …

i.e. it asserts the **dev path needs no `docker/.env`** — which is the *desired* behavior but
**not** the current behavior. The fix below makes the code match this claim.

### Secondary drift found (reconcile during Phase 0)

- **Model tags:** README + `local_models_preflight.go` (the actual preflight) require
  `qwen3:8b qwen3:4b gemma3:4b bge-m3`. But the `reset` tool's own parameter help and
  `reset_options.go` comments still say *"empty = qwen2.5:14b"* for the text model. A fresh
  user reading the tool help pulls the wrong model. Pick one source of truth (the preflight
  defaults are correct) and update the stale strings.

### Update — 2026-06-30, second agent pass (the "next wall")

A second agent-driven bring-up on a **git-less Windows clone** (`C:/Dev/Code/laborforge-release`)
confirms the thesis of this doc: the previously-documented wall was fixed, so this
pass sailed past it and hit a **brand-new, undocumented wall**.

- **env-bootstrap wall: PASSED.** `docker/.env` was present and generated with a
  real `INTERNAL_SERVICE_JWT_SECRET` (the §2 fix landed). No interpolation error.
- **New wall hit — CRLF line endings break `initdb`.** The clone had **no
  `.gitattributes`**, so all 65 `.sh` files were CRLF. `docker/initdb/01-rls-roles.sh`
  never executed (`#!/usr/bin/env bash\r` → invalid interpreter), so the
  `laborforge_app` / `laborforge_admin` roles were never created, and **Step 5/11
  (migrations) failed** with `password authentication failed for user
  "laborforge_admin"`. The error surfaces three layers downstream of the root
  cause, which is why it reads as a DB/credential bug, not a line-ending bug.
  - **Fix applied (in tree):** committed `.gitattributes` (`*.sh eol=lf`, `.bat`/`.ps1`
    `eol=crlf`) + normalized all `.sh` to LF. Recovery on an already-broken volume:
    normalize, then `docker compose -f docker/docker-compose.dev.yml down -v` so
    initdb re-runs on a clean Postgres volume.
- **Model-tag drift (this doc, above) confirmed live:** `lf reset --profile
  local_ollama` wired the admin agent to `qwen3:8b` (the overlay default), not the
  `qwen2.5:14b` the tool's `text_model` help implies. Pick one source of truth.
- **Local image + audio (out of scope for the original doc, recorded here):**
  image generation runs on a GPU LocalAI (auto-detected, CUDA) and works
  end-to-end; **voice does not run on the GPU image** — `cuda12-sherpa-onnx`
  crashes on load, so audio was moved to a dedicated **CPU** LocalAI
  (`docker/docker-compose.voice-localai.yml`, new). Piper TTS → Whisper STT
  roundtrip verified, $0. `scripts/setup_local_voice.py` host-side extraction does
  **not** work on Docker Desktop Windows (mount `Source` is a VM-internal
  `/run/desktop/...` path) — reuse the already-populated host model store instead.
- **Desktop app (LaborForge Console): built, but a scaffold at the time of this
  pass.** *(Superseded — no longer true; see the 2026-07-03 update just below.)*
  `wails build` succeeded (`LaborForge.exe`, WebView2 present, no CGO) but
  Bootstrap/Launch were TODO, so it could not drive the install and only handed
  off to an already-running stack.

  **Update 2026-07-03 — the Console is now a functional beta** that drives the
  install end-to-end: Docker bootstrap (streamed `RunBootstrap`), intent-based
  Setup/reset (`RunReset`), smoke verification (`RunSmoke`), stack lifecycle,
  and disk cleanup, behind a stage-aware welcome → install → setup journey
  (a single stage derived from `Status()` decides which nav items exist, where
  the app lands, and what the next-step CTA is). Honest caveats that remain:
  **not CI-built** (needs the Wails toolchain + WebView2, which the standard
  `lf` build doesn't carry), **not yet validated on a clean Windows VM**, and
  the Console binary has **no auto-update**. Current reality:
  [`cli/desktop/README.md`](../../cli/desktop/README.md).

**Takeaway for the next pass:** the friction is structural, not a one-off. Each
clone clears the last wall and finds the next. Surfacing these at the entry points
(`CLAUDE.md` "First-Run Reality", `QUICKSTART.md` reality callout) is done; keep
appending here so the knowledge accretes instead of being re-discovered.

---

## 2. Recommended architecture (for launch)

**Decision: generate `docker/.env` on first run (idempotent), shared by CLI and desktop.**
Do *not* add another hardcoded dev fallback.

Rationale — this is the "solidly architected for launch" choice:

1. **Matches the self-installation vision.** The desktop app + `lf bootstrap` story
   (`docs/plans/DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md`,
   `docs/roadmap/PLATFORM_SELF_INSTALLATION.md`) is "the platform installs its own
   dependencies and configures itself." A first-run secret bootstrap belongs in that same
   layer. Adding a public dev fallback is the opposite — it bakes a known secret into the
   image instead of provisioning per-install.
2. **One honest path for dev and prod.** Both keep the compose `:?required` posture; the
   difference is only *who* fills `docker/.env` (auto-generated for local; operator-provided
   for prod). The README's "prod only provide your own" line becomes literally true: dev gets
   one generated for it, silently.
3. **Unique secrets per install.** Every clone/desktop install gets independently-generated
   `APP_SECRET` / `AUTH_SECRET` / `INTERNAL_SERVICE_JWT_SECRET` (the three trust domains per
   `CLAUDE.md` + `SECURITY.md` + `CREDENTIAL_ARCHITECTURE.md`), instead of every dev box
   sharing the same publicly-known fallback.
4. **The machinery already half-exists.** `cli/internal/appservice/tuning.go` already does a
   *surgical upsert* into `docker/.env` (managed compose knobs) with a "never touch the
   secrets in there" contract, plus `dockerEnvPath()` resolution. The secret-ensure helper is
   a sibling of that code, not a new subsystem.

### Where it should live

- **Shared helper** (GUI-agnostic), e.g. `EnsureDockerEnvSecrets(repoRoot)` in
  `cli/internal/appservice/` (next to `bootstrap.go` / `tuning.go`) or a small
  `cli/internal/secrets`-adjacent package. Contract:
  - If `docker/.env` is absent → create it (optionally seeded from `docker/env.template`).
  - For each of `APP_SECRET`, `AUTH_SECRET`, `INTERNAL_SERVICE_JWT_SECRET`: if missing/empty,
    generate `secrets.token_urlsafe(32)`-equivalent and write it. **Never overwrite** an
    existing non-empty value (idempotent, safe to re-run, safe for prod operator values).
  - Do **not** write production-only keys (no `SECRETS_PROVIDER=gcp`, no cloud storage) — that
    was the mistake in the first manual attempt and it trips
    `modules/security/production_boot_assertion.py` in dev.
- **Call sites:**
  - `lf reset` / `lf launch` (`reset.go`, `launch_apply.go`) — call the helper *before* the
    first `docker compose` invocation.
  - Desktop `appservice` lifecycle — call it in the same place the GUI triggers
    bootstrap/launch, so the double-click path gets it too.
- **Compose:** leave both dev and prod at `:?required`. After first-run generation, the dev
  `.env` always provides the value, so the explicit failure only ever fires if the bootstrap
  helper was bypassed — which is the correct, loud failure mode.

### Acceptance for Phase 0

- `rm docker/.env && lf reset --param profile=… --param confirm=true` succeeds end-to-end
  with no manual env step.
- `docker/.env` afterward contains three distinct generated secrets and **no** cloud/prod keys.
- README statements about `docker/.env` are true against the code.
- Re-running reset does not rotate the secrets (idempotent).

---

## 3. Target seed — local-everything, $0

The objective seed (owner: "local ollama llms, local image gen, local audio; no prod keys"):

- **Profile:** `local_ollama` (fully local; every agent on host Ollama).
- **Flags:** `use_local_models=true`, `use_local_image_engine=true` (LocalAI overlay), voice/
  audio enabled.
- **Host prereq:** Ollama installed + running, models pulled (one `ollama pull` per model):
  `ollama pull qwen3:8b` · `ollama pull qwen3:4b` · `ollama pull gemma3:4b` · `ollama pull bge-m3`
  (text standard `qwen3:8b`, economy `qwen3:4b`, vision `gemma3:4b`, embeddings `bge-m3`).
- **Image engine:** dev-only overlay file `docker/docker-compose.localai.yml` (OpenAI-compatible
  LocalAI) — a *file*, not a compose profile. Reset wires it when `use_local_image_engine` is set.
- **Local audio:** voice/livekit/livekit-agents (the `voice` compose set). Confirm the local
  STT/TTS path does not silently require cloud Deepgram/ElevenLabs keys; if it does, that is a
  gap to record (the "local audio" claim must hold keyless).
- **Headless invocation (agent path):**
  `lf tools call reset --param profile=local_ollama --param confirm=true`
  (`confirm` is mandatory — it wipes the DB), or `lf launch --config <spec.json> --yes`.
- **api-keys:** `cp config/api_keys_template.yaml config/api_keys.yaml` (placeholders fine).

Pre-credit safety: `lf tools call smoke` exercises the tool surface with **no** LLM inference
before any expensive/seed step.

---

## 4. Phased roadmap

### Phase 0 — Make the dev path work + honest (code/docs) **✅ DONE on this branch**
- [x] Implemented `dockerenv.EnsureSecrets` — new package `cli/internal/dockerenv/`
      (idempotent; generates `APP_SECRET`/`AUTH_SECRET`/`INTERNAL_SERVICE_JWT_SECRET`;
      never rotates; writes only these dev-only keys; 0600). Unit-tested.
- [x] Wired into the single reset chokepoint (`ResetTool.Execute` — covers `lf reset`,
      `lf tools call reset`, `lf launch` local, and the desktop appservice which applies via
      `lf launch --config`) **and** a safety net in `ComposeUpTool.Execute` (covers
      `lf install` / `lf start`).
- [x] Removed the stray full-template `docker/.env` from triage; the helper now generates a
      clean minimal one.
- [x] Reconciled the README `docker/.env` note (now: auto-generated for dev, operator-provided
      for prod) — matches the code.
- [x] Fixed the `qwen2.5:14b` → `qwen3:8b` drift in `reset.go` / `reset_options.go`.
- **Verified:** on a simulated fresh clone (`rm docker/.env`), the real built binary generates
  the file, `docker compose config` interpolates (the original blocker), a re-run is a no-op
  (`generated: []`), and no cloud/prod keys leak (no `SECRETS_PROVIDER=gcp` → prod-safety
  assertion stays clean). A full `local_ollama` seed is Phase 1, to run in the clean clone.

### Phase 1 — Get to the target local seed (this machine, $0)
- [ ] Ollama up + models pulled; `config/api_keys.yaml` from template.
- [ ] `lf tools call smoke` (no-LLM) green.
- [ ] `lf tools call reset --param profile=local_ollama --param confirm=true` (local models + image engine).
- [ ] Re-bootstrap local coding agent (`docs/features/LOCAL_CODING_AGENT_INTEGRATION.md#post-reset-recovery`).
- **Test:** `/health`, `/api/public/status`, `/llms.txt`, frontend loads, one agent answers via
  local Ollama, one image generates via LocalAI, voice path initializes keyless.

### Phase 2 — Bootstrap-from-zero (the distribution story)
- [ ] Capture learnings + commit Phase 0/1 first (so nothing is lost when Docker is removed).
- [ ] `lf cleanup` to reclaim disk; export/note image list.
- [ ] **Uninstall Docker Desktop.**
- [ ] `lf bootstrap` (dry run) → review plan; then `lf bootstrap --execute --yes` from an
      **elevated** shell (winget install + engine start; reboot-resume if prompted).
- [ ] `lf bootstrap --launch` → hands off to `lf launch`; reach a healthy stack from zero.
- **Test:** a machine with *no* Docker reaches a running, seeded local stack via the CLI alone.

### Phase 3 — Desktop Wails app accounts for this path
- [ ] Audit `cli/desktop/` (functional beta as of 2026-07-03; was a scaffold when this doc
      was written) + `cli/internal/appservice` lifecycle phases vs the
      first-run/no-`docker/.env`/seed path. Confirm `EnsureDockerEnvSecrets` is reachable from
      the GUI launch action, not just the CLI.
- [ ] Note what is still unwired (`RunBootstrap`/`RunReset`/`RunSmoke` streaming ARE wired
      now; the open gaps are clean-VM validation, packaging/signing, and Console binary
      auto-update) — do not build it here; record the gap and where it plugs in.

### Phase 4 — Keep this doc current
- [ ] Update this file as phases complete; link from `docs/plans/DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md`.

---

## 5. Things-to-test checklist (acceptance)

- [ ] Fresh clone, no `docker/.env`: `lf reset` (any profile) boots without a manual env step.
- [ ] Generated `docker/.env` has 3 distinct secrets, no cloud/prod keys, survives re-reset.
- [ ] `production_boot_assertion` passes in dev (no `SECRETS_PROVIDER=gcp` leakage).
- [ ] RLS roles `laborforge_app` / `laborforge_admin` authenticate (no password mismatch).
- [ ] `local_ollama` seed completes keyless ($0): text, embeddings, vision, image, voice.
- [ ] Model tags documented == model tags the preflight enforces.
- [ ] `lf bootstrap` installs Docker from zero on a clean host and launches the stack.
- [ ] Desktop launch action runs the same env-bootstrap + seed path as the CLI.
- [ ] README claims verified against the live stack (the `/health`, `/api/public/status`,
      `/llms.txt` anchors the README itself recommends for diffing docs vs reality).

---

## 6. Open questions for the owner

1. **Secret bootstrap home:** `cli/internal/appservice` (shared with desktop) vs a dedicated
   `cli/internal/secrets` consumer — both work; appservice keeps it next to the existing
   `tuning.go` `.env` writer. Preference?
2. **`config/api_keys.yaml` auto-create:** `reset` already auto-creates it from the template
   with a warning. Keep silent-with-warning, or make it an explicit first-run step alongside
   the `.env` generation?
3. **Local audio keyless:** confirm the intended local STT/TTS backend so "local audio" holds
   with no Deepgram/ElevenLabs keys — or document that audio needs keys.
4. **Commit/branch:** this work is on `claude/sad-germain-956bf0` (worktree). Land Phase 0 as
   its own commit (per the one-logical-change rule) before Phase 1?

---

## 7. Runtime walls hit after a successful seed (2026-07-02)

Observed on the running `local_ollama` stack ~1h after a clean seed — these don't block
bring-up but silently degrade the first-session experience:

- **Chroma collection create race corrupts seed RAG.** Two concurrent RAG vectorization
  tasks both raced past the existence check in
  `modules/providers/vector/chroma.py:create_collection` and both called
  `create_collection`; the loser got `UniqueConstraintError` and the seed documents were
  never vectorized → memory hit rate 0% → platform `degradation_states` row. **Fixed** by
  switching to `client.get_or_create_collection`. Symptom to watch on reset: `=== CHROMA
  CREATE COLLECTION FAILED ===` + `UniqueConstraintError` in `log_entries` during seed.
- **`conversation-analysis` 600s timeout is cloud-tuned; local qwen3:8b runs take
  1000–1800s.** The resulting workflow failures tripped the "Critical: Percentage of
  workflows that fail" integrity check and **paused the Admin Ecosystem**, which then
  cascaded into agent-disabled MCP errors and onboarding failures. **Fixed**: seed YAML
  (`imports/packages/platform/system/workflows/conversation-analysis.yaml`) raised to
  1800s. Note the executor only enforces the timeout between LangGraph stream events, so a
  single slow node can overrun the limit by 20+ minutes before being flagged.
- **Host Ollama does not reliably restart after a Windows reboot.** The Startup-folder
  `Ollama.lnk` existed and was enabled, but the app was not running post-reboot; the stack
  has no preflight for this, so the failure surfaces indirectly (workflow timeouts, empty
  agent responses, 0% memory hit rate). Candidate fix: `lf`/desktop preflight that checks
  `:11434` before declaring the stack healthy, and/or a scheduled-task autostart.

---

## 8. First-login walls (2026-07-03)

The stack was healthy — and every documented way **in** was broken. Hit by the first
human actually trying to sign in to a fresh local install; a healthy seed dead-ended at
the login screen. Three independent walls stacked on the same door, plus one prereq wall
upstream:

- **Docs and CLI handed out credentials that don't exist.** `QUICKSTART.md`,
  `cli/internal/app/app.go`'s post-reset banner, and
  `INSTALLATION_AND_DEPLOYMENT.md` all said *"Login: admin@laborforge.io / admin"* — but
  the seed creates no password-login account with those credentials, so the documented
  first login fails at the password form with no hint of what to do instead. **Fix
  (landing 2026-07-03):** docs and CLI output rewritten around the real login story —
  the Console's **Superadmin access** (local dev auth bypass, below) and **magic-link
  sign-in** (with dev emails landing in the bundled Mailpit catcher, so the link is
  actually retrievable on a keyless local stack).
- **Auth links were built from a `https://laborforge.io` fallback, not the local
  stack.** `modules/api/auth.py` built magic-link and email-verification URLs with
  `os.environ.get("FRONTEND_URL", "https://laborforge.io")`; a local stack that never
  sets `FRONTEND_URL` mailed users a link to the *production domain* — a dead link
  (the token is minted by the **local** DB and valid nowhere else) that also navigated
  them off their own stack. This is exactly the class of prod-domain dependency the
  release tree must not have. **Fix (landing 2026-07-03):** links resolve via
  `modules/utils/public_base_url.get_public_base_url` — env first (`BASE_URL` /
  `APP_URL` / `FRONTEND_URL`), else derived from the request's forwarded
  headers/host — with a final `http://localhost:17003` fallback. No prod-domain
  fallback anywhere in the auth path.
- **The dev auth-bypass marker file was never created by anything.** The Console's
  "Superadmin access" (and `/console/launch`) rides the dev auth bypass in
  `modules/dev/local_auth.py`, whose gate chain requires explicit
  `ENVIRONMENT=development` + the `LABORFORGE_LOCAL_AUTH_BYPASS` env value + a local
  request host **+ `config/local_auth_bypass.flag` on disk**. The dev compose ships the
  env halves; **nothing in the tree ever created the marker file**, so the advertised
  passwordless dev sign-in silently failed on every fresh install. **Fix (landing
  2026-07-03):** the dev reset creates the marker at the same chokepoint that
  provisions `docker/.env` secrets (`ensureLocalAuthBypassMarker`,
  `cli/internal/tools/lifecycle/local_auth_marker.go`, called from `reset.go`).
  Safe by construction: the marker alone grants nothing (the other three gate
  conditions still apply), prod boots assert the file's absence, and it is
  gitignored — delete it to disable the bypass on your machine.
- **Prereq wall: the documented `ollama pull` one-liner is invalid.** README, the
  Windows/Mac installer scripts, and §3 of this doc said
  `ollama pull qwen3:8b qwen3:4b gemma3:4b bge-m3` — but `ollama pull` accepts exactly
  **one** model per invocation, so the command errors and the fresh user pulls
  *nothing*, surfacing later as the local-models preflight (or empty agent responses)
  rather than at the command itself. **Fix (landing 2026-07-03):** one `ollama pull`
  per model everywhere the command is given (README, `WINDOWS_CLICK_TO_INSTALL.ps1`,
  `MAC_LINUX_RUN_TO_INSTALL.sh`, §3 above — already corrected). The preflight
  (`local_models_preflight.go`) already printed correct per-model commands; the prose
  now matches it.

Same takeaway as §1: each pass clears the previous wall and finds the next. Bring-up is
now solid through seed; the *first-session human experience* (login, links, prereq
commands) is where the walls live today. Keep appending here.
