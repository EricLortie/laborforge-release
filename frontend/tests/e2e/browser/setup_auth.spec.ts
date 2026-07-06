import { test, expect } from '@playwright/test'

/**
 * Auth setup test - run this before other authenticated tests.
 *
 * This test logs in and saves the auth state to playwright/.auth/user.json
 * so other tests can use it via storageState.
 *
 * Run with: npx playwright test setup_auth.spec.ts
 */

const TEST_ECOSYSTEM = process.env.TEST_ECOSYSTEM || 'admin'

test('authenticate and save state', async ({ page }) => {
  await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/login`, {
    waitUntil: 'domcontentloaded',
    timeout: 30_000
  })

  // Wait for page to be ready
  await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

  // In dev mode, use the local auth bypass
  const devBypassButton = page.locator('button:has-text("Continue as Superadmin")')

  // Wait for either bypass button OR email field to be visible
  await page.waitForSelector('button:has-text("Continue as Superadmin"), [name="email"]', {
    timeout: 15_000
  }).catch(() => {})

  if (await devBypassButton.isVisible().catch(() => false)) {
    // Dev mode - click bypass button
    await devBypassButton.click()

    // Wait for redirect after login
    await page.waitForURL((url) => !url.pathname.includes('login'), { timeout: 30_000 })
  } else {
    // If no bypass button, skip this test
    test.skip(true, 'Dev bypass not available')
  }

  // Verify we're logged in
  expect(page.url()).not.toContain('login')

  // Save auth state
  await page.context().storageState({ path: 'playwright/.auth/user.json' })
})
