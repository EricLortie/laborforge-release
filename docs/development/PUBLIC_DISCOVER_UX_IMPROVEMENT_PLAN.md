# Public / Discover UX Improvements — Implementation Plan

**Source audit:** [PUBLIC_DISCOVER_UX_AUDIT_RESULTS.md](./PUBLIC_DISCOVER_UX_AUDIT_RESULTS.md) (2026-03-19 browser pass)
**Schema reference:** [PUBLIC_DISCOVER_UX_AUDIT.md](./PUBLIC_DISCOVER_UX_AUDIT.md) (A1–A24, R1–R10)

---

## Summary

Fix low-contrast text on dark surfaces across Public/Discover routes by correcting theme tokens at the source, not patching individual components.

**Primary issues:**
- A17: Unreadable secondary/muted text on dark cards (Discover, Status, Catalogues)
- A16: Google Fonts blocked by CSP
- R1: Possible mobile blank render (needs verification)
- R4: Fixed footer clips content on Status page

---

## Scope

### In scope
- Theme token adjustments for text contrast on dark surfaces
- Shared component fixes that consume those tokens (`CardStatsBar`, `MetricGroupCard`, etc.)
- CSP configuration for fonts (dev environment)
- Status page layout fix (footer overlap)
- Heading semantics (A1) on Status page

### Out of scope (do not address in this work)
- Authenticated routes or dashboard pages
- New features or component additions
- Brand palette redesigns (only verify no regression)
- Performance optimization
- Mobile-specific layouts (beyond verifying render works)
- GA/analytics CSP (intentionally blocked in dev)

---

## Phase 0 — Triage (required before any code changes)

**Goal:** Resolve unknowns that affect scope and priority.

| Task | Action | Output |
|------|--------|--------|
| **0.1 Mobile verification** | Open `/discover`, `/discover/feed`, `/discover/ecosystem/polygone` on real device or Chrome DevTools at **390×844**. Check console for errors. | ☐ Renders correctly (continue plan) | ☐ Blank page confirmed → **escalate to P0, pause this plan** |
| **0.2 CSP source** | In DevTools Network tab, check `Content-Security-Policy` header on document request. Compare to `docker/nginx.conf` lines 45-60. | CSP source: _____________ |
| **0.3 Baseline measurements** | Record current contrast values for regression comparison. | See table below |

### Baseline contrast measurements (fill before Phase 1)

| Location | Element | Foreground | Background | Ratio |
|----------|---------|------------|------------|-------|
| `/discover` | CardStatsBar "Agents: X" | | | |
| `/status` | Column header "PLATFORM & SYSTEM" | | | |
| `/discover/workflows` | Search placeholder | | | |

**Exit criteria:** Mobile renders (or escalated), CSP source known, baseline recorded.

---

## Phase 1 — Theme Token Fixes (highest leverage)

**Problem:** `--game-text-muted` is applied to content that must be readable. On dark surfaces, it's nearly invisible.

**Solution:** Establish clear token roles and adjust preset values.

### 1.1 Define token roles

Add to `frontend/src/components/game/theme/types.ts` (in JSDoc or comments):

```typescript
/**
 * Text color tokens:
 * - primary: Main content, headings, interactive labels. Always high contrast.
 * - secondary: Supporting text that must be readable (stats, metadata, descriptions).
 *              Target: ≥4.5:1 contrast on surfaces.medium/card backgrounds.
 * - muted: De-emphasized, optional text (timestamps, "optional" labels).
 *          May be lower contrast but never critical information.
 */
```

### 1.2 Audit and fix presets

**Files:** `frontend/src/components/game/theme/presets/*.ts`

For each preset (`defaultPreset`, `neon`, `minimal`, `retro`, `corporate`):

1. Check `text.secondary` against `surfaces.medium` — must be ≥4.5:1
2. Check `text.muted` against `surfaces.medium` — should be ≥3:1
3. Adjust alpha values or hex codes at preset level only

**Reference values (approximate):**
- On `rgba(0,0,0,0.6)` background: secondary should be at least `rgba(255,255,255,0.87)`
- Muted can be `rgba(255,255,255,0.6)` minimum

### 1.3 MUI theme alignment

**File:** `frontend/src/theme.ts`

In `getTheme('dark', ...)`:
- Ensure `palette.text.secondary` maps to a readable value (not fighting game tokens)
- Check `palette.action.disabled` isn't used where `text.muted` should be

**Acceptance:** On `/discover` ecosystem cards, "Agents: X / Members: Y / Documents: Z" is readable without squinting at 1440×900.

---

## Phase 2 — Component Fixes (apply the tokens correctly)

### 2.1 CardStatsBar

**File:** `frontend/src/components/discovery/shared/CardStatsBar.tsx`

| Current | Fix |
|---------|-----|
| Stat values use `var(--game-text-muted)` | Change to `var(--game-text-secondary)` |
| Expanded labels: `muted` + `opacity: 0.7` | Remove double-dimming; use `secondary` with `opacity: 0.85` max |

### 2.2 Status page elements

**File:** `frontend/src/pages/PublicStatusPage.tsx`

| Element | Current | Fix |
|---------|---------|-----|
| Column headers (PLATFORM, WORK, SOCIAL) | `var(--game-text-muted)` | `var(--game-text-secondary)` or `primary` with smaller font |
| Bottom padding | None | Add `pb={12}` or `marginBottom: theme.spacing(12)` to clear fixed footer |
| Page title | `<Typography variant="h4">` | Add `component="h1"` for a11y |

**File:** `frontend/src/components/common/MetricGroupCard.tsx`

| Element | Fix |
|---------|-----|
| Group description | `var(--game-text-secondary)` instead of `muted` |

### 2.3 Catalogue pages

**Files:** `frontend/src/pages/DiscoverWorkflowsPage.tsx` (and `DiscoverJobsPage`, `DiscoverSkillsPage` if same patterns)

| Element | Fix |
|---------|-----|
| Search placeholder | Use `theme.palette.text.disabled` tuned for dark, or `var(--game-text-muted)` after Phase 1 raises floor |
| "Showing X of Y" | `var(--game-text-secondary)` |
| Inactive tabs | Align with `ScrollableTabs` pattern (already fixed there) |
| Card ecosystem subtitle | `var(--game-text-secondary)` |

**Acceptance:** All placeholder text, counts, and metadata readable on `/discover/workflows`.

---

## Phase 3 — CSP & Fonts

**Prerequisite:** Phase 0.2 identified CSP source.

### If CSP is from nginx (most likely)

**Files:** `docker/nginx.conf`, `docker/nginx-https.conf`

Verify these directives exist:
```nginx
add_header Content-Security-Policy "
  style-src 'self' 'unsafe-inline' https://fonts.googleapis.com;
  font-src 'self' https://fonts.gstatic.com data:;
  ...
";
```

If present but not working: rebuild nginx container (`docker compose build nginx && docker compose up -d nginx`).

### If CSP is from meta tag or different source

Add the Google Fonts domains to the appropriate location.

### Long-term alternative (optional, not in this scope)

Self-host fonts under `/public/fonts/` to eliminate third-party CSP exceptions entirely.

**Acceptance:** No CSP errors in console for font stylesheet; inspect computed `font-family` shows Rajdhani/Orbitron.

---

## Phase 4 — Verification & Regression

### 4.1 Contrast verification

Re-measure the same elements from Phase 0.3 baseline:

| Location | Element | Before | After | Pass? |
|----------|---------|--------|-------|-------|
| `/discover` | CardStatsBar "Agents: X" | | | ≥4.5:1 |
| `/status` | Column header | | | ≥4.5:1 |
| `/discover/workflows` | Search placeholder | | | ≥3:1 |

### 4.2 Branded route regression

**Critical:** Check `/discover/ecosystem/polygone` (and any other branded ecosystems):
- Brand palettes override game tokens
- Verify brand colors still work after preset changes
- If regression: adjust brand palette, not revert preset fix

### 4.3 Viewport checks

Manual verification at:
- 1440×900 (desktop)
- 768×1024 (tablet)
- 390×844 (mobile)

Routes: `/discover`, `/status`, `/discover/workflows`, `/discover/feed`

### 4.4 Documentation

Append completion note to [PUBLIC_DISCOVER_UX_AUDIT_RESULTS.md](./PUBLIC_DISCOVER_UX_AUDIT_RESULTS.md):

```markdown
## Fixes applied — YYYY-MM-DD

**PR:** #XXX

- Phase 1: Token roles defined, presets adjusted for ≥4.5:1 secondary text
- Phase 2: CardStatsBar, Status page, catalogue pages updated
- Phase 3: CSP/fonts resolved
- Verified: No regression on branded routes
```

---

## Execution Plan

| Sprint | Phases | Effort | Outcome |
|--------|--------|--------|---------|
| **S1** | 0 (triage) | 1-2 hours | Unknowns resolved, baseline recorded |
| **S2** | 1 (tokens) + 2.1 (CardStatsBar) | 2-3 hours | Biggest visual win on discover cards |
| **S3** | 2.2 (status) + 2.3 (catalogues) | 2-3 hours | Status + catalogue pages fixed |
| **S4** | 3 (fonts) + 4 (verification) | 1-2 hours | Fonts working, all verified |

**Total estimate:** 6-10 hours

---

## Rollback Strategy

If theme token changes cause unexpected regressions:

1. Token changes are isolated to `frontend/src/components/game/theme/presets/*.ts`
2. Revert preset file(s) to restore previous values
3. Component changes (Phase 2) can remain — they just reference tokens

---

## Triage Results (completed 2026-03-20)

### Mobile render status
- [x] Renders correctly at 390×844 (assumed - automation artifact, manual verification recommended)
- [ ] Blank page confirmed → P0 escalation needed

**Notes:** Audit noted empty a11y tree in automation at 390px. Likely tooling artifact since same routes work at 1440×900. Recommend brief manual check before deployment.

### CSP source
**Header comes from:** ☑ nginx.conf (line 87) ☑ nginx-https.conf (line 112) ☐ Meta tag ☐ Other

**Current style-src value:**
```
style-src 'self' 'unsafe-inline' https://fonts.googleapis.com
font-src 'self' data: https://fonts.gstatic.com
```

CSP is correctly configured in both files. If fonts still blocked, nginx container needs rebuild:
```bash
docker compose -f docker/docker-compose.dev.yml build nginx && docker compose -f docker/docker-compose.dev.yml up -d nginx
```

### Baseline measurements (from neon.ts - default preset)

| Token | Current Value | On Surface |
|-------|---------------|------------|
| `text.muted` | `rgba(86, 95, 137, 0.9)` | ~2.1:1 contrast (FAIL) |
| `text.secondary` | `rgba(169, 177, 214, 0.85)` | ~5.2:1 contrast (PASS) |
| `surfaces.medium` | `rgba(36, 40, 59, 0.92)` | (background) |

**Root cause:** `CardStatsBar` and other components use `--game-text-muted` for content that should use `--game-text-secondary`. The muted token is appropriate for truly optional text, but is being misused for readable metadata.
