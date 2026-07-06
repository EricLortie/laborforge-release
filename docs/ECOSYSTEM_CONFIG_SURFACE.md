# Ecosystem settings & config — surface map

**Purpose:** Single reference for where ecosystem configuration lives, what gets seeded, what `/discover` and authenticated UIs see, and what MCP touches. Use this when adding fields, APIs, or debugging mismatches between public list vs detail vs workspace settings.

**Related tooling:** `scripts/audit/ecosystem_config_surface_audit.py` — lists all `CascadingConfigManager` getters; optional `--grep` / `--json`.

---

## Storage model (two buckets)

| Bucket | Source | Role |
|--------|--------|------|
| **ORM columns** | Root `access_policy` in `imports/.../ecosystem.yaml` → `modules/yaml_seeder.py` → `Ecosystem` row | Discovery visibility and interaction checks: `listed`, `indexable`, `featured`, `is_platform`, `access_level`, `access_config`, `interaction_policy`, `rate_limits`, `fork_policy`, tags/categories, etc. |
| **JSON `ecosystems.settings`** | YAML `settings:` on the ecosystem (+ deep merge with admin ecosystem in `get_all_settings_for_ecosystem`) | Everything else: `participation`, `theme`, `voice_config`, `feature_flags`, `memory`, `social`, `provider_configs`, … |

`CascadingConfigManager` (`modules/cascading_config.py`) resolves most behavior from **`settings` + admin cascade**. Participation also merges **`feature_flags.registration`** (see `get_participation_config`).

---

## API / code anchors

| Surface | Route / entry | Code |
|--------|----------------|------|
| **Public ecosystem list** | `GET /api/public/ecosystems` | `modules/api/public/discovery.py` (`get_public_ecosystems`) |
| **Public ecosystem detail** | `GET /api/public/ecosystems/{slug}` | Same file (`get_public_ecosystem`) |
| **Auth-aware discover (ecosystems)** | `GET /api/discover/ecosystems` | `modules/api/discover.py` — `enrich_ecosystem_with_membership` / `enrich_ecosystems_batch` |
| **Privacy / access policy editor** | `GET` / `PUT /api/privacy/ecosystems/{id}/settings` | `modules/api/privacy.py` |
| **Full merged settings blob** | `GET /settings/ecosystems/{ecosystem_id}/settings` | `modules/api/settings.py` → `CascadingConfigManager.get_all_settings_for_ecosystem` |

**Frontend:** ecosystem access policy — `frontend/src/api/accessPolicy.ts` (`getEcosystemAccessPolicy`, `updateEcosystemAccessPolicy`); editor — `frontend/src/components/settings/AccessPolicyEditor.tsx` (used from `PrivacyTab` / agent `AccessPolicyTab`).

---

## Matrix: domain → seeded vs who sees it

Legend: **Y** = exposed or editable on that surface, **partial** = subset or derived, **–** = not intended there.

| Domain / config | Seeded (YAML → DB) | Public `/discover` + `/api/public/*` | Auth `/api/discover/*` | Authenticated UI + edit | MCP servers |
|-----------------|-------------------|--------------------------------------|-------------------------|---------------------------|-------------|
| **Discovery columns** (`listed`, `indexable`, `featured`, `is_platform`, `access_level`, tags, …) | Root `access_policy` | **Y** list + detail | **Y** | **Y** (`/api/privacy/...`) + `AccessPolicyEditor` | Rarely; e.g. routing checks |
| **`access_config` / `interaction_policy` / rate limits / fork** | Same | **Y** (e.g. `can_interact`, policies on detail) | **Y** | **Y** privacy API + editor | Mostly **–** |
| **Participation** (`settings.participation` + flags → `get_participation_config`) | `settings.participation` (+ admin `feature_flags`) | **partial** — full **`participation_policy` + `participation_state` on `GET /api/public/ecosystems/{slug}`**; **public list does not attach participation** | **Y** — includes `participation_policy`, `participation_state`, `viewer_can_join` | **Y** — privacy GET merged policy; PUT merges `settings.participation` | **registration** MCP checks policy; most others **–** |
| **`participation_state` (computed)** | – (derived in API) | Detail **Y**; public list **–** | **Y** | **partial** (editor edits policy; state = f(viewer, policy)) | **–** |
| **Brand palette** | `settings` cascade | **Y** detail only (`brand_palette`, source, inherited) | **–** (not in discover enrich helpers) | Brand/theme settings paths | **–** typical |
| **Theming / theme preset** | `settings.theme`, `theming` | **Y** detail (`theming`, `settings.theme`, `theme_preview_enabled`) | **–** in discover enrich | Settings UI | **–** |
| **`content_publicly_searchable`** | `settings` | **–** not clearly on public ecosystem HTTP response | **–** | Full settings / other tabs | **Y** — `platform_gateway`, `content`, `discovery` MCP |
| **`social.enabled` (social block)** | `settings.social` | **partial** — e.g. `capabilities` in `compute_ecosystem_discovery_data` | Same idea where enrichment runs | Settings / social | **`social` MCP** (uses `CascadingConfigManager` in places) |
| **Voice, chunking, RAG, content_views, memory, …** | YAML + `settings` | **–** on typical discover payloads | **–** | Settings + runtime | **vector**, **content**, **diagnostics**, etc. |
| **Comms / reports / SEO / processing / validation** | `settings.*` | **–** | **–** | Targeted endpoints (e.g. comms in `settings.py`) | **reports**, **workflow**, **collaboration**, … |
| **`get_all_settings_for_ecosystem` blob** | Merged tenant + admin JSON + identity fields | **–** (size + sensitivity) | **–** | **`GET /settings/ecosystems/{id}/settings`** (admin-only keys stripped for non-admins) | **admin** MCP (`settings` on entities), **entity_management** |

---

## Known gaps / inconsistencies

1. **Public list vs detail:** `GET /api/public/ecosystems` does **not** include `participation_state` / `viewer_can_join`. `GET /api/discover/ecosystems` **does**. UI that only uses the public list cannot show join CTA state without an extra fetch or switching API.
2. **`content_publicly_searchable`:** Heavily used by MCP and internal search; not obviously returned on `GET /api/public/ecosystems/{slug}` — WebMCP / clients may see `undefined` unless the API adds it.
3. **Two editing models:** Narrow **privacy** PUT for access + participation vs **`/settings/.../override`** for arbitrary `settings` keys — operators need both mental models.

**Legacy naming:** Public and discover list/detail responses set **`is_system`** from **`ecosystem.is_platform`** where older clients expect it; prefer **`is_platform`** in new code.

---

## Discover hub (`/discover`) — hub vs detail

**Context:** Main ecosystem grid uses **`GET /api/discover/ecosystems`** (`enrich_ecosystems_batch` in `modules/api/discover.py`). Ecosystem **detail** at `/disciscover/ecosystem/:slug` uses **`GET /api/public/ecosystems/{slug}`**, which remains richer (capabilities, primary agent, brand palette, theming, etc.).

**Discover list parity (implemented):** Batch enrich includes **`is_platform` + `is_system`**, **`verified`**, **`indexable`**, **`interaction_policy`**, **`rate_limits`**, **`fork_policy`**, **`can_fork` / `can_rate` / `rate_limited`** (with client IP), **`workflow_count` / `conversation_count`**, and list **`can_interact`** uses the same IP-aware path as public detail. **`GET /api/public/ecosystems/{slug}`** also emits **`is_system`** as an alias of **`is_platform`**.

**Still mainly on public / discovery-compute paths (optional next):** **`tool_count`**, **`capabilities`**, **`primary_agent`**, **`last_activity`**, **`discovery_highlights`**, **`interaction_count`**, **`fork_count`** — not yet batched on **`/api/discover/ecosystems`** (adds query cost or needs a shared batch helper).

### Field naming (`is_platform` vs `is_system`)

Prefer **`is_platform`** in new code. APIs expose **`is_system`** where older clients expect it; **`PublicEcosystemPage`** reads **`is_platform ?? is_system`** for badges.

### Theming

**`/discover`** (hub) sits under global `PublicLayout` theme. **Per-ecosystem** brand palette / theme applies under **`PublicEcosystemBrandThemeWrapper`** only for nested routes like **`/discover/ecosystem/:slug`**. Expect **generic chrome on the hub**, **tenant-branded detail** — intentional split today, but a launch gap if you want the directory to feel “on-brand” per card.

### Surfaces that still use **public** ecosystem list (thinner / no participation)

These are **not** the main `/discover` grid but affect “first contact”:

- **`GET /api/public/ecosystems`** — e.g. `LandingPage` carousels, `PlatformLoginPage` picker, `PublicChatLauncher` / mobile launcher — **no `participation_state`** on list rows (see gaps above).

### Copy / empty states

`DiscoverPage` empty state still nudges **“join”** in places; with registration off, consider copy that emphasizes **browse → detail → chat** instead of joining.

---

## Extending this doc

When you add a new `CascadingConfigManager.get_*` consumer:

1. Note which **bucket** (ORM vs `settings`) it reads.
2. Add a row or extend an existing row in the matrix.
3. Re-run `python scripts/audit/ecosystem_config_surface_audit.py --json` to refresh the getter inventory.

Last updated from an internal cross-surface audit (ecosystem scope).
