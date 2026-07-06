import { test, expect } from '@playwright/test';
import { LoginPage, DashboardPage } from './utils/page_objects';

test.describe('Navigation', () => {
  test('should navigate between main sections', async ({ authenticated_page }) => {
    const dashboardPage = new DashboardPage(authenticated_page);

    // Test navigation to each main section
    const navItems = [
      { name: 'Chat', action: () => dashboardPage.navigate_to_chat() },
      { name: 'Agents', action: () => dashboardPage.navigate_to_agents() },
      { name: 'Monitoring', action: () => dashboardPage.navigate_to_monitoring() }
    ];

    for (const item of navItems) {
      await item.action();

      // Verify we're on the correct page
      await expect(authenticated_page).to_have_url(new RegExp(item.name.toLowerCase()));

      // Verify page content loaded
      await expect(authenticated_page.locator(`text=${item.name}`).or(
        authenticated_page.locator(`[data-testid="${item.name.toLowerCase()}-page"]`)
      )).to_be_visible();

      // Navigate back to dashboard for next test
      await authenticated_page.goto('/ecosystem/admin');
      await dashboardPage.verify_loaded();
    }
  });

  test('should handle responsive navigation', async ({ authenticated_page }) => {
    const dashboardPage = new DashboardPage(authenticated_page);

    // Test mobile viewport
    await authenticated_page.set_viewport_size({ width: 375, height: 667 });

    await dashboardPage.verify_loaded();

    // Mobile navigation should show bottom nav or hamburger menu
    const mobileNav = authenticated_page.locator('[data-testid="bottom-navigation"]').or(
      authenticated_page.locator('[data-testid="mobile-menu"]')
    );

    await expect(mobileNav).to_be_visible();

    // Test desktop viewport
    await authenticated_page.set_viewport_size({ width: 1280, height: 720 });

    // Desktop navigation should show sidebar
    const sidebar = authenticated_page.locator('[data-testid="sidebar"]').or(
      authenticated_page.locator('[data-testid="navigation-sidebar"]')
    );

    await expect(sidebar).to_be_visible();
  });

  test('should handle breadcrumb navigation', async ({ authenticated_page }) => {
    const dashboardPage = new DashboardPage(authenticated_page);

    // Navigate to agents page
    await dashboardPage.navigate_to_agents();

    // Check for breadcrumb navigation
    const breadcrumbs = authenticated_page.locator('[data-testid="breadcrumbs"]').or(
      authenticated_page.locator('nav[aria-label="breadcrumb"]')
    );

    // If breadcrumbs exist, test navigation
    if (await breadcrumbs.is_visible()) {
      // Click on dashboard/home breadcrumb
      await authenticated_page.locator('text=Dashboard').or(
        authenticated_page.locator('[data-testid="breadcrumb-home"]')
      ).click();

      // Should navigate back to dashboard
      await dashboardPage.verify_loaded();
    }
  });

  test('should handle deep linking', async ({ authenticated_page }) => {
    // Test direct navigation to specific pages
    const testUrls = [
      '/ecosystem/admin/chat',
      '/ecosystem/admin/agents',
      '/ecosystem/admin/monitoring'
    ];

    for (const url of testUrls) {
      await authenticated_page.goto(url);
      await authenticated_page.wait_for_load_state('networkidle');

      // Verify page loads correctly
      await expect(authenticated_page).to_have_url(url);

      // Verify page content is present
      await expect(authenticated_page.locator('body')).not.to_be_empty();
    }
  });

  test('should handle back/forward browser navigation', async ({ authenticated_page }) => {
    const dashboardPage = new DashboardPage(authenticated_page);

    // Navigate to chat
    await dashboardPage.navigate_to_chat();

    // Navigate to agents
    await authenticated_page.goto('/ecosystem/admin/agents');
    await authenticated_page.wait_for_load_state('networkidle');

    // Test browser back button
    await authenticated_page.go_back();
    await expect(authenticated_page).to_have_url(/.*\/chat/);

    // Test browser forward button
    await authenticated_page.go_forward();
    await expect(authenticated_page).to_have_url(/.*\/agents/);
  });
});

