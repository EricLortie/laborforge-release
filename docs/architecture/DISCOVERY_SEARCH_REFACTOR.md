# Discovery: search-first, config-driven index refactor

**Status:** Implemented — 7 of 8 indexes migrated (2026-06-20). See [Implementation status](#implementation-status-2026-06-20).
**Extends:** [`INDEX_CONTROLS_DESIGN.md`](./INDEX_CONTROLS_DESIGN.md) (the date-first index-controls work). That effort standardized sort tabs and shipped a content date filter; this one supersedes its "add a category filter per page" direction in favor of search-first discovery.

## Summary

Replace the discovery surfaces' filter sprawl with **one reusable, descriptor-driven `<DiscoveryIndex>` element** whose primary control is a **smart, ranked, multi-field search**, backed by **one standardized backend search contract**. The element loads the right controls for each entity from a per-module descriptor. This is a refactor: it cuts complexity by collapsing 3 frontend header systems + per-page bespoke wiring into one component, and 6 copy-pasted `ILIKE` searches into one ranked helper — while making search actually find things.

The north-star UX: someone on a discovery index has a *need* ("a research agent", "an active project") and types it; the box matches across the fields that carry that meaning, ranked. Dropdowns make people learn a taxonomy before they can use it; search meets intent.

## Implementation status (2026-06-20)

Shipped across PRs #1078 (Phase 0 backend), #1082 + #1094 (the element + templated pages + debounced search), #1095 (agents), #1099 (ecosystems), #1100 (rooms).

- **Phase 0 (backend contract)** — done. `modules/api/discover_search.py` (`build_discovery_search` + `SEARCH_FIELDS`) replaced the bespoke `ILIKE` chains.
- **The element** — `<DiscoveryIndex>` + per-entity descriptors live in `frontend/src/components/discovery/`. It owns URL state, sort tabs, **debounced search** (responsive local input, debounced URL write + refetch), data fetch, pagination, results count, SEO and WebMCP. It **renders through** `CatalogueDiscoverTemplate` (the presenter is wrapped, not deleted).
- **7 of 8 indexes migrated** — jobs, skills, workflows, projects, agents, ecosystems, rooms. Each page is now a descriptor + a one-line component.
- **Container extensions added** while migrating: data-derived category options (`useData → categories → filters` ctx, for skills/ecosystems), `dataAttributes` passthrough (agent-readable hooks), `useDebouncedSearch`, and `paginated: false` (single-fetch + client-side filter, for rooms).

### Content is the documented exception (not migrated)

`PublicContentDirectoryPage` stays bespoke (decision 2026-06-20). It diverges from the catalog model in ways that would push bespoke complexity *into* the shared element for little shared-chrome payoff:

- **Category lives in the URL path** (`/discover/content/:categorySlug`) — canonical, crawler-facing SEO URLs (see the crawler-legibility work). The element is query-param-based; forcing it would break those URLs or make content bypass the standard filter mechanism.
- A **date-range chip filter** (not a dropdown — would need a `renderExtraFilters` escape hatch), **client-side de-duplication** of the same document across ecosystems, and **viewStyle-driven** grid.

If content is ever migrated it needs: `renderExtraFilters` (custom filter UI), `useParams`-based category inside `useData`, and the dedup carried into `useData` — plus the existing `paginated: false`.

### Deltas from the original plan

- `CatalogueDiscoverTemplate` is **kept** as the presenter (the element wraps it; not deleted as Phase 2 anticipated).
- Category dropdowns were **kept** for parity during migration; Phase 4's "drop the dropdowns once search covers category" is still pending.
- Per-tab custom empty states + a few cross-link CTAs (agents/ecosystems/rooms; rooms' width toggle + sign-in CTA) were dropped for the standard entity empty state — a deliberate simplification, restorable later via a container empty-state / `headerActions` slot.
- Phase 1 (broaden + rank `SEARCH_FIELDS` per entity) remains as scoped — the element migration did not change the field sets beyond Phase 0.
- Media indexes remain standalone (unchanged).

## Principles

1. **Search-first.** The search box is the primary affordance on every index. Sort tabs stay (browse mode); a *small* number of intent toggles remain where a binary can't be typed. Taxonomy dropdowns are removed — search subsumes them.
2. **Design for intent, not data-convenience.** Choose the axis the user's goal needs (agents → capability), never the one the API happens to expose cheaply (agents → ecosystem dropdown). A backend gap is work to do, not a reason to substitute. See `memory: feedback-design-for-intent-not-data-convenience`.
3. **One source of truth per entity.** "What this entity is searchable by" is declared once and drives both the backend query and the frontend hint.
4. **Incremental and revertable.** Every phase ships as its own PR(s); the user-facing search win lands before the riskier visual migration.

## Motivation — current state (audited 2026-06-19)

### Backend: six bespoke, un-ranked searches

Every discover endpoint hand-rolls the same pattern — a flat `ILIKE '%term%'` OR-chain over ~3 columns, no shared helper, no ranking, no full-text:

| Entity | Fields searched today | Method | Ranked | Notable un-searched fields |
|---|---|---|---|---|
| Ecosystem | name, slug, description | `ILIKE` OR | no | tags, categories |
| Agent | name, slug, public_description | `ILIKE` OR | no | **capabilities, tags, tools** |
| Job | display_name, description, slug | `ILIKE` OR | no | category, tools (tool_policy) |
| Skill | name, description, slug | `ILIKE` OR | no | tags, required_tools/capabilities |
| Workflow | name, description, slug | `ILIKE` OR | no | tags, workflow_category |
| Content | **filename, slug only** | `ILIKE` OR | no | **Summary.title, Summary.summary**, byline, category |

Source: `modules/api/discover.py` (ecosystems ~902, agents ~1397, jobs ~1638, skills ~2164, workflows ~2669, content ~1205). There is **no shared search helper** — six independent implementations. `AgentMemory` already has a weighted `tsvector` column (`tsv`); discovery does not use it.

The takeaway: the rich fields that actually express intent (an agent's capabilities/tags, a job's category, a piece of content's title/summary) are stored and never matched. Content search not matching its own title is the most visible symptom.

### Frontend: three header systems + per-page wiring

| Page | File | Layout system | Sort tabs | Notes |
|---|---|---|---|---|
| Ecosystems | `pages/DiscoverPage.tsx` | `GameDiscoverHeader` (bespoke) | hand-rolled | category dropdown |
| Agents | `pages/DiscoverAgentsPage.tsx` | `GameDiscoverHeader` (bespoke) | `useDiscoverSortTabs` | no filters |
| Content | `pages/PublicContentDirectoryPage.tsx` | `GameDiscoverHeader` (bespoke) | `useDiscoverSortTabs` | category + date range + dedup |
| Jobs | `pages/DiscoverJobsPage.tsx` | `CatalogueDiscoverTemplate` | `useDiscoverSortTabs` | hardcoded category list |
| Skills | `pages/DiscoverSkillsPage.tsx` | `CatalogueDiscoverTemplate` | `useDiscoverSortTabs` | category from API |
| Workflows | `pages/DiscoverWorkflowsPage.tsx` | `CatalogueDiscoverTemplate` | hand-rolled | — |
| Projects | `pages/discover/DiscoverProjectsPage.tsx` | `CatalogueDiscoverTemplate` | hand-rolled | — |
| Rooms | `pages/PublicSocialRoomsPage.tsx` | `GameDiscoverHeader` (bespoke) | hand-rolled | client-side filter, no pagination |
| Media | `pages/discover/Discover{Images,Videos,Audio}Page.tsx` | `MediaDiscoveryIndex` (standalone) | inline | separate tree |

Shared today: `useDiscoverUrlState`, `useDiscoverSortTabs` (5 of 8 pages — 3 reinvent it), `GameDiscoverHeader`, `DiscoverResultsToolbar`, `CatalogueDiscoverTemplate` (4 pages). Estimated ~2,000 LOC of near-duplicate search/filter/tab/pagination wiring across the bespoke pages.

## Target architecture

### 1. Per-entity descriptor registry (frontend)

A single registry (`frontend/src/components/discovery/registry.ts`) maps each entity to a descriptor. "Load the right controls per module context" = look up the descriptor for the current entity.

```ts
interface DiscoveryDescriptor<T> {
  key: 'ecosystem' | 'agent' | 'job' | 'skill' | 'workflow' | 'project' | 'content' | 'room'
  title: string
  description: string
  icon?: React.ReactNode

  // data
  dataHook: (params: DiscoveryParams) => UseQueryResult<PaginatedResult<T>>
  card: React.ComponentType<{ item: T }>

  // controls
  sortTabs: SortTab[]                 // value/label/icon/config (sortBy + flags)
  defaultTab?: string
  searchHint: string                  // "Search by name, capability, tag…" — generated from the search-field contract
  toggles?: ToggleDescriptor[]        // intent toggles ONLY (e.g. agents: "available to chat"); not taxonomy dropdowns

  // layout
  gridColumns?: ResponsiveColumns
  emptyState: { title: string; emptyMessage: string; filteredMessage: string }

  // integration
  seo: { title: string; description: string; canonicalPath: string }
  webMcpScope: string
  pageSize?: number
  parentScope?: { type: 'ecosystem' | 'agent'; slug: string }  // ecosystem-scoped tabs reuse the same element
}
```

### 2. `<DiscoveryIndex descriptor={…}>`

One component owns the entire index: search box (primary), sort tabs, the few toggles, results count, grid, pagination, empty state, SEO, WebMCP, and search↔pagination reset. Pages collapse to ~10-LOC stubs that pass a descriptor. The same component powers **ecosystem-scoped detail tabs** (an ecosystem's agents/content/jobs) via `parentScope`, since those reuse the same cards and data hooks.

### 3. Backend search contract

A single helper plus a per-entity field declaration replaces the six hand-rolled chains:

```python
# modules/api/discover_search.py (new)
SEARCH_FIELDS = {
    "agent":     [(Agent.name, "A"), (Agent.public_description, "C"),
                  (Agent.capabilities, "B"), (Agent.tags, "B")],
    "content":   [(Summary.title, "A"), (Content.filename, "A"),
                  (Summary.summary, "C"), (Content.byline, "B")],
    # … one entry per entity …
}

def build_discovery_search(entity: str, term: str):
    """Ranked OR-match across the entity's declared fields (weight A>B>C).
    Phase 0/1: weighted ILIKE. Later: tsvector @@ for the heavy entities."""
```

Weights: `A` = name/title/display_name, `B` = tags/capabilities/category, `C` = description/summary/body. The same field list generates the frontend `searchHint`, so "what's searchable" is declared once.

### 4. The tie (why this cuts complexity)

- 6 backend search impls → 1 helper + 1 `SEARCH_FIELDS` map.
- 3 frontend header systems + 8 bespoke wirings → 1 `<DiscoveryIndex>` + 8 descriptors (~10 LOC each).
- Hand-rolled tab/filter/pagination state in 4 pages → owned by the component.
- New filter/feature added once → every index inherits it.

## Decisions (approved)

1. **Start with ranked `ILIKE`** (no migration, ships fast). Move **content** and **agents** to generated `tsvector` columns only if quality/perf demands it (own migration, deferred).
2. **Agents is the pilot** — broaden its search (Phase 1) and migrate its page (Phase 3) end-to-end as the reference implementation, then fan out.
3. **Commit to search-first**: remove the category dropdowns (Jobs/Skills/Content) once search covers category; keep only intent toggles. Browsing "what's here" stays covered by the default grid + sort tabs.
4. This document drives the phased PRs.

## Phased rollout

Each phase is independently shippable and revertable. Phase 1 (the user-facing win) deliberately precedes the visual migration.

| Phase | Scope | Risk | Payoff |
|---|---|---|---|
| **0 — Backend foundation** | Extract `build_discovery_search` + `SEARCH_FIELDS` set to *today's* fields (pure refactor, behavior-identical); replace the 6 chains. | Low | 6→1; ranking scaffold in place |
| **1 — Broaden + rank search** | Expand each entity's `SEARCH_FIELDS` to its context-relevant set + weights. One small PR each, **agents first**. Content first-class: +title/summary. | Low–med | "Search by anything relevant" lands |
| **2 — Build the element** | `<DiscoveryIndex>` + descriptor registry; migrate the 4 **templated** pages (jobs/skills/workflows/projects); delete `CatalogueDiscoverTemplate`. | Med | Component proven on low-risk pages |
| **3 — Migrate bespoke pages** | Ecosystems, agents, content, rooms onto the element; delete hand-rolled wiring (~2,000 → ~500 LOC). | Med (visual) | Real consolidation |
| **4 — Search-first polish** | Drop redundant dropdowns; add the few intent toggles; ecosystem-scoped tabs via `parentScope`; decide media (fold in or leave standalone). | Low–med | One element, everywhere |

## Per-entity search-field target (the contract)

| Entity | A (high) | B (medium) | C (low) |
|---|---|---|---|
| Ecosystem | name, slug | tags, categories | description |
| Agent | name | capabilities, tags, tools | public_description |
| Job | display_name | category, tool names | description |
| Skill | name | tags, required tools/capabilities | description |
| Workflow | name | workflow_category, tags | description |
| Content | title (Summary), filename | byline, category | summary, dek |
| Room | name | topic/scope | description |

## What gets deleted

- `components/discover/CatalogueDiscoverTemplate.tsx` (absorbed by `<DiscoveryIndex>`).
- Hand-rolled tab state in `DiscoverPage`, `DiscoverWorkflowsPage`, `DiscoverProjectsPage`, `PublicSocialRoomsPage`.
- Per-page search/filter/results/pagination wiring (ecosystems, agents, content, rooms).
- Category dropdowns on Jobs/Skills/Content (and the hardcoded `JOB_CATEGORIES`).
- The 6 bespoke backend `ILIKE` chains.

## Verification

- **Phase 0/1 (backend)** is independently testable per entity — assert the query matches the new fields, and that results rank name/title hits above description hits. No UI risk.
- **Phases 2–3 (frontend)** go one page at a time with a visual spot-check each; all 8 surfaces can't be eyeballed locally at once (sparse local data), so incremental migration is the safety mechanism. Typecheck stays budget-neutral; the consolidated component carries its own unit tests (tab behavior, pagination reset on search/filter, empty state).

## Open / future

- **tsvector phase-in** for content + agents (generated weighted `tsvector` columns + GIN index) if ranked-`ILIKE` proves slow or noisy at scale. Reuse the `AgentMemory.tsv` pattern.
- **Autocomplete / typeahead** once full-text + trigram indices exist.
- **Media** (`MediaDiscoveryIndex`) — fold into `<DiscoveryIndex>` with a masonry layout mode, or leave standalone if the media-specific filters don't fit the descriptor cleanly.
