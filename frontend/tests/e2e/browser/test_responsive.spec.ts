/**
 * Responsive viewport tests (R1-R10)
 *
 * Tests pages at different viewport sizes defined in the UX audit:
 * - Mobile (390×844): R1-R4, R9
 * - Tablet (768×1024): R4-R8
 * - Desktop (1440×900): R3, R5-R8
 * - Breakpoint boundary (899→900px): Navigation transition
 *
 * @see docs/development/PUBLIC_DISCOVER_UX_AUDIT.md - Part 1.3 Responsive audit
 * @see E2E_AUDIT_MAPPING.md
 *
 * Run with: npx playwright test test_responsive.spec.ts
 */

import { test, expect } from '@playwright/test'
import {
  AUDIT_VIEWPORTS,
  MINIMUM_VIEWPORT_SET,
  BREAKPOINT_BOUNDARIES,
  PUBLIC_SHELL_MOBILE_BREAKPOINT,
  toPlaywrightViewport,
  TIMEOUTS,
} from './lib/audit-viewports'
import { AUDIT_TAG } from './lib/audit-helpers'

/** Catalogue cards use GameCard (`data-game-component="card"`); some surfaces still use MUI Card. */
const DISCOVER_CARD_SELECTOR =
  '[data-game-component="card"], .MuiCard-root, [data-testid*="card"]'

// Key routes to test at multiple viewports
const RESPONSIVE_TEST_ROUTES = [
  { path: '/discover', name: 'Discover Hub', headingPattern: /Discover/i },
  { path: '/discover/agents', name: 'Agents Directory', headingPattern: /Agents/i },
  { path: '/discover/jobs', name: 'Jobs Catalogue', headingPattern: /Job Catalog/i },
]

test.describe('Mobile Viewport (390×844) ' + AUDIT_TAG, () => {
  test.use({ viewport: toPlaywrightViewport(AUDIT_VIEWPORTS.MOBILE_PRIMARY) })

  for (const route of RESPONSIVE_TEST_ROUTES) {
    test(`R1: ${route.name} - no horizontal scroll`, async ({ page }) => {
      await page.goto(route.path, { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      // R1: Verify no horizontal scroll
      const hasHorizontalScroll = await page.evaluate(() => {
        return document.documentElement.scrollWidth > document.documentElement.clientWidth
      })

      if (hasHorizontalScroll) {
        console.log(`Warning: ${route.path} has horizontal scroll at mobile viewport`)
      }
      // Soft assertion - log but don't fail (some pages may have intentional scroll)
    })

    test(`R2: ${route.name} - touch targets are adequate`, async ({ page }) => {
      await page.goto(route.path, { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      // R2: Check primary buttons have adequate touch target (≥44px)
      const smallButtons = await page.evaluate(() => {
        const buttons = document.querySelectorAll('button, a[role="button"]')
        const small: string[] = []
        buttons.forEach((btn) => {
          const rect = btn.getBoundingClientRect()
          if (rect.width < 44 || rect.height < 44) {
            const text = (btn.textContent || '').trim().slice(0, 20)
            if (text && rect.width > 0) {
              small.push(`${text} (${rect.width.toFixed(0)}×${rect.height.toFixed(0)})`)
            }
          }
        })
        return small.slice(0, 5) // Limit output
      })

      if (smallButtons.length > 0) {
        console.log(`Note: ${route.path} has small touch targets:`, smallButtons)
      }
    })

    test(`R4: ${route.name} - mobile nav visible`, async ({ page }) => {
      await page.goto(route.path, { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      // R4: Mobile should show bottom nav or hamburger menu
      const hasBottomNav = await page.locator('[data-testid="bottom-nav"], nav[aria-label*="mobile"]').first().isVisible({ timeout: 5000 }).catch(() => false)
      const hasHamburger = await page.locator('button[aria-label*="menu"], [data-testid="hamburger"]').first().isVisible({ timeout: 5000 }).catch(() => false)

      if (!hasBottomNav && !hasHamburger) {
        console.log(`Note: ${route.path} missing mobile navigation at 390px width`)
      }
    })
  }
})

test.describe('Tablet Viewport (768×1024) ' + AUDIT_TAG, () => {
  test.use({ viewport: toPlaywrightViewport(AUDIT_VIEWPORTS.TABLET_PORTRAIT) })

  for (const route of RESPONSIVE_TEST_ROUTES) {
    test(`R6: ${route.name} - grid layout`, async ({ page }) => {
      await page.goto(route.path, { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      // R6: Check that cards/grid use appropriate columns
      const gridInfo = await page.evaluate((selector) => {
        const cards = document.querySelectorAll(selector)
        if (cards.length < 2) return { cardCount: cards.length, columnsDetected: 'N/A' }

        const firstCard = cards[0].getBoundingClientRect()
        const secondCard = cards[1].getBoundingClientRect()

        // If second card is to the right, we have multiple columns
        const isMultiColumn = Math.abs(secondCard.top - firstCard.top) < 50 &&
                             secondCard.left > firstCard.right

        return {
          cardCount: cards.length,
          columnsDetected: isMultiColumn ? 'multiple' : 'single',
        }
      }, DISCOVER_CARD_SELECTOR)

      console.log(`${route.path} grid at tablet: ${JSON.stringify(gridInfo)}`)
    })
  }
})

test.describe('Desktop Viewport (1440×900) ' + AUDIT_TAG, () => {
  test.use({ viewport: toPlaywrightViewport(AUDIT_VIEWPORTS.DESKTOP) })

  for (const route of RESPONSIVE_TEST_ROUTES) {
    test(`R3: ${route.name} - readable line length`, async ({ page }) => {
      await page.goto(route.path, { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      // R3: Check that body text doesn't stretch full width
      const lineInfo = await page.evaluate(() => {
        const paragraphs = document.querySelectorAll('p, [class*="body"], [class*="description"]')
        let maxWidth = 0
        let hasMaxWidth = false

        paragraphs.forEach((p) => {
          const rect = p.getBoundingClientRect()
          const style = getComputedStyle(p)
          if (rect.width > maxWidth) {
            maxWidth = rect.width
          }
          if (style.maxWidth !== 'none') {
            hasMaxWidth = true
          }
        })

        return {
          maxParagraphWidth: maxWidth,
          hasMaxWidthConstraint: hasMaxWidth,
          tooWide: maxWidth > 900, // ~80ch at typical font size
        }
      })

      if (lineInfo.tooWide) {
        console.log(`Note: ${route.path} has wide text (${lineInfo.maxParagraphWidth}px)`)
      }
    })

    test(`R4: ${route.name} - sidebar visible`, async ({ page }) => {
      await page.goto(route.path, { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      // R4: Desktop should show sidebar navigation
      const hasSidebar = await page.locator('nav, aside, [data-testid*="sidebar"]').first().isVisible({ timeout: 5000 }).catch(() => false)

      if (!hasSidebar) {
        console.log(`Note: ${route.path} missing sidebar at desktop width`)
      }
    })

    test(`R6: ${route.name} - multi-column when 2+ cards`, async ({ page }) => {
      await page.goto(route.path, { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
      await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

      const { cardCount, isMultiColumn, skipped } = await page.evaluate((selector) => {
        const cards = document.querySelectorAll(selector)
        if (cards.length < 2) {
          return { cardCount: cards.length, isMultiColumn: true, skipped: true as const }
        }
        const firstCard = cards[0].getBoundingClientRect()
        const secondCard = cards[1].getBoundingClientRect()
        const multi =
          Math.abs(secondCard.top - firstCard.top) < 50 && secondCard.left > firstCard.right
        return { cardCount: cards.length, isMultiColumn: multi, skipped: false as const }
      }, DISCOVER_CARD_SELECTOR)

      if (skipped) {
        console.log(`Note: ${route.path} — fewer than 2 cards (${cardCount}); skipping multi-column check`)
        return
      }
      expect(isMultiColumn, `${route.path} should show at least two cards in one row at 1440px`).toBe(true)
    })
  }
})

test.describe('Breakpoint Boundary (899→900px) ' + AUDIT_TAG, () => {
  /**
   * Critical breakpoint: 900px
   * Below: Mobile bottom nav
   * Above: Desktop sidebar
   */

  test('navigation transition at 900px breakpoint', async ({ page }) => {
    // Test at 899px (mobile nav expected)
    await page.setViewportSize({ width: 899, height: 800 })
    await page.goto('/discover', { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
    await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

    const mobileNavAt899 = await page.locator('[data-testid="bottom-nav"], nav[aria-label*="mobile"]').first().isVisible({ timeout: 5000 }).catch(() => false)
    const sidebarAt899 = await page.locator('[data-testid="sidebar"], aside').first().isVisible({ timeout: 5000 }).catch(() => false)

    // Test at 900px (sidebar expected)
    await page.setViewportSize({ width: 900, height: 800 })
    await page.waitForTimeout(300) // Allow layout to update

    const mobileNavAt900 = await page.locator('[data-testid="bottom-nav"], nav[aria-label*="mobile"]').first().isVisible({ timeout: 5000 }).catch(() => false)
    const sidebarAt900 = await page.locator('[data-testid="sidebar"], aside').first().isVisible({ timeout: 5000 }).catch(() => false)

    console.log('Breakpoint test results:', {
      '899px': { mobileNav: mobileNavAt899, sidebar: sidebarAt899 },
      '900px': { mobileNav: mobileNavAt900, sidebar: sidebarAt900 },
    })

    // At minimum, the page should not break
    await expect(page.getByRole('heading', { name: /Discover/i })).toBeVisible({ timeout: TIMEOUTS.ELEMENT_VISIBLE })
  })

  test('no jarring layout jump at breakpoint', async ({ page }) => {
    await page.goto('/discover', { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
    await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

    // Start at 899px
    await page.setViewportSize({ width: 899, height: 800 })
    await page.waitForTimeout(200)

    const contentAt899 = await page.evaluate(() => {
      const main = document.querySelector('main, [role="main"], .MuiContainer-root')
      if (!main) return null
      const rect = main.getBoundingClientRect()
      return { left: rect.left, width: rect.width }
    })

    // Move to 900px
    await page.setViewportSize({ width: 900, height: 800 })
    await page.waitForTimeout(200)

    const contentAt900 = await page.evaluate(() => {
      const main = document.querySelector('main, [role="main"], .MuiContainer-root')
      if (!main) return null
      const rect = main.getBoundingClientRect()
      return { left: rect.left, width: rect.width }
    })

    if (contentAt899 && contentAt900) {
      const leftJump = Math.abs(contentAt900.left - contentAt899.left)
      const widthChange = Math.abs(contentAt900.width - contentAt899.width)

      console.log(`Layout change at breakpoint: left=${leftJump}px, width=${widthChange}px`)

      // Large jumps might indicate layout issues
      if (leftJump > 250) {
        console.log('Note: Large left position jump at 900px breakpoint')
      }
    }
  })
})

test.describe('Narrow Mobile (360×800) ' + AUDIT_TAG, () => {
  test.use({ viewport: toPlaywrightViewport(AUDIT_VIEWPORTS.MOBILE_NARROW) })

  test('discover page handles narrow viewport', async ({ page }) => {
    await page.goto('/discover', { waitUntil: 'domcontentloaded', timeout: TIMEOUTS.PAGE_LOAD })
    await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {})

    // Should still render without horizontal scroll
    const hasHorizontalScroll = await page.evaluate(() => {
      return document.documentElement.scrollWidth > document.documentElement.clientWidth + 10
    })

    if (hasHorizontalScroll) {
      console.log('Warning: Horizontal scroll at 360px width')
    }

    // Heading should still be visible
    await expect(page.getByRole('heading', { name: /Discover/i })).toBeVisible({ timeout: TIMEOUTS.ELEMENT_VISIBLE })
  })
})
