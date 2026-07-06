# Discovery card shell (unified layout)

Public discovery surfaces (`/discover`, landing carousels) use several entity cards (`EcosystemCard`, `PublicAgentCard`, etc.). This document describes the **shared shell contract** and the **DRY components** that implement it so grids and carousels stay visually coherent without forcing identical inner content per entity type.

## Principles

1. **Unify the shell, not the body** — Same outer rhythm (hover, footer strip, status row behavior). Entity-specific fields stay in the body.
2. **Layout mode is explicit** — Parents pass `layoutMode: 'grid' | 'comfortable'`. Cards do not guess from the route.
3. **Tokens only** — Surfaces use `cardThemeTokens.ts` and game CSS variables (`--game-*`) so ecosystem / admin theme overrides flow through.
4. **DRY** — One implementation per pattern (`DiscoveryCardFooter`, `DiscoveryMetricsPanel`, `DiscoveryCatalogCard`, etc.).

## Code location

| Path | Role |
|------|------|
| `frontend/src/components/discovery/shell/` | Shell primitives + `DiscoveryCatalogCard` renderer |
| `frontend/src/components/discovery/composition/` | Pure `compose*Card` logic (unit-tested) |
| `frontend/src/components/discovery/shell/README.md` | Quick import reference |
| `frontend/src/components/discovery/cardThemeTokens.ts` | Shared color/border mixes |
| `frontend/src/components/discovery/shared/CardStatsBar.tsx` | Stats bar + `filterVisibleStatItems()` |
| `frontend/src/components/discovery/shell/discoveryCatalogTile.ts` | Catalogue tile flex + sticky footer helpers |

## Architecture

```
Discover*Page / CatalogueDiscoverTemplate
  → renderCard(item, index, ctx)   // ctx: layoutMode, surface, compact
  → thin entity adapter (Public*Card)
  → compose*Card (pure TS)
  → DiscoveryCatalogCard (slot renderer)
  → shell primitives (Eyebrow, Header, Description, ActionStrip, …)
```

## `DiscoveryCatalogCard`

Single renderer for catalogue tiles. Responsibilities:

1. `CardLink` when `composition.navigation.mode === 'link'`
2. `GameCard` + catalogue tile sx (or `DiscoveryCardShell` when `shellVariant="thick"`)
3. Region order: eyebrow → media → header → status → signal → description → body sections → engagement → actions
4. `layoutMode === 'grid'` placeholders for sections with `placeholderInGrid`
5. Optional `data-agent-id` / `data-agent-section`

Entity adapters map `compose*` output to `slots` and primitives.

## Catalogue tile helpers (GameCard)

- **`buildDiscoveryGameCardGlossProps(cardConfig, { premium? })`** — border/glow props from `getCardConfig()`.
- **`discoveryCatalogTileContainerSx(cardConfig, extraSx?)`** — full-height column flex + hover.

## Layout modes

| Mode | Use when | Behavior |
|------|----------|----------|
| `grid` | Discover grids | Optional panels stay visible with **muted placeholders** when empty. |
| `comfortable` | Carousels, marketing rows | Empty optional panels are **omitted**. |

**Wiring**

- `CatalogueDiscoverTemplate` / `DiscoveryIndex` inject `ctx` into `renderCard(item, index, ctx)`.
- `cardLayoutMode` on the template sets `ctx.layoutMode` (distinct from page grid/list `layoutMode`).
- Carousels pass `layoutMode="comfortable"` and `compact`.

## Shell components

| Primitive | Role |
|-----------|------|
| `DiscoveryCardShell` | Thick cards (ecosystem); shell lift hover |
| `DiscoveryCardFooter` | Multi-button row; `equalWidth` / `singleColumn` |
| `DiscoveryStatusRow` | Single-line status (no panel bg) |
| `DiscoveryInsetPanel` | Presets: `surfaceMetrics`, `primaryAgent` |
| `DiscoveryMetricsPanel` | Title + stats; grid empty label |
| `DiscoveryCardEyebrow` | Context line above title |
| `DiscoveryCardHeader` | Icon + title + badges + inline stats |
| `DiscoveryCardDescription` | Clamped body2 block |
| `DiscoveryCardTagRow` | Tags with +N cap |
| `DiscoveryCardActionStrip` | Single full-width CTA (sticky footer) |
| `DiscoveryCardStatFooter` | Stats strip (sticky footer) |
| `DiscoveryCardActions` | Declarative `CatalogCardAction[]` CTAs |

### Inset presets

- `surfaceMetrics` — bordered metrics panel
- `primaryAgent` — host agent inset (doc formerly said `hostAgent`; code uses `primaryAgent`)

## Composition layer

Each entity has a pure `compose*Card` in `composition/`:

| Module | Entity |
|--------|--------|
| `composeAgentCard` | Agents |
| `composeWorkflowCard` | Workflows |
| `composeRoomCard` | Rooms |
| `composeJobCard` | Jobs |
| `composeSkillCard` | Skills |
| `composeProjectCard` | Projects |
| `composeContentCard` | Content |
| `composeEcosystemCard` | Ecosystems |
| `composeSharedConversationCard` | Shared conversations |

Shared types: `CatalogCardCompositionBase`, `CatalogCardAction`, `CatalogCardSection` in `composition/catalogCardTypes.ts`.

## Entity coverage

| Card | Pattern |
|------|---------|
| `WorkflowDiscoverCard`, `PublicRoomCard` | `DiscoveryCatalogCard` + compose |
| `PublicSkillCard` | `variant: 'catalog' \| 'compact'`; `SkillCard` → compact wrapper |
| `PublicAgentCard` | `composeAgentCard` + metrics grid placeholders |
| `EcosystemCard` | `DiscoveryCardShell` + `composeEcosystemCard` (metrics / primary agent) |
| Others | Migrating onto `DiscoveryCatalogCard` incrementally |

## Adding a new catalogue entity

1. Add `composeNewEntityCard.ts` (pure, unit-tested).
2. Add a ~100-line adapter mapping slots to primitives.
3. Pass `ctx` from `renderCard` for `layoutMode` / `compact`.
4. Document slot mapping in this file.

## Related docs

- Migration plan: product threads; **this file is the source of truth** for implementation.
