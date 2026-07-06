# GameTheme Component Library

The canonical UI primitive layer for LaborForge. CSS-variable driven,
preset-aware, brand-overridable, and agent-composable.

> Status: foundation complete. Eight new primitives shipped (`GameChip`,
> `GameTooltip`, `GameMenu`, `GameDialog`, `GameAccordion`, `GameForm`,
> `GameField`, plus `gameSyntaxTheme`) on top of the existing 24 components.
> Public/Discover surface, chat, and contextual-artifacts column are migrated;
> a long tail of authenticated-only components still uses the legacy
> `theme.palette.mode === 'dark'` pattern (see [Migration Recipe](#migration-recipe)).

---

## Why this exists

LaborForge is multi-tenant and agents-as-code. Tenants can override brand
colors. Agents can author UIs by emitting artifacts (see
[Agent-Driven Composition](#agent-driven-composition)). To support both, the
visual layer needs three properties that the legacy MUI palette-mode setup
couldn't provide:

1. **Always-on, preset-driven**: Every consumer reads the same CSS variables
   regardless of which preset (`midnight`, `aurora`, `cozy`, …) is active.
   No more `theme.palette.mode === 'dark' ? X : Y` ternaries that go stale
   the moment a tenant switches preset.
2. **Brand-overridable per ecosystem**: Tenants tune `--game-primary`,
   `--game-secondary`, etc. via `EcosystemThemeConfig`; primitives downstream
   pick up the override automatically because they all reference the same
   custom property.
3. **Agent-targetable**: Every primitive emits `data-game-component`,
   `data-agent-id`, `data-agent-action`, etc. data attributes. Automation
   agents can locate UI elements by role/intent, not by DOM structure.

---

## CSS variable contract

Defined in [theme/utils.ts](theme/utils.ts) (`presetToCSSVariables`) and
applied to `document.documentElement` by `GameThemeProvider`. The full set:

| Family       | Vars                                                                                    |
|--------------|------------------------------------------------------------------------------------------|
| Surfaces     | `--game-surface-dark/-medium/-light/-transparent`                                       |
| Borders      | `--game-border-subtle/-medium/-bright`                                                  |
| Text         | `--game-text-primary/-secondary/-muted/-accent`                                         |
| Color tokens | `--game-{primary,secondary,success,danger,warning,info}{,-dim,-glow,-light}`            |
| Semantic     | `--game-semantic-role/-status/-category`                                                |
| Type         | `--game-font-display/-heading/-body`                                                    |
| Motion       | `--game-transition-fast/-normal/-slow`                                                  |
| Radius       | `--game-radius-sm/-md/-lg`                                                              |
| Spacing      | `--game-space-xs/-sm/-md/-lg/-xl/-2xl/-3xl/-4xl`                                        |
| Effects      | `--game-blur-subtle/-medium/-strong`, `--game-shadow-glow/-elevated`                    |
| Toggles      | `--game-glow-multiplier`, `--game-animated-borders`                                     |

**The single rule**: in styled components and `sx` props, use these tokens.
Never branch on `theme.palette.mode`. Never hard-code MUI palette names like
`'primary.main'` or `'background.paper'`. Never reach for `useTheme()` for
color decisions (use it only for `theme.spacing()`, `theme.breakpoints`,
`theme.transitions` — none of which depend on palette mode).

---

## Component inventory

### Containers
- **GameCard** — variant card with glow, multiple visual modes
- **GamePanel** — bordered panel container with optional tabs
- **GameAccordion** — themed collapsible (replaces raw MUI Accordion)
- **GameDialog** — modal dialog with accent strip, backdrop blur, motion

### Interactive
- **GameButton / GameButtonSection** — primary CTA primitive
- **GameTabs / GameTabPanel** — tab navigation
- **GameMenu / GameMenuItem / GameMenuDivider / GameMenuSectionHeader** — anchored dropdowns
- **GamePopover** — lower-level themed popover surface
- **GameTooltip** — themed tooltip with optional accent color

### Form controls
- **GameTextField / GameTextArea** — themed inputs (note: use `gameSize`/`gameVariant`)
- **GameSelect** — themed select (uses `options` array, NOT children)
- **GameSwitch** — themed toggle
- **GameCheckbox** — themed checkbox
- **GameSearchFilterPanel** — composed filter UI
- **GameEntityAge** — birthday-style age caption for discovery cards (entity vs editorial tone)
- **GamePaginationControls** — paged navigation

### Form composites (agent-driven)
- **GameField** — universal field renderer (9 field types, supports `readOnly`)
- **GameKeyCapture** — capture a keyboard shortcut by pressing it; backs the `key_capture` field type (see docs/architecture/HOTKEY_BINDINGS.md)
- **GameForm** — form layout with submit/cancel and validation surfacing
- **`fieldFromArtifact()`** — adapter from `CustomFieldFormArtifact.fields[]` (snake_case) → `GameFieldDefinition` (camelCase)

### Data display
- **GameDataTable** — sortable, selectable table with skeleton loading
- **GameMetricCard** — single-stat card
- **GameChartCard** — chart frame
- **GameProgressBar** — themed progress bar
- **GameAlert** — banner alert with severity variants
- **GameNotice** — collapsible platform/sitewide notice that wraps `GameAlert` for the expanded view and renders a one-line strip when collapsed. Supports per-key `localStorage` persistence (`collapseKey`), three modes (`auto` / `full` / `strip`), and re-expands automatically when severity/title change. Reach for this instead of building a bespoke sticky banner.
- **GamePrimaryActionCard** — the canonical "one-click into the thing this page is for" hero CTA. Composes `GameCard` + an avatar slot + `GameButton` primary/secondary + optional live-session pill + optional `GameNotice` degraded strip. Action-agnostic: hosts chat, voice, "run this workflow", "open document". Action buttons stay clickable through degraded states. See [docs/reports/ECOSYSTEM_VIEW_REDESIGN_2026_06_04.md](../../../docs/reports/ECOSYSTEM_VIEW_REDESIGN_2026_06_04.md).
- **GamePrimaryAgentCTA** — agent-aware wrapper around `GamePrimaryActionCard` that encodes the platform's chat-is-the-CTA objective. Voice button is primary when voice is configured and available; text chat is the secondary. When voice is unavailable, text chat is the only button. Use on ecosystem / agent / room detail pages.
- **GameBadge** — status badge (labelled chip + icon)
- **GameStatusDot** — the small **status dot** primitive: a compact colored dot (optional `pulse`/`ring`/`label`+tooltip) for any single-axis state — health, presence/availability, live, connection, sync. Carries no domain semantics; callers map their vocabulary onto a `tone` (shares `GameBadgeSeverity` + `severityColors`, so a dot and a badge of the same tone match). `GameAvatarWithStatusDot` overlays one bottom-right on an avatar. Use this (not a hand-rolled `borderRadius:'50%'` box) for status dots; use `StatusPill`/`GameBadge` when you need text+icon.
- **GameChip** — first-class chip primitive (filled/outlined/soft variants)
- **GameResultsCount** — results summary

### Discover surfaces (`/discover/*`, public share links)

Use **`PublicErrorState`** ([`components/common/PublicErrorState.tsx`](../common/PublicErrorState.tsx)) for resource load failures (404, 403, 410) on catalog and detail pages. Pass `error` + `resourceLabel`; copy is derived via [`getPublicResourceError`](../../utils/publicApiErrors.ts).

Use **`PublicEmptyState`** for intentional empty lists (zero results, no posts yet).

Reserve **`GameErrorAlert`** for chat/runtime/streaming errors (LLM, provider, tool failures) — not for static resource not-found.

### Other
- **GameOptimizedImage** — lazy-loaded image with intersection observer
- **GameDiscoverHeader** — header for `/discover/*` pages
- **GameProfileContactSelector** — specialized contact picker

### Theme infrastructure
- **GameThemeProvider** — context + applies preset to document root
- **GlobalGameStyles** — global CSS injection
- **gameSyntaxTheme / useGameSyntaxTheme** — Prism theme using `--game-*` vars (drop-in replacement for `vscDarkPlus`/`oneLight`)

---

## Authoring conventions

When creating a new primitive or migrating an existing component, mirror
these patterns from `GameDataTable.tsx` and `GameButton.tsx`:

### 1. Styled components with transient props

```tsx
import { styled } from '@mui/material'
import { motion } from 'framer-motion'
import { shouldForwardTransientProp } from '../../utils/styled'

const StyledButton = styled(motion.button, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $variant: GameButtonVariant; $size: GameButtonSize }>(
  ({ $variant, $size }) => ({
    background: variantColors[$variant].background,
    height: sizeConfig[$size].height,
    // ...
  }),
)
```

`shouldForwardTransientProp` strips `$`-prefixed props before they hit the
DOM. Use `motion.*` from framer-motion when you want enter/hover/tap
animations.

### 2. CSS vars as literal strings, with hex fallback

```tsx
const variantColors = {
  primary: {
    background: 'linear-gradient(135deg, var(--game-primary, #00f0ff) 0%, var(--game-primary-dim, #00c4d4) 100%)',
    text: '#0a0a0f',
    glow: 'var(--game-primary-glow, rgba(0, 240, 255, 0.4))',
  },
}
```

The hex fallbacks make the component render correctly even before the
provider mounts (e.g., during SSR or in Storybook stories without
`GameThemeProvider`). The CSS var resolves at render time, so preset
switching is automatic.

### 3. Variant + size + agent props

Every primitive should expose:

```tsx
interface MyPrimitiveProps {
  variant?: 'default' | 'primary' | 'success' | 'danger' | 'warning' | 'info'
  size?: 'sm' | 'md' | 'lg'

  // Agent accessibility
  agentId?: string
  agentAction?: string
  agentContext?: Record<string, string>
}
```

…and emit them as `data-*` on the root:

```tsx
const agentDataAttrs = {
  'data-game-component': 'my-primitive',
  'data-variant': variant,
  'data-size': size,
  ...(agentId && { 'data-agent-id': agentId }),
  ...(agentAction && { 'data-agent-action': agentAction }),
  ...Object.fromEntries(
    Object.entries(agentContext || {}).map(([k, v]) => [`data-agent-${k}`, v]),
  ),
}
```

### 4. forwardRef + generic forwarding (when needed)

```tsx
export const MyPrimitive = forwardRef<HTMLDivElement, MyPrimitiveProps>(
  function MyPrimitive(props, ref) {
    return <StyledRoot ref={ref} {...props} />
  },
)
```

### 5. Loose `sx` typing

For consumers that compose `sx` from utility helpers, type `sx?: any`
rather than `SxProps<Theme>` — the strict type is too narrow for several
existing call sites.

---

## Agent-driven composition

The strategic point of this library: **agents author UIs by emitting
artifacts; the frontend renders them through these primitives without
per-tenant code.** The reference flow is the curator's `custom_field_form`
artifact:

### 1. Curator emits an artifact

```python
# modules/agents/curator (illustrative)
return {
    "display_type": "custom_field_form",
    "title": "Tell me about this contact",
    "context_message": "I noticed they're a vendor — these fields help me track them.",
    "data": {
        "entity_type": "contact",
        "entity_id": 42,
        "fields": [
            {"name": "vendor_category", "label": "Category",
             "field_type": "select", "required": True,
             "options": [{"value": "supplier", "label": "Supplier"}, ...]},
            {"name": "notes", "label": "Notes",
             "field_type": "textarea"},
        ],
        "current_values": {"vendor_category": "supplier"},
        "suggested_values": {"notes": "Reliable supplier from prior project"},
    },
}
```

### 2. Frontend listens, renders with `GameDialog` + `GameForm`

```tsx
// components/mcp/CustomFieldFormModal.tsx (after migration)
import { GameDialog, GameForm, fieldFromArtifact } from '../game'

const fields = artifact.data.fields.map(fieldFromArtifact)

return (
  <GameDialog
    open={open}
    onClose={handleClose}
    title={artifact.data.title}
    description={artifact.data.context_message}
    variant="primary"
    size="md"
    agentId="custom-field-form"
    agentSection={artifact.data.entity_type}
  >
    <GameForm
      fields={fields}
      values={values}
      errors={errors}
      suggestedValues={artifact.data.suggested_values}
      onChange={handleChange}
      onSubmit={handleSubmit}
      onCancel={handleClose}
      submitLabel="Save"
    />
  </GameDialog>
)
```

That's the entire surface. The 9 supported `field_type`s
(`text` / `textarea` / `number` / `boolean` / `date` / `datetime` / `select` /
`multi_select` / `key_capture`) all render through `GameField` automatically. Tenant brand
colors flow through CSS vars. Preset changes track at runtime. Agent data
attributes (`data-game-component="form"`, `data-field-name="..."`) make the
form scriptable.

### 3. Future expansion — generic UI composition

A natural next step (not implemented yet) is letting agents compose any
primitive tree, not just forms. The artifact contract would be:

```yaml
type: GameDialog
props:
  title: "Confirm shipment"
  variant: "warning"
  size: "sm"
children:
  - type: GameField
    props:
      field: { name: "tracking_number", label: "Tracking #", fieldType: "text", required: true }
  - type: GameButtonSection
    children:
      - type: GameButton
        props: { variant: "ghost", label: "Cancel" }
      - type: GameButton
        props: { variant: "primary", label: "Confirm" }
```

A small recursive renderer driven by the same `data-*` attribute discipline
gives agents direct UI authoring without each new artifact type needing a
React component. Out of scope for this PR; flagged as the obvious extension.

---

## Migration recipe

For any file still using `theme.palette.mode === 'dark'` ternaries, MUI
palette names like `'primary.main'`, or grayscale references like
`'grey.300'`:

### Pattern → replacement table

| Legacy pattern                                                        | Replacement                                                         |
|----------------------------------------------------------------------|----------------------------------------------------------------------|
| `theme.palette.mode === 'dark' ? '#1e1e1e' : '#ffffff'`              | `'var(--game-surface-medium)'`                                       |
| `theme.palette.mode === 'dark' ? grey[900] : grey[100]`              | `'var(--game-surface-dark)'`                                         |
| `theme.palette.mode === 'dark' ? 'grey.300' : 'grey.700'`            | `'var(--game-text-secondary)'`                                       |
| `theme.palette.mode === 'dark' ? 'grey.700' : 'grey.300'` (border)   | `'var(--game-border-medium)'`                                        |
| `'background.paper'` / `'background.default'`                        | `'var(--game-surface-medium)'` / `'var(--game-surface-dark)'`        |
| `'divider'`                                                          | `'var(--game-border-subtle)'`                                        |
| `theme.palette.primary.main`                                         | `'var(--game-primary)'`                                              |
| `theme.palette.success.main`                                         | `'var(--game-success)'`                                              |
| `alpha(theme.palette.primary.main, 0.1)`                             | `'var(--game-primary-glow)'`                                         |
| `alpha(theme.palette.warning.main, 0.2)`                             | `'var(--game-warning-glow)'`                                         |
| `'success.main'` / `'success.lighter'` (string ref)                  | `'var(--game-success)'` / `'var(--game-success-glow)'`               |
| `'error.main'` / `'error.dark'`                                      | `'var(--game-danger)'` / `'var(--game-danger-glow)'`                 |
| `'warning.main'`                                                     | `'var(--game-warning)'`                                              |
| `'info.main'` / `'info.lighter'`                                     | `'var(--game-info)'` / `'var(--game-info-glow)'`                     |
| `'text.primary'`                                                     | `'var(--game-text-primary)'`                                         |
| `'text.secondary'`                                                   | `'var(--game-text-secondary)'`                                       |
| `'text.disabled'` / `'grey.500'`                                     | `'var(--game-text-muted)'`                                           |
| `'action.hover'`                                                     | `'var(--game-surface-light)'`                                        |
| `theme.shape.borderRadius`                                           | `'var(--game-radius-md)'`                                            |
| `theme.transitions.create([...], { duration: 200 })`                 | `'border-color var(--game-transition-fast) ease, …'`                 |
| `<Dialog ...>`                                                       | `<GameDialog ...>` (preferred)                                       |
| `<Tooltip ...>`                                                      | `<GameTooltip ...>` (preferred)                                      |
| `<Chip ... />`                                                       | `<GameChip color="..." variant="filled|outlined|soft" />`            |
| `<Menu> + <MenuItem>`                                                | `<GameMenu> + <GameMenuItem>`                                        |
| `<Accordion> + <AccordionSummary> + <AccordionDetails>`              | `<GameAccordion label="..." />`                                      |

### Before / after

```tsx
// BEFORE
const theme = useTheme()
const isDark = theme.palette.mode === 'dark'

<Paper sx={{
  bgcolor: isDark ? 'grey.900' : 'background.paper',
  border: 1,
  borderColor: 'divider',
  color: isDark ? 'grey.300' : 'grey.700',
}}>
  ...
</Paper>

// AFTER
<Paper sx={{
  bgcolor: 'var(--game-surface-medium)',
  border: '1px solid var(--game-border-subtle)',
  color: 'var(--game-text-secondary)',
  backgroundImage: 'none',
}}>
  ...
</Paper>
```

`backgroundImage: 'none'` overrides MUI Paper's default elevation overlay,
which would otherwise fight the `bgcolor`.

### When to drop `useTheme()` entirely

After the swap, `useTheme()` is usually unused. Remove it (and the
`alpha`, `grey`, etc. imports it pulled in) so unused-import linting stays
green. Keep `useTheme()` only when something actually depends on
`theme.spacing()`, `theme.breakpoints`, `theme.transitions.duration`, or
`theme.zIndex` — none of which are affected by preset.

### Categorical accents (per-type colors)

Some files (e.g., the original `ArtifactCard`) had a per-artifact-type
color map. That visual encoding is fine — keep the map, but use the
accent hex on top of `var(--game-surface-medium)` rather than as a
background. See `contextual-artifacts/ArtifactCard.tsx` for the reference
shape.

### Syntax highlighter

`react-syntax-highlighter` (Prism mode) takes a JS theme object, not CSS.
Replace `vscDarkPlus`/`oneLight` imports with `gameSyntaxTheme`:

```tsx
import { gameSyntaxTheme } from '../game/GameSyntaxTheme'

<SyntaxHighlighter style={gameSyntaxTheme} language="ts" PreTag="div">
  {code}
</SyntaxHighlighter>
```

Because `gameSyntaxTheme` is a JS object whose values are
`'var(--game-primary)'`-style strings, preset changes take effect without
remounting the highlighter.

### Files still in scope

A grep for the legacy patterns covers ~150 files. Already migrated:

- `frontend/src/components/chat/*` (3 files)
- `frontend/src/components/contextual-artifacts/*` (11 files)
- `frontend/src/components/artifacts/ArtifactErrorBoundary.tsx`
- `frontend/src/components/MessageRenderer.tsx`
- `frontend/src/components/ToolCallCard.tsx`
- `frontend/src/components/mcp/CustomFieldFormModal.tsx` (refactored to GameDialog + GameForm)
- `frontend/src/components/public/PublicLayout.tsx` (cleanup)
- `frontend/src/components/game/GameDataTable.tsx` (PR #101 baseline)

Remaining clusters, in rough priority order:

1. **Authenticated chat-adjacent**: `MessageRenderer` consumers, `ChatWindow`, `Sidebar`, `ConversationsFlyout`, `AvatarChatLayout`, `PodcastChatLayout`
2. **Curator/MCP**: `CuratorArtifactRenderer`, `MCPVisualization`, `MCPTableView`, `MCPToolSelectorModal`
3. **Layout**: `CollapsibleSidebar/*`, `QuickAccessButtons`, `ChatFAB` — *`RadialMenu` promoted to the `components/game/GameRadialMenu` primitive (token-native, persistent touch labels); the old path now re-exports it.*
4. **Pages** (~5 files): `PasswordGatePage`, `MonitoringPage`, `MemoriesPage`, `AgentViewPage`, `theme.ts`
5. **Monitoring** (~14 files): everything under `components/monitoring/**`
6. **Workflows** (~10 files): everything under `components/workflows/**`
7. **Settings** (~16 files): everything under `components/settings/**`
8. **Timeline** (6 files): everything under `components/timeline/**`
9. **Long tail**: `notifications`, `oauth2`, `voice`, `multi-agent`, `schema`, `agents`, `agent-page`, `social`, `tasks`, `summaries`, `seo`, `search`, `models`, `jobs`, `file-processing`, `debug`, `content`, `card`, `avatar`

The recipe is mechanical. A single afternoon of focused work clears most
of it; the per-file complexity ranges from one-line ternary swaps to
~5–10 small edits.

### Auth-page tables → GameDataTable

A separate, lower-priority sweep replaces raw `<Table>`/`<TableBody>`/etc.
with `GameDataTable`. Targets:

- `pages/CostAnalyticsPage.tsx`
- `pages/AdminIntegrityPage.tsx`
- `pages/AgentialWorkflowsDashboard.tsx`
- `pages/ConversationsPage.tsx`
- `pages/MemoryMetricsPage.tsx`
- `pages/TaskDetailPage.tsx`
- Components: `LoggingDashboard`, `MCPTableView`, `PlatformMonitoringPanel`, `RetryAnalytics`, OAuth2 lists, `EvalRunsView`/`EvalsTab`, `ActivityTable(View)`, cost-analytics panels, `DocumentsTab`, `TasksDashboardPage`

The API shape (columns / data / getRowKey) is similar but cleaner.

---

## Storybook

`npm run storybook` mounts the existing stories. New primitives don't yet
have co-located `.stories.tsx`; adding them is a drop-in follow-up so
designers and operators can preview presets/brand overrides in isolation.

---

## Single source of truth

If there's ever a conflict between this doc and the code, the code wins.
Update the doc when:

- A new CSS variable is added to `theme/utils.ts`
- A new primitive lands in `components/game/`
- The `CustomFieldFormArtifact` contract changes and the `fieldFromArtifact`
  adapter needs new mappings
