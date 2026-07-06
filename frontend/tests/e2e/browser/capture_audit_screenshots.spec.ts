/**
 * Comprehensive Screenshot Capture for UX Audit
 *
 * Captures screenshots of all smoke-testable public routes at multiple viewports
 * for manual design review aligned with the UX audit document.
 *
 * @see docs/development/PUBLIC_DISCOVER_UX_AUDIT.md
 * @see E2E_AUDIT_MAPPING.md
 *
 * Run with: npx playwright test capture_audit_screenshots.spec.ts --workers=1
 * Output: screenshots/audit/
 */

import { test } from '@playwright/test'
import { getSmokeTestableRoutes, type AuditRoute } from './lib/audit-helpers'
import { AUDIT_VIEWPORTS, TIMEOUTS } from './lib/audit-viewports'
import * as fs from 'fs'
import * as path from 'path'

// Routes to capture
const routes = getSmokeTestableRoutes()

// Viewports to capture
const viewports = [
  { name: 'desktop', width: 1440, height: 900 },
  { name: 'tablet', width: 768, height: 1024 },
  { name: 'mobile', width: 390, height: 844 },
]

// Output directory
const OUTPUT_DIR = 'screenshots/audit'

test.describe('Audit Screenshot Capture', () => {
  test.setTimeout(180_000) // 3 minutes per test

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

  // Ensure output directory exists
  test.beforeAll(async () => {
    const fullPath = path.resolve(OUTPUT_DIR)
    if (!fs.existsSync(fullPath)) {
      fs.mkdirSync(fullPath, { recursive: true })
    }
    console.log(`Screenshots will be saved to: ${fullPath}`)
  })

  // Generate tests for each route at each viewport
  for (const route of routes) {
    for (const viewport of viewports) {
      test(`${route.id}: ${route.path} @ ${viewport.name}`, async ({ page }) => {
        // Set viewport
        await page.setViewportSize({ width: viewport.width, height: viewport.height })

        // Navigate to route
        await page.goto(route.path, {
          waitUntil: 'domcontentloaded',
          timeout: TIMEOUTS.PAGE_LOAD,
        })

        // Wait for network to settle
        await page.waitForLoadState('networkidle', { timeout: TIMEOUTS.NETWORK_IDLE }).catch(() => {
          console.log(`  Network idle timeout for ${route.path}, continuing...`)
        })

        // Wait for content to render
        await page.waitForTimeout(1500)

        // Generate filename: PUB-008_discover_desktop.png
        const routeSlug = route.path.replace(/\//g, '_').replace(/^_/, '') || 'home'
        const filename = `${route.id}_${routeSlug}_${viewport.name}.png`
        const filepath = path.join(OUTPUT_DIR, filename)

        // Capture screenshot
        await page.screenshot({
          path: filepath,
          fullPage: false, // Viewport-sized screenshot
          animations: 'disabled',
          timeout: 30_000,
        })

        console.log(`  Captured: ${filename}`)
      })
    }
  }
})

// Summary test at the end
test('Screenshot Summary', async () => {
  const fullPath = path.resolve(OUTPUT_DIR)
  const files = fs.existsSync(fullPath) ? fs.readdirSync(fullPath).filter(f => f.endsWith('.png')) : []

  console.log('\n=== Screenshot Capture Summary ===')
  console.log(`Total screenshots: ${files.length}`)
  console.log(`Routes captured: ${routes.length}`)
  console.log(`Viewports: ${viewports.map(v => v.name).join(', ')}`)
  console.log(`Output directory: ${fullPath}`)
  console.log('\nFiles:')
  files.forEach(f => console.log(`  ${f}`))
  console.log('==================================\n')
})
