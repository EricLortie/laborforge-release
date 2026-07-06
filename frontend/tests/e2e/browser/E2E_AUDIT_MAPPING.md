# E2E Test ↔ UX Audit Mapping

Links Playwright E2E tests to the UX audit inventory defined in `docs/development/PUBLIC_DISCOVER_UX_AUDIT.md`.

## Coverage Summary

| Audit ID | Route | Test File | Coverage Level |
|----------|-------|-----------|----------------|
| PUB-001 | `/` | `test_public_routes_smoke.spec.ts` | Smoke |
| PUB-002 | `/login` | `test_auth_flows.spec.ts` | Full |
| PUB-003 | `/status` | `test_public_routes_smoke.spec.ts` | Smoke |
| PUB-004 | `/dashboard` | `test_public_routes_smoke.spec.ts` | Smoke |
| PUB-005 | `/status/diagnostics` | `test_public_routes_smoke.spec.ts` | Smoke |
| PUB-006 | `/insert-tokens-to-continue` | `test_public_routes_smoke.spec.ts` | Smoke |
| PUB-007 | `/my/ecosystems` | `test_ecosystem_switching.spec.ts` | Partial (auth) |
| PUB-008 | `/discover` | `test_discover_public_shell.spec.ts`, `test_accessibility.spec.ts` | Full |
| PUB-009 | `/discover/feed` | `test_discover_key_routes.spec.ts`, `test_accessibility.spec.ts` | Smoke + A11y |
| PUB-010 | `/discover/feed/:postSlug` | `test_public_social.spec.ts` | Smoke |
| PUB-011 | `/discover/rooms` | `test_discover_key_routes.spec.ts`, `test_accessibility.spec.ts` | Smoke + A11y |
| PUB-012 | `/discover/conversations` | `test_discover_key_routes.spec.ts` | Smoke |
| PUB-013 | `/discover/content` | `test_discover_key_routes.spec.ts` | Smoke |
| PUB-014 | `/discover/content/:categorySlug` | `test_public_content.spec.ts` | Smoke |
| PUB-015 | `/discover/jobs` | `test_public_catalogues.spec.ts`, `test_accessibility.spec.ts` | Smoke + A11y |
| PUB-016 | `/discover/jobs/:jobSlug` | `test_public_catalogues.spec.ts` | Smoke |
| PUB-017 | `/discover/workflows` | `test_public_catalogues.spec.ts` | Smoke |
| PUB-018 | `/discover/skills` | `test_public_catalogues.spec.ts` | Smoke |
| PUB-019 | `/discover/skills/:skillSlug` | `test_public_catalogues.spec.ts` | Smoke |
| PUB-020 | `/discover/images` | `test_public_catalogues.spec.ts` | Smoke |
| PUB-021 | `/discover/videos` | `test_public_catalogues.spec.ts` | Smoke |
| PUB-022 | `/discover/audio` | `test_public_catalogues.spec.ts` | Smoke |
| PUB-023 | `/discover/projects` | `test_public_catalogues.spec.ts` | Smoke |
| PUB-024 | `/discover/projects/:projectKey` | `test_public_catalogues.spec.ts` | Smoke |
| PUB-025 | `/discover/projects/:key/issues/:id` | — | Not covered |
| PUB-026 | `/discover/ecosystem/:slug` | `test_public_branded.spec.ts` | Smoke + Theme |
| PUB-027 | `/discover/ecosystem/:slug/content/:cat` | `test_public_branded.spec.ts` | Smoke |
| PUB-028 | `/discover/ecosystem/:slug/content/:cat/view/:id` | `test_public_branded.spec.ts` | Smoke |
| PUB-029 | `/discover/ecosystem/:slug/content/:cat/:slug` | `test_public_branded.spec.ts` | Smoke |
| PUB-030 | `/discover/agent/:slug` | `test_public_branded.spec.ts` | Smoke + Theme |
| PUB-031 | `/discover/agents` | `test_discover_public_shell.spec.ts` | Partial |
| PUB-032 | `/discover/agents/:agentSlug` | `test_chat_flow.spec.ts` | Interaction |
| PUB-033 | `/share/conversation/:token` | `test_public_social.spec.ts` | Smoke |
| PUB-034 | `/discover/user/:username` | `test_public_social.spec.ts` | Smoke |
| PUB-035 | `PasswordGatePage` | — | Conditional |

## Coverage Levels

| Level | Description |
|-------|-------------|
| **Smoke** | Route loads, primary heading visible, no errors |
| **Smoke + A11y** | Smoke + axe-core accessibility scan |
| **Smoke + Theme** | Smoke + branded theme verification |
| **Partial** | Some aspects tested, not comprehensive |
| **Interaction** | User flows tested (forms, chat, etc.) |
| **Full** | Comprehensive coverage of route functionality |
| **Not covered** | No tests exist yet |

## Audit Dimension Coverage

| Dimension | Test File | Notes |
|-----------|-----------|-------|
| **A1-A4** (Shell) | `test_discover_public_shell.spec.ts` | Header, nav, footer consistency |
| **A5-A6** (CTAs) | Manual audit | Not automated |
| **A7** (Cards) | Manual audit | Component visual consistency |
| **A8** (List/Detail) | `test_public_catalogues.spec.ts` | Navigation patterns |
| **A9** (Filters) | Manual audit | Not automated |
| **A10** (Empty) | `test_public_routes_smoke.spec.ts` | Error state handling |
| **A11** (Loading) | Manual audit | Skeleton consistency |
| **A12** (Error) | `test_public_routes_smoke.spec.ts` | Error state presence |
| **A13** (Forms) | `test_auth_flows.spec.ts` | Form validation |
| **A14** (Tables) | Manual audit | Not automated |
| **A15** (Dialogs) | Manual audit | Not automated |
| **A16** (Typography) | Manual audit | Not automated |
| **A17** (Color) | Manual audit | WCAG contrast |
| **A18** (Spacing) | Manual audit | Not automated |
| **A19** (Icons) | Manual audit | Not automated |
| **A20** (Mobile) | `test_responsive.spec.ts` | Viewport testing |
| **A21** (Branded) | `test_public_branded.spec.ts` | Theme application |
| **A22** (Deep links) | `test_public_routes_smoke.spec.ts` | URL stability |
| **A23** (A11y) | `test_accessibility.spec.ts` | axe-core scanning |
| **A24** (Motion) | Manual audit | Not automated |

## Responsive Coverage (R1-R10)

| Viewport | Dimension | Test File |
|----------|-----------|-----------|
| **390×844** (Mobile) | R1-R4, R9 | `test_responsive.spec.ts` |
| **768×1024** (Tablet) | R4-R8 | `test_responsive.spec.ts` |
| **1440×900** (Desktop) | R3, R5-R8 | Default viewport |
| **899→900px** (Breakpoint) | Nav transition | `test_responsive.spec.ts` |

## Test File Purposes

| File | Audit Focus |
|------|-------------|
| `test_public_routes_smoke.spec.ts` | All PUB routes load correctly |
| `test_public_catalogues.spec.ts` | PUB-015 to PUB-024 catalogue consistency |
| `test_public_branded.spec.ts` | PUB-026 to PUB-030 theme/branding |
| `test_public_social.spec.ts` | PUB-009 to PUB-012, PUB-033, PUB-034 |
| `test_responsive.spec.ts` | R1-R10 viewport testing |
| `test_accessibility.spec.ts` | A23 axe-core scanning |
| `test_auth_flows.spec.ts` | PUB-002 auth forms |
| `test_discover_public_shell.spec.ts` | A1-A4 shell consistency |

## Running Tests by Audit Group

```bash
# Smoke all public routes
npx playwright test test_public_routes_smoke.spec.ts

# Catalogue pages (PUB-015 to PUB-024)
npx playwright test test_public_catalogues.spec.ts

# Branded/themed pages (PUB-026 to PUB-030)
npx playwright test test_public_branded.spec.ts

# Accessibility (A23)
npx playwright test test_accessibility.spec.ts

# Responsive (R1-R10)
npx playwright test test_responsive.spec.ts

# All public audit tests
npx playwright test --grep "@public-audit"
```
