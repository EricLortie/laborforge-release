import { test, expect } from '@playwright/test'

/**
 * Smoke test for migrated GameTheme controls on the public ecosystem profile.
 */
test.describe('/discover/ecosystem profile GameTheme @public-audit', () => {
  test('admin ecosystem profile renders GameTabs and activity chrome', async ({ page }) => {
    await page.goto('/discover/ecosystem/admin', {
      waitUntil: 'domcontentloaded',
      timeout: 60_000,
    })

    const checklist = page.getByLabel('Loading progress')
    if (await checklist.isVisible().catch(() => false)) {
      await expect(checklist.getByText('Access')).toBeVisible()
      await expect(checklist.getByText('Route')).toBeVisible()
    }

    await expect(page.getByRole('heading', { name: /Admin Ecosystem/i })).toBeVisible({
      timeout: 30_000,
    })

    const tablist = page.getByRole('tablist').first()
    await expect(tablist).toBeVisible({ timeout: 20_000 })
    await expect(tablist.getByRole('tab', { name: 'Stream' })).toBeVisible()
    await expect(tablist.getByRole('tab', { name: 'Agents' })).toBeVisible()

    await tablist.getByRole('tab', { name: 'Agents' }).click()
    await expect(page.getByText(/agents/i).first()).toBeVisible({ timeout: 15_000 })

    await tablist.getByRole('tab', { name: 'Stream' }).click()

    const viewToggle = page.getByRole('group', { name: 'Activity view mode' })
    if (await viewToggle.isVisible().catch(() => false)) {
      await expect(viewToggle.getByLabel('Table view')).toBeVisible()
      await viewToggle.getByLabel('Table view').click()
      await viewToggle.getByLabel('Feed view').click()
    }
  })
})
