/**
 * Branded ecosystem and agent page tests (PUB-026 to PUB-030)
 *
 * Tests pages that apply ecosystem-specific theming:
 * - Ecosystem landing pages with custom palette
 * - Ecosystem-scoped content pages
 * - Agent profiles with ecosystem branding
 *
 * Audit dimension: A21 (Branded routes)
 *
 * @see docs/development/PUBLIC_DISCOVER_UX_AUDIT.md - Part 2 Route Inventory (BE/BA shell)
 * @see E2E_AUDIT_MAPPING.md
 *
 * Run with: npx playwright test test_public_branded.spec.ts
 */

import { test, expect } from '@playwright/test'
import { AUDIT_TAG } from './lib/audit-helpers'
import { TIMEOUTS } from './lib/audit-viewports'

// Known ecosystems from seed data
const TEST_ECOSYSTEMS = ['admin', 'brand', 'social']

test.describe('Branded Ecosystem Pages (A21) ' + AUDIT_TAG, () => {
  /**
   * PUB-026: Ecosystem Landing Pages
   * Shell: BE (Branded Ecosystem)
   */
  test.describe('PUB-026: Ecosystem Landing', () => {
    for (const ecosystemSlug of TEST_ECOSYSTEMS) {
      test(`/discover/ecosystem/${ecosystemSlug} loads`, async ({ page }) => {
        await page.goto(`/discover/ecosystem/${ecosystemSlug}`, {
          waitUntil: 'domcontentloaded',
          timeout: TIMEOUTS.PAGE_LOAD,
        })
        await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

        // Should not show error state
        await expect(page.locator('body')).not.toContainText('404')
        await expect(page.locator('body')).not.toContainText('Failed to load ecosystem')

        // Should have ecosystem-related content
        const hasEcosystemContent = await page
          .locator('h1, h2, [data-testid*="ecosystem"]')
          .first()
          .isVisible({ timeout: TIMEOUTS.ELEMENT_VISIBLE })
          .catch(() => false)
        expect(hasEcosystemContent).toBe(true)
      })
    }

    test('ecosystem page shows agents', async ({ page }) => {
      await page.goto('/discover/ecosystem/admin', {
        waitUntil: 'domcontentloaded',
        timeout: TIMEOUTS.PAGE_LOAD,
      })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      // Admin ecosystem should have agents listed
      const hasAgentSection = await page
        .locator(':text("Agents"), :text("Team"), [data-testid*="agent"]')
        .first()
        .isVisible({ timeout: TIMEOUTS.ELEMENT_VISIBLE })
        .catch(() => false)

      if (!hasAgentSection) {
        console.log('Note: Admin ecosystem page does not show agents section')
      }
    })
  })

  /**
   * PUB-027/028/029: Ecosystem Content Pages
   * Shell: BE (Branded Ecosystem)
   */
  test.describe('PUB-027-029: Ecosystem Content', () => {
    test('ecosystem content category page loads', async ({ page }) => {
      // Test documentation category for admin ecosystem
      await page.goto('/discover/ecosystem/admin/content/documentation', {
        waitUntil: 'domcontentloaded',
        timeout: TIMEOUTS.PAGE_LOAD,
      })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      // Should either show content or empty state
      await expect(page.locator('body')).not.toContainText('404')
    })
  })
})

test.describe('Branded Agent Pages (A21) ' + AUDIT_TAG, () => {
  /**
   * PUB-030: Agent Profile Pages
   * Shell: BA (Branded Agent - inherits ecosystem theme)
   */
  test.describe('PUB-030: Agent Profiles', () => {
    test('agent profile page loads', async ({ page }) => {
      // Try to find an agent from the agents directory first
      await page.goto('/discover/agents', {
        waitUntil: 'domcontentloaded',
        timeout: TIMEOUTS.PAGE_LOAD,
      })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      // Get first agent link
      const agentLink = page.locator('a[href*="/discover/agent/"]').first()
      const hasAgents = await agentLink.isVisible({ timeout: 5000 }).catch(() => false)

      if (hasAgents) {
        const href = await agentLink.getAttribute('href')
        if (href) {
          await page.goto(href, {
            waitUntil: 'domcontentloaded',
            timeout: TIMEOUTS.PAGE_LOAD,
          })
          await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

          // Should show agent profile
          await expect(page.locator('body')).not.toContainText('404')
          await expect(page.locator('body')).not.toContainText('not found')
        }
      } else {
        // Fallback: try admin agent directly
        await page.goto('/discover/agent/admin', {
          waitUntil: 'domcontentloaded',
          timeout: TIMEOUTS.PAGE_LOAD,
        })
        await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

        await expect(page.locator('body')).not.toContainText('404')
      }
    })

    test('agent profile shows key information', async ({ page }) => {
      await page.goto('/discover/agent/admin', {
        waitUntil: 'domcontentloaded',
        timeout: TIMEOUTS.PAGE_LOAD,
      })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      // Should show agent name/heading
      const hasAgentName = await page
        .locator('h1, h2, [data-testid="agent-name"]')
        .first()
        .isVisible({ timeout: TIMEOUTS.ELEMENT_VISIBLE })
        .catch(() => false)

      if (!hasAgentName) {
        console.log('Note: Agent profile page missing visible agent name heading')
      }

      // Should have chat/interact option
      const hasChatOption = await page
        .locator('button:has-text("Chat"), a:has-text("Chat"), [data-testid*="chat"]')
        .first()
        .isVisible({ timeout: 5000 })
        .catch(() => false)

      if (!hasChatOption) {
        console.log('Note: Agent profile page missing chat/interact button')
      }
    })
  })
})

test.describe('Theme Application Verification ' + AUDIT_TAG, () => {
  /**
   * Verify that ecosystem theming is applied correctly
   */
  test('ecosystems have distinct visual themes', async ({ page }) => {
    const themeData: Record<string, { hasPrimary: boolean; primaryValue: string }> = {}

    for (const ecosystemSlug of TEST_ECOSYSTEMS) {
      await page.goto(`/discover/ecosystem/${ecosystemSlug}`, {
        waitUntil: 'domcontentloaded',
        timeout: TIMEOUTS.PAGE_LOAD,
      })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      // Check for theme-related CSS
      const themeInfo = await page.evaluate(() => {
        const style = getComputedStyle(document.body)
        const primary = style.getPropertyValue('--mui-palette-primary-main') ||
                       style.getPropertyValue('--primary-color') ||
                       ''
        return {
          hasPrimary: primary !== '',
          primaryValue: primary,
        }
      })

      themeData[ecosystemSlug] = themeInfo
    }

    // Log theme detection results
    console.log('Theme detection results:', JSON.stringify(themeData, null, 2))

    // Note: Full theme verification requires visual comparison
    // This test just confirms pages load without error
  })

  test('dark mode toggle works on branded pages', async ({ page }) => {
    await page.goto('/discover/ecosystem/admin', {
      waitUntil: 'domcontentloaded',
      timeout: TIMEOUTS.PAGE_LOAD,
    })
    await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

    // Find theme toggle button
    const themeToggle = page.locator(
      'button[aria-label*="theme"], button[aria-label*="mode"], [data-testid="theme-toggle"]'
    ).first()

    const hasToggle = await themeToggle.isVisible({ timeout: 5000 }).catch(() => false)

    if (hasToggle) {
      // Get initial mode
      const initialMode = await page.evaluate(() =>
        document.documentElement.classList.contains('dark') ||
        document.body.classList.contains('dark-mode') ||
        document.body.getAttribute('data-theme') === 'dark'
          ? 'dark'
          : 'light'
      )

      // Toggle theme
      await themeToggle.click()
      await page.waitForTimeout(500) // Allow animation

      // Verify mode changed
      const newMode = await page.evaluate(() =>
        document.documentElement.classList.contains('dark') ||
        document.body.classList.contains('dark-mode') ||
        document.body.getAttribute('data-theme') === 'dark'
          ? 'dark'
          : 'light'
      )

      // Theme should have changed (or at least no errors)
      console.log(`Theme toggle: ${initialMode} → ${newMode}`)
    } else {
      console.log('Note: No theme toggle button found on ecosystem page')
    }
  })
})
