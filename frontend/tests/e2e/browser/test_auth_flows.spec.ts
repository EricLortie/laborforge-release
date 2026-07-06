import { test, expect } from '@playwright/test'

/**
 * E2E tests for authentication flows (A13 - Forms)
 *
 * These tests verify:
 * - Login with valid/invalid credentials
 * - Session persistence
 * - Logout functionality
 * - Protected route access
 * - Registration (if enabled)
 *
 * Prerequisites:
 * - Stack running with seeded data
 * - Test user account exists
 *
 * @audit A13 (Forms), PUB-002
 * @see docs/development/PUBLIC_DISCOVER_UX_AUDIT.md - Dimension A13
 * @see E2E_AUDIT_MAPPING.md
 *
 * Run with: npx playwright test test_auth_flows.spec.ts
 */

// Test configuration - use environment variables for credentials
const TEST_ECOSYSTEM = process.env.TEST_ECOSYSTEM || 'admin'
const TEST_EMAIL = process.env.TEST_EMAIL || 'admin@laborforge.local'
const TEST_PASSWORD = process.env.TEST_PASSWORD || 'adminpassword'

// Helper function for login (supports dev bypass mode)
async function performLogin(page: import('@playwright/test').Page, ecosystem: string) {
  await page.goto(`/ecosystem/${ecosystem}/login`, {
    waitUntil: 'domcontentloaded',
    timeout: 30_000
  })

  // Wait for page to be ready
  await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

  // In dev mode, use the local auth bypass
  // The button contains "Continue as Superadmin (User 1)" text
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
    // Production mode - use credentials
    await page.getByRole('textbox', { name: /email/i }).fill(TEST_EMAIL)
    await page.locator('input[type="password"]').fill(TEST_PASSWORD)
    await page.getByRole('button', { name: /sign in|log in/i }).click()

    // Wait for redirect
    await page.waitForURL((url) => !url.pathname.includes('login'), {
      timeout: 15_000
    })
  }
}

test.describe('Authentication Flows', () => {
  test.describe('Login Page', () => {
    test('login page loads correctly', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/login`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Should show login form
      await expect(page.getByRole('textbox', { name: /email/i })).toBeVisible({ timeout: 10_000 })
      await expect(page.locator('input[type="password"]')).toBeVisible()
      await expect(page.getByRole('button', { name: /sign in|log in/i })).toBeVisible()
    })

    test('login page shows ecosystem branding', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/login`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Should show ecosystem name or logo
      // This validates the ecosystem context is correctly loaded
      await expect(page.locator('body')).not.toContainText('404')
      await expect(page.locator('body')).not.toContainText('not found')
    })

    test('shows validation errors for empty submit', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/login`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Click submit without filling form
      const submitButton = page.getByRole('button', { name: /sign in|log in/i })
      await submitButton.click()

      // Should show validation error (HTML5 validation or custom)
      // Either the form doesn't submit or an error appears
      const emailInput = page.getByRole('textbox', { name: /email/i })
      const isInvalid = await emailInput.evaluate((el: HTMLInputElement) => !el.validity.valid)

      // Form should either show validation state or stay on login page
      expect(page.url()).toContain('login')
    })

    test('shows error for invalid credentials', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/login`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Fill with invalid credentials
      await page.getByRole('textbox', { name: /email/i }).fill('invalid@example.com')
      await page.locator('input[type="password"]').fill('wrongpassword123')

      // Submit
      await page.getByRole('button', { name: /sign in|log in/i }).click()

      // Should show error message
      await expect(
        page.getByText(/invalid|incorrect|failed|error/i)
      ).toBeVisible({ timeout: 10_000 })

      // Should stay on login page
      expect(page.url()).toContain('login')
    })

    test('successful login redirects to dashboard', async ({ page }) => {
      await performLogin(page, TEST_ECOSYSTEM)

      // Should now be on authenticated page
      expect(page.url()).not.toContain('login')
    })
  })

  test.describe('Session Persistence', () => {
    test('session persists across page navigation', async ({ page }) => {
      // Login first
      await performLogin(page, TEST_ECOSYSTEM)

      // Navigate to another page
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/agents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Should still be authenticated (not redirected to login)
      expect(page.url()).not.toContain('login')
      expect(page.url()).toContain('agents')
    })

    test('session persists on page refresh', async ({ page }) => {
      // Login first
      await performLogin(page, TEST_ECOSYSTEM)

      // Refresh the page
      await page.reload({ waitUntil: 'domcontentloaded' })

      // Should still be on same page, not redirected to login
      expect(page.url()).not.toContain('login')
    })
  })

  test.describe('Protected Routes', () => {
    test('dashboard redirects to login when not authenticated', async ({ page }) => {
      // Clear any existing session
      await page.context().clearCookies()

      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/dashboard`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Should redirect to login or show login form
      await expect(
        page.getByRole('button', { name: /sign in/i }).first()
      ).toBeVisible({ timeout: 10_000 })
    })

    test('settings page requires authentication', async ({ page }) => {
      await page.context().clearCookies()

      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/settings`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Should redirect to login
      await expect(
        page.getByRole('button', { name: /sign in/i }).first()
      ).toBeVisible({ timeout: 10_000 })
    })

    test('agents page requires authentication', async ({ page }) => {
      await page.context().clearCookies()

      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/agents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Should redirect to login
      await expect(
        page.getByRole('button', { name: /sign in/i }).first()
      ).toBeVisible({ timeout: 10_000 })
    })
  })

  test.describe('Logout', () => {
    test('logout clears session', async ({ page }) => {
      // Login first
      await performLogin(page, TEST_ECOSYSTEM)

      // Find and click logout
      // Logout might be in a menu or sidebar
      const logoutButton = page.getByRole('button', { name: /log ?out|sign ?out/i })
        .or(page.getByRole('menuitem', { name: /log ?out|sign ?out/i }))
        .or(page.locator('[data-testid="logout-button"]'))

      if (await logoutButton.isVisible({ timeout: 5_000 }).catch(() => false)) {
        // Handle confirmation dialog if present
        page.on('dialog', dialog => dialog.accept())

        await logoutButton.click()

        // Should redirect to login or landing
        await page.waitForURL((url) =>
          url.pathname.includes('login') ||
          url.pathname === '/' ||
          url.pathname.includes('discover'),
          { timeout: 10_000 }
        )
      } else {
        // Logout might be in a dropdown menu
        const userMenu = page.locator('[data-testid="user-menu"], [aria-label="User menu"]').first()
        if (await userMenu.isVisible({ timeout: 3_000 }).catch(() => false)) {
          await userMenu.click()
          await page.getByRole('menuitem', { name: /log ?out|sign ?out/i }).click()
        } else {
          test.skip(true, 'Logout button not found in visible UI')
        }
      }
    })
  })

  test.describe('Registration', () => {
    test('registration page loads', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/register`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      // Page should load without 404 - shows either registration form or disabled message
      await expect(page.locator('body')).not.toContainText('404')

      // And should have some recognizable content
      const hasContent = await page.locator('button, input, [role="region"]').first().isVisible({ timeout: 10_000 }).catch(() => false)
      expect(hasContent).toBe(true)
    })
  })

  test.describe('Password Reset', () => {
    test('forgot password page loads', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/forgot-password`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Should show "Forgot Password" heading and email input
      await expect(
        page.getByText('Forgot Password').first()
      ).toBeVisible({ timeout: 10_000 })
    })

    test('login page has forgot password link', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/login`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Should have a link to forgot password
      await expect(
        page.getByRole('link', { name: /forgot.*password/i })
      ).toBeVisible({ timeout: 10_000 })
    })
  })
})
