import { chromium, type FullConfig } from '@playwright/test';

/**
 * Global setup for Playwright tests
 * Handles authentication state persistence for faster test execution
 */
async function globalSetup(config: FullConfig) {
  // Only run setup in development environment
  if (process.env.NODE_ENV === 'production') {
    return;
  }

  const browser = await chromium.launch();
  const page = await browser.newPage();

  try {
    // Navigate to the app
    await page.goto('/');

    // Check if we need to authenticate
    // This assumes the app has a login page at /discover or similar
    // Adjust based on actual authentication flow
    const loginButton = page.locator('text=Login').or(page.locator('[data-testid="login-button"]'));
    const isVisible = await loginButton.isVisible().catch(() => false);

    if (isVisible) {
      // Perform authentication if needed
      // This should be customized based on your actual auth flow
      console.log('Authentication required - please customize global-setup.ts');
    }

    // Save authentication state
    await page.context().storageState({ path: 'tests/e2e/browser/.auth/user.json' });

  } catch (error) {
    console.warn('Global setup authentication failed:', error);
    // Continue without auth state - tests can handle auth individually
  } finally {
    await browser.close();
  }
}

export default globalSetup;

