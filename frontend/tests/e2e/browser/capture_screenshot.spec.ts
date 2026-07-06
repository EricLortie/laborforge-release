/**
 * Screenshot Capture Test
 *
 * Captures screenshots of key pages for design review.
 * Waits for content to load before capturing.
 */

import { test, expect } from '@playwright/test'

test.describe('Screenshot Capture', () => {
  // Increase timeout for screenshot tests
  test.setTimeout(120000)

  // Bypass font loading issues
  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => {
      Object.defineProperty(document, 'fonts', {
        value: {
          ready: Promise.resolve(),
          check: () => true,
          load: () => Promise.resolve([]),
        },
      })
    })
  })

  test('capture landing page', async ({ page }) => {
    await page.setViewportSize({ width: 1920, height: 1080 })
    await page.goto('/', { waitUntil: 'domcontentloaded', timeout: 60000 })

    // Wait for the landing page hero content to appear
    await page.waitForSelector('text=Build Worlds', { timeout: 30000 }).catch(() => {
      console.log('Hero text not found, trying alternative...')
    })

    // Alternative: wait for stats bar content
    await page.waitForSelector('text=Ecosystems', { timeout: 15000 }).catch(() => {
      console.log('Stats bar not found, waiting longer...')
    })

    // Let any animations settle
    await page.waitForTimeout(3000)

    await page.screenshot({
      path: 'test-results/landing-page.png',
      animations: 'disabled',
      timeout: 60000,
    })
    console.log('Landing page screenshot saved')
  })

  test('capture discover page', async ({ page }) => {
    await page.setViewportSize({ width: 1920, height: 1080 })
    await page.goto('/discover/agents', { waitUntil: 'networkidle', timeout: 60000 }).catch(() => {
      console.log('networkidle timed out, continuing...')
    })

    // Wait for the page structure to load
    await page.waitForSelector('nav, [data-testid="sidebar"], .MuiDrawer-root', {
      timeout: 10000,
    }).catch(() => {
      console.log('Sidebar not found, waiting longer...')
    })

    await page.waitForTimeout(2000)

    await page.screenshot({
      path: 'test-results/discover-page.png',
      animations: 'disabled',
      timeout: 60000,
    })
    console.log('Discover page screenshot saved')
  })

  test('capture ecosystem page', async ({ page }) => {
    await page.setViewportSize({ width: 1920, height: 1080 })
    await page.goto('/discover/ecosystems', { waitUntil: 'networkidle', timeout: 60000 }).catch(() => {
      console.log('networkidle timed out, continuing...')
    })

    await page.waitForSelector('nav, [data-testid="sidebar"]', { timeout: 10000 }).catch(() => {})
    await page.waitForTimeout(2000)

    await page.screenshot({
      path: 'test-results/ecosystem-page.png',
      animations: 'disabled',
      timeout: 60000,
    })
    console.log('Ecosystem page screenshot saved')
  })
})
