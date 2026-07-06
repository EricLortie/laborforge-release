# Game Theme Components Reference

Technical reference for the LaborForge game-styled component library and its theme configurability.

**Last Updated:** 2026-03-16
**Components Audited:** 21
**Average Configurability Score:** 7.4/10

---

## Quick Reference

### Component Configurability Summary

| Component | Score | CSS Vars | Issues | Priority |
|-----------|-------|----------|--------|----------|
| GameCard | 9/10 | Excellent | Minor shadow values | Low |
| GameSearchFilterPanel | 9/10 | Excellent | None | - |
| GamePanel | 8/10 | Good | Icon size, tab radius | Low |
| GameButton | 8/10 | Good | Border width | Low |
| GameBadge | 8/10 | Good | Pulse duration | Low |
| GameTabs | 8/10 | Good | Background colors | Low |
| GameDataTable | 8/10 | Good | Scrollbar dims | Low |
| GameProgressBar | 8/10 | Good | Animation duration | Low |
| GamePaginationControls | 8/10 | Good | None | - |
| GameTextField | 7/10 | Good | Glow blur values | Medium |
| GameSelect | 7/10 | Good | Menu styling | Medium |
| GameSwitch | 7/10 | Good | Track colors | Medium |
| GameCheckbox | 7/10 | Fair | Unchecked colors | Medium |
| GameMetricCard | 7/10 | Fair | **Trend colors hardcoded** | High |
| GameChartCard | 7/10 | Good | Chart.js fonts | Medium |
| GameTextArea | 7/10 | Good | BG/border colors | Medium |
| GameAlert | 6/10 | Fair | **Severity colors hardcoded** | High |
| GameProfileContactSelector | 5/10 | Poor | **Fonts, sizes hardcoded** | High |

---

## CSS Variables Reference

### Colors (24 variables)

```css
/* Primary brand color */
--game-primary           /* Base primary color */
--game-primary-dim       /* Darker variant */
--game-primary-glow      /* Glow effect color (rgba) */
--game-primary-light     /* Lighter variant */

/* Secondary color */
--game-secondary
--game-secondary-dim
--game-secondary-glow
--game-secondary-light

/* Semantic colors */
--game-success, --game-success-dim, --game-success-glow, --game-success-light
--game-danger, --game-danger-dim, --game-danger-glow, --game-danger-light
--game-warning, --game-warning-dim, --game-warning-glow, --game-warning-light
--game-info, --game-info-dim, --game-info-glow, --game-info-light
```

### Surfaces (4 variables)

```css
--game-surface-dark        /* Darkest background */
--game-surface-medium      /* Standard card background */
--game-surface-light       /* Elevated/lighter areas */
--game-surface-transparent /* Glassmorphism background */
```

### Borders (3 variables)

```css
--game-border-subtle   /* Subtle dividers */
--game-border-medium   /* Standard borders */
--game-border-bright   /* Emphasized borders */
```

### Text (4 variables)

```css
--game-text-primary    /* Main text */
--game-text-secondary  /* Secondary/label text */
--game-text-muted      /* Disabled/hint text */
--game-text-accent     /* Accent/link text */
```

### Typography (3 variables)

```css
--game-font-display    /* Display headings */
--game-font-heading    /* Section headings */
--game-font-body       /* Body text */
```

### Effects (11 variables)

```css
/* Transitions */
--game-transition-fast     /* 150ms - hover, focus */
--game-transition-normal   /* 300ms - standard animations */
--game-transition-slow     /* 500ms - elaborate animations */

/* Border Radius */
--game-radius-sm    /* 4-6px - buttons, inputs */
--game-radius-md    /* 8-12px - cards, panels */
--game-radius-lg    /* 16-20px - modals, large panels */

/* Blur */
--game-blur-subtle   /* 8px - light glassmorphism */
--game-blur-medium   /* 12px - standard glassmorphism */
--game-blur-strong   /* 20px - heavy glassmorphism */

/* Shadows */
--game-shadow-glow      /* Brand glow effect */
--game-shadow-elevated  /* Elevation shadow */

/* Effect Toggles */
--game-glow-multiplier     /* 0, 0.5, 1, 1.5 based on glowIntensity */
--game-animated-borders    /* '1' or '0' */
```

---

## Component Details

### GameCard

**File:** `frontend/src/components/game/GameCard.tsx`

**Props:**
```typescript
interface GameCardProps {
  variant?: 'default' | 'elevated' | 'outlined' | 'ghost'
  size?: 'sm' | 'md' | 'lg'
  glowIntensity?: 'none' | 'subtle' | 'medium' | 'intense'
  glowColor?: string
  animatedBorder?: boolean
  cornerAccents?: boolean
  holographicShimmer?: boolean
  pulsingGlow?: boolean
  scanLines?: boolean
  disableBlur?: boolean
  disableAnimations?: boolean
  animateOnMount?: boolean
  animatedBorderSpeed?: number
}
```

**CSS Variables Used:**
- `--game-primary` (glow color)
- `--game-surface-dark`, `--game-surface-medium`, `--game-surface-transparent`
- `--game-border-subtle`
- `--game-blur-medium`
- `--game-radius-md`
- `--game-transition-normal`

**Hardcoded Values:**
- Glow opacities (0.3 to 0.7)
- Corner accent size (16px)
- Box shadow offsets

**Configurability:** 9/10 - Excellent variant support, glow presets, premium effects

---

### GamePanel

**File:** `frontend/src/components/game/GamePanel.tsx`

**Props:**
```typescript
interface GamePanelProps {
  variant?: 'default' | 'elevated' | 'sunken' | 'bordered'
  title?: string
  subtitle?: string
  icon?: React.ReactNode
  actions?: React.ReactNode
  collapsible?: boolean
  defaultCollapsed?: boolean
  tabs?: TabConfig[]
  activeTab?: string
  glowColor?: string
  showHeader?: boolean
  footer?: React.ReactNode
  noPadding?: boolean
  maxHeight?: number | string
}
```

**CSS Variables Used:**
- `--game-primary`
- `--game-surface-dark`, `--game-surface-medium`, `--game-surface-transparent`
- `--game-border-subtle`, `--game-border-medium`
- `--game-blur-strong`
- `--game-radius-lg`
- `--game-transition-fast`
- `--game-text-primary`, `--game-text-muted`, `--game-text-secondary`

**Hardcoded Values:**
- Tab border radius (6px) - should use `--game-radius-sm`
- Icon box size (40px)
- Scrollbar dimensions

**Configurability:** 8/10 - Good variant support, tab system, collapsible

---

### GameButton

**File:** `frontend/src/components/game/GameButton.tsx`

**Props:**
```typescript
interface GameButtonProps extends ButtonProps {
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger' | 'success'
  size?: 'sm' | 'md' | 'lg'
  glowColor?: string
  glow?: boolean
  startIcon?: React.ReactNode
  endIcon?: React.ReactNode
  fullWidth?: boolean
  loading?: boolean
  disableAnimations?: boolean
}
```

**CSS Variables Used:**
- `--game-primary`, `--game-primary-dim`, `--game-primary-light`
- `--game-success`, `--game-danger` variants
- `--game-font-heading`
- `--game-radius-sm`
- `--game-transition-fast`

**Hardcoded Values:**
- Border width (2px for secondary)
- Height/padding per size (design constants - OK)

**Configurability:** 8/10 - 5 variants, 3 sizes, glow control

---

### GameAlert

**File:** `frontend/src/components/game/GameAlert.tsx`

**Props:**
```typescript
interface GameAlertProps {
  severity: 'success' | 'error' | 'warning' | 'info'
  variant?: 'filled' | 'outlined' | 'standard'
  title?: string
  children: React.ReactNode
  icon?: React.ReactNode
  hideIcon?: boolean
  dismissible?: boolean
  onClose?: () => void
  action?: React.ReactNode
}
```

**CSS Variables Used:**
- `--game-radius-md`
- `--game-blur-subtle`
- `--game-text-secondary`, `--game-text-muted`

**ISSUE - Hardcoded Severity Colors:**
```typescript
// Currently hardcoded - SHOULD use CSS variables
const severityConfig = {
  success: { color: '#22c55e', ... },  // Should be var(--game-success)
  error: { color: '#ef4444', ... },    // Should be var(--game-danger)
  warning: { color: '#f59e0b', ... },  // Should be var(--game-warning)
  info: { color: '#3b82f6', ... },     // Should be var(--game-info)
}
```

**Configurability:** 6/10 - Missing CSS variable usage for severity colors

---

### GameMetricCard

**File:** `frontend/src/components/game/GameMetricCard.tsx`

**Props:**
```typescript
interface GameMetricCardProps {
  size?: 'sm' | 'md' | 'lg'
  value: string | number
  label: string
  icon?: React.ReactNode
  trend?: 'up' | 'down' | 'flat' | 'none'
  trendValue?: string
  glowColor?: string
  currency?: boolean
  percentage?: boolean
  suffix?: string
  prefix?: string
  animated?: boolean
  animationDuration?: number
  tooltip?: string
  onClick?: () => void
}
```

**CSS Variables Used:**
- `--game-primary`
- `--game-text-primary`, `--game-text-muted`
- `--game-radius-md`
- `--game-blur-medium`
- `--game-font-heading`, `--game-font-body`
- `--game-transition-fast`

**ISSUE - Hardcoded Trend Colors:**
```typescript
// Currently hardcoded RGB values
up: { color: 'rgb(74, 222, 128)' }    // Should be var(--game-success)
down: { color: 'rgb(248, 113, 113)' } // Should be var(--game-danger)
```

**Configurability:** 7/10 - Trend colors should use CSS variables

---

### GameProfileContactSelector

**File:** `frontend/src/components/game/GameProfileContactSelector.tsx`

**Props:**
```typescript
interface GameProfileContactSelectorProps {
  userId: number
  currentContactAgent: PrimaryContactAgent | null
  onAgentChange: (agent: PrimaryContactAgent | null) => void
  readOnly?: boolean
  glowColor?: string
}
```

**CSS Variables Used:**
- `--game-primary`
- `--game-radius-md`, `--game-radius-sm`
- `--game-blur-strong`

**ISSUES - Multiple Hardcoded Values:**
```typescript
// Font families hardcoded
fontFamily: '"Rajdhani", sans-serif'
fontFamily: '"Orbitron", sans-serif'
// Should use: var(--game-font-heading), var(--game-font-display)

// Avatar size hardcoded
width: 56, height: 56
// Should be configurable prop

// List height hardcoded
maxHeight: '400px'
// Should be configurable
```

**Configurability:** 5/10 - Needs significant refactoring for theme compliance

---

### GameDataTable

**File:** `frontend/src/components/game/GameDataTable.tsx`

**Props:**
```typescript
interface GameDataTableProps<T> {
  columns: ColumnConfig[]
  data: T[]
  getRowKey: (row: T) => string | number
  size?: 'sm' | 'md' | 'lg'
  selectable?: boolean
  selectedKeys?: Set<string | number>
  onSelectionChange?: (keys: Set<string | number>) => void
  onRowClick?: (row: T) => void
  sortColumn?: string
  sortDirection?: 'asc' | 'desc'
  onSortChange?: (column: string, direction: 'asc' | 'desc') => void
  loading?: boolean
  loadingRows?: number
  emptyMessage?: string
  glowColor?: string
  striped?: boolean
  hoverable?: boolean
}
```

**CSS Variables Used:**
- `--game-primary`
- `--game-text-primary`, `--game-text-muted`
- `--game-radius-md`
- `--game-transition-fast`
- `--game-font-heading`, `--game-font-body`

**Note:** Uses `theme.palette.mode` for background colors - theme-aware

**Configurability:** 8/10 - Selection, sorting, custom rendering

---

### GameChartCard

**File:** `frontend/src/components/game/GameChartCard.tsx`

**Props:**
```typescript
interface GameChartCardProps {
  size?: 'sm' | 'md' | 'lg'
  title?: string
  subtitle?: string
  icon?: React.ReactNode
  actions?: React.ReactNode
  glowColor?: string
  loading?: boolean
  error?: string
  height?: number | string
  children: React.ReactNode
  footer?: React.ReactNode
}
```

**Utility Functions:**
```typescript
// Returns Chart.js configuration with game theme
getGameChartOptions(title?: string): ChartOptions

// Generates dataset colors matching theme
getGameChartColors(count: number): string[]
```

**CSS Variables Used:**
- `--game-primary`
- `--game-text-primary`, `--game-text-muted`
- `--game-radius-lg`, `--game-blur-medium`
- `--game-font-heading`, `--game-font-body`
- `--game-danger` (error state)

**Hardcoded Values:**
- Chart.js font families (Inter, Rajdhani)
- Chart.js legend/tooltip colors

**Configurability:** 7/10 - Good integration, but Chart.js fonts hardcoded

---

## Effect Settings

### glowIntensity

Controls the intensity of glow effects across components.

| Value | Multiplier | Effect |
|-------|------------|--------|
| `none` | 0 | No glow effects |
| `low` | 0.5 | Subtle glow |
| `medium` | 1 | Standard glow |
| `high` | 1.5 | Intense glow |

**Implementation:**
```typescript
// Computed in utils.ts → presetToCSSVariables
'--game-glow-multiplier': String(glowMultiplier)
'--game-shadow-glow': glowMultiplier > 0
  ? `0 0 ${Math.round(20 * glowMultiplier)}px ${colors.primary.glow}`
  : 'none'
```

### borderStyle

Controls the border radius style.

| Value | Radius Scale |
|-------|--------------|
| `sharp` | 0px, 2px, 4px |
| `rounded` | 4px, 8px, 16px |
| `pill` | 8px, 16px, 9999px |

### animationSpeed

Controls transition timing.

| Value | Timing |
|-------|--------|
| `slow` | 500ms |
| `normal` | 300ms |
| `fast` | 150ms |

### enableBackdropBlur

When `false`, all `--game-blur-*` variables are set to `0px`.

### enableAnimatedBorders

Sets `--game-animated-borders` to `'1'` or `'0'` for component-level checks.

### enableScanlines

CRT-style scanline overlay effect (used by terminal preset).

---

## Preset Summary

### Available Presets (10)

| Preset | Category | Primary Color | Glow | Style |
|--------|----------|---------------|------|-------|
| `neon` | Cyberpunk/Tech | Cyan #00f0ff | High | Sharp, glowing |
| `terminal` | Cyberpunk/Tech | Green #22c55e | High | CRT, scanlines |
| `midnight` | Elegant/Professional | Purple #8b5cf6 | Medium | Deep, elegant |
| `minimal` | Elegant/Professional | Gray #6b7280 | None | Clean, sharp |
| `cozy` | Warm/Inviting | Amber #f5a623 | Low | Rounded, warm |
| `sunset` | Warm/Inviting | Orange #f97316 | High | Energetic |
| `forest` | Nature-Inspired | Green #22c55e | Low | Organic, calm |
| `ocean` | Nature-Inspired | Teal #0891b2 | Medium | Serene, deep |
| `rose` | Creative/Expressive | Pink #f472b6 | Low | Soft, elegant |
| `aurora` | Creative/Expressive | Cyan #22d3ee | High | Ethereal, magical |

### Ecosystem Assignments

| Ecosystem | Preset | Rationale |
|-----------|--------|-----------|
| Admin | `terminal` | Control room/operations aesthetic |
| LaborForge | `midnight` | Luxurious brand identity |
| The Lofts | `cozy` | Warm social spaces |
| Hipster Energy Club | `aurora` | Consciousness/creative themes |
| POLYGONE | `minimal` | Brutalist geometry |

---

## Recommendations

### High Priority Fixes

1. **GameAlert** - Replace hardcoded severity colors with CSS variables
2. **GameMetricCard** - Replace hardcoded trend colors with CSS variables
3. **GameProfileContactSelector** - Use `--game-font-*` variables

### Medium Priority

4. **GameCheckbox, GameSwitch** - Use CSS variables for inactive colors
5. **GameTextArea** - Replace background/border hardcoded values
6. **GameChartCard** - Expose Chart.js font customization

### Best Practices

1. **Always use CSS variables** for colors, radii, transitions, blur
2. **Check `effects.*` settings** before rendering premium effects
3. **Use size presets** (sm/md/lg) consistently
4. **Provide glowColor prop** for custom brand color overrides
5. **Respect reduced motion** preferences via `disableAnimations`

---

## Migration Checklist

When updating a component for full theme compliance:

- [ ] Uses `--game-primary` family for brand colors
- [ ] Uses `--game-surface-*` for backgrounds
- [ ] Uses `--game-border-*` for borders
- [ ] Uses `--game-text-*` for typography colors
- [ ] Uses `--game-radius-*` for border-radius
- [ ] Uses `--game-transition-*` for animations
- [ ] Uses `--game-blur-*` for glassmorphism
- [ ] Uses `--game-font-*` for font families
- [ ] Respects `effects.enableAnimatedBorders`
- [ ] Respects `effects.glowIntensity`
- [ ] Respects `effects.enableBackdropBlur`
- [ ] No hardcoded hex colors
- [ ] No hardcoded pixel values for themeable properties

---

## Related Documentation

- [Ecosystem Theming Enhancement Plan](../features/ECOSYSTEM_THEMING_ENHANCEMENT.md)
- [Frontend Architecture](../architecture/FRONTEND_ARCHITECTURE.md)
- [UI Components Guide](./UI_COMPONENTS.md)

---

## Files Reference

### Theme System Files

```
frontend/src/components/game/theme/
├── index.ts                 # Main exports
├── types.ts                 # TypeScript interfaces
├── utils.ts                 # CSS variable generation
├── useGameThemePreset.ts    # Theme hook
├── ecosystemTheme.ts        # Ecosystem integration
└── presets/
    ├── index.ts             # Preset registry
    ├── neon.ts              # Default preset
    ├── cozy.ts
    ├── midnight.ts
    ├── forest.ts
    ├── sunset.ts
    ├── ocean.ts
    ├── rose.ts
    ├── terminal.ts
    ├── minimal.ts
    └── aurora.ts
```

### Component Files

```
frontend/src/components/game/
├── GameCard.tsx
├── GamePanel.tsx
├── GameButton.tsx
├── GameTextField.tsx
├── GameTextArea.tsx
├── GameSelect.tsx
├── GameSwitch.tsx
├── GameCheckbox.tsx
├── GameTabs.tsx
├── GameAlert.tsx
├── GameBadge.tsx
├── GameMetricCard.tsx
├── GameChartCard.tsx
├── GameDataTable.tsx
├── GameProgressBar.tsx
├── GamePaginationControls.tsx
├── GameSearchFilterPanel.tsx
└── GameProfileContactSelector.tsx
```
