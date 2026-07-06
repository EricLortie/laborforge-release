import { test, expect } from '@playwright/test';
import { LoginPage, DashboardPage } from './utils/page_objects';

test.describe('Authentication Flow', () => {
  test('should login and logout successfully', async ({ page }) => {
    const loginPage = new LoginPage(page);
    const dashboardPage = new DashboardPage(page);

    // Navigate to login page
    await loginPage.navigate_to('/discover');

    // Login as admin
    await loginPage.login_as_admin();

    // Verify we're on the dashboard
    await dashboardPage.verify_loaded();

    // Test logout
    await dashboardPage.click_button('Logout');

    // Should be redirected to login page
    await expect(page).toHaveURL(/.*\/discover/);
  });

  test('should persist authentication state', async ({ page, context }) => {
    const loginPage = new LoginPage(page);
    const dashboardPage = new DashboardPage(page);

    // Login and save state
    await loginPage.navigate_to('/discover');
    await loginPage.login_as_admin();
    await dashboardPage.verify_loaded();

    // Save authentication state
    await context.storageState({ path: 'test-auth-state.json' });

    // Create new page with saved state
    const newPage = await context.newPage();
    const newDashboardPage = new DashboardPage(newPage);

    // Navigate to dashboard - should be authenticated
    await newPage.goto('/ecosystem/admin');
    await newDashboardPage.verify_loaded();
  });

  test('should handle invalid credentials', async ({ page }) => {
    const loginPage = new LoginPage(page);

    // Navigate to login page
    await loginPage.navigate_to('/discover');

    // Try to login with invalid credentials
    await loginPage.login('invalid@example.com', 'wrongpassword');

    // Should show error message
    await expect(page.locator('text=Invalid credentials').or(
      page.locator('[data-testid="error-message"]')
    )).to_be_visible();
  });
});

