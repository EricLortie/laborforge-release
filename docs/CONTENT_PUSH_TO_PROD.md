# Pushing New Content from Local to Prod

How to get new seeded content (agents, avatars, documents, ecosystem assets) that
already lives in the repo packages onto a **running prod** — safely, and aligned
with the stack's data-safety and operator-substrate principles.

> **TL;DR.** Prod deploys are no-seed, so new package content never reaches prod
> on its own. Do **not** run a full or scoped seed on prod to fix that — even
> `--only agents` drags in credential/provider/model-catalog side effects. Until
> a true content-only push exists, use the **surgical targeted-import** pattern in
> §3: a minimal, single-entity script that touches only the content row, proven on
> local, explicitly authorized, verified.

## 1. The problem: no-seed deploys don't carry content

Prod deploys are **no-seed** (`scripts/debug/prod_deploy_no_seed.sh`): they
`git pull` + rebuild + recreate containers, but **never re-run the seed**. Named
volumes (Postgres, object storage) persist untouched. That's deliberate — it's
what makes a deploy safe: no data loss, and no re-baking agents `is_active=False`
against a degraded chat-provider default.

The cost: **content added to the repo packages *after* prod's original seed never
reaches prod automatically.** A freshly-seeded local stack has it; prod doesn't.

This is exactly how the 16 Hipster Energy agent avatars ended up present in
`.local` but absent on `.io` — the static `avatar.png` files were added to the
agent packages after prod's launch seed, and no deploy re-imports them. (The 13
with static files were back-filled via the §3 pattern on 2026-06-24; the other 3
use the rendered orb-visualizer and need no file.)

## 2. The mechanisms, and why most are wrong for this

| Mechanism | What it does | Use for content push? |
|---|---|---|
| **Full seed** (`lf db_seed`) | Wipe + reseed from YAML | ❌ Data loss. And reseeding against a degraded provider bakes agents `is_active=False`. |
| **Scoped seed** (`lf db_seed --only agents`) | "Update and maintain" — reconcile one scope additively | ⚠️ **Not cleanly scoped.** Verified on local: `--only agents` *also* re-imports API keys (64), provider configs, the file-storage providers, and the full **3,505-model catalog** as implicit prerequisites. Run against prod's live `ecosystem_secrets`, that risks overwriting runtime credentials with seed-config values. |
| **Ad-hoc `docker exec` DB write** | Raw prod-DB mutation via shell | ❌ Bypasses deployment guardrails; blocked by policy. Prod writes must be auditable, not raw shell. |
| **Audited gateway** (`/api/external/tools/*`) | Scoped, logged operator tools | ✅ *Preferred* — but no content-push tool exists today. Importing a package file into storage + setting a URL is a seed-type op, not a generic agent-update. |

### Why the scoped-seed side effects matter

`config/api_keys.yaml` is **seed-time only**; the canonical runtime credential
store is the `ecosystem_secrets` table, mutated through `UnifiedCredentialService`.
Re-running the seed re-imports `api_keys.yaml` over the top of that. If prod's real
keys were ever set at runtime (the intended path) rather than baked into the YAML,
a reseed can silently clobber them — and you'd only find out when tokens return and
a provider authenticates with a stale value. That's an unacceptable risk to take on
a cosmetic content push.

## 3. Interim best practice: the surgical targeted import

Until proper tooling exists (§4), push content with a **surgical, single-entity
script** that touches *only* the content and nothing else:

1. **Diagnose** — confirm precisely what's missing on prod (e.g. *N* agents with
   `avatar_url IS NULL`), and that the source assets are **static files in the
   repo**. Generated assets (avatars/logos/branding) need the image provider —
   defer those to token-return.
2. **Reuse the seeder's *leaf* helper, not the pipeline.** For avatars that's
   `YAMLSeeder._upload_seeded_agent_image_from_file(file_path, ecosystem_id, agent)`,
   which uploads one package file → storage and returns the hosted URL. Set only
   the one field (`avatar_url`). **Never** call `run_seed.py` or the full
   `YAMLSeeder.seed_*` entry points — those are what pull in credentials/providers.
3. **Prove it on local first.** Null one record, run the import, and verify it
   (a) back-fills that record and (b) **skips records that already have the field**
   (idempotent — no double-uploads, no churn on healthy rows).
4. **Get explicit authorization** for the prod write, then run it and **verify**:
   count the affected rows and spot-check the rendered result on the public surface
   (e.g. `/discover/agents`).

This is exactly how the Hipster avatars shipped: instantiate
`YAMLSeeder(Path("imports"), environment="production")`, iterate the ecosystem's
agents, and for each one missing `avatar_url` that has a
`imports/packages/agents/<slug>/files/avatar.{png,jpg,…}`, upload it and set the
URL. Result: **13 imported, 3 visualizer-only skipped, zero credential/config rows
touched.**

### Hard rules

- **Never** run a full or scoped seed on prod *to push content.* The
  credential/provider/model-catalog side effects and the degraded-provider re-bake
  risk are never worth a content change.
- **Separate "content" from "config" in your head.** Agents, avatars, documents,
  and ecosystem assets are safe to push *additively*. Credentials, provider
  configs, and the model catalog are **runtime-authoritative** and must not be
  reasserted from seed YAML as a side effect.
- **Only static assets push without the LLM.** Generated media
  (`ENABLE_AGENT_AVATAR_SEEDING`, `ENABLE_ECOSYSTEM_BRANDING_SEEDING`) needs the
  image provider; leave it for when credits return.
- **Idempotent or nothing.** The script must skip already-populated rows so it can
  be re-run safely and never re-uploads a file that's already hosted.

## 4. What we should build (aligned with stack intention)

The stack already commits to: no-seed data safety, runtime-authoritative
credentials, the "four doors converge on `entity_management` services" write
spine, and operator actions through the **audited gateway** rather than raw shell.
A first-class content push fits all four:

1. **Orthogonal seed sub-scopes.** Split today's monolithic scopes so content
   reconciles *without* dragging in credentials/providers — e.g.
   `lf db_seed --only agent-media` (avatars/covers/logos), `--only documents`,
   `--only agents-config` (persona/instructions/tools, no media). Make the
   api-key and provider-catalog imports **opt-in prerequisites**, not implicit
   every-run steps. Then `--only agent-media` on prod is genuinely surgical and the
   §3 hand-script becomes unnecessary.
2. **A `content push` command** — first-class, guardrailed, idempotent:
   `lf content push --ecosystem <slug> [--dry-run]`. It diffs repo packages against
   prod, imports *only* content additively through the `entity_management` services
   (the same write spine the four doors use), and never touches credentials.
   Dry-run prints the diff; apply executes and reports counts.
3. **Expose it through the audited gateway.** Per the operator-substrate thesis, a
   content push to prod should be a *scoped, logged* gateway action — not a raw
   `docker exec`. That is what makes it repeatable, reviewable, and aligned with
   "gateway over DB writes."
4. **Wire it into CD.** Content merged to `main` should reach prod through the
   deploy pipeline (a post-deploy `content push` step), closing the local↔prod
   content gap automatically. This is the content half of the
   Octopus/Terraform-grade CD capability the platform still needs.

Until 1–4 exist, the §3 surgical targeted-import pattern is the sanctioned interim
path: minimal blast radius, proven on local, explicitly authorized, verified.

---

_Owner: operator agent. Companion to [`scripts/debug/prod_deploy_no_seed.sh`](../scripts/debug/prod_deploy_no_seed.sh)
and the scoped-seed work (`lf db_seed --only`). Update as the §4 tooling lands._
