# Source-Available Readiness & Public Distribution Plan

**Status:** Prep largely executed; **fresh repo not yet cut.** Phases 0/1/3/4 done
(legal, secrets, hygiene, community). **Gate 1 (PII) is now materially closed:**
the seeded superuser is `admin@example.org` (PII-free, blank password/SSO-attach);
`admin/users.yaml`, `admin/ecosystem.yaml`, `org_roles.yaml` are scrubbed; the
residual `eric@laborforge.io` mentions in snapshot-travel files
(`STATE_OF_THE_STACK_AT_LAUNCH.md`, `seed_users.py`, `env.template`,
`tool_approval.py`) were scrubbed 2026-06-30. The address now survives only where
it never reaches the snapshot — the excluded `eric/` ecosystem (§2a) and the
pruned `docs/reports/` (§2b). **One gate remains before the trigger:** §7 —
actually produce + verify the clean snapshot (documented + dry-run-proven, never
run for real). New since this was written: desktop app, local image gen,
content-safety — see §2.6. **Exclude-list re-validation (2026-06-30):** see §7
step 2c (agents: exact match, no drift; +11 shared jobs carry dead excluded-tenant
refs — non-fatal).
**Owner:** (project author — see handoff note in §6)
**Last updated:** 2026-06-30 (Gate 1 PII closed; exclude-list re-validated vs current main)
**Branch:** `claude/open-source-readiness-p4toml`

This document is the plan of record for turning LaborForge from a private
working repository into a **publicly distributable, source-available**
project. It captures (a) the finalized licensing decision, (b) an audit of
the repository's current state, and (c) a phased, checkable execution plan.

> **Read this first — what kind of release this is.**
> LaborForge is a *vibe-coded art project* released as a statement: a
> demonstration that comprehensive autonomous-AI labor systems were already
> buildable by small teams. It is being released **unmaintained** — the
> author does not intend ongoing stewardship. Every decision below is shaped
> by three facts: (1) the release is **source-available, not OSI "open
> source"**, by deliberate choice; (2) there will be **no maintainer** to
> enforce license terms or interpret ambiguity; (3) the project's ethics
> travel in the **NOTICE/manifesto and seeded corpus**, not only in the legal
> text — in an agential world, downstream agents read the repo, so the stated
> intent is itself operative.

---

## 0. Release model — fresh repository, history discarded

The public release will **not** carry this repository's git history. The
prepared tree is cloned into a new folder, its `.git` is deleted, and a
**brand-new repository** is initialized with a single initial commit that
becomes the public release.

This changes what "readiness" means and simplifies several blockers:

- **No history archaeology.** Because history is discarded, anything that
  ever existed in past commits (secrets, large files) does **not** carry
  over. There is nothing to `git filter-repo`. The entire risk surface
  collapses to the **working tree at snapshot time** — whatever files are
  present and not ignored when the fresh repo runs its first `git add`.
- **`.gitignore` becomes fully effective and central.** In the current repo
  many junk/sensitive files are *already tracked*, so `.gitignore` can't drop
  them. In a fresh `git init`, nothing is tracked yet, so a **complete
  `.gitignore` excludes them automatically on the first commit** — no
  `git rm --cached` needed. The gitignore is the primary safety net.
- **Two distinct cleanup actions — don't conflate them:**
  - **Delete from the working tree** — must not exist even locally in the
    snapshot: the private key/cert, internal security/planning docs, stale
    backups, any uncleared personal content.
  - **Gitignore only** — fine to exist/regenerate locally but never commit:
    runtime output (`logs/`, `uploads/`, app data), `.env*`, build artifacts
    (the `.exe`), caches, `node_modules`, virtualenvs.

The exact steps and the verification that proves what the fresh repo will
contain are in **§7 (clean-snapshot procedure)**.

---

## 1. Licensing decision (final)

### 1.1 The license stack

The project ships under a **two-layer grant**:

1. **Base license — PolyForm Small Business 1.0.0, unmodified.**
   - Free use for any person or company that, in the prior tax year, had
     **fewer than 100** employees + contractors **and less than $1,000,000
     USD** (2019, inflation-adjusted) total revenue.
   - Permitted use is **any purpose, including commercial / for-profit**.
     PolyForm is **not copyleft** — downstream users are not required to
     publish modifications.
   - Large private entities are **excluded** (this is what keeps the
     "rich jackass making megabucks" out — they exceed the size cap and,
     with no author to sell an upgrade license, have **no path in**).
   - **Do not edit the PolyForm text.** Modifying it would make it a
     bespoke/homemade license and forfeit the recognizability and legal
     vetting that are the entire reason to use a standard license. All
     custom terms live in the separate Additional Permissions file (below).

2. **Additional Permissions grant — counterhegemonic public-sector use.**
   Layered on top of PolyForm (the GPL "additional permissions / linking
   exception" pattern), because PolyForm's size cap would otherwise lock out
   every government — including the public-sector adopters the platform's
   `canadian-sovereign` / ITSG-33 / PIPEDA posture was explicitly built for.

   > *Notwithstanding the size limits of the PolyForm Small Business
   > License, any national government and its agencies — **except the
   > governments of the United States, the People's Republic of China, and
   > the Russian Federation** — is granted a perpetual, irrevocable,
   > royalty-free license to use, run, host, and offer this software for
   > non-commercial public-benefit purposes.*

   - The exclusion is a **named list** (US, China, Russia), not a GDP index.
     This was chosen over "top N by GDP" deliberately: GDP rankings are a
     moving, source-dependent target that a license with no steward cannot
     resolve. A named list is deterministic and self-resolving forever. The
     intent is **explicitly counterhegemonic** — denying the tool to the
     three dominant great-power states while gifting it to everyone else.
   - Large governments **not** on the exclusion list (e.g. Canada) are
     re-admitted by this grant despite the size cap.
   - Excluded governments fall back to the base license, under which they
     are too large to qualify — so they have no grant.

### 1.2 Consequences to accept (state these plainly in the README)

- **This is "source-available," not "open source."** The README, repo
  description, and metadata must **not** call it "open source." Use
  *"source-available under a fair-source license."* It will be rejected from
  OSI-gated package ecosystems and some Linux distros — accepted trade.
- **No graduation path.** Because the author is walking away, a good-faith
  small user that grows past the PolyForm cap has nobody to buy an upgrade
  from. The project is structurally **capped at "small forever, or stop."**
  This is a feature for the anti-concentration intent, but say it out loud.
- **A license grants legality, not adoption.** The Canadian-government (or
  any government) path is a procurement/assurance process (security review,
  ITSG-33 control mapping, Authority to Operate) — the license only removes
  the legal barrier. Government counsel also generally prefers OSI licenses,
  so the fair-source choice adds friction there. The PIPEDA/ITSG-33 posture
  in the seed data is a head start on that pitch, not a substitute for it.

### 1.3 Files to author (Phase 0 below)

- `LICENSE` — verbatim PolyForm Small Business 1.0.0.
- `LICENSE-ADDITIONAL-GRANT.md` (or `ADDITIONAL_PERMISSIONS.md`) — the
  counterhegemonic public-sector grant in §1.1.
- `NOTICE` — the art statement / manifesto + abandonment notice +
  no-warranty disclaimer + the counterhegemonic rationale. In an agential
  release this is the operative ethics artifact; write it for a human *and*
  for a downstream agent reading the corpus.
- License metadata in `pyproject.toml` (`license` field), and a matching
  declaration in `frontend/package.json` (currently `"private": true`).
- A short licensing summary block in `README.md` pointing at all three.

---

## 2. Current-state audit (2026-06-26)

### 2.1 Already in good shape — keep

- `README.md` — strong, detailed "what is this" (583 lines). Needs only the
  license-accuracy edit (§1.2) and a defunct-node note (§2.4).
- `SECURITY.md` — real coordinated-disclosure process. **Caveat in §2.4.**
- CI: `.github/workflows/ci.yml` (frontend vitest, Go CLI tests, ratcheting
  typecheck budget); `.github/dependabot.yml`; `.github/pull_request_template.md`.
- `.gitignore` — robust; already ignores `config/api_keys.yaml`, `.env*`,
  `keys/manifest_private.pem`, per-ecosystem `api_keys.yaml`, secret debug
  dumps, etc.

### 2.2 🔴 Blockers (must fix before any public push)

| # | Finding | Detail / path |
|---|---------|---------------|
| B1 | **No LICENSE** | No `LICENSE`/`COPYING`; `pyproject.toml` has no `license` field; `frontend/package.json` is `"private": true`. Until fixed, the repo is "all rights reserved" — legally non-distributable. Resolved by Phase 0. |
| B2 | **Tracked private key** | `docker/ssl/server-key.pem` is a live `-----BEGIN PRIVATE KEY-----` (self-signed dev cert, CN `laborforge.local`, expires 2026-09-12). `laborforgecert.crt` at repo root is the matching cert. Remove from tree; generate at setup. Referenced by `docker/nginx-https.conf`, `docs/future-projects/LOCAL_HTTPS_SETUP.md`, `docs/future-projects/QUICK_HTTPS_FIX.md`. (`keys/manifest_public.pem` is a *public* key — fine to keep.) |
| B3 | **Working-tree secret scan** (history is discarded) | The release uses a fresh repo (§0), so past commits don't carry over and `git filter-repo` is unnecessary. The remaining risk is the **working tree at snapshot time**: scan files directly (`gitleaks detect --no-git --source .` / `trufflehog filesystem .`) before the first commit, with a complete `.gitignore` as the backstop (§7). |
| B4 | **Content/IP/PII review of seeded data** | `imports/ecosystems-to-migrate/sonder-uncertainly/` ships personal blog posts, research papers, and whitepapers; other seeded ecosystems carry essays and avatars. Publishing makes all of it public. Confirm authorship/rights for every seeded document and screen for personal data before release. |
| B5 | **Runtime data in the tree** | `logs/actions_2025-07-19.json` (operational log — possible PII) and `uploads/ecosystem_1/...` (content) sit in the working tree. Add `logs/` and `uploads/` to `.gitignore` so they don't enter the fresh snapshot, and delete the existing instances from the snapshot tree. (`runtime/` is source code — keep.) |

### 2.3 🟠 Strongly recommended before publishing

| # | Finding | Detail / path |
|---|---------|---------------|
| R1 | **28 MB build artifact** | `laborforge.exe`. Should not be in the fresh repo — `.gitignore` it and delete it from the snapshot tree; ship it as a GitHub Release asset and have installer scripts download it. Referenced by `WINDOWS_CLICK_TO_INSTALL.*`, `MAC_LINUX_RUN_TO_INSTALL.sh`, `cli/Makefile`, etc. |
| R2 | **Internal process docs at root, some leak attack surface** | `SECURITY_FIX_PLAN.md` (62 KB), `SECURITY_FIX_PLAN_AGGRESSIVE.md` (35 KB), `SECURITY_AUDIT_2026-02-28.md`, `SECURITY_AUDIT_2026-04-01.md` enumerate weaknesses and remediations — publishing telegraphs the threat surface. `PLAN.md`, `PLAN-theme-editor.md` (30 KB), `MERGE_BLOCKERS.md` are internal planning clutter. Move to a private location or prune to sanitized writeups. |
| R3 | **Missing community files** | No `CONTRIBUTING.md`, no `CODE_OF_CONDUCT.md`, no `.github/ISSUE_TEMPLATE/`. Add them — with a contributor note that, given the unmaintained status, PRs/issues may go unanswered. |
| R4 | **Dependency license compatibility** | Audit `poetry.lock` and `frontend/package-lock.json` (`pip-licenses`, `license-checker`). A GPL/AGPL dependency would impose copyleft and conflict with non-copyleft source-available redistribution. Resolve any incompatibility before release. |
| R5 | **Stray clutter / backups** | e.g. `config/settings.yaml.backup`, `imports/packages/platform/system/database_providers_basic.yaml.bak`, `modules/langgraph/core/agent.py.backup.REMOVED`. Remove. |

### 2.4 🟡 Polish & honesty

- **Disclosure contact will be orphaned.** `SECURITY.md` promises coordinated
  disclosure (60–90 days) to `security@laborforge.ai`. With no maintainer and
  the domain at risk (see below), that promise can't be kept. Either line up
  an owner for the inbox or rewrite `SECURITY.md` to state the project is
  unmaintained and reports are best-effort.
- **Defunct federation node.** `laborforge.io` (primary federated node) is
  offline / may be lost. Scrub or mark-as-defunct any references that imply a
  live network; don't ship a README that points users at a dead node.
- **Verify admin API-key template is placeholder-only.** `imports/packages/
  platform/ecosystems/admin/api_keys.yaml` is intentionally tracked as the
  documentation template — confirm it contains no real keys end-to-end.
- **First-run reproducibility.** Validate `QUICKSTART.md` from a clean clone
  on a fresh machine — reproducible first-run is the biggest adoption factor.
- **Agent-tooling files are now public.** `CLAUDE.md`, `AGENTS.md`,
  `CLAUDE_CODE_GUARDRAILS.md`, `.cursorrules`, `.cursor/` are fine to keep;
  just confirm they contain nothing private.

### 2.5 Seed profile & seeded-content decision (refines B4)

B4 ("content/IP/PII review of seeded data") resolved into a design decision
about **what the default seed should be** for a public release, not just a
file-by-file clearance. Decision taken (finalized 2026-06-26):

- **Default seed → `admin` + `public`.** `admin` is boot-critical (hard-coded
  `ADMIN_ECOSYSTEM_ID = 1`); `public` is a clean, non-personal demonstrative
  tenant. Nothing else installs by default.
- **Kept in-tree but opt-in (NOT default-installed), each labelled to indicate
  it is an example/demonstration ecosystem:** `brand` (LaborForge), `social`
  (The Lofts), `hipster-energy`, `athenaeum`. This preserves "variety of
  examples available" without baking them into a fresh install.
- **Deleted from the tree entirely:** `eric`, `sonder-uncertainly`, `polygone`
  (+ the game-engine / Liminal references that ride with POLYGONE).

| Ecosystem | Disposition | Why |
|-----------|-------------|-----|
| `admin` | **Keep — default** | Boot-critical. |
| `public` | **Keep — default** | Clean demonstrative public surface; no personal content. |
| `brand` (LaborForge) | **Keep — opt-in, labelled** | Project narrative; useful example, not needed in a fresh install. |
| `social` (The Lofts) | **Keep — opt-in, labelled** | Example social ecosystem. |
| `hipster-energy` | **Keep — opt-in, labelled** | Example research-art ecosystem (264 docs). |
| `athenaeum` | **Keep — opt-in, labelled** | Example tenant. |
| `eric` | **DELETE from tree** | **PII** — `ERIC_LORTIE_RESUME.md` ships a real email + phone. Hard blocker. |
| `sonder-uncertainly` | **DELETE from tree** | 345 semi-autobiographical personal posts; not the project's to publish. |
| `polygone` | **DELETE from tree** | Couples to the separate game-engine / Liminal codebase; remove those references from the public release. (It served its purpose proving external-MCP integration.) |

**Blast radius (measured 2026-06-26)** — this is a major refactor, not a small
edit, and must be verified by running the seed + Go/frontend test suites:

- `polygone`: ~160 files — 47 code (incl. CLI Go lifecycle + 6 Go/frontend
  **tests** that assert on the slug), 30 docs, 20 agent/env packages
  (`apex`/`edge`/`grid`/`node` agent packages, production env manifest).
- `sonder-uncertainly`: ~105 files — 22 code, 1 migration, 33 docs, the
  `uncertain-eric` agent package, and a **duplicate** copy under
  `imports/ecosystems-to-migrate/sonder-uncertainly/`.
- `eric`: wired into ~20 `job.yaml` `seed_assignments`, a dedicated
  `eric-public-brand` job package, a production env manifest, and the `admin`
  proof's `expected_members: [eric@laborforge.io]` in `seed_contracts.yaml`.

**Preserve, don't delete.** The fresh repo is a *snapshot/copy* (§7), so
`eric` / `sonder-uncertainly` / `polygone` and their dedicated packages are
**kept on disk and in the current repo, and simply excluded from the release
snapshot** — nothing is `git rm`'d. Only *shared* files that would dangle a
reference in the snapshot get edited.

**Mechanics for the seed effort (staged on `feat/oss-seed-reshape`):**
1. **Seed contracts/profiles** *(DONE — first commit on the branch)*: default
   (`prod_launch`) repointed to `admin` + `public`; `eric`/`sonder`/`polygone`
   dropped from the profile and the contract proof matrix; `brand`/`social`/
   `athenaeum`/`hipster-energy` kept (opt-in via `lf launch`/`SEED_ECOSYSTEM_SLUGS`);
   personal `expected_members` removed. YAML-validated.
2. **Shared-file de-reference** *(next)*: drop `eric`/`sonder`/`polygone` from
   the catalog (`imports/catalog/...`), the env manifests
   (`imports/packages/environments/{local,production}/manifest.json`), and the
   `~20` baseline job `seed_assignments`. These serve kept ecosystems too, so
   they're edited (not excluded).
3. **Snapshot-exclude list** *(§7)*: the *dedicated* dirs/files — the three
   ecosystem dirs, the duplicate `imports/ecosystems-to-migrate/sonder-uncertainly`,
   the polygone agent packages (`apex`/`edge`/`grid`/`node`), the sonder
   `uncertain-eric` package, the `game-*` + `eric-public-brand` job packages, and
   the per-tenant production env ecosystem yamls — are added to the snapshot
   `--exclude` list. Kept locally; never copied into the fresh repo.
4. **Docs (cosmetic, optional):** scrub tenant-name examples toward generic
   `example.org` — aligns with the "platform code/docs describe capabilities
   functionally, not in a tenant's voice" principle. Not a build blocker.
5. **Labelling:** mark the kept opt-in ecosystems as example/demo; update the
   QUICKSTART bundle table to match the new default.
6. **Verify:** run `lf analyze` **on the produced snapshot** (the pre-seed
   composition validator catches any dangling reference from an excluded
   package without a full seed), then a seed against the new default + the Go
   test suite before publish.

---

## 2.6 New since this plan was written (2026-06-26 → ongoing) — impact on the release

Significant work merged after the audit above. None of it blocks; most *helps*.
The one structural change is to the **distribution model (R1 / Phase 5)**.

- **Desktop app (Wails v2) — reshapes distribution.** `lf` now has a GUI shell
  (`cli/desktop/`, separate Go module so Wails/CGO stays off the lean CLI):
  double-click → native window → it bootstraps Docker, brings the stack up via
  the existing lifecycle tools, and embeds a webview of the frontend + lifecycle
  controls (start/stop/reset/logs/health). **The `.exe` is now the *product*, not
  a CLI build artifact.** R1's "gitignore the .exe, ship as a Release asset" still
  holds (never commit the binary), but **Phase 5 must now: build the desktop app,
  code-sign it, and ship it as the primary installer/Release asset.** Remaining
  desktop work (action methods streaming progress, clean-Windows-VM validation,
  packaging + code-signing) is tracked in
  [`docs/plans/DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md`](plans/DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md)
  — reconcile its phases A–C with this plan's Phase 5 before publish.
- **Local image generation (LocalAI).** Fully-local image gen wired into the
  `local_ollama` reset (brings up LocalAI + seeds image gen; host-shared model
  store, no per-stack duplication). Strengthens the **free, $0, all-local
  first-run** story — the headline adoption path for a source-available release.
  → README/QUICKSTART need a line; **R4 must be re-run** to cover the LocalAI +
  Wails dependency trees for license compatibility.
- **Content-safety gating + maturity tiers + jurisdictional gating** (design
  #1286): immutable safety floor (code) + jurisdiction×category legality matrix
  (data) + maturity tiers + clamp/enforcement. Directly mitigates the §5
  "unmaintained autonomous-agent safety surface" risk — **cite it in the NOTICE /
  README** as part of the honest framing.
- **Security-audit sweep fixed** (#1285): `payment_url` scheme validation,
  agent presence/interests authorization, admin-gated org-role + routing-rule
  creation. Hardens the released surface.
- **Docs-hygiene pass** (#1282): stale docs deprecated — a partial down-payment
  on the §7 slop-prune (still run the full prune at snapshot).
- **Public capability census** (`/api/public/capabilities`): a verifiable
  "what this does" surface — useful for grounding README claims.

**Net:** readiness is unchanged-to-improved; refresh action items are (1) rewrite
Phase 5/R1 around the desktop binary as the product, (2) re-run R4 for LocalAI +
Wails, (3) add the local-image + desktop lines to README/QUICKSTART, (4) cite the
content-safety floor in NOTICE. The two original gates (Phase 2 content/PII scrub,
§7 snapshot) are unchanged.

---

## 3. Phased execution plan

Work top-to-bottom; do not publish until Phase 0–2 are complete.

> **Progress (executed on `claude/open-source-readiness-p4toml`, then continued
> locally on `claude/hopeful-stonebraker-a6a1c5`, PR #1227):** Phases 0, 1, 3,
> and 4 are largely done (see ticks). **Done locally since the cloud pass:**
> R4 dependency-license audit (one AGPL transitive found and gated — see
> [`DEPENDENCY_LICENSES.md`](DEPENDENCY_LICENSES.md)); admin-template spot check
> (placeholder-only ✔); `cert-init` runtime regen smoke-tested (valid cert) and
> the manual `generate_dev_certs.sh` fixed for Windows/Git Bash; stale host URLs
> in `lf status` + QUICKSTART corrected (3000/8000 → 17003/17000).
> **Still outstanding before publish:** the seed-profile redesign + seeded-content
> IP/PII removal (B4, Phase 2 — see §2.5 below; decision taken: minimal default =
> admin + de-personalized brand + public); the `.exe` Release-asset wiring (R1
> residual); a full `gitleaks` pass at snapshot; and the rest of Phase 5.

### Phase 0 — Legal foundation (unblocks distribution)
- [x] Add `LICENSE` (PolyForm Small Business 1.0.0, verbatim).
- [x] Add `LICENSE-ADDITIONAL-GRANT.md` (counterhegemonic public-sector grant, §1.1).
- [x] Add `NOTICE` (manifesto + abandonment + no-warranty + rationale).
- [x] Set `license` in `pyproject.toml`; reconcile `frontend/package.json`.
- [x] Add license summary to `README.md`; remove any "open source" wording (use "source-available").
- [x] (R4) Dependency-license audit; resolve any GPL/AGPL conflict. *Done — frontend clean; the one AGPL transitive (`icalendar-searcher` via the optional CalDAV provider) is gated out of the default install (`docker/requirements-caldav.txt`). Audit + re-run commands in [`DEPENDENCY_LICENSES.md`](DEPENDENCY_LICENSES.md). PR #1227.*

### Phase 1 — Secrets & sensitive files
- [x] (B2) Remove `docker/ssl/server-key.pem`, `docker/ssl/server-cert.pem`, `laborforgecert.crt`; regenerate at runtime via the `cert-init` compose service + `scripts/dev/generate_dev_certs.sh`. *Smoke-tested (PR #1227): the `cert-init` alpine/openssl path generates a valid cert (correct `laborforge.local` SAN); the manual script was also rewritten to use that same image so it works on Windows/Git Bash (host openssl + MSYS mangled the `-subj`).*
- [x] (B3) Working-tree secret scan run (pattern-based; clean apart from the now-removed dev key). *Still run a full `gitleaks detect --no-git` at snapshot (§7).* No history scrubbing needed (fresh repo — §0/§7).
- [x] (B5) Add `logs/`, `uploads/` to `.gitignore`; delete tracked runtime data from the tree.
- [x] (§2.4) Verify admin `api_keys.yaml` template is placeholder-only. *Done — `imports/packages/platform/ecosystems/admin/api_keys.yaml` is pure documentation/comments end to end; zero real keys.*

### Phase 2 — Content, IP & privacy
- [ ] (B4 → §2.5) Reshape the default seed to **admin + public** (in progress on `feat/oss-seed-reshape`). Keep `brand`/`social`/`hipster-energy`/`athenaeum` as **labelled opt-in**; **`eric`/`sonder-uncertainly`/`polygone` are preserved locally and excluded from the release snapshot — NOT deleted**. Status: seed-contract spine **done** (default repointed, removed tenants dropped from contracts); remaining = shared-file de-reference (catalog, env manifests, ~20 job seed-assignments), the §7 snapshot-exclude list, optional doc scrub, and `lf analyze`-on-snapshot verification.
- [x] (§2.4) Scrub/mark-defunct `laborforge.io` references. *Resolved — README has no live-node claims (federation mentions are capability descriptions); the ~361 hits are internal (seed emails/code/config); the only user-facing one (QUICKSTART admin login) is cosmetic. Any remaining cleanup rides along with the seed reshape.*

### Phase 3 — Repo hygiene & de-bloat
- [x] (R1) Remove `laborforge.exe` from tracking (now gitignored). *Still: ship as a Release asset and update installer scripts before publish.*
- [x] (R2) Remove internal docs (`SECURITY_FIX_PLAN*`, `SECURITY_AUDIT_*`, `PLAN*.md`, `MERGE_BLOCKERS.md`) from the tree.
- [x] (R5) Delete stray `*.backup` / `*.bak` / `*.REMOVED` files (now gitignored).

### Phase 4 — Community & contribution surface
- [x] (R3) Add `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `.github/ISSUE_TEMPLATE/`.
- [x] (§2.4) `SECURITY.md` rewritten to state unmaintained / best-effort disclosure.

### Phase 5 — Distribution & first-run
- [ ] (§2.4) Verify `QUICKSTART.md` from a clean clone.
- [ ] **Rewrite `README.md` for launch** — done in the fresh repo *before the
  initial commit* (the public-facing audience differs from the current dev
  README; no need to churn the dev repo). Cover: what this is (demonstration
  artifact), source-available licensing, run-it (incl. the free local-Ollama
  path), and the unmaintained status. Pairs with the doc prune (§7 step 2b).
- [ ] (§7) Produce the clean snapshot: harden `.gitignore`, delete/exclude
  must-not-ship files (incl. removed-tenant content §7-2a and slop docs §7-2b),
  scan the tree, re-sign edited packages, fresh `git init`, and verify
  `git ls-files` before the first commit.
- [ ] Confirm GitHub repo settings (default merge = "Rebase and merge", per `CLAUDE.md`).
- [ ] Publish (make repo public / cut first tagged release with the `.exe` asset).

---

## 4. Open decisions still needed

- **Sub-national scope of the exclusion.** The named exclusion lists national
  *governments* (US, China, Russia). It does not address rich sub-national
  bodies (e.g. a US state). Per the author's "leave it at that," the current
  plan treats the exclusion as national-government-only; revisit only if the
  loophole matters.
- **Disclosure-contact ownership** (§2.4) — keep an inbox alive, or declare
  unmaintained.
- **Internal docs** (R2) — relocate vs. sanitize-and-keep vs. delete.

## 5. Risks & honest caveats

- Source-available status narrows distribution channels and complicates
  government adoption — accepted, by design.
- An unmaintained autonomous-agent system that strangers may deploy is a real
  safety/liability surface; the NOTICE must disclaim loudly and the README
  must frame this as a demonstration artifact, not production software.
- License terms with no steward are, in practice, a *statement* more than an
  *enforced* mechanism. That is consistent with the project's purpose.

## 6. Handoff note

The author intends not to maintain this project after release. Whoever
executes this plan should assume no follow-up: bake every grant, disclaimer,
and intent **into the repository at release time**, because nothing can be
added or interpreted by an absent maintainer afterward.

---

## 7. Clean-snapshot procedure (producing the fresh repo)

Goal: a pristine snapshot whose first `git add` captures *exactly* the files
intended for public release — no secrets, no runtime data, no artifacts.

1. **Harden `.gitignore` first** (categories in §0). Cover at minimum:
   `.env*`; secret config (`config/api_keys.yaml`, `config/sso_secrets.yaml`,
   …); private keys/certs (`*.pem`, `*.key`, `*.crt` — except any
   intentionally-public key like `keys/manifest_public.pem`); runtime output
   (`logs/`, `uploads/`, app-data dirs); build artifacts (`*.exe`, `dist/`,
   `build/`); dependency dirs (`node_modules/`, virtualenvs); caches and
   editor cruft.
2. **Delete (not just ignore) the working-tree files that must not ship:**
   `docker/ssl/server-key.pem`, `docker/ssl/server-cert.pem`,
   `laborforgecert.crt`, `laborforge.exe`, internal docs
   (`SECURITY_FIX_PLAN*`, `SECURITY_AUDIT_*`, `PLAN*.md`, `MERGE_BLOCKERS.md`),
   stray `*.backup` / `*.bak` / `*.REMOVED`.
2a. **Snapshot-exclude the removed-tenant content (§2.5) — `rsync --exclude`,
   NOT delete (these are kept locally). COMPLETE set, derived 2026-06-26 from a
   staged dry-run (any agent package whose `target_ecosystem` is a removed tenant
   + the tenant-dedicated job/MCP/env packages):**
   - Ecosystems: `imports/packages/platform/ecosystems/{eric,sonder-uncertainly,polygone}/`
     and `imports/ecosystems-to-migrate/sonder-uncertainly/`
   - Agent packages (12, by `target_ecosystem`): `imports/packages/agents/{apex,edge,grid,node,prism,signal,vector,vertex,void}/` (polygone), `.../buddy/` + `.../internal/` (eric), `.../uncertain-eric/` (sonder)
   - Job packages (11): `imports/packages/jobs/{game-commander,game-director,game-engineer,game-observer,game-tester,liminal-game-orchestrator,polygone-dev,polygone-marketing,polygone-studio-rhythm,sonder-uncertainly-publisher,eric-public-brand}/`
   - MCP servers (game/Liminal): `imports/packages/mcp_servers/{liminal-game,unity-mcp}/`
   - Env overlays: `imports/packages/environments/*/ecosystems/{eric,polygone,sonder-uncertainly}.yaml` (and scrub the parent `environments/{local,production}/manifest.json` ecosystem lists, or exclude the author-specific prod overlay outright — see step 6 re-sign).
2c. **Seed-critical scrubs (the dry-run found these; they would otherwise FAIL or
   leak PII). These edit kept, signed files → do them in the snapshot and re-sign
   the platform package (step 6):**
   - `imports/packages/platform/system/org_roles.yaml` — remove the role
     `seed_assignments` to `eric`/`sonder-uncertainly`/`polygone` and the
     `eric@laborforge.io` entries. `seed_reference_validation` **errors** on role
     assignments to unknown ecosystems, so leaving these breaks the seed.
   - `imports/packages/platform/ecosystems/admin/users.yaml` + `ecosystem.yaml` —
     remove the seeded `eric@laborforge.io` user (username/github/timezone) and
     the admin-team observer membership. **PII** in the default seed.
   - Cosmetic-only (optional, scrub at re-sign for polish; otherwise inert):
     the no-op `ecosystem_slug:` lines in shared multi-tenant jobs
     (`baseline-*`, `campaign-manager`, `caller`, …), comment/doc mentions
     (`instance_config.yaml`, `mcp_server_registry.yaml`, `capability_taxonomy.yaml`,
     admin `DEMO_TENANT_CONTENT.md`), and `clubhaus` persona flavor text.

   **Dry-run result (2026-06-26):** staged `git archive HEAD` + the excludes
   above → 9,427 → ~8,078 files; docs 1,418 → 842. Verified: no tenant content
   dirs, no `config/api_keys.yaml`, no private key (public key present), default
   profile resolves to `[admin, public]`. Only the no-op/cosmetic refs above plus
   the two must-fix scrubs remained.

   **Exclude-list re-validation (2026-06-30, against current main — the
   dry-run above was 4 days + ~120 PRs stale):**
   - **Agent packages — exact match, no drift.** Every agent package whose
     `manifest.json:target_ecosystem` is a removed tenant is precisely the 12
     listed in step 2a (`apex,edge,grid,node,prism,signal,vector,vertex,void`
     → polygone; `buddy,internal` → eric; `uncertain-eric` → sonder). No new
     excluded-tenant agents appeared.
   - **Job packages — one new class to scrub (non-fatal).** Beyond the 11
     tenant-*dedicated* jobs already excluded (step 2a), **11 *shared*
     multi-tenant jobs still list a removed tenant in their `target_ecosystems`
     array:** `baseline-{a2a,human-interaction,workflow}`, `campaign-manager`,
     `caller`, `ci-engineer`, `ecosystem-settle-in`, `internal-operations`,
     `local-assistant`, `video-producer`, `visual-archivist`. These are KEPT
     (shared), so the fix is to **scrub the dead `eric`/`polygone`/
     `sonder-uncertainly` entries from their `target_ecosystems`**, NOT exclude
     them. Per the 2026-06-26 dry-run, a job pointing at a missing ecosystem is
     **non-fatal** (skipped, unlike role assignments which error), so this is
     release polish, not a blocker — but it should be done at the snapshot
     re-sign (step 6) and confirmed by `lf analyze` (step 7).

   **0-cost seed run (2026-06-26):** `lf tools run reset --profile local_ollama`
   (host Ollama, qwen2.5:7b — no cloud, $0) completed **exit 0, total_errors: 0,
   health_check: true**: 1 ecosystem (admin), 17 agents, 33 MCP servers, 821
   tools, 56 workflows. Confirms the minimal stack installs/seeds/boots free.
   *Finding:* job packages whose **owner ecosystem** isn't in the active seed
   emit a **non-fatal** `Owner ecosystem not found` (skipped, total_errors=0) —
   the removed-tenant jobs (`eric-public-brand`, `liminal-game-orchestrator`,
   `polygone-*`) are excluded so they vanish; the kept opt-in-tenant jobs
   (`brand-team-coordination`, `hipster-twelve-vibe-sprint`, `metrics-review`,
   `roadmap-review-cycle`, brand/hipster-owned) will log the same harmless line
   under the `admin+public` default until those ecosystems are opted in. Tidy-up
   optional (the seed completes clean either way).

   The shared-file de-reference (step 1 / §2.5) must have removed every
   reference to these before the snapshot, so `lf analyze` on the snapshot
   passes (step 6).
2b. **Prune slop documentation (decision 2026-06-26: rule-based "prune obvious
   slop").** Of ~2,334 tracked `.md` files, ~800–1,000 are internal process
   exhaust that a public puller does not need. Kept locally; excluded from the
   snapshot. Rule:
   - **Exclude whole internal-exhaust dirs:** `docs/{analysis,implementation-history,
     implementation,future-projects,reports,bugs,project-management,archive,
     generated,operations,planning,_maintenance,migrations,runbooks,design}/`.
   - **Exclude process-exhaust filename patterns everywhere** (incl. inside
     kept dirs like `features`/`architecture`): `*_AUDIT*`, `*HANDOFF*`,
     `*_SUMMARY*`, `*_COMPLETE*`/`*COMPLETION*`, `*PHASE[0-9]*PROGRESS*`,
     `*_FIX*`, `*INVESTIGATION*`, `*REMEDIATION*`, `*TRANCHE*`, `*POST_PR*`,
     and dated `*20(25|26)-[0-9][0-9]*`.
   - **Keep:** root docs (README — rewritten per §3 Phase 5 — plus QUICKSTART,
     CLAUDE.md, AGENTS.md, SECURITY.md, CONTRIBUTING, CODE_OF_CONDUCT, LICENSE
     files, NOTICE) and the load-bearing dirs `docs/{architecture,development,
     deployment,tutorials,testing,security,security-compliance,installer,
     app-functionality,ui-components,technical-overview,troubleshooting}/`
     (with the slop-pattern files above still pruned out of them).
   Review the resulting kept-set once before commit; this is a heuristic, not a
   hand-curation.
3. **Snapshot from a tree the app has never run in** (or ensure every runtime
   output dir is gitignored) — otherwise a "fresh install" test run will
   litter `logs/`, `uploads/`, and data dirs into the snapshot.
4. **Scan the working tree for secrets** (not history):
   `gitleaks detect --no-git --source .` (or `trufflehog filesystem .`).
   Resolve every hit.
5. **Clone to a new folder, drop history, re-init** — excluding `.git` and the
   removed-tenant paths from step 2a:
   ```bash
   rsync -a --exclude='.git' \
     --exclude='imports/packages/platform/ecosystems/eric' \
     --exclude='imports/packages/platform/ecosystems/sonder-uncertainly' \
     --exclude='imports/packages/platform/ecosystems/polygone' \
     --exclude='imports/ecosystems-to-migrate/sonder-uncertainly' \
     --exclude='imports/packages/agents/apex' --exclude='imports/packages/agents/edge' \
     --exclude='imports/packages/agents/grid' --exclude='imports/packages/agents/node' \
     --exclude='imports/packages/agents/uncertain-eric' \
     --exclude='imports/packages/jobs/game-*' --exclude='imports/packages/jobs/eric-public-brand' \
     ./laborforge/ ./laborforge-release/
   cd ./laborforge-release && git init && git add -A
   ```
6. **Re-sign edited packages with the existing key** (decision 2026-06-26: reuse
   `keys/manifest_private.pem`, which lives in the main checkout — never copy it
   into the snapshot). The platform package signature was invalidated by the
   `seed_contracts` repoint, and any package whose tenant-name references were
   scrubbed needs re-signing. Sign via `cli/internal/tools/packages/signing.go`
   (`ManifestSigner`); ship only `keys/manifest_public.pem`. At seed these are
   info-level either way, so this is release-hygiene, not a hard blocker.
7. **Verify before the first commit** — the gate that proves release contents:
   ```bash
   lf analyze            # pre-seed composition validator — must PASS (no dangling
                         # references to the excluded tenant packages)
   git status            # review the staged set
   git ls-files | sort   # the EXACT file list that will be published
   ```
   Grep the list for `pem|key|crt|secret|\.env|\.exe|api_keys\.yaml` (confirm the
   PRIVATE key did NOT come along), and for `eric|sonder-uncertainly|polygone`
   to confirm the excluded content is absent.
8. **Add the license files (§1.3), commit, and publish** per Phase 5.

---

## Versioning & release

Decided 2026-06-27. The public launch version is **`0.1.0`** — full policy in [`VERSIONING.md`](../VERSIONING.md).

- **Why `0.1.0`:** a fresh public repo (§0) plus a reset data layer make this the genuine *first version of
  the public artifact*. Semver `0.x` signals no stability / data guarantees, matching "released
  **unmaintained**, demonstration artifact." The internal `0.37.x` development numbering is discarded
  history; it does not carry over. No `1.0.0` is planned.
- **Anchored in:** root `VERSION` (canonical) → mirrored in `frontend/package.json` and
  `instance_config.yaml` (the value the running instance reports), and the `v0.1.0` git tag (the CLI stamps
  its version from `git describe --tags`).
- **CHANGELOG:** a fresh root [`CHANGELOG.md`](../CHANGELOG.md) starts at `[0.1.0]`. The abandoned
  `docs/project-management/version-control/CHANGELOG.md` (internal, last `0.37.77`) stays out of the snapshot.
- **Release CI:** [`.github/workflows/release.yml`](../.github/workflows/release.yml) — on a `v*` tag it
  builds the cross-platform `lf` CLI archives (`make release`) and publishes a GitHub Release with them as
  assets (satisfies R1's "ship the CLI as a Release asset"). The Wails desktop `.exe` is **not** built there
  yet (needs the Wails toolchain + WebView2 + code signing) — add a separate job when ready.

**At publish:** after the clean snapshot is verified (item 7), set the in-tree version mirrors to `0.1.0`,
commit, then `git tag v0.1.0 && git push --tags` to trigger the release workflow.
