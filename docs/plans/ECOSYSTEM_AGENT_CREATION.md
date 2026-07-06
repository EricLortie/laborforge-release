# Ecosystem & Agent Creation — Launch Audit

**Status:** Audit complete 2026-07-01. **P0 + P1-5 implemented 2026-07-01**
(convergence bugs closed, missing cascade defaults seeded, service/model
defaults reconciled — see the ✅ markers in §2/§3.2/§4.2/§6). Creation works via
the seeded/admin path; still **not launch-ready for self-service** (the P1
self-service surface, §6 item 4, remains a decision + build).
**Scope:** Every surface that creates an ecosystem or an agent — REST, MCP, CLI/Seed,
UI — plus the flags that govern creation, the cascading defaults from admin, and
how created entities are found and actioned.
**Method:** Four parallel code audits (surfaces, entity-service defaults, cascading
config, access/discoverability). File:line references throughout.

---

## 0. Executive summary

- **Convergence spine holds.** All four "doors" (Import/Seed, REST, MCP, UI) funnel
  ecosystem and agent *writes* through `EcosystemService` / `AgentService`
  (`modules/services/entity_management/`), which own defaults, validation,
  versioning, and post-create hooks. The two REST bypasses found in the audit
  (`auth.py`, `internal_admin.py`) were closed 2026-07-01 — see §2.
- **Three overlapping ecosystem-create endpoints** still exist across three files
  (all now converged on the service) — **consolidation to one canonical path**
  remains open (§6 item 6).
- **Admin seeds the full capability ladder** — text, background, embedding, image,
  vision, audio, plus **`reasoning`**, **`video_generation`**, and
  **`code_generation`** (added 2026-07-01; see §4.2).
- **Agent service/model defaults aligned** — `chat_policy`, `chat_rate_limits`,
  `confidence`, and `memory_scope` column defaults now match `AgentService.create()`
  (§3.2).
- **No self-service tenant path.** Ecosystem creation is **superuser-only**; there
  is no public signup/approval flow. Agents are member-gated (+ feature flags +
  subscription check).
- **Everything defaults to private + unlisted**, so nothing appears in `/discover`
  until `listed=true` + `access_level=public` are explicitly set.

**Launch verdict:** **operator-provisioned launch** (superuser seeds tenants) is
in good shape for creation — P0 blockers are closed. A *self-service* launch
(public users create ecosystems/agents) still needs the tenant-signup surface
(§6 item 4) and ecosystem-create UI (§6 item 11).

---

## 1. The convergence spine

Per `modules/CLAUDE.md`, platform entity writes must go through the entity
services; the four doors converge there so a row created via one door is
bit-identical to one created via another:

| Door | Ecosystem create | Agent create |
|---|---|---|
| **Seed/Import** (`yaml_seeder.py`) | ✅ `EcosystemService.upsert_by_slug()` (`:556-704`, `UpdateMode.SEED`, `system_bootstrap=True`) | ✅ `AgentService.upsert_by_slug()` (`:890-1139`) |
| **REST** | ✅ all three endpoints → `EcosystemService.create()` — see §2 | ✅ `AgentService.create(pathway=API_CREATE)` (`modules/api/agents.py:983`) |
| **MCP** (admin server) | ✅ `EcosystemService.create()` (`ecosystem_management.py:537`) | ✅ `AgentService.create(pathway=ADMIN_MCP)` (`ecosystem_management.py:978`) |
| **UI** (frontend) | ❌ **no UI** — API only | ✅ `POST /api/agents` (`frontend/src/api/index.ts:324`, `AgentEditPage.tsx`) |

**Post-create hooks the services run:** ecosystem → summary trigger, baseline-job
provisioning (`EcosystemInitializationService.provision_baseline_jobs()`),
MCP-instance bootstrap, versioning. agent → consent workflow (pathway-specific),
FollowGraph bootstrap, SEO enqueue, A2A card-cache invalidation, check-in sync,
versioning.

---

## 2. Ecosystem-create — three REST endpoints (converged; consolidation open)

| Endpoint | File:line | Auth | Convergence |
|---|---|---|---|
| `POST /api/admin/ecosystems` | `admin.py:105` (router `:77`) | **superuser** (`get_current_superuser` at router) | ✅ `EcosystemService.create()` (`:160`) — **canonical** |
| `POST /api/auth/admin/ecosystems` | `auth.py:1521` | `current_superuser` | ✅ `EcosystemService.create()` (`:1594`) |
| `POST /api/internal/admin/ecosystems/create` | `internal_admin.py:1335` | `current_superuser` | ✅ `EcosystemService.create()` (`:1367`) |

Three superuser endpoints doing the same thing. Agent-create is clean by contrast:
one REST path (`agents.py:802-1012`), one MCP tool, both converged.

> ✅ **Done (2026-07-01).** Both `auth.py:1521` and `internal_admin.py:1335`
> now route through `EcosystemService.create()` (baseline jobs, MCP bootstrap,
> summary trigger, versioning all fire in the service; the manual
> `trigger_summary_if_needed` calls were removed to avoid double-firing).
> `auth.py` also had a latent bug — its broad `except Exception` swallowed the
> slug-conflict `HTTPException(400)` into a `500`; now it re-raises HTTPException
> and closes the session in `finally`. The convergence CI guardrail
> (`scripts/maintenance/check_direct_orm_writes.py`) is green. **Consolidating
> the three endpoints into one canonical path (§6 item 6) is still open** — the
> two are converged but not yet removed/redirected.

---

## 3. Creation defaults (what a new entity gets)

Required field for both: **`name` only**. Everything else defaults.

### 3.1 Ecosystem (`ecosystem_service.py:212`)
| Field | Default | Note |
|---|---|---|
| `slug` | auto from name | globally unique |
| `is_active` | `True` | |
| `listed` | **`False`** | not discoverable |
| `access_level` | **`"private"`** | |
| `indexable` / `featured` / `verified` / `is_platform` | `False` | |
| `access_config` | merged with `ECOSYSTEM_ACCESS_DEFAULTS` (`access_policy.py:41`) | never empty |
| `interaction_policy` | merged with `ECOSYSTEM_INTERACTION_DEFAULTS` → `default_chat_policy="disabled"`, `allow_anonymous=True` | |
| `rate_limits` | `{views_per_hour:100, chats_per_hour:10}` | |
| `fork_policy` | `"disabled"` · `attribution_required=True` · `commercial_use_allowed=False` | |
| `a2a_enabled` `True` / `ap_federation_enabled` `True` / `ap_default_visibility` `"public"` | | |
| `settings` | run through `_build_default_settings()` (adds `ui.chat.typing_indicator`) | |
| `model_config` | **absent if omitted** | ⚠️ if caller passes `{}`, it's stored → *breaks inheritance* (`imports/CLAUDE.md`) |
| `description`/prompts/urls/`contact_email`/`primary_agent_id` | `None` | |

### 3.2 Agent (`agent_service.py:155`)

Canonical defaults: `AgentService.create()` and the matching `_models_core.py`
column defaults (aligned 2026-07-01 — see blockquote below).

| Field | Default | Note |
|---|---|---|
| `slug` | auto (`generate_unique_agent_slug()`) | globally unique |
| `enabled` | `True` | if `False` → `settings.disabled_by/disabled_reason` populated |
| `listed` | **`True`** | ← opposite of ecosystems |
| `access_level` | `"inherit"` | inherits ecosystem tier |
| `chat_policy` | `"rate_limited"` | service + model aligned |
| `chat_rate_limits` | `{per_hour:20, per_day:200}` | service + model aligned |
| `fork_policy`/`embed_policy` | `"disabled"` | |
| `confidence` | `0.8` | service + model aligned |
| `memory_scope` | `"session"` | service + model aligned |
| `is_platform_agent` | `False` | promoting to `True` needs system privilege |
| `model`/`provider` | **cascaded from ecosystem** `model_config.text_generation` if omitted; **no inventory validation** (deferred to runtime) | if ecosystem default missing → `None` → runtime failure |
| `consent_status` `"pending"` / `awaiting_onboarding` `True` | | consent workflow triggers even on seed |
| `capabilities`/`tools`/`tags` | `[]` (tools = eco defaults + agent + system-if-platform, deduped) | |
| `persona`/`instructions`/`email`/`public_description` | `None` | |

> ✅ **Done (2026-07-01).** The `_models_core.py` Agent column defaults were
> aligned to the `AgentService.create()` values (the canonical convergence door
> per `modules/CLAUDE.md` rule #7): `confidence` 0.85→0.8, `memory_scope`
> `"all"`→`"session"`, `chat_policy` `'disabled'`→`'rate_limited'`,
> `chat_rate_limits` `{10,100}`→`{20,200}`. No migration needed (Python-side
> `default=`, no `server_default`). Direction was model→service because every
> converged create already yields the service values; this only changes stray
> raw inserts to match, no behavior change for real creates. Code comments on
> both sides now cross-reference to prevent re-divergence. No existing test
> asserted the real column defaults (why this drifted unnoticed) — a
> flush-and-assert integration test would lock it in (§6 item 13).

---

## 4. Cascading defaults from admin

**Cascade order** (`cascading_config.py:227`): `Agent → Ecosystem → Admin (id=1) →
system hardcoded`. `model_config` cascades per-capability; `settings.*` cascades
only for keys in **`SETTINGS_TO_SYNC`** (164 keys, `settings_merge.py:43-165`) —
**keys not on that list are silently dropped on seed** (no warning).

### 4.1 What admin seeds as the cascade root (`admin/ecosystem.yaml`)
`model_config`: text_generation, background_text_generation, embedding,
image_generation, image_analysis, vision_analysis, audio_generation,
audio_transcription, **reasoning**, **video_generation**, **code_generation**
— each with provider+model (+ text has a fallback chain).
`settings`: voice_config, hotkeys, rate_limits, session_config, payments
(placeholder mode), persona_scoring, osprey (observe/fail-open), custom_fields,
landing. system_prompt = the platform base prompt; ecosystem_prompt = `""`.

### 4.2 Extended capability defaults (seeded 2026-07-01)

These three capabilities were missing from the admin cascade root at audit time;
they are now seeded so generic requests resolve instead of failing to null:

| Capability | What was seeded |
|---|---|
| **`reasoning`** | `model_config.reasoning` — points at the working text chain; Tier-0 agents still override to frontier per-agent. Local overlay maps `reasoning`→qwen3:8b. |
| **`video_generation`** | `model_config.video_generation` — image SKU placeholder for cloud; in the local overlay's `DROPPED_CAPABILITIES`, so local mode reports unavailable instead of 401ing a dead cloud provider. |
| **`code_generation`** | `model_config.code_generation` — same model as text (cloud) + added to the local overlay (→ local text model) so it resolves in both cloud and local-only mode. |

> **Model-name discipline:** per `modules/CLAUDE.md` "Never Hardcode Model
> Names," the three new entries reuse models **already vetted in the same
> admin `ecosystem.yaml`** (no new SKUs introduced). `reasoning` and
> `code_generation` point at the working text model; `video_generation` reuses
> the image SKU as a placeholder. Operators wanting a frontier reasoning model
> or a real text-to-video provider should swap those per the inline comments.

**Remaining cascade traps** (still open — §6 items 7–8):
- **Embedding dimension mismatch** — the embedding *model* cascades, but its
  *vector dimension* is a separate hardcoded table (`memory/constants.py:45`). A
  tenant overriding embedding to a model not in that table (e.g. a 1024-dim model)
  inserts into the `vector(1536)` column → failure. Validate on seed.
- **Admin YAML is the single source of truth** for `model_config` — a typo in a
  model id cascades to every ecosystem and agent, with no fallback. Add a CI check
  of admin model names against the provider catalog.
- **`SETTINGS_TO_SYNC` silent-drop** and **top-level keys under `settings:`**
  (`voice_config`, `session_config` must be top-level, not nested) — add a
  seed-time validation pass that warns on unknown/misplaced keys.

---

## 5. Access control, visibility & discoverability

### 5.1 Who can create
| Entity | REST | MCP | Gates |
|---|---|---|---|
| **Ecosystem** | **superuser only** (`admin.py:77` router dep) | admin server (system/agent context) | none beyond superuser; **no per-user quota enforced** |
| **Agent** | ecosystem **member** (`require_ecosystem_membership`, `agents.py:846`); superuser bypasses | admin server (ecosystem-scoped or system) | feature flags `agent_management.{creation_enabled:true, require_membership:true, max_agents_per_ecosystem:0=unlimited}` + `SubscriptionEnforcementService.check_can_create_agent()` → 402 |

### 5.2 Visibility flags → creation default → what they gate
- Ecosystem: `is_active`(T, integrity may flip), `listed`(**F**), `access_level`
  (**private**; enum private/none/direct_link/members/authenticated/public),
  `indexable`(F, SEO), `featured`(F, curator), `interaction_policy.default_chat_policy`(disabled).
- Agent: `enabled`(T), `listed`(**T**), `access_level`(**inherit**),
  `chat_policy`(`rate_limited` — service + model aligned; see §3.2),
  `is_platform_agent`(F → cascades to all ecosystems when T).

### 5.3 `/discover` predicates (`modules/api/discover.py`)
- **Ecosystem, anonymous:** `is_active AND listed AND access_level='public'`.
  Authenticated non-member adds `'authenticated'`; members also see their own;
  superuser sees all active.
- **Agent, anonymous:** `enabled AND listed AND access_level IN ('public','inherit')
  AND ecosystem is public+listed`. Members also see agents in their ecosystems
  (incl. unlisted).

Net: a freshly-created ecosystem is invisible in `/discover` (private+unlisted);
an agent is `listed=true` but still hidden until **its ecosystem** is public+listed.
Per the surface-boundary rule, management happens on `/ecosystem/*` (authenticated),
discovery on `/discover` (public read).

---

## 6. Launch gaps & recommendations (prioritized)

### P0 — blockers for a clean launch
1. ✅ **Done.** **Eliminate the two direct-ORM ecosystem-create paths**
   (`auth.py:1598`, `internal_admin.py:1360`) → route through
   `EcosystemService.create()`. Restores baseline jobs, MCP bootstrap,
   versioning, and consistent defaults. (See §2.)
2. ✅ **Done.** **Seed the missing `reasoning` model default** in admin
   `model_config`. (See §4.2.)
3. ✅ **Done.** **Reconcile the service-vs-model default mismatches**
   (`chat_policy`, `chat_rate_limits`, `confidence`, `memory_scope`) so every
   door yields identical rows regardless of path. (See §3.2.)

### P1 — before self-service, or for correctness
4. **Decide the self-service story.** Today ecosystem creation is superuser-only
   with no signup/approval flow. For a public launch either (a) keep it
   operator-provisioned and document it, or (b) build a tenant-request/approval
   surface (`POST /api/ecosystems/request` → review → provision via the service).
5. ✅ **Done.** **Seed `video_generation` + `code_generation`** defaults (even
   reusing existing models) so workflow typos fail at seed, not silently at
   runtime. (See §4.2.)
6. **Consolidate the three ecosystem-create endpoints** to one canonical path.
   > ✅ **Partial (2026-07-01):** shared `modules/api/ecosystem_create_shared.py`
   > used by `admin.py`, `auth.py` (deprecated alias), and `internal_admin.py`.
   > Canonical REST path: `POST /api/admin/ecosystems`.
7. **Add seed-time validation:** unknown `settings` keys (not in `SETTINGS_TO_SYNC`),
   misplaced top-level keys (`voice_config`/`session_config` under `settings:`),
   and embedding models missing from the dimension table.

### P2 — hardening / polish
8. **CI check** of admin `model_config` model ids against the provider catalog
   (a typo cascades platform-wide with no fallback).
9. **Ecosystem creation quota** — no per-user/platform cap exists; add one before
   any non-superuser path opens.
10. **Document the visibility defaults** — created entities are private/unlisted;
    the UI/onboarding should make "make this public" an explicit, obvious step.
    > ✅ **Partial (2026-07-01):** new-agent create form shows `/discover` visibility callout.
11. **No ecosystem-create UI** — if self-service lands, the frontend needs a
    create-ecosystem flow (agent-create UI already exists).
    > ✅ **Partial (2026-07-01):** `SuperadminEcosystemOnboardingPage` at
    > `/superadmin/onboarding/new-ecosystem`; linked from Settings sidebar.
12. **Convergence guardrail AST gap** (found while doing P0 item 1). The
    direct-ORM checker (`scripts/maintenance/check_direct_orm_writes.py`) only
    catches the inline `db.add(Ecosystem(...))` shape — it MISSED both bugs in
    §2 because they used the two-step `eco = Ecosystem(...); db.add(eco)` form.
    Extend the AST visitor to track a local variable bound to a watched-entity
    constructor and flag `db.add(<that var>)`. Until then the guardrail can't
    prevent a regression of the exact bug it exists to catch.
    > ✅ **Done (2026-07-01):** `_OrmWriteVisitor` tracks ctor assignments.
13. **No column-default regression test** (found while doing P0 item 3). Nothing
    asserts the real SQLAlchemy Agent column defaults — which is why `chat_policy`
    / `confidence` / `memory_scope` / `chat_rate_limits` silently drifted from the
    service. Add a flush-and-assert integration test (bare `Agent(name, slug,
    ecosystem_id)` → flush → assert each default == the `AgentService.create()`
    value) so the two can't diverge unnoticed again.
    > ✅ **Done (2026-07-01):** `tests/integration/entity_management/test_agent_column_defaults.py`;
    > also fixed `listed` column default (`False`→`True`) to match service.

> **Earlier than creation:** this audit assumes a *seeded* platform. The
> empty-install → first-seed → usable phase (Console blind spot, the mounted
> `SetupWizard` path, two divergent seed paths, and the missing fresh-install
> test) is covered in the companion [FIRST_RUN_ONBOARDING.md](FIRST_RUN_ONBOARDING.md).

---

## Appendix — key file map
- Services (convergence hub): `modules/services/entity_management/{ecosystem_service.py, agent_service.py}`; pattern in `docs/architecture/ENTITY_SERVICE_PATTERN.md`, history in `WRITE_SPINE_CONVERGENCE.md`.
- REST: `modules/api/admin.py:105`, `modules/api/auth.py:1521`, `modules/api/internal_admin.py:1335` (all eco → `EcosystemService.create()`); `modules/api/agents.py:802` (agent).
- MCP: `modules/mcp_servers/admin/tools/ecosystem_management.py` (`create_ecosystem` `:337`, `create_agent` `:750`).
- Seed: `modules/yaml_seeder.py` (`_seed_ecosystem_via_service` `:556`, `_seed_agent_via_service` `:890`).
- Cascade: `modules/cascading_config.py:227`; `SETTINGS_TO_SYNC` in `modules/services/entity_management/settings_merge.py:43`.
- Defaults/enums: `modules/_models_core.py` (Ecosystem `:69-187`, Agent `:733-1009`), `modules/permissions/access_policy.py:41-62`.
- Discover predicates: `modules/api/discover.py` (eco `:326-371`, agent `:600-671`).
- Admin cascade root: `imports/packages/platform/ecosystems/admin/ecosystem.yaml` (`model_config` incl. reasoning/video/code_generation).
- Convergence guardrail: `scripts/maintenance/check_direct_orm_writes.py` (see §6 item 12 for AST gap).
