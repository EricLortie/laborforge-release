import { test, expect } from '@playwright/test'

/**
 * Smoke tests for key /discover routes.
 *
 * These are intentionally shallow:
 * - Verify route loads (SPA render)
 * - Verify primary heading is present
 *
 * They avoid chat/tool calls, and do not require auth.
 *
 * @audit PUB-008, PUB-009, PUB-011, PUB-012, PUB-013
 * @see docs/development/PUBLIC_DISCOVER_UX_AUDIT.md
 * @see E2E_AUDIT_MAPPING.md
 */
test.describe('/discover key routes @public-audit', () => {
  test('loads /discover', async ({ page }) => {
    await page.goto('/discover', { waitUntil: 'domcontentloaded', timeout: 60_000 })
    // Heading may be "Discover Ecosystems" or "Discover AI Ecosystems"
    await expect(page.getByRole('heading', { name: /Discover.*Ecosystems/i })).toBeVisible({ timeout: 20_000 })
  })

  test('loads /discover/feed', async ({ page }) => {
    await page.goto('/discover/feed', { waitUntil: 'domcontentloaded', timeout: 60_000 })
    await expect(page.getByRole('heading', { name: 'Public Feed' })).toBeVisible({ timeout: 20_000 })
  })

  test('loads /discover/rooms', async ({ page }) => {
    await page.goto('/discover/rooms', { waitUntil: 'domcontentloaded', timeout: 60_000 })
    await expect(page.getByRole('heading', { name: 'Public Rooms', exact: true })).toBeVisible({ timeout: 20_000 })
  })

  test('loads /discover/content', async ({ page }) => {
    await page.goto('/discover/content', { waitUntil: 'domcontentloaded', timeout: 60_000 })
    await expect(page.getByRole('heading', { name: 'Content' })).toBeVisible({ timeout: 20_000 })
  })

  test('loads /discover/conversations', async ({ page }) => {
    await page.goto('/discover/conversations', { waitUntil: 'domcontentloaded', timeout: 60_000 })
    await expect(page.getByRole('heading', { name: 'Conversations' })).toBeVisible({ timeout: 20_000 })
  })
})


