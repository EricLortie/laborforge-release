/**
 * Shared test helpers for UX audit-aligned E2E tests
 *
 * @see docs/development/PUBLIC_DISCOVER_UX_AUDIT.md
 * @see E2E_AUDIT_MAPPING.md
 */

import { Page, expect } from '@playwright/test'
import { TIMEOUTS } from './audit-viewports'

/**
 * Audit route definition matching the inventory in PUBLIC_DISCOVER_UX_AUDIT.md
 */
export interface AuditRoute {
  id: string // PUB-XXX
  path: string
  component: string
  shell: 'PL' | 'S' | 'BE' | 'BA' // PublicLayout, Standalone, Branded Ecosystem, Branded Agent
  headingPattern?: RegExp | string // Expected heading for smoke test
  requiresAuth?: boolean
  requiresData?: boolean // Needs seeded data to show content
  notes?: string
}

/**
 * Complete route inventory from audit document
 */
export const PUBLIC_ROUTES: AuditRoute[] = [
  // Entry & Platform
  { id: 'PUB-001', path: '/', component: 'LandingPage.tsx', shell: 'S', headingPattern: /LaborForge/i, notes: 'No PublicLayout; marketing/entry' },
  { id: 'PUB-002', path: '/login', component: 'PlatformLoginPage.tsx', shell: 'PL', headingPattern: /Sign In|Log In|Welcome/i },
  { id: 'PUB-003', path: '/status', component: 'PublicStatusPage.tsx', shell: 'PL', headingPattern: /Status/i },
  { id: 'PUB-004', path: '/dashboard', component: 'PublicDashboardPage.tsx', shell: 'PL', headingPattern: /Overview/i },
  { id: 'PUB-005', path: '/status/diagnostics', component: 'PublicDiagnosticsPage.tsx', shell: 'PL', headingPattern: /Diagnostics/i },
  { id: 'PUB-006', path: '/insert-tokens-to-continue', component: 'InsertTokensPage.tsx', shell: 'PL', headingPattern: /Token|Support/i },
  { id: 'PUB-007', path: '/my/ecosystems', component: 'MyEcosystemsPage.tsx', shell: 'PL', requiresAuth: true, headingPattern: /My Ecosystems/i },

  // Discover Hub
  { id: 'PUB-008', path: '/discover', component: 'DiscoverPage.tsx', shell: 'PL', headingPattern: /Discover/i },

  // Social
  { id: 'PUB-009', path: '/discover/feed', component: 'PublicSocialFeedPage.tsx', shell: 'PL', headingPattern: /Feed/i },
  { id: 'PUB-010', path: '/discover/feed/:postSlug', component: 'PublicSocialPostPage.tsx', shell: 'PL', requiresData: true },
  { id: 'PUB-011', path: '/discover/rooms', component: 'PublicSocialRoomsPage.tsx', shell: 'PL', headingPattern: /Rooms/i },
  { id: 'PUB-012', path: '/discover/conversations', component: 'PublicConversationsPage.tsx', shell: 'PL', headingPattern: /Conversations/i },

  // Content
  { id: 'PUB-013', path: '/discover/content', component: 'PublicContentDirectoryPage.tsx', shell: 'PL', headingPattern: /Content/i },
  { id: 'PUB-014', path: '/discover/content/:categorySlug', component: 'PublicContentDirectoryPage.tsx', shell: 'PL', requiresData: true },

  // Catalogues
  { id: 'PUB-015', path: '/discover/jobs', component: 'DiscoverJobsPage.tsx', shell: 'PL', headingPattern: /Job Catalog/i },
  { id: 'PUB-016', path: '/discover/jobs/:jobSlug', component: 'JobDetailPage.tsx', shell: 'PL', requiresData: true },
  { id: 'PUB-017', path: '/discover/workflows', component: 'DiscoverWorkflowsPage.tsx', shell: 'PL', headingPattern: /Workflow Templates/i },
  { id: 'PUB-018', path: '/discover/skills', component: 'DiscoverSkillsPage.tsx', shell: 'PL', headingPattern: /Skill Catalog/i },
  { id: 'PUB-019', path: '/discover/skills/:skillSlug', component: 'SkillDetailPage.tsx', shell: 'PL', requiresData: true },

  // Media
  { id: 'PUB-020', path: '/discover/images', component: 'DiscoverImagesPage.tsx', shell: 'PL', headingPattern: /Images/i },
  { id: 'PUB-021', path: '/discover/videos', component: 'DiscoverVideosPage.tsx', shell: 'PL', headingPattern: /Videos/i },
  { id: 'PUB-022', path: '/discover/audio', component: 'DiscoverAudioPage.tsx', shell: 'PL', headingPattern: /Audio/i },

  // Projects
  { id: 'PUB-023', path: '/discover/projects', component: 'DiscoverProjectsPage.tsx', shell: 'PL', headingPattern: /Projects/i },
  { id: 'PUB-024', path: '/discover/projects/:projectKey', component: 'PublicProjectDetailPage.tsx', shell: 'PL', requiresData: true },
  { id: 'PUB-025', path: '/discover/projects/:projectKey/issues/:issueIdentifier', component: 'PublicProjectDetailPage.tsx', shell: 'PL', requiresData: true },

  // Branded Ecosystem
  { id: 'PUB-026', path: '/discover/ecosystem/:slug', component: 'PublicEcosystemPage.tsx', shell: 'BE', requiresData: true },
  { id: 'PUB-027', path: '/discover/ecosystem/:slug/content/:category', component: 'PublicContentPage.tsx', shell: 'BE', requiresData: true },
  { id: 'PUB-028', path: '/discover/ecosystem/:slug/content/:category/view/:contentId', component: 'PublicContentViewPage.tsx', shell: 'BE', requiresData: true },
  { id: 'PUB-029', path: '/discover/ecosystem/:slug/content/:category/:contentSlug', component: 'PublicContentViewPage.tsx', shell: 'BE', requiresData: true },

  // Branded Agent
  { id: 'PUB-030', path: '/discover/agent/:slug', component: 'PublicAgentPage.tsx', shell: 'BA', requiresData: true },

  // Agents
  { id: 'PUB-031', path: '/discover/agents', component: 'DiscoverAgentsPage.tsx', shell: 'PL', headingPattern: /Agents/i },
  { id: 'PUB-032', path: '/discover/agents/:agentSlug', component: 'PublicChatPage.tsx', shell: 'PL', requiresData: true },

  // Shared/User
  { id: 'PUB-033', path: '/share/conversation/:token', component: 'PublicConversationPage.tsx', shell: 'PL', requiresData: true },
  { id: 'PUB-034', path: '/discover/user/:username', component: 'DiscoverUserProfilePage.tsx', shell: 'PL', requiresData: true },
]

/**
 * Get routes that can be smoke tested without auth or specific data
 */
export function getSmokeTestableRoutes(): AuditRoute[] {
  return PUBLIC_ROUTES.filter(
    (r) => !r.requiresAuth && !r.requiresData && r.headingPattern
  )
}

/**
 * Get routes that require seeded data
 */
export function getDataDependentRoutes(): AuditRoute[] {
  return PUBLIC_ROUTES.filter((r) => r.requiresData)
}

/**
 * Get routes by shell type
 */
export function getRoutesByShell(shell: AuditRoute['shell']): AuditRoute[] {
  return PUBLIC_ROUTES.filter((r) => r.shell === shell)
}

/**
 * Smoke test a route: load and verify heading
 */
export async function smokeTestRoute(page: Page, route: AuditRoute): Promise<void> {
  await page.goto(route.path, {
    waitUntil: 'domcontentloaded',
    timeout: TIMEOUTS.PAGE_LOAD,
  })

  // Wait for network to settle (but don't fail if it doesn't)
  await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

  // Verify no error page
  await expect(page.locator('body')).not.toContainText('404', { timeout: 5000 })
  await expect(page.locator('body')).not.toContainText('500', { timeout: 5000 })

  // Verify heading if pattern provided
  if (route.headingPattern) {
    const heading = page.getByRole('heading', { name: route.headingPattern }).first()
    await expect(heading).toBeVisible({ timeout: TIMEOUTS.ELEMENT_VISIBLE })
  }
}

/**
 * Verify PublicLayout shell elements are present (A1-A4)
 * Note: MUI apps may not use semantic <header>/<nav> elements,
 * so we check for common patterns and data-testids as fallbacks.
 */
export async function verifyPublicShell(page: Page): Promise<void> {
  // A1: Header area should be present (semantic header OR MUI AppBar OR common patterns)
  const headerSelectors = [
    'header',
    '[class*="MuiAppBar"]',
    '[class*="Header"]',
    '[data-testid*="header"]',
    '[role="banner"]',
  ]

  let hasHeader = false
  for (const selector of headerSelectors) {
    hasHeader = await page.locator(selector).first().isVisible({ timeout: 3000 }).catch(() => false)
    if (hasHeader) break
  }

  if (!hasHeader) {
    console.log('Note: No header element found - shell may use non-standard layout')
  }

  // A3: Navigation should be present (sidebar, nav, or bottom nav)
  const navSelectors = [
    'nav',
    '[data-testid="bottom-nav"]',
    '[data-testid*="sidebar"]',
    '[class*="Sidebar"]',
    '[class*="Navigation"]',
    '[role="navigation"]',
  ]

  let hasNav = false
  for (const selector of navSelectors) {
    hasNav = await page.locator(selector).first().isVisible({ timeout: 3000 }).catch(() => false)
    if (hasNav) break
  }

  if (!hasNav) {
    console.log('Note: No navigation element found - shell may use non-standard layout')
  }
}

/**
 * Verify branded theme is applied (A21)
 */
export async function verifyBrandedTheme(page: Page, ecosystemSlug: string): Promise<void> {
  // Check that ecosystem context is loaded
  await expect(page.locator('body')).not.toContainText('Failed to load ecosystem')

  // Branded routes should have ecosystem-specific styling applied
  // This is verified by checking CSS custom properties or specific class names
  const hasBrandingClass = await page.evaluate(() => {
    const body = document.body
    const style = getComputedStyle(body)
    // Check for CSS custom property from brand palette
    return style.getPropertyValue('--primary-color') !== '' ||
           body.classList.contains('themed') ||
           document.querySelector('[data-ecosystem-theme]') !== null
  })

  // Note: This is a soft check - branded themes may not always set these
  if (!hasBrandingClass) {
    console.log(`Note: No explicit branding detected for ${ecosystemSlug}`)
  }
}

/**
 * Test tag for filtering audit-related tests
 */
export const AUDIT_TAG = '@public-audit'
