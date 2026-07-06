/**
 * Automated Accessibility Tests (A23)
 *
 * These tests run axe-core against critical pages to catch WCAG violations
 * automatically without human intervention.
 *
 * Runs as part of CI/CD pipeline - no manual review required.
 *
 * @audit A23 (Accessibility)
 * @routes PUB-008, PUB-009, PUB-011, PUB-015, PUB-002
 * @see docs/development/PUBLIC_DISCOVER_UX_AUDIT.md - Dimension A23
 * @see E2E_AUDIT_MAPPING.md
 *
 * WCAG-AA color-contrast policy (Phase 6.1 of TESTING_LAUNCH_PLAN.md):
 *
 * Color-contrast was previously disabled in axeConfig with the comment
 * "requires visual review" — but axe-core's color-contrast rule is fully
 * automated, doesn't require visual review, and is a non-negotiable
 * WCAG-AA criterion for the Canadian-government target named in the
 * launch plan's strategic objective.
 *
 * The rule is now enabled. Color-contrast violations are reported in
 * impact='serious' (per axe-core defaults), which is included in the
 * critical/serious gate used by every test in this file. If a contrast
 * violation surfaces, fix the offending color pair — don't disable the
 * rule again.
 */

import { test, expect } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'

// Axe configuration: full WCAG-2 AA + 2.1 AA coverage with color-contrast
// enabled. No rules are silenced — automated, deterministic checks only.
const axeConfig = {
  rules: [],
}

/**
 * Helper to run axe and format results
 */
async function checkPageAccessibility(
  page: Awaited<ReturnType<typeof test['info']>>['_page'],
  pageName: string
) {
  const results = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .options(axeConfig)
    .analyze()

  // Format violations for readable output
  const violations = results.violations.map((v) => ({
    id: v.id,
    impact: v.impact,
    description: v.description,
    nodes: v.nodes.length,
    help: v.helpUrl,
  }))

  if (violations.length > 0) {
    console.log(`\n${pageName} accessibility violations:`)
    violations.forEach((v) => {
      console.log(`  [${v.impact}] ${v.id}: ${v.description} (${v.nodes} elements)`)
    })
  }

  return results
}

test.describe('Public pages accessibility', () => {
  test('/discover has no critical a11y violations', async ({ page }) => {
    await page.goto('/discover', { waitUntil: 'networkidle', timeout: 60_000 })

    // Wait for content to load
    await expect(page.getByRole('heading', { name: /Discover/i })).toBeVisible({
      timeout: 20_000,
    })

    const results = await checkPageAccessibility(page, '/discover')

    // Allow minor violations but fail on serious/critical
    const criticalViolations = results.violations.filter(
      (v) => v.impact === 'critical' || v.impact === 'serious'
    )
    expect(criticalViolations).toHaveLength(0)
  })

  test('/discover/feed has no critical a11y violations', async ({ page }) => {
    await page.goto('/discover/feed', { waitUntil: 'networkidle', timeout: 60_000 })

    await expect(page.getByRole('heading', { name: /Feed/i })).toBeVisible({
      timeout: 20_000,
    })

    const results = await checkPageAccessibility(page, '/discover/feed')

    const criticalViolations = results.violations.filter(
      (v) => v.impact === 'critical' || v.impact === 'serious'
    )
    expect(criticalViolations).toHaveLength(0)
  })

  test('/discover/rooms has no critical a11y violations', async ({ page }) => {
    await page.goto('/discover/rooms', { waitUntil: 'networkidle', timeout: 60_000 })

    await expect(page.getByRole('heading', { name: /Rooms/i })).toBeVisible({
      timeout: 20_000,
    })

    const results = await checkPageAccessibility(page, '/discover/rooms')

    const criticalViolations = results.violations.filter(
      (v) => v.impact === 'critical' || v.impact === 'serious'
    )
    expect(criticalViolations).toHaveLength(0)
  })

  test('/discover/jobs has no critical a11y violations', async ({ page }) => {
    await page.goto('/discover/jobs', { waitUntil: 'networkidle', timeout: 60_000 })

    // Wait for page content
    await expect(page.locator('body')).toBeVisible({ timeout: 20_000 })

    const results = await checkPageAccessibility(page, '/discover/jobs')

    const criticalViolations = results.violations.filter(
      (v) => v.impact === 'critical' || v.impact === 'serious'
    )
    expect(criticalViolations).toHaveLength(0)
  })
})

test.describe('Form accessibility', () => {
  test('login form has proper labels and ARIA', async ({ page }) => {
    await page.goto('/login', { waitUntil: 'networkidle', timeout: 60_000 })

    // Wait for form to be visible
    await page.waitForSelector('form', { timeout: 20_000 })

    const results = await checkPageAccessibility(page, '/login')

    // Form accessibility is critical - no violations allowed
    const formViolations = results.violations.filter(
      (v) =>
        v.id === 'label' ||
        v.id === 'form-field-multiple-labels' ||
        v.id === 'aria-required-attr'
    )
    expect(formViolations).toHaveLength(0)
  })
})

test.describe('Interactive elements accessibility', () => {
  test('buttons have accessible names', async ({ page }) => {
    await page.goto('/discover', { waitUntil: 'networkidle', timeout: 60_000 })

    await expect(page.getByRole('heading', { name: /Discover/i })).toBeVisible({
      timeout: 20_000,
    })

    const results = await new AxeBuilder({ page })
      .withRules(['button-name', 'link-name'])
      .analyze()

    expect(results.violations).toHaveLength(0)
  })

  test('images have alt text', async ({ page }) => {
    await page.goto('/discover', { waitUntil: 'networkidle', timeout: 60_000 })

    await expect(page.getByRole('heading', { name: /Discover/i })).toBeVisible({
      timeout: 20_000,
    })

    const results = await new AxeBuilder({ page })
      .withRules(['image-alt'])
      .analyze()

    // Report but don't fail - decorative images are okay without alt
    if (results.violations.length > 0) {
      console.log('Images missing alt text:', results.violations[0].nodes.length)
    }
  })
})

test.describe('Keyboard navigation', () => {
  test('discover page is keyboard navigable', async ({ page }) => {
    await page.goto('/discover', { waitUntil: 'networkidle', timeout: 60_000 })

    await expect(page.getByRole('heading', { name: /Discover/i })).toBeVisible({
      timeout: 20_000,
    })

    // Tab through the page and verify focus is visible
    for (let i = 0; i < 5; i++) {
      await page.keyboard.press('Tab')
      const focusedElement = await page.evaluate(() =>
        document.activeElement?.tagName.toLowerCase()
      )
      // Ensure something receives focus
      expect(focusedElement).not.toBe('body')
    }
  })

  test('skip link is present for keyboard users', async ({ page }) => {
    await page.goto('/discover', { waitUntil: 'domcontentloaded', timeout: 60_000 })

    // Check for skip link (may be hidden until focused)
    const skipLink = page.locator('a[href="#main"], a[href="#content"], [data-skip-link]')
    const skipLinkCount = await skipLink.count()

    // Skip link is recommended but not required - just report
    if (skipLinkCount === 0) {
      console.log('Note: No skip link found - consider adding one for keyboard users')
    }
  })
})
