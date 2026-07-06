# Authenticated engine family — the map

> Status: design (branch `claude/authenticated-engine-family-map`, 2026-06-28)
> Owner: platform / frontend
> Builds on: [AUTHENTICATED_EDITOR_FRAMEWORK.md](AUTHENTICATED_EDITOR_FRAMEWORK.md)
> (the editor engine) · sized by
> [AUTHENTICATED_PAGES_SURVEY.md](AUTHENTICATED_PAGES_SURVEY.md)

## What this is

The survey showed the authenticated surface is **not** mostly editors — it's
~15 lists, ~7 detail views, ~7 dashboards, ~2 editors, and ~17 genuinely-distinct
surfaces. So the framework is **a family of four schema-driven engines sharing
one foundation**, not a single editor. This doc is the map: the shared
foundation, the four engines, how agents interact with all of them, and the
build sequence.

The guiding principle is unchanged: **the same declarative schema is the single
contract for humans and agents** — the frontend mirror of the backend's "four
doors, one write spine."

## The family

```mermaid
flowchart TB
    subgraph FOUNDATION["Shared foundation (components/authenticated/surface)"]
      CTX["SurfaceContext — entity/collection + mode + variant + viewer"]
      VOCAB["Field/column vocabulary = GameFieldDefinition (1:1 with custom_field_form)"]
      VIS["visibleWhen(ctx) — variant-aware visibility"]
      VAL["per-field validation (editors)"]
      AGENT["Agent-interaction contract — describe / drive / propose"]
      REG["type registries (field / column / metric renderers)"]
    end

    FOUNDATION --> EDITOR["SchemaEditor (BUILT) — forms"]
    FOUNDATION --> LIST["SchemaList — tables/grids + filters + row/bulk actions"]
    FOUNDATION --> DASH["SchemaDashboard — metrics / charts / leaderboards"]
    FOUNDATION --> DETAIL["SchemaDetail — read sections + actions"]

    LIST -->|create/edit modal| EDITOR
    LIST -->|row click| DETAIL
    DETAIL -->|edit| EDITOR
```

All four render **through GameTheme primitives only** (so they inherit the
`data-*` / WebMCP agent hooks for free) and are described by the same schema
shape. Rendering each is mostly **consolidating primitives that already exist
scattered** (see the survey) into one declarative contract.

## The shared foundation (lock this now)

> **As-built:** extracted to `components/authenticated/surface/` alongside
> `SchemaList` — `SurfaceContext`, `visibleItems`, the `SurfaceDescriptor` +
> `describeFields` agent contract, and the cell-renderer registry. The editor's
> `EditorContext` is now an alias of `SurfaceContext`, and the editor is
> describable via `describeEditorSchema`.

Lives in `components/authenticated/surface/`. Extracted from the editor engine
when `SchemaList` is built — not pre-refactored speculatively.

### Context

```ts
interface SurfaceContext<E = unknown> {
  entity: E | null            // the row/record (detail/editor); null in create/list
  mode: 'create' | 'edit' | 'view'
  variant?: string | null     // e.g. agent_class — drives visibility everywhere
  ecosystemSlug?: string | null
  viewer?: { isSuperuser?: boolean; roles?: string[] }  // viewer-aware visibility
}
```

### One field/column vocabulary

Fields, list columns, detail rows, and dashboard metrics all reference
`GameFieldDefinition` (`components/game/GameField`) — the **same** vocabulary the
curator emits as `custom_field_form` artifacts. We never invent a parallel field
type. Editors render it as an input; lists render it as a column/cell; detail
renders it read-only (`GameField` already has `readOnly`).

### Visibility & validation

`visibleWhen(ctx)` gates sections / columns / fields by variant + viewer — the
same predicate that hides Instinct tabs. Hidden ⇒ not rendered **and** not
validated. Validation is editor-only, declared per field (already built).

### The agent-interaction contract (the keystone)

This is the part that must be coherent across all four engines and is expensive
to retrofit. Every surface is:

1. **Describable** — exposes a machine-readable descriptor of what it offers:
   ```ts
   interface SurfaceDescriptor {
     kind: 'editor' | 'list' | 'detail' | 'dashboard'
     entity: string
     // editor: fields + validity; list: columns + filters + actions;
     // detail: fields + actions; dashboard: metrics
     fields?: { name: string; type: string; required?: boolean; options?: unknown[] }[]
     filters?: { name: string; type: string; options?: unknown[] }[]
     actions?: { id: string; label: string; destructive?: boolean }[]
     metrics?: { key: string; label: string }[]
   }
   ```
   An agent asks "what can I do on this surface, and what's valid?" via a WebMCP
   tool (`describe_surface`) and/or a REST introspection endpoint — without
   scraping the DOM.
2. **Drivable** — rendered through `GameField`/`GameForm`/`GamePanel`/
   `GameDataTable`/`GameButton`, which already stamp
   `data-game-component` / `data-field-name` / `data-field-type` /
   `data-agent-*`. The WebMCP `UIControlBridge` reads state and fills / submits /
   filters / clicks actions; the descriptor's ids map to those selectors.
3. **Proposable** — `suggestedValue` (fields) and suggested filters/selections
   (lists) let an agent *propose* and a human *confirm*.

Together this makes each surface the frontend half of "four doors, one write
spine": a human submit, a REST call, a WebMCP drive, and an MCP tool all flow
through the **same** validated schema. The later backend-derived schema
(introspection service) feeds the same descriptor — the seam is here from day
one.

### Type registries

`field` (editor inputs — the 8 GameFieldTypes + extensions like entity-picker,
model-picker), `column` (list cell renderers), and `metric` (dashboard tiles)
registries, each extended in one place rather than per page.

## The four engines

### SchemaEditor — BUILT
Sections of fields + visibility + validation + custom `render` escape hatch,
through `GamePanel` tabs + `GameForm` + `GameDialog`. See the editor doc.
**Gaps to add demand-pulled:** multi-step / wizard mode (Superadmin onboarding),
array / nested-record sections, async option loading.

### SchemaList — BUILT
> **As-built:** `components/authenticated/schemaList/` — `ListSchema`/`ColumnSpec`/
> `FilterSpec`/`ActionSpec`/`ListEditorConfig`, pure unit-tested helpers
> (search/filter/sort/paginate, client-side over host-loaded rows),
> `describeListSchema` (the list's agent contract), and the `SchemaList` renderer.
> Supports custom cell renders, row/bulk actions with **confirmation dialogs**
> (`ActionSpec.confirm`), an embedded `SchemaEditor`-in-`GameDialog` for
> create/edit, and **grid/list view modes** (`view.renderCard`).
>
> **Migrated pilots:** `EcosystemAdminInvitesPage` (datetime/boolean cells, status
> filter, resend/revoke, invite editor) · `EcosystemAdminUsersPage` (custom user
> cell, role filter, view/promote/demote/remove w/ confirm) ·
> `SuperadminEcosystemsPage` (multi-field editor incl. dynamic agent select +
> boolean; view/edit/keys/delete) · `MemoriesPage` (grid+list, MemoryCard grid,
> custom cells).
>
> **v1 limit:** client-side data only (host hands in the rows). Server-paginated
> lists (Conversations, VectorDB, MCP servers, MyEcosystems, …) need a
> controlled/server-mode follow-up before migrating.

Serves ~15 pages **and** powers the create/edit modals embedded in many of them.
Consolidates `GameDataTable` + `GameSearchFilterPanel` + `GamePaginationControls`
+ `ViewModeToggle` + `GameCard` grids.

```ts
interface ListSchema<Row = any, E = unknown> {
  columns: ColumnSpec<Row>[]        // reuse GameFieldDefinition for type/render
  filters?: FilterSpec[]            // search/select/tab facets
  sort?: { default?: string }
  pagination?: { pageSize?: number }
  rowActions?: ActionSpec<Row>[]    // per-row (edit/delete/run…)
  bulkActions?: ActionSpec<Row[]>[]
  onRowHref?: (row: Row) => string  // → detail
  editor?: EditorSchema             // create/edit in a GameDialog (SchemaEditor)
  view?: 'table' | 'grid'           // ViewModeToggle
}
```
Agent affordances: introspect columns/filters/actions, set filters, page, invoke
row/bulk actions, open the create modal.

### SchemaDashboard — build third (mostly consolidation)
Serves ~7 pages. Consolidates `GameMetricCard` / `GameStatsGrid` /
`GameChartCard` / `GameLeaderboardCard` / `GamePanel` tabs. Read-only.

```ts
interface DashboardSchema<E = unknown> {
  tabs?: { id: string; label: string; visibleWhen?: (c: SurfaceContext<E>) => boolean }[]
  sections: ({ kind: 'metrics'; metrics: MetricSpec[] }
           | { kind: 'chart'; chart: ChartSpec }
           | { kind: 'leaderboard'; leaderboard: LeaderboardSpec }
           | { kind: 'custom'; render: (p: SurfaceRenderProps<E>) => React.ReactNode })[]
  timeRange?: boolean
}
```
Agent affordances: introspect + read metric values.

### SchemaDetail — build last
Serves ~7 pages. Read-mode sections of `GameFieldDefinition` (via `GameField`
`readOnly`) + custom panels + tabs + actions. Largely the editor's
`EditorSectionSpec` in read mode + an actions row.

```ts
interface DetailSchema<E = unknown> {
  sections: { id: string; label: string; icon?: React.ReactNode
    visibleWhen?: (c: SurfaceContext<E>) => boolean
    fields?: GameFieldDefinition[]   // rendered read-only
    render?: (p: SurfaceRenderProps<E>) => React.ReactNode }[]
  tabs?: boolean
  actions?: ActionSpec<E>[]
}
```
Agent affordances: introspect + read + invoke actions.

## Composition

The engines compose rather than overlap:
- **List → editor**: a list's `editor` schema renders `SchemaEditor` inside a
  `GameDialog` for create/edit (admin users/invites/ecosystems, social,
  conversations). Build editor + list ⇒ the modal forms come for free.
- **List → detail**: `onRowHref` navigates to a `SchemaDetail`.
- **Detail → editor**: an "edit" action opens the `SchemaEditor`.

## Build sequence

1. ~~**Foundation** — extract `surface/`; refactor `SchemaEditor` to consume it;
   lock the agent contract.~~ **DONE.**
2. ~~**SchemaList** — biggest bucket + unlocks modal editors.~~ **DONE** (engine
   + first pilot). Migrate the remaining ~14 lists demand-pulled.
3. **SchemaDashboard** — mostly consolidation of existing metric/chart cards.
4. **SchemaDetail** — read sections + actions.

Within each engine, migrate **demand-pulled**: pick the next page that needs a
missing capability, build the capability for its cluster, then sweep the pages
that share it. New field/column/metric types land in the registries once.

## Out of scope

- The ~17 **distinct** surfaces (canvas/studio/chat/viewer/diagnostic — see the
  survey) stay bespoke; do not force them into the family.
- **SettingsPage** (35+ domain tabs) is its own **Phase-2** track: decompose
  individual tabs into `SchemaEditor`s over time, not a single migration.

## Guardrails

- **GameTheme only** in engine code (so the agent `data-*` hooks come for free).
- **Typecheck budget only decreases** per migration.
- **The agent contract is mandatory**, not optional polish — a surface that
  isn't describable/drivable isn't done.
- **Strangler** — the old page stays until its replacement lands, then is
  deleted; never break a live surface mid-migration.
