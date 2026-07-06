# Ecosystem Theming Enhancement Plan

## Overview

This document outlines the plan to enhance the LaborForge ecosystem theming system, addressing current underutilization and establishing a scalable, performant, and consistent design token architecture.

---

## Current State Assessment

### Utilization Metrics
| Metric | Current | Target |
|--------|---------|--------|
| CSS Variables Used | 53% (19/36) | 100% |
| Effect Settings Applied | 33% (2/6) | 100% |
| Game Components Aligned | 24% (5/21) | 100% |
| Available Presets | 2 | 6+ |

### Critical Issues
1. **47% of CSS variables defined but never used** - blur, radius, transition variants
2. **Effect settings computed but not applied** - borderStyle, animationSpeed, enableAnimatedBorders
3. **Component hardcoding** - border-radius, backdrop-filter values inline instead of variables
4. **Limited preset variety** - only neon (default) and cozy available

---

## Design Principles

### 1. Single Source of Truth
All themeable values flow from `ThemePreset` → CSS Variables → Components. No component should define its own color, spacing, or timing values.

### 2. Semantic Naming
Variables named by purpose, not appearance:
- `--game-surface-elevated` not `--game-dark-gray`
- `--game-transition-interactive` not `--game-150ms`

### 3. Cascading Inheritance
```
Platform Default (neon)
    ↓
Ecosystem Preset (e.g., cozy)
    ↓
Ecosystem Brand Palette Overrides
    ↓
Component-level Overrides (rare)
```

### 4. Performance First
- CSS custom properties are native browser features (no JS runtime)
- Variables set once on `:root`, inherited by all descendants
- No per-component style recalculation on theme change

### 5. Progressive Enhancement
- Base styling works without JavaScript
- Enhanced effects (animations, glows) layer on top
- Reduced motion preferences respected

---

## Architecture

### Design Token Hierarchy

```
ThemePreset (TypeScript)
    │
    ├── colors: ThemeColors
    │   ├── primary: ThemeColorSet { base, dim, glow, light }
    │   ├── secondary: ThemeColorSet
    │   ├── success: ThemeColorSet
    │   ├── danger: ThemeColorSet
    │   ├── warning: ThemeColorSet
    │   └── info: ThemeColorSet
    │
    ├── surfaces: ThemeSurfaces { dark, medium, light, elevated, transparent }
    │
    ├── borders: ThemeBorders { subtle, medium, bright }
    │
    ├── text: ThemeText { primary, secondary, muted, accent, inverse }
    │
    ├── typography: ThemeTypography { display, heading, body, mono }
    │
    ├── spacing: ThemeSpacing { xs, sm, md, lg, xl, 2xl }  [NEW]
    │
    ├── radius: ThemeRadius { none, sm, md, lg, full }  [NEW]
    │
    ├── shadows: ThemeShadows { sm, md, lg, glow, inset }  [NEW]
    │
    ├── effects: ThemeEffects
    │   ├── glowIntensity: 'none' | 'low' | 'medium' | 'high'
    │   ├── borderStyle: 'sharp' | 'rounded' | 'pill'
    │   ├── animationSpeed: 'slow' | 'normal' | 'fast'
    │   ├── enableBackdropBlur: boolean
    │   ├── enableAnimatedBorders: boolean
    │   ├── enableScanlines: boolean
    │   └── enableGlowEffects: boolean  [NEW]
    │
    └── transitions: ThemeTransitions { fast, normal, slow, none }  [NEW]
```

### CSS Variable Naming Convention

```css
--game-{category}-{variant}[-{modifier}]

/* Examples */
--game-primary                    /* color */
--game-primary-dim                /* color variant */
--game-surface-medium             /* surface */
--game-radius-md                  /* radius */
--game-spacing-lg                 /* spacing */
--game-transition-fast            /* timing */
--game-shadow-glow                /* shadow */
--game-blur-medium                /* blur */
```

---

## Implementation Phases

### Phase 1: Fix Existing Infrastructure (Foundation)

**Goal:** Make all defined CSS variables actually work in components.

#### 1.1 Border Radius Migration
Replace all hardcoded `border-radius` with CSS variables:

```typescript
// Before (hardcoded)
borderRadius: '12px'

// After (variable)
borderRadius: 'var(--game-radius-md)'
```

**Files to update:**
- `GameCard.tsx` - 12px → `--game-radius-md`
- `GamePanel.tsx` - 16px → `--game-radius-lg`
- `GameButton.tsx` - 6px → `--game-radius-sm`
- `GameTextField.tsx` - 8px → `--game-radius-sm`
- `GameAlert.tsx` - 10px → `--game-radius-md`
- `GameBadge.tsx` - 4px → `--game-radius-sm`

#### 1.2 Blur Variable Migration
Replace hardcoded `backdrop-filter` values:

```typescript
// Before
backdropFilter: 'blur(12px)'

// After
backdropFilter: 'blur(var(--game-blur-medium))'
```

#### 1.3 Transition Variable Migration
Replace hardcoded transition timings:

```typescript
// Before
transition: 'all 0.2s ease'

// After
transition: 'all var(--game-transition-fast) ease'
```

#### 1.4 Effect Settings Application
Implement the effect settings that are defined but not applied:

```typescript
// GameThemeProvider.tsx - Apply borderStyle
useEffect(() => {
  const style = preset.effects.borderStyle
  // Already computed in CSS vars, just ensure components use them
}, [preset])

// Components check enableAnimatedBorders
{preset.effects.enableAnimatedBorders && <AnimatedBorder />}
```

---

### Phase 2: Expand Token System

**Goal:** Add missing design tokens for complete theming control.

#### 2.1 Spacing Scale
Add consistent spacing tokens:

```typescript
// types.ts
export interface ThemeSpacing {
  xs: string   // 4px
  sm: string   // 8px
  md: string   // 16px
  lg: string   // 24px
  xl: string   // 32px
  '2xl': string // 48px
}

// utils.ts - Generate CSS variables
'--game-spacing-xs': spacing.xs,
'--game-spacing-sm': spacing.sm,
// ...
```

#### 2.2 Shadow System
Expand shadow tokens beyond glow:

```typescript
export interface ThemeShadows {
  sm: string      // Subtle elevation
  md: string      // Card elevation
  lg: string      // Modal elevation
  glow: string    // Brand glow effect
  inset: string   // Inner shadow
}
```

#### 2.3 Typography Expansion
Add font weights and sizes:

```typescript
export interface ThemeTypography {
  display: string
  heading: string
  body: string
  mono: string       // [NEW] Code/monospace
  weights: {
    normal: number   // 400
    medium: number   // 500
    semibold: number // 600
    bold: number     // 700
  }
}
```

---

### Phase 3: New Presets

**Goal:** Create diverse presets to validate the system and provide ecosystem variety.

#### 3.1 Preset Specifications

| Preset | Primary | Style | Use Case | Ecosystem |
|--------|---------|-------|----------|-----------|
| `neon` | Cyan (#00f0ff) | High contrast, sharp, glowing | Tech/admin | Admin, LaborForge |
| `cozy` | Amber (#f5a623) | Warm, rounded, soft | Social | The Lofts |
| `minimal` | Slate (#64748b) | Subtle, professional, no glow | Business | POLYGONE |
| `ethereal` | Purple (#a855f7) | Mystical, medium glow, flowing | Creative | Hipster Energy |
| `forest` | Green (#22c55e) | Earth tones, organic, natural | Personal | Eric |
| `midnight` | Indigo (#6366f1) | Deep, calm, focused | Focus work | Sonder |

#### 3.2 Preset Structure Template

```typescript
// presets/minimal.ts
export const minimalPreset: ThemePreset = {
  name: 'minimal',
  displayName: 'Minimal Professional',
  description: 'Clean, subtle theme for business contexts',

  colors: {
    primary: {
      base: '#64748b',      // Slate
      dim: '#475569',
      glow: 'rgba(100, 116, 139, 0.2)',  // Very subtle
      light: '#94a3b8',
    },
    // ... other colors
  },

  effects: {
    glowIntensity: 'none',        // No glow
    borderStyle: 'rounded',       // Soft corners
    animationSpeed: 'fast',       // Snappy
    enableBackdropBlur: true,
    enableAnimatedBorders: false, // No animation
    enableScanlines: false,
  },
  // ...
}
```

---

### Phase 4: Component Alignment

**Goal:** Ensure all game components fully utilize the token system.

#### 4.1 Component Audit Checklist

For each component in `frontend/src/components/game/`:

- [ ] Uses `--game-primary` family for brand colors
- [ ] Uses `--game-surface-*` for backgrounds
- [ ] Uses `--game-border-*` for borders
- [ ] Uses `--game-text-*` for typography colors
- [ ] Uses `--game-radius-*` for border-radius
- [ ] Uses `--game-transition-*` for animations
- [ ] Uses `--game-blur-*` for glassmorphism
- [ ] Uses `--game-shadow-*` for elevation
- [ ] Respects `effects.enableAnimatedBorders`
- [ ] Respects `effects.glowIntensity`

#### 4.2 High-Priority Component Refactors

1. **GameCard** - Currently 90% hardcoded, needs full variable integration
2. **GamePanel** - Hardcoded radius/blur, needs migration
3. **GameProgressBar** - All inline styling, needs variable integration

---

### Phase 5: Non-Game Component Extension (Optional)

**Goal:** Extend theming to components outside `/game/` folder.

#### 5.1 Approach Options

**Option A: CSS Variable Inheritance (Recommended)**
Non-game components reference `--game-*` variables directly:
```typescript
// AgentCard.tsx
background: 'var(--game-surface-medium)',
```

**Option B: MUI Theme Integration**
Map game variables to MUI theme:
```typescript
const muiTheme = createTheme({
  palette: {
    primary: { main: 'var(--game-primary)' },
  },
})
```

#### 5.2 Priority Components
- `Sidebar.tsx` - Already uses some game variables
- `AgentCard.tsx` - High visibility
- Chat components - Core user experience

---

## Validation Strategy

### 1. Visual Testing
- Screenshot comparison before/after for each ecosystem
- Verify preset switching works in real-time
- Check reduced motion preference handling

### 2. Performance Testing
- Measure CSS variable resolution time
- Verify no layout thrashing on theme change
- Check memory usage of theme context

### 3. Accessibility Testing
- Contrast ratios for all presets (WCAG AA minimum)
- Focus indicators visible in all themes
- Screen reader announcements for theme changes

### 4. Ecosystem Assignment Testing

| Ecosystem | Preset | Visual Check |
|-----------|--------|--------------|
| Admin | neon | Cyan glow, sharp corners |
| LaborForge | neon | Brand colors applied |
| The Lofts | cozy | Amber warmth, rounded |
| POLYGONE | minimal | Slate, subtle, professional |
| Hipster Energy | ethereal | Purple glow, mystical |
| Eric | forest | Green earth tones |
| Sonder | midnight | Deep indigo, calm |

---

## File Changes Summary

### New Files
```
frontend/src/components/game/theme/presets/minimal.ts
frontend/src/components/game/theme/presets/ethereal.ts
frontend/src/components/game/theme/presets/forest.ts
frontend/src/components/game/theme/presets/midnight.ts
```

### Modified Files
```
frontend/src/components/game/theme/types.ts        # Expand token types
frontend/src/components/game/theme/utils.ts        # Add new CSS variables
frontend/src/components/game/theme/presets/index.ts # Register presets
frontend/src/components/game/GameCard.tsx          # Variable migration
frontend/src/components/game/GamePanel.tsx         # Variable migration
frontend/src/components/game/GameButton.tsx        # Variable migration
frontend/src/components/game/GameTextField.tsx     # Variable migration
frontend/src/components/game/GameAlert.tsx         # Variable migration
imports/packages/platform/ecosystems/*/ecosystem.yaml # Assign presets
```

---

## Success Criteria

1. **100% CSS variable utilization** - All defined variables used in components
2. **6+ presets available** - Diverse options for ecosystem customization
3. **Zero hardcoded theme values** - All colors, spacing, timing via variables
4. **All effect settings functional** - borderStyle, animationSpeed, etc. applied
5. **Each ecosystem has distinct visual identity** - Verified via screenshots
6. **No performance regression** - Theme switching < 16ms (one frame)

---

## Appendix: CSS Variable Reference

### Current Variables (36 defined)
```css
/* Colors - 24 variables */
--game-primary, --game-primary-dim, --game-primary-glow, --game-primary-light
--game-secondary, --game-secondary-dim, --game-secondary-glow
--game-success, --game-success-dim, --game-success-glow
--game-danger, --game-danger-dim, --game-danger-glow
--game-warning, --game-warning-dim, --game-warning-glow
--game-info, --game-info-dim, --game-info-glow
--game-error, --game-error-glow

/* Surfaces - 4 variables */
--game-surface-dark, --game-surface-medium, --game-surface-light, --game-surface-transparent

/* Borders - 3 variables */
--game-border-subtle, --game-border-medium, --game-border-bright

/* Text - 4 variables */
--game-text-primary, --game-text-secondary, --game-text-muted, --game-text-accent

/* Typography - 3 variables */
--game-font-display, --game-font-heading, --game-font-body

/* Effects - 8 variables */
--game-transition-fast, --game-transition-normal, --game-transition-slow
--game-radius-sm, --game-radius-md, --game-radius-lg
--game-blur-subtle, --game-blur-medium, --game-blur-strong
--game-shadow-glow, --game-shadow-elevated
```

### Proposed New Variables (Phase 2)
```css
/* Spacing - 6 variables */
--game-spacing-xs, --game-spacing-sm, --game-spacing-md
--game-spacing-lg, --game-spacing-xl, --game-spacing-2xl

/* Shadows - 3 additional */
--game-shadow-sm, --game-shadow-md, --game-shadow-lg

/* Typography - 4 additional */
--game-font-mono
--game-font-weight-normal, --game-font-weight-medium
--game-font-weight-semibold, --game-font-weight-bold
```
