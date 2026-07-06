import { test, expect } from '@playwright/test'

/**
 * Public chat session HUD — quota chip shows remaining/limit after conversation starts.
 * Requires dev stack with Admin agent at /discover/agents/admin.
 */
test.describe('Public chat session HUD', () => {
  test('shows session HUD test id after conversation loads', async ({ page }) => {
    await page.goto('/discover/agents/admin')
    await page.waitForLoadState('networkidle')

    const composer = page.locator('textarea').first()
    if (await composer.count() === 0) {
      test.skip(true, 'Chat composer not available — agent may be offline')
    }

    await composer.fill('HUD smoke check')
    await composer.press('Enter')

    await expect(page.getByTestId('chat-session-hud').first()).toBeVisible({
      timeout: 60_000,
    })
  })
})
