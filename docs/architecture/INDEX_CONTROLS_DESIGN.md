# Index Controls & Dynamic Table Header Design

**Status:** Partially implemented — datetime filter slice shipped (see [Implementation Log](#implementation-log))  
**Created:** 2026-06-17  
**Last updated:** 2026-06-18  
**Audience:** Frontend, API, product — future implementation review

---

## Executive Summary

Public and tenant **index views** (discover catalogues, content libraries, activity rosters) need a unified, prominent way to **sort and filter by datetime**, and will eventually need **numeric sorts** (tokens, cost) on agents and ecosystems. Today those concerns are split across incompatible patterns: card-grid discover pages use coarse header **tabs** (`Recent`, `Popular`, `Featured`), while analytics/admin pages use **`GameDataTable`** column sort with no shared URL state or filter model.

This document proposes a **config-driven index control system** — one schema that powers a prominent toolbar (card grid) and an extensible table header (roster/table view), plus the backend contract extensions required for datetime ranges and cost/token sorting.

**Goals:**

- Datetime sort and filter are first-class and visually prominent on content views and all index surfaces.
- Sort/filter controls are reusable GameTheme components, configured per index without copy-paste.
- Future dimensions (token usage, cost, unknown metrics) plug in via schema, not new one-off pages.
- Server-side sort/filter for paginated lists; client sort only where lists are bounded.
- One URL/query-param model shared across card and table layouts.

**Non-goals (this phase):**

- Replacing every legacy `DataTable` instance in one pass.
- Exposing raw cost analytics on anonymous public discover without access-policy review.
- Building a full spreadsheet/grid product (column resize, pivot, etc.).

---

## Implementation Log

### 2026-06-18 — Datetime filter slice (content discovery)

Shipped the **"Close"-rated** datetime capability end-to-end on the content
directory (`/discover/content`), the doc's designated Phase-1 pilot. This is the
thin, high-value slice — **not** the full polymorphic `IndexControlSchema`
framework, which stays deferred (see follow-ups).

**What shipped**

- **Backend** — `GET /api/discover/content` gains `date_from` / `date_to`
  (ISO-8601). They filter on the **editorial date**,
  `coalesce(publication_date, uploaded_at)` — the same timestamp the default
  `recent` sort orders by, so filter and ordering agree on a document's age.
  Integration test: `tests/integration/test_discover_content_date_range.py`.
- **Frontend** — reusable GameTheme primitive `GameDateRangeFilter` (preset
  chips, styled to match `GameSearchFilterPanel`'s toggle chips) + the
  `useDiscoverDateRange` hook (URL state + token→`date_from` mapping, pagination
  reset). Wired into `PublicContentDirectoryPage`. Helper unit tests:
  `components/discovery/shared/__tests__/useDiscoverDateRange.test.ts`.

**Decisions made during implementation**

1. **Preset token in the URL, not explicit `from`/`to` dates.** "Last 7 days" is
   a *relative* window; storing the token (`?range=7d`) keeps a shared link
   meaning "the 7 days ending now" and makes chip-highlighting drift-free across
   day boundaries. The absolute `date_from`/`date_to` the backend wants are
   computed at fetch time. The explicit `from`/`to` URL keys in the
   `date-range` control schema (`urlFrom`/`urlTo`) are **reserved for the future
   custom-range picker**, not used by the preset chips.
2. **API param names: `date_from` / `date_to`** (this doc's standard). Note the
   existing `public/activity.py` endpoint uses the older `start_date` /
   `end_date`; reconciling it onto the standard is a tracked follow-up, not done
   here (it would change a live param contract).
3. **Filter targets `coalesce(publication_date, uploaded_at)`**, resolving Open
   Question #5 for content discovery: an editorially back/forward-dated document
   filters by the date readers see, not its raw upload time.
4. **Sort param model (resolves Open Question #4, recorded — not yet built):**
   keep the closed-set `sort_by` enum (regex-validated) for preset sorts;
   introduce the open-ended `sort=field:direction` form **only** when the first
   open-ended numeric sort (cost/token) actually lands. Today's enum
   (`^(recent|alphabetical|featured)$`) would 422 any schema-declared sort field,
   so the "extensible via schema" promise is gated on this — do it as the first
   step of the cost/token work, not before.
5. **Cost/token sorting stays out** and should get **its own design doc** behind
   an access-policy + aggregation review — it's a data-pipeline + visibility
   problem (RLS-isolated, eventually-consistent cost ledger), not a sort control.

**Immediate follow-ups (not in this slice)**

- Custom `from`/`to` date picker (the `urlFrom`/`urlTo` half of the schema).
- `sort_by` + `date_from`/`date_to` on the ecosystem-scoped content endpoint
  (`public/content.py::get_ecosystem_content`, still fixed order) and the agent
  content tab.
- Reconcile `public/activity.py` onto `date_from`/`date_to`.
- The full `IndexControlSchema` / `useIndexControls` / `GameIndexToolbar`
  framework and the table-header layer (Phases 1–2 proper).

### 2026-06-18 — Activity views (date presets) + shared kernel

Brought the date-window presets to the ecosystem + agent **activity** views —
the surface where time is the *primary* browsing axis. The backend already
filtered on `start_date`/`end_date` and `usePublicActivity.setFilter` already
plumbed them through; only the UI was missing (`ActivityFilters` rendered
category + event-type selects and nothing else). So this was a UI-only wire-up.

**What shipped**

- Extracted a **surface-agnostic preset kernel**,
  `components/discovery/shared/dateRangePresets.ts` (`DATE_RANGE_PRESETS`,
  `isoDaysAgo`, `presetLowerBound`, `presetForLowerBound`). One preset list +
  one set of date math, two param mappings: `useDiscoverDateRange` maps to
  `date_from`/`date_to`; activity maps to `start_date`/`end_date`. No
  duplication, no drift between surfaces.
- `ActivityFilters` now renders `GameDateRangeFilter` above the dimension
  selects. The active preset is derived from `params.start_date` via
  `presetForLowerBound` — safe because activity params are session-local
  (`useState`, not URL), so the absolute date never outlives the `now` it was
  computed against. Reuses the existing `setFilter`/`clearFilters`/
  `hasActiveFilters` plumbing.
- Kernel unit tests (`__tests__/dateRangePresets.test.ts`), including the
  `presetForLowerBound` round-trip the activity highlight depends on.

**Notes / still open**

- Activity keeps its native `start_date`/`end_date` param names — deliberately
  *not* renamed (it's a live contract). The doc's "standardize on
  `date_from`/`date_to`" is now an *optional* reconciliation: the shared kernel
  makes either naming a one-line mapping, so there's little value in churning it.
- Presets only; custom from/to picker still deferred.

### 2026-06-18 — Ecosystem content tab: sort tabs

Added **Recent / A–Z / Featured** sort tabs to the ecosystem detail page's
Content tab (`PublicEcosystemPage`), matching the `/discover/content` directory.
**Sort only** — the date filter stays deferred until the tab paginates (it
fetches a single `limit: 30` page with no pagination control, so a date filter
could silently hide rows; sort has no such hazard).

**What shipped**

- **Backend** — `get_ecosystem_content` (`public/content.py`) gains optional
  `sort_by` (`recent` | `alphabetical` | `featured`), same semantics as
  `discover_content`: `recent` = `coalesce(publication_date, uploaded_at)` desc,
  `alphabetical` = filename asc, `featured` = editorial-picks-first. **Omitting
  `sort_by` preserves the prior featured-first editorial order** (back-compat for
  any non-frontend caller). Integration test:
  `tests/integration/test_ecosystem_content_sort.py`.
- **Frontend** — `GameTabs` (existing primitive) with the shared `SORT_TAB`
  presets, above the category + search filters. Mirrors the directory's mapping
  exactly: **"Featured" filters to `featured_only`** (editorial picks) rather than
  a distinct sort. Local state like the page's other content filters; sort is a
  *mode* (kept out of "clear filters"), matching the directory.

**Notes**

- No `?tab=` URL collision: the sort uses local component state (the page already
  owns `?tab=` for its page-level tabs, and keeps content filters in local state).
  If the sort should become shareable later, give it a distinct param key (e.g.
  `?csort=`), not `?tab=`.
- Pagination is the next frontend tranche; once it lands, the date-range chips
  can be added to this tab safely (and sort gains an explicit page-reset).

### 2026-06-18 — Reusable pagination foundation + content-tab date filter

Built the reusable pagination foundation ("step 1 of doing it everywhere") and
proved it on the two content tabs — which also unblocked the ecosystem content
tab's date-range filter.

**Foundation (reusable)**

- `api/pagination.ts` — canonical `PaginatedResult<T>` = `{total, skip, limit,
  results}`. The discover response interfaces now alias/extend it (type-only).
- `components/discovery/shared/paginationCore.ts` — pure 0-indexed math
  (`pageToSkip`, `skipToPage`, `totalPagesOf`, `clampPage`, `paginationFrom`),
  unit-tested. One home for the page↔skip translation that had drifted across
  `useDiscoverEcosystems`/`DiscoverPage`.
- `components/discovery/shared/usePagination.ts` — storage-agnostic
  `usePaginationCore` + `useUrlPagination` (discover) / `useLocalPagination`
  (content tabs, modals). **Page-state only:** it derives `skip`/`limit` from the
  page without needing `total`, so it composes with the data query (which needs
  `skip`) without a use-before-declaration cycle; consumers derive `totalPages`
  from the response via `totalPagesOf`. `reset()`-on-filter + `hideOnSinglePage`
  cover the shrink case.

**Pilots**

- Ecosystem content tab — `useLocalPagination` + `GamePaginationControls`, **plus
  the date-range filter** (`date_from` added to `get_ecosystem_content`, mirroring
  `discover_content`). Sort/category/search/date all reset to page 1.
- Agent content tab — pagination only (same local pattern).

**Decisions**

- Content tabs use **local-state** pagination (matches their existing local
  filters), not URL — per the chosen scope.
- The page-based feed response and the 1-indexed activity model stay **separate**
  — not forced onto the offset `PaginatedResult` / hook.

**Deferred rollout** (the foundation is ready): migrate the discover pages +
`useDiscoverEcosystems` internals onto `useUrlPagination` (deletes the inline
page↔skip math); converge activity (1-indexed) and admin `DocumentsTab` (MUI
`TablePagination`); a backend `paginate()` helper to DRY the ~16 hand-rolled
offset endpoints (+ the unused `modules/schemas/pagination.py`); agent content
tab sort/date parity.

### Where the date filter belongs (surface-fit verdict)

Audited every index/listing surface (top-level + embedded-in-detail-views). A
date-range filter earns its place only where **all three** hold: (1) time is a
primary browsing axis, (2) the list is large / server-paginated, and (3) a
**recency** timestamp exists — `last_active`/`last_run`/`published`, *not* just
`created_at` (creation time is what the **Recent sort** already covers; a date
filter over it is fake utility).

| Surface | Verdict |
|---------|---------|
| Activity (eco + agent) | ✅ **shipped** — time is the axis; backend was ready |
| `/discover/content` | ✅ **shipped** (2026-06-18 slice) |
| Admin documents table (`DocumentsTab`) | **Candidate** — large + server-paginated, already column-sorts; needs a backend date param. This is where the Phase-2 table-header date popover lands |
| Skills / Workflows catalogs | **Maybe — reframed** — only worth it filtered on `last_executed_at` ("recently active"), which the preset *chips* already fit; **not** creation time |
| `/discover` ecosystems · `/discover/agents` · jobs | ❌ **No** — creation-only timestamps; these are *identity* rosters, not time-series. Recent-sort already covers novelty; a range filter is noise |
| Eco/agent content tabs (detail views) | **Paginated + date filter shipped** ✅ (2026-06-18) — both content tabs now use the reusable `useLocalPagination` + `GamePaginationControls`; the ecosystem tab also got the date-range filter (unblocked by pagination). Agent tab is pagination-only; its sort/date parity is the remaining follow-up |
| Stream strips (live rooms / recent posts / chats), collection detail | ❌ **No** — too small, or curated by position; a filter fragments "what's now" or contradicts the curator |

Embedded detail-view lists mostly fail tests (1)–(2); the one that fits — the
activity timeline in the Stream tab — is the same surface as the top-level
activity view, so it's already covered. Cost/token sorting stays out (own doc).

---

## Problem Statement

### Two parallel systems

| Layer | What exists | What it handles |
|-------|-------------|-----------------|
| **Discover indexes** | `GameDiscoverHeader`, `SORT_TAB`, `useDiscoverSortTabs`, `GameSearchFilterPanel`, `CatalogueDiscoverTemplate` | Preset sorts, search, dropdown filters, toggle chips |
| **Analytics / admin tables** | `GameDataTable`, legacy `DataTable`, inline tables (`DocumentsTab`) | Per-column asc/desc/null sort, selection, expandable rows |

Discover indexes are **card grids**. `CatalogueDiscoverTemplate` `layoutMode: 'list'` is a vertical stack of cards, not a table. `GameDataTable` is not used on `/discover/*` roster pages.

### User-visible gaps

1. **Content views** — Ecosystem and agent content tabs have category + search only; no sort UI. Category pages (`PublicContentPage`) use fixed `uploaded_at` ordering from the API.
2. **Datetime** — “Recent” is a header tab, not an explicit chronological control. No date-range filter UI on discover surfaces (activity API supports `start_date`/`end_date`; UI types exist but date pickers were never wired).
3. **Token / cost** — No discover `sort_by` for cost or tokens; list payloads do not include aggregate metrics. Monitoring panels client-sort full result sets — wrong model for paginated discover.
4. **Extensibility** — Each index page copy-pastes `TAB_CONFIG` blocks. No registry for control types (datetime, numeric range, enum, toggle).

---

## Current State (as of 2026-06-17)

### Frontend primitives

| Component / hook | Location | Role |
|------------------|----------|------|
| `SORT_TAB` | `frontend/src/components/discovery/shared/discoverSortTabs.tsx` | Shared tab labels/icons for preset sorts |
| `useDiscoverSortTabs` | `frontend/src/components/discovery/shared/useDiscoverSortTabs.ts` | URL `tab` → per-page config |
| `useDiscoverUrlState` | `frontend/src/components/discover/useDiscoverUrlState.ts` | URL `page`, `q`, arbitrary keys |
| `GameDiscoverHeader` | `frontend/src/components/game/GameDiscoverHeader.tsx` | Title, tabs, optional inline search |
| `GameSearchFilterPanel` | `frontend/src/components/game/GameSearchFilterPanel.tsx` | Search + `GameSelect` + toggle chips only |
| `CatalogueDiscoverTemplate` | `frontend/src/components/discover/CatalogueDiscoverTemplate.tsx` | Unified catalogue shell (jobs, skills, workflows, projects) |
| `GameDataTable` | `frontend/src/components/game/GameDataTable.tsx` | Sortable columns; no header filters |
| `GameField` (`date` / `datetime`) | `frontend/src/components/game/GameField.tsx` | Form fields only; not index controls |

**Discover pages using sort tabs:** ecosystems (`DiscoverPage`), agents (`DiscoverAgentsPage`), jobs (`DiscoverJobsPage`), content directory (`PublicContentDirectoryPage`).

**Discover pages with manual tab wiring (not `useDiscoverSortTabs`):** skills, workflows, projects.

**Content without sort UI:** `PublicEcosystemPage` content tab, `AgentContentTab`, `PublicContentPage` (category listing).

### Backend sort/filter (discover)

| Endpoint | `sort_by` values | Date range filter |
|----------|------------------|-------------------|
| `GET /api/discover/ecosystems` | `recent`, `popular`, `alphabetical`, `featured` | No |
| `GET /api/discover/agents` | `name`, `recent`, `popular`, `featured`, `alphabetical` | No |
| `GET /api/discover/content` | `recent`, `alphabetical`, `featured` | No |
| `GET /api/public/ecosystems/{slug}/content` | Fixed order (`publication_date` / `uploaded_at`) | No |
| Public activity | `sort_by` + `sort_order` on columns | `start_date`, `end_date` supported |

Cost/token data lives under **`/api/cost-analytics/*`** (monitoring scope), not discover list endpoints.

### Reference patterns elsewhere

- **`DashboardFilters`** — preset time ranges (`1d`, `7d`, `30d`) with GameCard shell; not URL-synced discover pattern.
- **`LoggingDashboard`** — `getDateRange()` presets + custom dates; admin-only.
- **`CostByAgentPanel`** — local `useState` sort on full agent list; anti-pattern for paginated discover.

---

## Proposed Architecture

### 1. Index control schema

A declarative schema per entity/index defines controls once. Example shape (illustrative):

```typescript
type IndexControl =
  | { kind: 'search'; urlKey: 'q'; apiKey: 'search' }
  | { kind: 'sort-preset'; options: SortPreset[] }           // Recent, Featured, Member…
  | { kind: 'sort-column'; field: string; types: SortableFieldType }
  | { kind: 'date-range'; urlFrom: 'from'; urlTo: 'to'; presets: ['7d','30d','90d'] }
  | { kind: 'numeric-range'; field: 'cost_usd'; min?: number; max?: number }
  | { kind: 'select'; field: 'category'; options: FilterOption[] }
  | { kind: 'toggle'; field: 'member_only'; requiresAuth?: true }

interface IndexControlSchema {
  entityType: string
  controls: IndexControl[]
  defaultSort: SortState
  serverSort: boolean          // true for paginated discover
  viewModes?: ('grid' | 'table')[]
}
```

### 2. `useIndexControls(schema)`

Built on or alongside `useDiscoverUrlState`:

- Read/write URL params for all control kinds.
- Map URL state → API query params per entity (each schema supplies mappers).
- Reset `page` when sort/filter changes.
- Expose `hasActiveFilters`, `activeSortLabel`, `apiParams` for React Query hooks.

### 3. `GameIndexToolbar` (GameTheme)

Prominent control rail above results:

- Search, sort selector (preset + column/direction), date presets, optional “more filters”.
- Renders from schema; hides controls when `requiresAuth` or `requiresMetric` not satisfied.
- Composes with `GameDiscoverHeader`: **tabs = curation/audience modes**; **toolbar = data controls** (do not overload the `tab` param for column sort).

### 4. Table header as schema consumer

`GameIndexColumnHeader` (or extended `GameDataTable` columns):

- Sortable headers driven by `sort-column` fields in schema.
- Optional per-column filter popovers for `date-range`, `numeric-range`, `select`.
- Reuses `GameDataTable` sort cycle (asc → desc → clear) and styling.

**One schema, two layouts:** card grid and table read the same `useIndexControls` state so view-mode toggles do not reset filters.

### 5. Backend contract

#### Datetime (near term)

- Standardize optional `date_from` / `date_to` (ISO-8601) on list endpoints that expose temporal fields.
- Document which timestamp wins per entity (`publication_date` vs `uploaded_at` vs `created_at`).
- Index-friendly filters on `coalesce(publication_date, uploaded_at)` for content.

#### Cost / token (later)

- Pre-aggregated sortable fields on `Agent` / `Ecosystem` or materialized rollups (time-window TBD).
- New `sort_by` values or unified `sort=field:direction` query param.
- List payloads include metrics displayed in cards/columns.
- Access policy: public vs member vs admin visibility for cost data.

**Server-side sort is mandatory** for paginated discover; client sort only for bounded local lists.

---

## Surface Matrix (gap tracker)

| Surface | Sort today | Filter today | Table view | Cost/token ready |
|---------|-----------|--------------|------------|------------------|
| `/discover/content` | Recent / A–Z / Featured tabs | Category, search, **date range ✅** | No | No |
| Ecosystem content tab | **Recent / A–Z / Featured ✅** | Category, search, **date range ✅**, **paginated ✅** | No | No |
| Agent content tab | Fixed API order | Category, search | No | No |
| `/discover/agents` | Tab presets | Search, ecosystem | No | No API |
| `/discover` ecosystems | Tab presets | Category, tags, search | No | No API |
| Jobs / skills / workflows / projects | Mixed tab wiring | Category, search | No | Partial (jobs: `estimated_cost_per_run`) |
| Activity (stream/table) | Column sort on `timestamp` | Category, type, **date presets ✅** | Yes | N/A |
| Admin documents | Column sort on `uploaded_at` | Custom inline | Yes (custom) | N/A |

---

## Implementation Phases

### Phase 1 — Schema + toolbar (frontend, ~1–2 weeks)

- Define `IndexControlSchema` types and `useIndexControls`.
- Implement `GameIndexToolbar` / extend `GameSearchFilterPanel` → `GameIndexControlPanel`.
- Pilot on **content directory** (`PublicContentDirectoryPage`) — already has sort tabs + filters.
- Promote datetime: preset chips (7d, 30d, 90d) + optional custom range via `GameField` datetime.
  - ✅ **Shipped 2026-06-18** as a standalone primitive (`GameDateRangeFilter` +
    `useDiscoverDateRange`) ahead of the schema — preset chips only; custom range
    still pending. See [Implementation Log](#implementation-log).

**Deliverable:** One index fully on schema; datetime sort label prominent in toolbar.

### Phase 2 — Table header layer (~1 week)

- `GameIndexColumnHeader` + schema-driven columns for `GameDataTable`.
- Wire **activity table**: date range filters (backend already supports params).
- Document migration path from ad-hoc column arrays.

**Deliverable:** Activity view demonstrates schema + table header + date filter.

### Phase 3 — Backend expansion (parallel, ~1–2+ weeks)

- `date_from` / `date_to` on discover content and public ecosystem content endpoints.
- `sort_by` on ecosystem-scoped content (today fixed order).
- Aggregates + sort for agent/ecosystem cost and token usage (design time window and visibility first).

**Deliverable:** OpenAPI/query docs; migrations or rollup tables as needed.

### Phase 4 — Rollout (~2–4 weeks incremental)

- Migrate discover pages off duplicated `TAB_CONFIG`.
- Add optional table view on dense rosters (agents, ecosystems, content).
- Ecosystem/agent content tabs once backend sort exists.

---

## Design Decisions

1. **Separate curation tabs from data controls** — `featured` / `member_only` stay as tabs or toggles; column sort and date range live in the toolbar.
2. **Extend `GameDataTable`, do not fork** — new layer feeds column definitions; keep sort styling and a11y.
3. **URL as source of truth** — shareable, back-button friendly; extend `useDiscoverUrlState` patterns.
4. **Schema declares performance mode** — `serverSort`, `debounceMs`, `requiresAuth`, `requiresMetric`.
5. **Fail closed on missing API support** — hide or disable controls when endpoint cannot serve them.

---

## Distance Estimate (2026-06-17)

| Capability | Distance |
|------------|----------|
| Datetime sort more prominent | **Close** — mostly UI on existing `sort_by=recent` |
| Datetime range filter | **Done for content + activity** ✅ — shipped on `/discover/content` and the eco/agent activity views (2026-06-18) via a shared preset kernel; remaining: other list endpoints (where it fits) + custom from/to picker |
| Reusable GameTheme index controls | **Medium** — ~60% of shell exists; missing schema + polymorphic controls |
| Dynamic extensible table header | **Medium–far** — `GameDataTable` is sort-only today |
| Agent/ecosystem sort by token/cost | **Far** — aggregates, API, access policy before UI |

---

## Key File References

| Area | Path |
|------|------|
| Sort tab presets | `frontend/src/components/discovery/shared/discoverSortTabs.tsx` |
| Sort tab hook | `frontend/src/components/discovery/shared/useDiscoverSortTabs.ts` |
| URL state | `frontend/src/components/discover/useDiscoverUrlState.ts` |
| Catalogue shell | `frontend/src/components/discover/CatalogueDiscoverTemplate.tsx` |
| Filter panel | `frontend/src/components/game/GameSearchFilterPanel.tsx` |
| Table primitive | `frontend/src/components/game/GameDataTable.tsx` |
| Content directory (pilot) | `frontend/src/pages/PublicContentDirectoryPage.tsx` |
| Discover content API | `modules/api/discover.py` (`discover_content`) |
| Public ecosystem content | `modules/api/public/content.py` (`get_ecosystem_content`) |
| Activity date filters (API) | `modules/api/public/activity.py` |
| Game theme catalogue | `frontend/src/components/game/GAME_THEME.md` |

---

## Open Questions

1. **Cost/token time window** — all-time vs rolling 30d vs user-selectable range on discover?
2. **Public visibility** — may anonymous users sort by cost, or members/admins only?
3. **Default view mode** — card-first with table toggle, or table-first for certain entities?
4. **Param naming** — expand `sort_by` enums vs `sort=field:direction` for open-ended fields?
5. **Content timestamp** — sort/filter on `publication_date`, `uploaded_at`, or coalesced editorial date?

---

## Related Documents

- [CONTENT_ENGAGEMENT_DESIGN.md](./CONTENT_ENGAGEMENT_DESIGN.md) — mentions time-range filters on trending content (agent discovery; not built).
- [GAME_THEME.md](../../frontend/src/components/game/GAME_THEME.md) — `GameSearchFilterPanel`, `GameDataTable` baseline.
- [UI_UX_AUDIT.md](../UI_UX_AUDIT.md) — discover/ecosystem UX issues.
- [ECOSYSTEM_CONFIG_SURFACE.md](../ECOSYSTEM_CONFIG_SURFACE.md) — where public content settings surface.

---

*Review this document when starting index-control work or adding new sortable metrics to discover APIs.*
