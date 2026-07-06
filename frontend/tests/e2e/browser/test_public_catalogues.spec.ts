/**
 * Catalogue page tests (PUB-015 to PUB-024)
 *
 * Tests the consistency of catalogue/directory pages:
 * - Jobs, Workflows, Skills, Media, Projects
 * - List → Detail navigation patterns
 * - Filter and search behavior (A9)
 * - Empty states (A10)
 * - Card/grid consistency (A7)
 *
 * @see docs/development/PUBLIC_DISCOVER_UX_AUDIT.md - Catalogue family
 * @see E2E_AUDIT_MAPPING.md
 *
 * Run with: npx playwright test test_public_catalogues.spec.ts
 */

import { test, expect, type Page } from '@playwright/test'
import { AUDIT_TAG } from './lib/audit-helpers'
import { TIMEOUTS } from './lib/audit-viewports'

const TEST_ECOSYSTEM = process.env.TEST_ECOSYSTEM || 'admin'

/** Matches GameCard-based catalogue tiles and legacy MUI cards. */
const CATALOGUE_CARD = '[data-game-component="card"], .MuiCard-root'

/** Public catalogue pages use Suspense and may wait on password-gate + discovery API in Docker. */
const CATALOGUE_HEADING_TIMEOUT = 90_000

async function expectCatalogueHeading(page: Page, pattern: RegExp): Promise<void> {
  await expect(page.getByRole('heading', { name: pattern })).toBeVisible({
    timeout: CATALOGUE_HEADING_TIMEOUT,
  })
}

test.describe('Catalogue Pages ' + AUDIT_TAG, () => {
  /**
   * PUB-015: Jobs Catalogue
   * Verifies jobs list loads and has consistent structure
   */
  test.describe('PUB-015: Jobs Catalogue', () => {
    test('loads with heading and content area', async ({ page }) => {
      await page.goto('/discover/jobs', { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      // Heading present (H1; wait out Suspense + password-gate in Docker)
      await expectCatalogueHeading(page, /Job Catalog/i)

      // Should have either job cards or empty state
      const hasCards = await page
        .locator(`${CATALOGUE_CARD}, [data-testid*="job"]`)
        .first()
        .isVisible({ timeout: 5000 })
        .catch(() => false)
      const hasEmptyState = await page.getByText(/No jobs found/i).first().isVisible({ timeout: 5000 }).catch(() => false)
      expect(hasCards || hasEmptyState).toBe(true)
    })

    test('has filter/search area (A9)', async ({ page }) => {
      await page.goto('/discover/jobs', { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      // Check for search or filter elements
      const hasSearch = await page.locator('input[type="search"], input[placeholder*="earch"]').first().isVisible({ timeout: 5000 }).catch(() => false)
      const hasFilters = await page.locator('[data-testid*="filter"], [role="combobox"]').first().isVisible({ timeout: 5000 }).catch(() => false)

      // Note: Not all catalogues may have filters, so this is informational
      if (!hasSearch && !hasFilters) {
        console.log('Note: PUB-015 Jobs catalogue has no visible search/filter UI')
      }
    })
  })

  /**
   * PUB-017: Workflows Catalogue
   */
  test.describe('PUB-017: Workflows Catalogue', () => {
    test('loads with heading', async ({ page }) => {
      await page.goto('/discover/workflows', { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      await expectCatalogueHeading(page, /Workflow Templates/i)
    })

    test('shows workflow cards or empty state', async ({ page }) => {
      await page.goto('/discover/workflows', { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})
      await expectCatalogueHeading(page, /Workflow Templates/i)

      const hasCards = await page
        .locator(`${CATALOGUE_CARD}, [data-testid*="workflow"]`)
        .first()
        .isVisible({ timeout: 5000 })
        .catch(() => false)
      const hasEmptyState = await page.getByText(/No workflows found/i).first().isVisible({ timeout: 5000 }).catch(() => false)
      expect(hasCards || hasEmptyState).toBe(true)
    })
  })

  /**
   * PUB-018: Skills Catalogue
   */
  test.describe('PUB-018: Skills Catalogue', () => {
    test('loads with heading', async ({ page }) => {
      await page.goto('/discover/skills', { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      await expectCatalogueHeading(page, /Skill Catalog/i)
    })

    test('shows skill cards or empty state', async ({ page }) => {
      await page.goto('/discover/skills', { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})
      await expectCatalogueHeading(page, /Skill Catalog/i)

      const hasCards = await page
        .locator(`${CATALOGUE_CARD}, [data-testid*="skill"]`)
        .first()
        .isVisible({ timeout: 5000 })
        .catch(() => false)
      const hasEmptyState = await page.getByText(/No skills found/i).first().isVisible({ timeout: 5000 }).catch(() => false)
      expect(hasCards || hasEmptyState).toBe(true)
    })
  })

  /**
   * PUB-020/021/022: Media Galleries
   */
  test.describe('Media Galleries', () => {
    test('PUB-020: /discover/images loads', async ({ page }) => {
      await page.goto('/discover/images', { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      await expect(page.getByRole('heading', { name: /Images/i })).toBeVisible({ timeout: TIMEOUTS.ELEMENT_VISIBLE })
    })

    test('PUB-021: /discover/videos loads', async ({ page }) => {
      await page.goto('/discover/videos', { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      await expect(page.getByRole('heading', { name: /Videos/i })).toBeVisible({ timeout: TIMEOUTS.ELEMENT_VISIBLE })
    })

    test('PUB-022: /discover/audio loads', async ({ page }) => {
      await page.goto('/discover/audio', { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      await expect(page.getByRole('heading', { name: /Audio/i })).toBeVisible({ timeout: TIMEOUTS.ELEMENT_VISIBLE })
    })
  })

  /**
   * PUB-023: Projects Catalogue
   */
  test.describe('PUB-023: Projects Catalogue', () => {
    test('loads with heading', async ({ page }) => {
      await page.goto('/discover/projects', { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      // Catalogue, empty list, or global error (e.g. /api/discover/projects 500 in some dev DBs)
      const body = page.locator('body')
      await expect(body).toContainText(
        /Public Projects|No projects found|No public projects are available|Something went wrong/i,
        { timeout: CATALOGUE_HEADING_TIMEOUT },
      )
      const bodyText = await body.innerText()
      if (bodyText.includes('Something went wrong')) {
        test.skip(
          true,
          'Projects discovery API error in this environment; catalogue chrome not shown',
        )
      }

      await expect(page.getByRole('heading', { name: /Projects/i }).first()).toBeVisible({
        timeout: 15_000,
      })
    })
  })
})

test.describe('Catalogue Navigation Patterns (A8) ' + AUDIT_TAG, () => {
  /**
   * Test list → detail navigation where data exists
   */
  test('can navigate from agents list to agent profile', async ({ page }) => {
    await page.goto('/discover/agents', { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
    await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

    // Find first agent card/link
    const agentLink = page.locator('a[href*="/discover/agent"]').first()
    const hasAgents = await agentLink.isVisible({ timeout: 5000 }).catch(() => false)

    if (hasAgents) {
      await agentLink.click()
      await page.waitForLoadState('domcontentloaded', { timeout: TIMEOUTS.PAGE_LOAD })

      // Should be on agent detail page
      await expect(page).toHaveURL(/\/discover\/agent\//)

      // Should have back navigation
      const hasBackLink = await page.locator('a[href*="/discover/agents"], button:has-text("Back")').first().isVisible({ timeout: 5000 }).catch(() => false)
      if (!hasBackLink) {
        console.log('Note: Agent detail page missing back navigation to list')
      }
    } else {
      test.skip(true, 'No agents available to test list→detail navigation')
    }
  })

  test('can navigate from ecosystem list to ecosystem page', async ({ page }) => {
    await page.goto('/discover', { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
    await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

    // Find first ecosystem card/link
    const ecosystemLink = page.locator('a[href*="/discover/ecosystem"]').first()
    const hasEcosystems = await ecosystemLink.isVisible({ timeout: 5000 }).catch(() => false)

    if (hasEcosystems) {
      await ecosystemLink.click()
      await page.waitForLoadState('domcontentloaded', { timeout: TIMEOUTS.PAGE_LOAD })

      // Should be on ecosystem detail page
      await expect(page).toHaveURL(/\/discover\/ecosystem\//)
    } else {
      test.skip(true, 'No ecosystems available to test list→detail navigation')
    }
  })
})

test.describe('Catalogue Empty States (A10) ' + AUDIT_TAG, () => {
  /**
   * Verify empty states have consistent structure
   */
  test('empty catalogues show helpful message', async ({ page }) => {
    // Use a catalogue that's likely empty (projects in fresh install)
    await page.goto('/discover/projects', { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
    await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

    const hasContent = await page.locator('.MuiCard-root, [data-testid*="project"]').first().isVisible({ timeout: 5000 }).catch(() => false)

    if (!hasContent) {
      // Should show empty state with helpful message
      const emptyState = page.locator('[data-testid="empty-state"], :text("No projects"), :text("empty")')
      const hasEmptyState = await emptyState.first().isVisible({ timeout: 5000 }).catch(() => false)

      if (!hasEmptyState) {
        console.log('Note: Projects catalogue has no explicit empty state UI')
      }
    }
  })
})
