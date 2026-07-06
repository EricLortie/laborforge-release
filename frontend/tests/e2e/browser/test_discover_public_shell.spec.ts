import { test, expect } from '@playwright/test'

/**
 * Public shell consistency tests (A1-A4)
 *
 * Tests the PublicLayout shell behavior:
 * - Header, navigation, launcher
 * - Shell element consistency
 *
 * @audit A1-A4 (Shell chrome)
 * @routes PUB-008, PUB-031
 * @see docs/development/PUBLIC_DISCOVER_UX_AUDIT.md - Dimensions A1-A4
 * @see E2E_AUDIT_MAPPING.md
 */
test.describe('/discover public shell @public-audit', () => {
  test.beforeEach(async ({ page }) => {
    if (process.env.PLAYWRIGHT_DEBUG_NGINX !== '1') return
    page.on('console', (msg) => {
      // eslint-disable-next-line no-console
      console.log(`[pw-console] ${msg.type()}: ${msg.text()}`)
    })
    page.on('pageerror', (err) => {
      // eslint-disable-next-line no-console
      console.log(`[pw-pageerror] ${err?.message || err}`)
    })
    page.on('requestfailed', (req) => {
      // eslint-disable-next-line no-console
      console.log(`[pw-requestfailed] ${req.method()} ${req.url()} :: ${req.failure()?.errorText}`)
    })
  })

  test('loads /discover and launcher navigates to agents directory', async ({ page }) => {
    // Avoid waiting for full "load" or "networkidle" in a SPA that may keep long-lived connections open.
    await page.goto('/discover', { waitUntil: 'domcontentloaded', timeout: 60_000 })

    // Public discover shell should render
    await expect(page.getByRole('heading', { name: 'Discover AI Ecosystems' })).toBeVisible({ timeout: 20_000 })
    await expect(page.locator('button[aria-label="Open chat launcher"]')).toBeVisible({ timeout: 20_000 })

    // Launcher should open
    await page.locator('button[aria-label="Open chat launcher"]').click()

    // Wait for radial options to mount (they are rendered in a Portal with animation).
    await expect(page.locator('[data-testid^="radial-option-"]').first()).toBeVisible()

    if (process.env.PLAYWRIGHT_DEBUG_DISCOVER === '1') {
      const buttons = await page.locator('button').evaluateAll((els) =>
        els.slice(0, 30).map((el) => ({
          aria: el.getAttribute('aria-label'),
          testid: el.getAttribute('data-testid'),
          testidLabel: el.getAttribute('data-testid-label'),
          text: (el.textContent || '').trim().slice(0, 40),
        }))
      )
      // eslint-disable-next-line no-console
      console.log('[discover-debug] buttons:', JSON.stringify(buttons, null, 2))
    }

    // Browse All should navigate to /discover/agents
    await page.locator('button[data-testid-label="browse-all"]').click()
    await expect(page).toHaveURL(/\/discover\/agents/)
  })

  test('can open sidebar text chat and toggle voice mode UI', async ({ page }) => {
    await page.goto('/discover', { waitUntil: 'domcontentloaded', timeout: 60_000 })

    await expect(page.locator('button[aria-label="Open chat launcher"]')).toBeVisible({ timeout: 20_000 })
    await page.locator('button[aria-label="Open chat launcher"]').click()
    await expect(page.locator('[data-testid^="radial-option-"]').first()).toBeVisible()

    // Prefer the pinned Admin Agent entry. If not present, fall back to the first featured agent.
    const adminAgent = page.locator('button[data-testid-label="admin-agent"]')
    if (await adminAgent.isVisible().catch(() => false)) {
      await adminAgent.click()
    } else {
      await page.locator('button[data-testid-label="primary-agents"]').click()
      const anyAgent = page.locator('button[data-testid^="radial-option-public-agent-"]').first()
      if (!(await anyAgent.isVisible().catch(() => false))) {
        test.skip(true, 'No featured agent entries present in public launcher.')
      }
      await anyAgent.click()
    }
    await page.locator('button[data-testid-label="sidebar-text"]').click()

    await expect(page.getByText('Sidebar chat').first()).toBeVisible()

    // Toggle voice mode UI (no mic permissions required for this assertion)
    await page.locator('button[aria-label="Open chat launcher"]').click()
    await expect(page.locator('[data-testid^="radial-option-"]').first()).toBeVisible()
    if (await adminAgent.isVisible().catch(() => false)) {
      await adminAgent.click()
    } else {
      await page.locator('button[data-testid-label="primary-agents"]').click()
      const anyAgent = page.locator('button[data-testid^="radial-option-public-agent-"]').first()
      if (!(await anyAgent.isVisible().catch(() => false))) {
        test.skip(true, 'No featured agent entries present in public launcher.')
      }
      await anyAgent.click()
    }
    await page.locator('button[data-testid-label="voice"]').click()
    await expect(page.locator('button[aria-label="Exit voice mode"]')).toBeVisible()
  })
})


