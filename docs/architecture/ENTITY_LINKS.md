# Entity Links — the generalized link system

A **link** is one concept across the whole platform: a row in `entity_links`,
described by the `link_platforms` registry, rendered by one GameTheme component
(`LinkList` / `LinkCard`), optionally enriched with an Open Graph **unfurl**
preview. The same machinery powers profile links (users), agent and ecosystem
links, and the donate page's "ways to support".

This replaced a scatter of one-off link handling (the old per-profile
`social_links` dict, and donation-specific `PaymentProvider.payment_url`
buttons). New link surfaces should consume this system, not re-implement it.

---

## Data model

Two tables (migration `829ea36264b4`):

### `link_platforms` — the registry
Seeded from [`imports/packages/platform/system/link_platforms.yaml`](../../imports/packages/platform/system/link_platforms.yaml).
One row per known platform; adding a platform is **one YAML entry** (+ an icon
mapping on the frontend), no code change.

| column | meaning |
|---|---|
| `slug` (PK) | short id, e.g. `github`, `kofi`, `kickstarter`, `custom` |
| `display_name` | UI label |
| `category` | grouping (see vocabulary below) |
| `icon_slug` | icon hint |
| `url_pattern` | optional template, e.g. `https://ko-fi.com/{handle}` (not auto-expanded yet) |
| `sort_order`, `is_active`, `metadata_extra` | |

**Category vocabulary** (open, not DB-enforced):
`social, code, writing, professional, video, audio, music, art, support,
crowdfunding, gaming, misc, custom`. The `support` and `crowdfunding`
categories are special — see [Donate integration](#donate-integration).

### `entity_links` — the links
One row per link, **polymorphic** on `(subject_type, subject_id)` — the same
table serves every entity type.

| column | meaning |
|---|---|
| `subject_type` | `user` \| `agent` \| `ecosystem` (app-enforced; no FK since the target table varies) |
| `subject_id` | id in the subject's table |
| `platform_slug` | FK → `link_platforms` (nullable; `custom` for bespoke) |
| `url` | the link |
| `display_label` | optional label override |
| `display_order`, `pinned`, `visible` | ordering + per-link privacy |
| `metadata_extra` (JSONB) | holds the `unfurl` preview (see below) |

---

## Attaching links (write path)

Links are authored in YAML `links:` blocks on user / agent / ecosystem packages
and applied by `_seed_entity_links` in `modules/yaml_seeder.py` (idempotent: one
row per `(subject, platform)` for known platforms; multiple `custom` links
allowed):

```yaml
links:
  - platform: github
    url: "https://github.com/EricLortie"
    pinned: true
    label: "My GitHub"      # optional → display_label
    order: 10               # optional → display_order
  - platform: kofi          # a support-category platform → shows on /donate
    url: "https://ko-fi.com/example"
  - platform: custom
    url: "https://example.org"
```

Writes go through the seeder. There is no general runtime link-CRUD service yet.

---

## Reading + serializing

`modules/services/entity_link_service.py` is the single read/serialize path:

- `get_public_links_for_subject(db, subject_type, subject_id, *, categories=None)`
  → `List[PublicEntityLink]`, joined to `link_platforms`, visible-only, with the
  unfurl preview folded in. `categories` filters by platform category (used by
  the donate page; links with no platform are excluded when it's set).
- `serialize_entity_link(link, platform)` / `unfurl_to_metadata(...)` are the
  helpers it composes.

`PublicEntityLink` (`modules/schemas/user.py`) is the response shape:
`id, url, display_label, display_order, pinned, platform, metadata`.

**Exposed on the public API** for all three subjects:
- users — `GET /api/by-username/{username}` → `PublicUserProfile.links`
- agents — `GET /api/public/agents/{slug}` → `links`
- ecosystems — `GET /api/public/ecosystems/{slug}` → `links`

(agent/ecosystem endpoints return dicts; the `links` key is added fail-open so a
link error never breaks a profile.)

---

## Unfurl (rich previews)

`metadata` (the `LinkMetadata` shape: `title / description / image_url /
site_name / favicon_url`) comes from an **Open Graph unfurl**, cached on
`EntityLink.metadata_extra['unfurl']`:

1. `URLMetadataService` (`modules/services/url_metadata_service.py`) fetches a
   URL's OG tags + favicon (Redis-cached, SSRF-guarded, size-limited).
2. The `enrich_entity_links` Celery task
   (`modules/tasks/entity_link_tasks.py`, beat: every 10 min) finds visible
   links lacking an `unfurl` payload and fills it. HTTP-only — no LLM, no
   backbone-health gate; bounded per tick by `batch_size`.
3. `unfurl_to_metadata` folds it into `PublicEntityLink.metadata`.
4. `LinkCard` renders favicon + description + thumbnail when present, else falls
   back to the platform icon + label.

New links get a preview within a beat cycle. A failed fetch is recorded (so a
broken URL isn't re-fetched every tick); periodic re-enrichment of stale/failed
links is a future follow-up.

---

## Frontend

`frontend/src/components/links/` is the reusable, GameTheme-based renderer:

- **`DisplayLink`** (`types.ts`) — the renderable shape; a superset of the API
  payload (`PublicEntityLink` is structurally assignable) plus optional
  `metadata` and an accent `color`.
- **`LinkCard`** — one link as a `GameCard` (favicon/icon + label + handle, and
  the unfurl thumbnail/description when enriched).
- **`LinkList`** — a set of links in a chosen **mode**:
  - `icons` — compact icon strip (profile headers, tight spaces)
  - `cards` — full cards (default), with unfurl previews
  - `list` — denser card list
  - `buttons` — labelled buttons (CTAs)
- **`presentation.tsx`** — icon resolution (by slug, then category), label /
  handle / tooltip derivation, sorting.

`components/public/profile/EntityLinks.tsx` is now a thin back-compat wrapper
over `LinkList` (keeps the `variant` API + `PublicEntityLink` payload type for
existing profile call sites).

To add a platform's icon: extend `slugToIcon` / `categoryToIcon` in
`presentation.tsx`. Unmapped platforms fall back to a category icon, then a
generic link icon — so a new platform always renders.

---

## Donate integration

The donate page's **"ways to support"** (Ko-fi, Patreon, Open Collective,
Liberapay, Kickstarter, itch.io, …) are `EntityLink`s in the `support` /
`crowdfunding` categories, **not** `PaymentProvider` rows. The split:

- **`PaymentProvider`** — payment *infrastructure*: Stripe processing + crypto
  wallets (+ legacy external buttons). Stays as-is.
- **`EntityLink`** (support/crowdfunding) — "go support me over there" links.
  The reusable, unfurl-capable, per-entity concept.

`DonationService.get_public_config` folds the ecosystem's support-category links
into the public config as `support_links` (via
`get_public_links_for_subject(..., categories=SUPPORT_LINK_CATEGORIES)`,
fail-open), alongside `crypto_addresses`. The donate page renders them with
`LinkList mode="cards"` under "SUPPORT VIA".

**Per-ecosystem by construction.** Each tenant attaches its own support links —
POLYGONE's itch.io/Kickstarter vs the platform's Open Collective/Liberapay —
shown the moment they're configured. The platform's links never leak to tenants.

Why links, not a processor: every external option points at the *operator's own*
account on that platform — LaborForge links out, never holds or pools funds, so
this scales freely and stays clear of money-transmitter obligations (same
principle as the self-custody crypto wallets).

---

## Operational notes

- **Adding platforms requires a seed.** New `link_platforms.yaml` rows only
  exist after the registry is re-seeded (scoped seed of the link-platforms
  step, or a full seed). Runtime serving reads the DB, not the YAML.
- **Support links show only when configured.** Like crypto wallets, no tenant
  has support links until an operator attaches them — the section is absent
  otherwise (correct per-tenant opt-in).
- **Agent profile rendering** of links is exposed in the API + typed in the
  frontend DTO, but not yet drawn on the (tab-heavy) `PublicAgentPage` — a
  fast-follow.

## Pointers

- Model: `modules/_models_core.py` (`LinkPlatform`, `EntityLink`)
- Registry seed: `imports/packages/platform/system/link_platforms.yaml`
- Service: `modules/services/entity_link_service.py`
- Unfurl: `modules/services/url_metadata_service.py`, `modules/tasks/entity_link_tasks.py`
- Frontend: `frontend/src/components/links/` (+ `README.md`)
- Donate: `modules/services/donation_service.py`, `modules/api/donations.py`, `frontend/src/pages/InsertTokensPage.tsx`
