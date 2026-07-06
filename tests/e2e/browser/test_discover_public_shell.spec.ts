import { test, expect } from '@playwright/test';

test.describe('/discover public shell', () => {
  test('loads /discover and public chat launcher navigates to agents directory', async ({ page }) => {
    await page.goto('/discover');
    await page.waitForLoadState('networkidle');

    // Public sidebar menu should be present
    await expect(page.getByText('Content').first()).toBeVisible();

    // Launcher should open
    await page.getByRole('button', { name: 'Open chat launcher' }).click();

    // Browse All should navigate to /discover/agents
    await page.getByText('Browse All').click();
    await expect(page).toHaveURL(/\/discover\/agents/);
  });

  test('can open sidebar text chat and toggle voice mode UI (no mic required)', async ({ page }) => {
    await page.goto('/discover');
    await page.waitForLoadState('networkidle');

    await page.getByRole('button', { name: 'Open chat launcher' }).click();

    // The launcher includes an Admin Agent entry when the system ecosystem is present.
    // If not seeded, skip rather than failing the whole suite.
    const adminAgent = page.getByText('Admin Agent').first();
    if (!(await adminAgent.isVisible().catch(() => false))) {
      test.skip(true, 'Admin Agent not present in public launcher (system seed not available).');
    }

    await adminAgent.click();
    await page.getByText('Sidebar Text').click();

    // Sidebar chat header label should appear
    await expect(page.getByText('Sidebar chat').first()).toBeVisible();

    // Toggle voice mode UI (we are not requesting microphone permissions here)
    await page.getByRole('button', { name: 'Open chat launcher' }).click();
    await adminAgent.click();
    await page.getByText('Voice').click();

    // Voice mode renders an explicit exit control
    await expect(page.getByRole('button', { name: 'Exit voice mode' })).toBeVisible();
  });
});


