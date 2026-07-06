# Dynamic Pages — Page-as-Data Composition

**Status:** Phase 0 in progress (this doc is the design of record)
**Audience:** anyone touching landing pages, ecosystem view pages, GameTheme, the
ecosystem-package seed, or agent content authoring.

## Why

LaborForge is moving from "one platform with a fixed `laborforge.io` landing
page" to a **highly configurable system** that can be installed as:

- a **single ecosystem** with a handful of agents (the open-source default), or
- a **multi-tenant platform** serving an admin ecosystem plus brand/social/tenant
  ecosystems (the hosted shape today).

The landing page, and eventually every marketing/“view” surface, must therefore
become **data**, not hardcoded JSX — seeded through the ecosystem package,
themable per-ecosystem, overridable by operators, and ultimately **assembled by
integrated agents on the fly**. The GameTheme system is the building-block layer
this composes from.

A lot of the machinery already exists. The gap is that it isn't *tied together*:
theming is per-ecosystem and runtime-switchable, agents can already emit
GameTheme blocks inline in prose, and the seed can already carry per-ecosystem
config — but there is no single contract that says **"a page is an ordered list
of sections, here is how each section renders, and here is where the list comes
from."** This document defines that contract and the path to it.

## The three rendering altitudes (what already exists)

Before adding anything, name what's already there. There are **three** places
data turns into GameTheme UI today. The new work is a fourth altitude that sits
*above* shortcodes and *reuses* everything below it — not a parallel renderer.

| Altitude | Mechanism | Scope | Data binding | Source |
|---|---|---|---|---|
| **Artifact** | `CuratorArtifactRenderer` — `switch` on `display_type` | Per-message, ephemeral, relevance-scored | None (self-contained `data`) | `frontend/src/components/mcp/CuratorArtifactRenderer.tsx` |
| **Shortcode** | `shortcodeRegistry` — tag → GameTheme binding | Inline content blocks inside a prose body | None | `frontend/src/lib/markdown/shortcodeRegistry.tsx` ↔ `modules/services/component_shortcodes/registry.py` |
| **Primitive** | GameTheme components | Leaf building blocks | n/a | `frontend/src/components/game/` |
| **→ Section (new)** | `SectionRenderer` — type → GameTheme renderer | **Page-level layout regions** | **Yes — may bind to live `/api/public/*` feeds** | `frontend/src/lib/pages/` (Phase 0) ↔ `modules/services/page_sections/` (Phase 2) |

The crucial precedents:

1. **The shortcode registry is mirrored backend↔frontend.** `registry.py`
   declares *shape only* (`ShortcodeSpec`: tag, attrs, container-vs-leaf) and
   exposes `catalog_summary()` which becomes the description of the
   `validate_component_markup` MCP tool — so agents learn the surface through
   tool discovery, no prompt fragment needed. The frontend
   (`shortcodeRegistry.tsx`) owns *rendering*. **The section registry follows
   this exact convention.** It is a sibling of the shortcode registry one
   altitude up, not a third invention.

2. **The "freeform" section block is nearly free.** `MarkdownRenderer.tsx`
   already does:
   ```tsx
   hasShortcodes(content)
     ? renderShortcodeTree(parseShortcodes(content), { renderMarkdown })
     : <PureMarkdownContent content={content} />
   ```
   So a `rich` section is literally `<MarkdownRenderer content={section.props.markdown} />`.
   It inherits the *entire* shortcode → GameTheme pipeline with zero new
   rendering code. This is the answer to "registry + freeform markdown block":
   the registry is the new section types; the freeform block is the existing
   markdown+shortcode renderer, unchanged.

3. **Data-bound sections reuse existing feeds.** The current `LandingPage.tsx`
   already composes live carousels (`AgentCarousel`, `EcosystemCarousel`,
   `ContentCarousel`, `JobCarousel`, `SkillsCarousel`, `RoomCarousel`) fed by
   `/api/public/*`. A `carousel` section is a thin binding over those — it does
   not reimplement fetching or card rendering.

## Core model: a page is an ordered list of sections

```ts
interface PageComposition {
  version: 1
  // Optional page-level theme hint; resolves through the existing
  // ecosystem theme cascade (see GAME_THEME.md). Pages do not invent theming.
  theme?: { preset?: string }
  sections: Section[]
}

type Section =
  | { type: 'hero';          props: HeroProps }
  | { type: 'stats';         props: StatsProps }
  | { type: 'carousel';      props: CarouselProps }   // binds to a live /api/public feed
  | { type: 'features-grid'; props: FeaturesGridProps }
  | { type: 'cta';           props: CtaProps }
  | { type: 'rich';          props: { markdown: string } } // → MarkdownRenderer (+ shortcodes)
  // …extended via the registry, same convention as shortcodes
```

Two kinds of section:

- **Static** (`hero`, `features-grid`, `cta`, `rich`) — copy lives in the
  descriptor. `rich` is the escape hatch: arbitrary prose + the full shortcode
  vocabulary when no first-class section type fits.
- **Data-bound** (`carousel`, `stats`) — the descriptor names a source
  (`{ source: 'agents', sort: 'popular' }`) and the section pulls from the
  existing public feed. This preserves the live showcase while making the
  surrounding copy editable.

Each `type` maps 1:1 to a registry binding that emits **GameTheme components
only** — never bespoke markup (per the frontend GameTheme mandate).

## Storage & resolution (the unified resolver)

A page composition for `(ecosystem, page_key)` resolves with strict precedence:

1. **Published `Page` row wins.** A `Content` row with `content_type='page'`,
   `slug == page_key`, that the viewer is allowed to see. This is the
   operator/agent-authored, **versioned, access-gated** override. It rides the
   existing `ContentService` write spine and entity versioning — authorship
   (`created_by_agent_id`), `access_level`, `search_tier`, and rollback all come
   for free.
2. **Else `settings.landing`** (for the home key) — the **seeded baseline** from
   the ecosystem package, mirroring how `settings.guidance` already flows.
3. **Else the code default** — the composition shipped in the frontend (the
   refactored current landing page from Phase 0).

This is the "both, unified behind one resolver" decision: `settings.landing` is
just "the default home page expressed as config"; `Page` rows are "everything
else, plus any override." Same schema in both; same `SectionRenderer` renders
both. No migration is needed to *start* — the seed populates `settings.landing`,
and the moment an agent or operator writes a `Page` row for that slug it takes
over.

> **Write-spine rule.** `Page` rows are `Content` and therefore go through
> `ContentService` / the four-doors convergence
> (`docs/architecture/WRITE_SPINE_CONVERGENCE.md`). No direct ORM writes.
> `settings.landing` goes through `EcosystemService` + the `SETTINGS_TO_SYNC`
> whitelist (`modules/services/entity_management/settings_merge.py`) — the key
> must be whitelisted or the seed silently drops it.

## Which ecosystem owns the apex landing (the platform pointer)

Routing today branches only on subdomain-vs-path (`getEcosystemFromHost()` /
`isApexDomain()` in `frontend/src/utils/ecosystemFromHost.ts`). Two host classes
choose their landing ecosystem differently:

- **Subdomain / tenant host** (`admin.laborforge.io`, a tenant subdomain, or a
  path-routed `/ecosystem/<slug>`) → that ecosystem owns its own `home`. It
  resolves against **its** composition. No pointer involved.
- **Apex / root host** (`laborforge.io`, `localhost`) → owned by a **platform
  setting** an operator picks: `active_landing_ecosystem`. The apex renders that
  ecosystem's landing composition **in place** (the URL stays the apex — no
  redirect to a subdomain). Default for the canonical install = **brand**, so
  `laborforge.io` shows brand's landing.

This subsumes the earlier "single-vs-multi install mode" binary: a
single-ecosystem (open-source) install is just the degenerate case — one
platform ecosystem, pointer aimed at it. A multi-tenant install points the apex
at brand while `admin` (a technical landing) and `social` (a social one) carry
their own seeded compositions — the same `SectionRenderer`, three distinct
seeded pages, demonstrating varied default configurations.

**The pointer:**
- **Stored** in the admin ecosystem's `settings` (e.g. `settings.active_landing_ecosystem`,
  a platform-ecosystem slug), whitelisted in `SETTINGS_TO_SYNC` and seeded via
  `admin/ecosystem.yaml`. Runtime-editable so operators can change it without a
  reseed. (Precedent: the platform-wide `push-model-to-system-ecosystems`
  operator action in `modules/api/settings.py` already fans out across
  `is_platform == True` ecosystems.)
- **Edited** from the existing superadmin **Platform Settings** surface
  (`Sidebar.tsx` → `/ecosystem/<admin>/settings/system`), as a selector over
  platform ecosystems (`is_platform == true`) **that have a saved landing
  composition**.
- **Consumed** server-side: one public endpoint resolves "the landing for this
  host" — applying the pointer at the apex, self-resolving for a subdomain — and
  returns the composition + the owning ecosystem's theme. The client stays dumb:
  it asks for the host's landing and renders whatever composition comes back. The
  resolver precedence (Page row → `settings.landing` → code default) runs
  *within* the chosen ecosystem.

The `SectionRenderer` itself is host-agnostic — it renders whatever composition
the resolver hands it.

## Ecosystem view page (standard vs landing)

Beyond the apex, each ecosystem chooses what its **in-app view page**
(`/ecosystem/<slug>` — the route in-app links resolve to) serves:

- **`standard`** (default) → the existing GameTheme tabbed `PublicEcosystemPage`
  (agents / content / jobs / skills / org / …).
- **`landing`** → the ecosystem's own `settings.landing` composition, rendered
  through the same `SectionRenderer`.

The choice is `ecosystem.settings["view_mode"]` (whitelisted, seedable,
operator-editable), resolved by `GET /api/public/ecosystems/<slug>/landing`
(returns `view_mode` + the composition). `PublicEcosystemPage` branches on it,
falling back to `standard` on error or when `landing` is selected without a
seeded composition — the view never blanks. Seeded demo: `social` is set to
`landing`.

Current scope: the ecosystem view's section context carries no live feed data,
so data-bound sections render intro-only there; static sections render fully.
Ecosystem-scoped feeds for those sections is the tracked `scope` follow-up.

## Agent authoring path (the destination)

Once page = data + a registry + a resolver, "an agent assembles the marketing
page on the fly" is: **agent emits a page-composition artifact → validated
against the section schema at the tool layer → persisted as a `Page` row.** This
reuses two existing patterns directly:

- **Validation-at-the-tool-layer** like `custom_field_form` /
  `validate_component_markup`: the backend `page_sections` catalog validates the
  section list (known types, required props, `rich` body runs shortcode
  `validate()`), and `catalog_summary()` feeds the authoring tool's description
  so agents learn the section surface through discovery.
- **The publish spine** like `publish_content`: persistence, authorship, access
  level, and versioning are `ContentService` concerns, not new code.

No new authoring infrastructure is invented — the page artifact is a new
*payload* over the same rails.

## Security: the freeform block

The `rich` block is the one new attack surface introduced by choosing
"registry + freeform markdown." It is author-supplied (operator today, agent
later) markdown that renders through `MarkdownRenderer`.

- The shortcode renderer already **fails soft** on unknown tags (renders source
  form), so an agent hallucinating a tag degrades gracefully.
- **But** raw markdown → HTML is an XSS surface. Before agents can write `rich`
  blocks (Phase 4), the markdown→HTML path that `Page`/`settings.landing`
  content flows through must enforce an **allowlist sanitizer** (no raw HTML
  passthrough, link-protocol allowlist). Treat the sanitizer as a Phase 4 gate,
  not an afterthought. Operator-authored `rich` blocks (Phase 2–3) inherit the
  same path, so the sanitizer lands no later than first non-code-authored use.

## Phased plan

| Phase | Deliverable | Risk |
|---|---|---|
| **0** ✅ | Section schema + `SectionRenderer` + registry; express the current `LandingPage.tsx` as the **code-default** composition. Pure refactor, identical render. | None |
| **1** ✅ | Seed→serve→render pipeline: icon-name registry (`lib/pages/icons.tsx`, the JSON seam); composition is pure data; `settings.landing` whitelisted; `landing_page` resolver + `GET /api/public/platform/landing`; `usePlatformLanding` → LandingPage renders the served composition (code default fallback). **brand** seeded with the full migrated page (generated from the code composition — same bytes), **admin**/**social** with skeleton landings, `admin.settings.active_landing_ecosystem = brand` consumed at the apex. Live seed→serve→render needs a stack reseed (worktree can't run it). | Low |
| **2** ✅ | Ecosystem **view-mode** (`standard` vs `landing`): backend resolver + endpoint, `PublicEcosystemPage` branch, `social` demo, **runtime operator toggle** in the ecosystem settings tab (`settings.view_mode`, whitelisted). Subdomain hosts already consume their own `settings.landing` (the subdomain root flows through the same `PublicEcosystemPage` view-mode branch). Superadmin **Platform Settings** selector (`GET`/`PUT /api/settings/platform/landing-ecosystem`) writes the apex pointer. Backend **`page_sections` catalog** (`modules/services/page_sections`, the shape mirror) with `validate_composition` + `catalog_summary`. Remaining: data-bound section `scope` (ecosystem-scoped feeds). | Low–Med |
| **3** | Unified resolver + `Page` content-type (operator/agent overrides, versioned); ecosystem-scoped data feeds for data-bound sections in the ecosystem view. | Medium |
| **4** | Mostly done: **agent authoring** — `author_ecosystem_landing` (`modules/services/landing_authoring.py`) validates a section list against the `page_sections` catalog (authoring mode, so `rich` is gated) and persists to `settings.landing` via `EcosystemService` (tenant-guarded, versioned); the **`set_landing_page` MCP tool** (content server) exposes it to agents with the section catalog embedded in its description. An agent can now assemble its ecosystem's landing on the fly. Remaining: the `rich`-block markdown **sanitizer** (unlocks `rich` authoring); optionally persisting to a versioned `Page` row (Phase 3) instead of `settings.landing`. | Medium |

The throughline: **define the page-as-data contract once in Phase 0**, and
themes (already done), seeding, the platform pointer, tenant config, and agent
authoring become different *writers/selectors* of the same contract.

## Non-duplication ledger

Explicit, because not-reinventing-existing-machinery is the whole point.

**Reused as-is (no new code):**
- GameTheme primitives & per-ecosystem theme cascade (`components/game/theme/ecosystemTheme.ts`) — pages do **not** invent theming.
- `MarkdownRenderer` + `renderShortcodeTree` + `parseShortcodes` — the entire `rich` block.
- `shortcodeRegistry.tsx` ↔ `component_shortcodes/registry.py` — the vocabulary inside `rich`, and the **convention** the section registry copies.
- `*Carousel` components + `/api/public/*` feeds — data-bound sections.
- `ContentService` / write-spine / entity versioning — `Page` persistence.
- `SETTINGS_TO_SYNC` + `EcosystemService` — `settings.landing` persistence.
- `custom_field_form` / `validate_component_markup` tool-layer validation pattern — agent authoring.

**Genuinely new:**
- `PageComposition` / `Section` schema (frontend `lib/pages/`, backend `page_sections/` mirror).
- `SectionRenderer` + the section binding registry (sibling of the shortcode registry, one altitude up).
- The unified `resolve_page_composition` precedence (Phase 3).
- The apex `active_landing_ecosystem` pointer + the public resolver endpoint +
  the superadmin Platform Settings selector (Phase 1–2). Reuses `is_platform`,
  the admin-settings/`SETTINGS_TO_SYNC` store, and the existing superadmin
  settings surface — the platform-fan-out pattern already exists.
- The icon-name registry (the JSON-seedable seam for `IconRef`; Phase 1).
- The `rich`/markdown sanitizer hardening (Phase 4).

## Open questions (tracked, not blocking Phase 0)

- **Schema source of truth across two languages.** The section type enum + prop
  schemas live in TS (render) and Python (validate). Mirror by hand with a
  contract test (as shortcodes do today), or generate one from a shared
  JSON-Schema. Decide at Phase 2 when the backend catalog lands.
- **`stats`/`carousel` source vocabulary.** Which `source` keys are allowed and
  how they map to public endpoints — enumerate in the registry at Phase 0, lock
  in Phase 2.
- **Per-section theme overrides.** Whether a single section can override the
  page/ecosystem preset, or theming stays page-level. Default: page-level only
  until a real need appears.
- **Data-bound section scope (platform vs ecosystem).** With distinct seeded
  landings per platform ecosystem, a `carousel`/`stats` section needs to say
  *whose* data it shows: the whole platform (brand's apex landing showcases all
  ecosystems/agents — the current behaviour) vs the owning ecosystem only
  (a tenant's landing showing its own agents). Proposal: section `source` carries
  a `scope: 'platform' | 'ecosystem'` (default `platform` for the brand apex
  showcase), resolved server-side against the owning ecosystem. Lock at Phase 1
  when the resolver endpoint lands.
