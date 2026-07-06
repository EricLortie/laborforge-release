import { test, expect } from '@playwright/test';
import { LoginPage, DashboardPage, MonitoringPage } from './utils/page_objects';

test.describe('Monitoring Dashboard', () => {
  test('should navigate monitoring tabs', async ({ authenticated_page }) => {
    const dashboardPage = new DashboardPage(authenticated_page);
    const monitoringPage = new MonitoringPage(authenticated_page);

    // Navigate to monitoring
    await dashboardPage.navigate_to_monitoring();
    await monitoringPage.verify_loaded();

    // Test tab navigation
    const tabs = ['Overview', 'Performance', 'System', 'Agents'];

    for (const tab of tabs) {
      await monitoringPage.select_tab(tab.toLowerCase());

      // Verify tab content is displayed
      await expect(authenticated_page.locator(`[data-testid="tab-${tab.toLowerCase()}"]`)).to_have_attribute('aria-selected', 'true');
    }
  });

  test('should display metrics on overview tab', async ({ authenticated_page }) => {
    const dashboardPage = new DashboardPage(authenticated_page);
    const monitoringPage = new MonitoringPage(authenticated_page);

    // Navigate to monitoring
    await dashboardPage.navigate_to_monitoring();
    await monitoringPage.verify_loaded();

    // Ensure we're on overview tab
    await monitoringPage.select_tab('overview');

    // Verify metrics are displayed
    await monitoringPage.verify_metrics_displayed();

    // Check for common metrics
    const metricSelectors = [
      '[data-testid="total-conversations"]',
      '[data-testid="active-agents"]',
      '[data-testid="system-health"]',
      'text=Conversations',
      'text=Agents',
      'text=Health'
    ];

    let foundMetrics = false;
    for (const selector of metricSelectors) {
      try {
        await expect(authenticated_page.locator(selector)).to_be_visible({ timeout: 2000 });
        foundMetrics = true;
        break;
      } catch {
        continue;
      }
    }

    // At least some metrics should be visible
    expect(foundMetrics).toBe(true);
  });

  test('should display performance metrics', async ({ authenticated_page }) => {
    const dashboardPage = new DashboardPage(authenticated_page);
    const monitoringPage = new MonitoringPage(authenticated_page);

    // Navigate to monitoring
    await dashboardPage.navigate_to_monitoring();
    await monitoringPage.verify_loaded();

    // Navigate to performance tab
    await monitoringPage.select_tab('performance');

    // Verify performance metrics are displayed
    await expect(authenticated_page.locator('[data-testid="performance-metrics"]').or(
      authenticated_page.locator('text=Response Time')
    ).or(
      authenticated_page.locator('text=Tokens')
    )).to_be_visible();
  });

  test('should handle system health monitoring', async ({ authenticated_page }) => {
    const dashboardPage = new DashboardPage(authenticated_page);
    const monitoringPage = new MonitoringPage(authenticated_page);

    // Navigate to monitoring
    await dashboardPage.navigate_to_monitoring();
    await monitoringPage.verify_loaded();

    // Navigate to system tab
    await monitoringPage.select_tab('system');

    // Verify system health indicators
    await expect(authenticated_page.locator('[data-testid="system-health"]').or(
      authenticated_page.locator('text=CPU')
    ).or(
      authenticated_page.locator('text=Memory')
    ).or(
      authenticated_page.locator('text=Database')
    )).to_be_visible();
  });
});

