# Loading Components

Standardized loading indicators for consistent UX across the application.

There are **three distinct concerns** — pick the right one:

1. **Navigation / route loading** → the shared **modal overlay** (`RouteLoadingOverlay` →
   `LoadingShell` checklist, driven by `RouteTransitionIndicator`). See immediately below.
2. **Bootstrap / password gate** → `LoadingShell` `phase="bootstrap"` (full viewport).
3. **In-component loading** (panels, cards, dropdowns, buttons) → **`LoadingIndicator`**
   `section` / `component` / `inline` / `button` variants (no checklist).

---

## LoadingShell — lifecycle checklist

Full-screen and route overlays use **`LoadingShell`**: Game-themed card, spinner, headline,
and an honest checklist of lifecycle stages (no fake progress).

| Row (examples) | Writer |
|----------------|--------|
| Shell | `App` mount (`markShellReady`) |
| Access | `PasswordGate` status probe |
| Route | `lazyRetry` + `RouteTransitionIndicator` |
| Session | `SessionManager` initial auth probe |
| Data / Page | `useMarkRouteReady(primaryLoading)` |
| Page-specific | `useLoadingStep` / route recipes |

### `useLoadingStep` — page rows (parent + optional subprocess)

```tsx
import { useLoadingStep } from '../../hooks/useLoadingStep'

// Parent only
useLoadingStep('agents', agentsQuery.isLoading, { label: 'Agents' })

// Parent + subprocess on one row (renders as "Data · Stream")
useLoadingStep('stream', stripPending, {
  label: 'Data',
  subLabel: 'Stream',
  subPending: activityQuery.isLoading,
})
```

Rows register as `scope: 'page'` and clean up on unmount. Max six visible rows; overflow
collapses to `+N more`.

### Route recipes

`LoadingRecipeRegistrar` (mounted in `App.tsx`) maps pathname patterns to default page row
labels via `frontend/src/loading/loadingRecipes.ts`. Pages override with `useLoadingStep`.

---

## Navigation / route loading — the modal overlay

`RouteLoadingOverlay` is the single shared visual for route/navigation loading
(backdrop + spinner box + sliding top progress bar). It is the ONE full-screen
route loader — don't hand-roll another.

- **`RouteTransitionIndicator`** (mounted once in `App.tsx`) shows it during route
  transitions (navigation intent + `location.pathname` changes).
- **`LoadingIndicator variant="route"`** renders the same overlay as the lazy-route
  `Suspense` fallback.

You normally don't render these directly — navigation triggers them.

### Tell the overlay when your page is ready: `useMarkRouteReady`

So the overlay hides when your page's data is actually ready (instead of guessing
from `useIsFetching` + timers), mark your primary load:

```tsx
import { useMarkRouteReady } from '../../stores/routeLoadingStore'

function MyPage() {
  const { data, isLoading } = useQuery({ queryKey: ['thing', id], queryFn })
  useMarkRouteReady(isLoading) // hold the overlay until primary data is ready
  // ...
}
```

- Pass the page's **primary** loading flag (the same condition as your top-level
  `if (isLoading) return <…>`). Don't include secondary / tab content.
- Call it unconditionally at the top of the component (Rules of Hooks).
- Pages that don't call it keep the legacy fetch/timer heuristic — adoption is
  incremental and safe.

Design + rollout (a **separate axis** from the `LoadingIndicator` variant
standardization below):
[`docs/project-management/LOADING_OVERLAY_UNIFICATION_PLAN.md`](../../../../docs/project-management/LOADING_OVERLAY_UNIFICATION_PLAN.md).

---

## Components

### LoadingIndicator

Universal loading component that handles all loading states with consistent branding.

#### Import

```tsx
import { LoadingIndicator } from '../components/loading';
```

#### Variants

##### `page` - Full Page Loading
Use for entire page loading (route changes, initial page load).

```tsx
<LoadingIndicator variant="page" message="Loading ecosystem..." />
```

**Features:**
- `LoadingShell` full viewport with lifecycle checklist
- Rajdhani headline + platform/page rows when writers are active

**When to use:**
- Page-level route loading
- Initial data fetch for entire page
- EcosystemProvider loading
- Major navigation transitions

---

##### `route` - Route overlay
Same visual as `RouteTransitionIndicator` — `LoadingShell` inside backdrop.

```tsx
<LoadingIndicator variant="route" message="Opening page..." />
```

---

##### `section` - Section/Modal Loading
Use for large sections, modals, dialogs, or tab content.

```tsx
<LoadingIndicator variant="section" message="Loading documents..." />
```

**Features:**
- Medium animated spinner (120px)
- Centered in container
- Same branded animation as page variant

**When to use:**
- Modal/dialog loading
- Large section data loading
- Tab content loading
- Card group loading

---

##### `component` - Component/Card Loading
Use for individual components, cards, or panels.

```tsx
<LoadingIndicator variant="component" message="Loading data..." />
```

**Features:**
- Small animated spinner (60px)
- Centered in component
- Same branded animation as page variant

**When to use:**
- Individual card loading
- Component-level data fetch
- Panel loading
- Small section loading

---

##### `inline` - Inline/Dropdown Loading
Use for compact spaces like dropdowns, selectors, and form fields.

```tsx
<LoadingIndicator variant="inline" message="Loading models..." size={20} />
```

**Features:**
- Compact horizontal layout
- Small spinner (20px default) + text
- Minimal space usage
- Aligned for form elements

**When to use:**
- Dropdown/select loading
- Form field loading
- Inline status indicators
- Compact UI elements

---

##### `button` - Button Loading
Use for button loading states (no message).

```tsx
<LoadingIndicator variant="button" size={16} />
```

**Features:**
- Tiny CircularProgress (16-20px)
- No message text
- Minimal space usage

**When to use:**
- Button loading states
- Icon button loading
- Compact action indicators

---

## Props

```tsx
interface LoadingIndicatorProps {
  variant?: 'page' | 'section' | 'component' | 'inline' | 'button';
  message?: string;
  size?: number;  // Custom size override (for inline/button variants)
  sx?: object;    // Additional MUI sx props
}
```

### Default Values
- `variant`: `'component'`
- `message`: `'Loading...'`
- `size`: Varies by variant (20 for inline, 20 for button)

---

## Usage Examples

### Full Page Loading
```tsx
// EcosystemProvider, Page-level loading
if (loading) {
  return <LoadingIndicator variant="page" message="Loading ecosystem..." />;
}
```

### Section Loading
```tsx
// Modal, Dialog, Large Section
{documentsLoading && (
  <Box py={4}>
    <LoadingIndicator variant="section" message="Loading documents..." />
  </Box>
)}
```

### Component Loading
```tsx
// Card, Panel, Component
if (loading) {
  return (
    <Card>
      <CardContent>
        <Box display="flex" justifyContent="center" alignItems="center" minHeight={200}>
          <LoadingIndicator variant="component" message="Loading voice monitoring..." />
        </Box>
      </CardContent>
    </Card>
  );
}
```

### Inline Loading
```tsx
// Dropdown, Selector, Form Field
if (loading) {
  return <LoadingIndicator variant="inline" message="Loading models..." size={20} />;
}
```

### Button Loading
```tsx
// Button loading state
<Button
  disabled={loading}
  startIcon={loading ? <LoadingIndicator variant="button" size={16} /> : <SaveIcon />}
>
  {loading ? 'Saving...' : 'Save'}
</Button>
```

---

## Migration Guide

### Before (Old Pattern)
```tsx
// Multiple lines, inconsistent
<Box display="flex" alignItems="center" gap={1}>
  <CircularProgress size={20} />
  <Typography variant="body2" color="text.secondary">
    Loading models...
  </Typography>
</Box>
```

### After (New Pattern)
```tsx
// Single line, consistent
<LoadingIndicator variant="inline" message="Loading models..." size={20} />
```

**Benefits:**
- 5 lines → 1 line
- Consistent branding
- Easier to maintain
- Professional appearance

---

## Best Practices

### ✅ DO

- Use `page` variant for full-page loading
- Use `section` variant for modals and large sections
- Use `component` variant for cards and panels
- Use `inline` variant for dropdowns and form fields
- Use `button` variant for button loading states
- Provide descriptive messages (e.g., "Loading models..." not just "Loading...")
- Use appropriate size for context

### ❌ DON'T

- Don't use CircularProgress directly (use LoadingIndicator instead)
- Don't create custom loading patterns (use existing variants)
- Don't use generic "Loading..." messages (be specific)
- Don't mix loading patterns (maintain consistency)
- Don't use `page` variant inside small components (use `component` or `inline`)

---

## Legacy Components

### LoadingSpinner
The original branded loading spinner component. Still used for `section` and `component`
variants. **Do not use for full-screen overlays** — use `LoadingShell` instead.

```tsx
import { LoadingSpinner } from '../components/loading';

<LoadingSpinner message="Loading..." size="large" />
```

**When to use:**
- Section/component embed loading only
- When migrating existing code gradually

**Note:** `page` and `route` variants use `LoadingShell`; `section`/`component` wrap `LoadingSpinner`.

---

## Implementation Status

### ✅ Phase A - Foundation (Complete)
- Created LoadingIndicator component
- Fixed critical issues:
  - EcosystemProvider
  - ProgressIndicator
  - VectorDBPage

### ✅ Phase B - High-Traffic Components (Complete)
- Updated 10 high-traffic components:
  - CapabilityModelSelector
  - ProviderSelector
  - AgentForm
  - VoiceMonitoring
  - VoiceAnalytics
  - ToolConfiguration
  - EcosystemSwitcher
  - OAuth2ClientList
  - SettingsPage
  - TasksPage

### 🔄 Phase C - Natural Adoption (Ongoing)
- Use LoadingIndicator for all new code
- Gradually replace old patterns when touching files
- No rush, no breaking changes

---

## Support

For questions or issues:
1. Check this README for usage examples
2. Look at existing implementations in the codebase
3. Search for `LoadingIndicator` to see real-world examples

---

## Changelog

**v0.8.1 (2025-10-05)** - Phase B Complete
- Updated 10 high-traffic components
- 80% of users see consistent loading

**v0.8.0 (2025-10-05)** - Phase A Complete
- Created LoadingIndicator component
- Fixed critical loading issues
- Established standard for all loading states
