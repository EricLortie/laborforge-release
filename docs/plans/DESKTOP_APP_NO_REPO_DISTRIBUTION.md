# Desktop app — the no-repo distribution fork (C3)

**Status:** design / not started. Fleshes out the "C3 fork" and v2 north-star in
[DESKTOP_APP_ROADMAP.md](DESKTOP_APP_ROADMAP.md). **Recommendation: worth doing —
and the first half (publish images) is worth doing soon regardless, because it
also fixes how *prod* deploys.**

> **Where this gets built:** in the **new repo created at launch** (commit →
> clean folder → fresh repo; the data layer is reshaped at launch). This file is
> a *plan carried over*, not current-repo work. The milestones below assume that
> clean codebase.

---

## The question

Today the 11 MB desktop exe is a thin **conductor**: it installs Docker, then
shells `docker compose` against a **local repo checkout** (95 MB source → ~800 MB
working tree after `npm install`/builds) to *build* the images and run the stack.
The exe contains none of the stack.

The goal of this fork: **download one app onto a clean machine — no git, no source
tree, no dev tooling — and have it set up and run LaborForge** by *pulling
pre-built images* instead of building from source. "The way ChatGPT/Claude have
apps."

## Does it make sense to move to? — yes, with sequencing

- It is the **only** path to genuine end-user self-serve distribution. The source
  install will always be dev/operator-facing.
- The pivotal piece — **publishing images to a registry** — has **dual payoff**:
  prod *currently builds from source on the VM* (`docker-compose.yml` uses
  `build:` for `api`/`frontend`/`worker`/`mcp-*`), which is slow and fragile.
  Publishing images fixes prod deploys *and* unlocks the desktop fork. Do it once,
  benefit twice.
- It is a real fork, but **smaller than it looks** (see "≈6 images" below).

**Recommendation:** don't block launch on it. Ship the source install now. Pull
the trigger when either (a) you want public self-serve distribution, or (b) you
want to stop building images on the prod VM. Build it in the order in
[Phasing](#phasing) so prod benefits at step 1.

---

## The reframe

**No-repo desktop = the prod deployment model ("run from images"), packaged for a
desktop, with the exe generating config and pulling images instead of cloning a
repo.** Prod already *wants* to run this way; it just hasn't been given published
images yet. So this fork is mostly "make prod's run-from-images real, then point
the desktop at it."

## The pivotal unlock: publish ≈6 images (not 50)

The running stack is ~60 containers, but they come from **very few build
contexts** (verified in `docker/docker-compose.yml`):

| Image | Dockerfile | Serves | Notes |
|---|---|---|---|
| `laborforge-backend` | `Dockerfile.prod` / `Dockerfile` | api + worker + worker-low + celery-beat | one image, different `command:` |
| `laborforge-mcp` | `Dockerfile.mcp` (×35 services) | **all 35 MCP servers** | one image, different `command:` per server |
| `laborforge-frontend` | `Dockerfile.web` | frontend | static build behind nginx |
| `laborforge-mcp-runtime` | `mcp_runtime/Dockerfile` | mcp-runtime | separate runtime |
| `laborforge-voice` | `Dockerfile.voice` | voice | optional (capability picker) |
| `laborforge-ops` | `ops_runner/Dockerfile` | ops runner | optional |

Infra (`postgres`/`redis`/`chroma`/`qdrant`/`milvus`/`nginx`) is **already public
images** — nothing to publish.

So "publish LaborForge images" is **~6 images on a version tag**, not per-service.
A CI release workflow (GitHub Actions / GoReleaser) builds + pushes them to a
registry (GHCR or GCP Artifact Registry) on each `vX.Y.Z` tag, matching the app
version and the Alembic migration head.

---

## What the exe gets from the repo today, and how each is replaced

The exe depends on the repo for exactly four things. Each has a clean no-repo
substitute.

### 1. The compose file
- **Today:** finds `docker-compose.dev.yml` in the checkout (`build:` contexts +
  dev source bind-mounts for hot-reload).
- **No-repo:** the exe **embeds a compose template** that uses
  `image: <registry>/laborforge-backend:<version>` (no `build:`, no source
  bind-mounts) and writes it to `~/.laborforge/compose/docker-compose.yml`.
  Generated from the prod compose at release time; pinned to the app version.
- **Exe change:** `resolveCompose()` gains an "image install" branch — use the
  generated compose under `~/.laborforge` when no repo is found, instead of
  searching parent dirs.

### 2. `.env` / secrets
- **Today:** `docker/.env` from the repo (`APP_SECRET`, `AUTH_SECRET`,
  `INTERNAL_SERVICE_JWT_SECRET`, DB creds, ports).
- **No-repo:** the exe **generates** the env on first run — independently random
  trust-domain secrets (per [CREDENTIAL_ARCHITECTURE.md](../architecture/CREDENTIAL_ARCHITECTURE.md)),
  default DB creds, ports — and **persists** them to `~/.laborforge/.env` (stable
  across restarts; regenerating would orphan encryption-at-rest). Tenant LLM/provider
  keys are *not* baked in — they go into `ecosystem_secrets` at runtime via the
  in-app credential flow (the four-layer model already supports this).
- **Exe change:** a first-run secret generator + env writer. Bounded and
  well-specified by the existing credential trust-domain table.

### 3. Images
- **Today:** built from `build:` contexts in the repo.
- **No-repo:** `docker compose pull` the published tags. The capability picker
  pulls only the needed optional images (voice, ops, specific MCP profile).
- **Exe change:** none structurally — `docker compose -f <generated> pull` then
  `up -d`. The bootstrap/lifecycle orchestration already exists.

### 4. Seed content + reset/migration orchestration — *the hard part*
- **Today:** the exe shells `lf` from `cli/`; reset/seed read `imports/packages/**`
  and run Alembic — all assuming the source tree.
- **No-repo, three sub-pieces:**
  - **Migrations** already travel **inside** the backend image (Alembic + versions
    are baked in). `docker compose exec api alembic upgrade head`. ✓ solved.
  - **Seed content** (`imports/packages/**`, ~43 MB) gets **`COPY`d into the
    backend image** at build, so the in-container seed code can read it. ✓ a
    Dockerfile line.
  - **The `lf` orchestration** moves from "exe shells repo's `lf`" to **"exe
    `docker compose exec api …`"** — driving the seed/reset that already exists as
    Python in `modules/` (the same path behind `lf tools call reset`). Bake `lf`
    (or the equivalent `python -m`) into the backend image.
- **Exe change:** reset/seed shells `docker compose exec api <seed cmd>` instead
  of `cli/laborforge.exe`. The streamed-progress + reload-safe op tracker already
  built carries straight over.

---

## Update model

- **Today (source):** `git pull` + rebuild; version from git branch@SHA.
- **No-repo:** `docker compose pull` (new tags) + `up -d` + `exec api alembic
  upgrade head`; version from the **image tag / app version**. The exe checks the
  registry for a newer tag. The footer already detects `repo_found=false` and can
  show an image-based "update available" instead of the git affordance.

## The exe becomes dual-mode

One binary, two modes it auto-detects:
- **Source install** (repo present) — today's behavior: build, git pull/rebuild,
  Git tab. Unchanged.
- **Image install** (no repo) — generated compose under `~/.laborforge`, pull
  images, exec-based seed/reset, tag-based updates, Git tab hidden.

This keeps the dev experience intact while adding the end-user path.

## Install-size math (image install vs source install)

| | Source install (today) | Image install (this fork) |
|---|---|---|
| Download | 95 MB clone | 11 MB exe |
| On disk (pre-run) | ~800 MB working tree | ~0 (config only) |
| Setup work | `npm install` + Go + `docker build` (slow) | `docker compose pull` (fast) |
| Images | tens of GB, **built locally** | tens of GB, **pulled** (minimal profile ~2–3 GB; full ~5–10 GB) |
| Data | Docker volumes (grows) | identical |

Image install is **smaller on disk and faster to set up** — no source, no build
cache, no toolchains.

## Roadmap (verify-driven milestones)

Each milestone produces one artifact and has a concrete "done when you can prove
X" — you check it off rather than estimate it. Ordering is fixed: **M1→M2** first
(they also fix prod), then **M3→M4→M5**, then the gate **M6**, then **M7/M8**.
M1–M5 is the whole *functional* thing; **M6 is a hard gate before handing the app
to real users.** You can stop after any milestone and have shipped something real.

| # | Milestone | Artifact | Done when | Owner |
|---|---|---|---|---|
| **M0** | Choose registry | GHCR (`ghcr.io/<org>/…`), public, free | decided | you (5 min) |
| **M1** | Publish images · *fixes prod* | `publish-images` script: build/tag `:<version>`/push the ≈6 images (all 35 MCP = one image); `COPY imports/packages` + `lf` into the backend image | `docker pull ghcr.io/…/laborforge-backend:<v>` works from another machine | me; you run per release |
| **M2** | Image-based compose · *fixes prod* | `docker-compose.images.yml` — prod compose with `build:` → `image:`, no source mounts | from an **empty folder**, `docker compose -f … up -d` brings the stack up | me; you can test in ~10 min |
| **M3** | Config generation | writes random `APP_SECRET`/`AUTH_SECRET`/`INTERNAL_SERVICE_JWT_SECRET` + DB creds + ports to `~/.laborforge/.env`, once, stable | generated `.env` + M2 → API healthy | me |
| **M4** | Exe image-mode | exe detects "no repo," uses generated compose + `.env`; Start = `pull` then `up -d` | rename the repo folder, run exe → it configures, pulls, starts | me |
| **M5** | Seed/reset via exec | image-mode reset runs `docker compose exec api <cmd>` (lf + seed baked in at M1); migrations via `exec api alembic upgrade head` | fresh image stack + Reset → seeded, usable platform | me |
| **M6** | **Destructive-action gating** · **hard gate** | see section below | on an image install, Reset needs a typed phrase + impact summary + backup offer; a dev install still resets with light friction | me |
| **M7** | Update by tag | image-mode update = `pull` new tags + `up -d` + migrate; version from tag | bump a tag → exe shows "update available," applies it | me |
| **M8** | Trust polish | signed installer + image signing + auto-update | no SmartScreen warning; one-click updates | later; needs a cert (only $ cost; optional) |

---

## M6 — Destructive-action gating (the part that gates distribution)

Today the gating assumes a **throwaway dev stack** — a checkbox before Reset is
fine because losing the data is a non-event. **The moment the app is in a
stranger's hands, their stack is their real data**, and the dev-grade friction is
dangerous. So gating must scale to *blast radius* and to *install mode*. This is a
hard prerequisite for M1–M5 being safe to hand out — not a polish item.

1. **Classify every shell action by blast radius** (one source of truth):
   - *reversible* — Start / Stop / Restart (no friction)
   - *recoverable* — Rebuild / Update (restarts live services, **no data loss**) → confirm
   - *destructive* — Reset (**wipes the database**) → strong gate
   - *irreversible* — hard delete, disk compact → strongest gate
2. **Mode-aware friction.** Source/dev install keeps today's light gating
   (throwaway). **Image/distributed install gets strict gating** — the exe already
   knows its mode from M4.
3. **Typed confirmation** for data-loss ops — type a phrase (the ecosystem name or
   `RESET`), not a checkbox — plus the native OS dialog (the `ConfirmUpdate`
   pattern already exists).
4. **Honest impact summary** before a wipe: "deletes N agents · M conversations ·
   X memories — not recoverable without a backup."
5. **Backup-before-wipe.** Offer (or auto-create) an export before Reset, reusing
   the export path — and honor the `AdminSessionLocal`/RLS fix so `agent_memories`
   aren't silently dropped from the backup.
6. **Recovery path** where feasible — a pre-reset snapshot that can be restored.

*Done when:* on an image install, Reset requires the typed phrase, shows the
impact summary, and offers a backup first; a dev install still resets with light
friction; and the action-classification table is the single place that defines
which tier each action is in.

## Decisions for you

- **Registry:** public GHCR (anyone pulls; simplest; fits OSS) vs private
  (auth in the exe; controls distribution). Affects step 1.
- **Image signing:** cosign now or later (couples with C4 code signing).
- **Seed-content licensing:** `imports/packages` gets baked into (possibly public)
  images — confirm that's intended for the bundled seed set.
- **Provider keys onboarding:** the app still needs the user's LLM key to run
  agents — first-run "add a key" flow (or ship usable on local Ollama only).
- **Backend image size:** if the api image carries heavy ML deps, consider a
  slim backend + optional ML image so the minimal profile stays light.

## Risks

- **Migration/image/app version skew** — the tag, the Alembic head, and the app
  must move together; the release workflow must enforce it.
- **First-run secret generation** must be correct and persisted (a regenerated
  `APP_SECRET` orphans encrypted data) — follow the trust-domain table exactly.
- **Image size vs "lightweight"** — without the capability picker, "pull
  everything" is many GB; the picker is what delivers the light footprint.
