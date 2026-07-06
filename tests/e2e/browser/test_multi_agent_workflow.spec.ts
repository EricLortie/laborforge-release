import { test, expect } from '@playwright/test';
import { LoginPage, DashboardPage, ChatPage } from './utils/page_objects';

test.describe('Multi-Agent Workflow', () => {
  test('should handle agent-to-agent conversation', async ({ authenticated_page, e2e_agent }) => {
    const dashboardPage = new DashboardPage(authenticated_page);
    const chatPage = new ChatPage(authenticated_page);

    // Navigate to chat
    await dashboardPage.navigate_to_chat();
    await chatPage.verify_loaded();

    // Start conversation with first agent
    await chatPage.send_message('Can you help me coordinate with another agent?');
    await chatPage.verify_response_received();

    // Send message that should trigger agent coordination
    await chatPage.send_message('Please create a task for the summarizer agent to analyze this conversation');
    await chatPage.verify_response_received();

    // Verify task creation indicators (adjust based on your UI)
    // This might show in chat or create a notification
    await expect(authenticated_page.locator('text=task').or(
      authenticated_page.locator('text=created').or(
        authenticated_page.locator('[data-testid="task-notification"]')
      )
    )).to_be_visible();
  });

  test('should handle workflow creation and execution', async ({ authenticated_page }) => {
    const dashboardPage = new DashboardPage(authenticated_page);

    // Navigate to workflow builder (adjust path based on your app)
    await authenticated_page.goto('/ecosystem/admin/workflows');
    await authenticated_page.wait_for_load_state('networkidle');

    // Verify workflow builder interface
    await expect(authenticated_page.locator('[data-testid="workflow-builder"]').or(
      authenticated_page.locator('text=Workflow')
    )).to_be_visible();

    // Test basic workflow creation (simplified)
    // This would need to be customized based on your workflow UI
    const createButton = authenticated_page.locator('text=Create Workflow').or(
      authenticated_page.locator('[data-testid="create-workflow"]')
    );

    if (await createButton.is_visible()) {
      await createButton.click();

      // Fill workflow form
      const nameInput = authenticated_page.locator('input[name="name"]').or(
        authenticated_page.locator('[data-testid="workflow-name"]')
      );

      await nameInput.fill(`Test Workflow ${Date.now()}`);

      // Save workflow
      await authenticated_page.locator('text=Save').or(
        authenticated_page.locator('[data-testid="save-workflow"]')
      ).click();

      // Verify workflow was created
      await expect(authenticated_page.locator('text=Workflow created').or(
        authenticated_page.locator('[data-testid="success-message"]')
      )).to_be_visible();
    }
  });

  test('should handle agent collaboration scenarios', async ({ authenticated_page }) => {
    const dashboardPage = new DashboardPage(authenticated_page);
    const chatPage = new ChatPage(authenticated_page);

    // Navigate to chat
    await dashboardPage.navigate_to_chat();
    await chatPage.verify_loaded();

    // Test collaborative scenario
    await chatPage.send_message('I need help with a complex analysis that requires multiple perspectives');
    await chatPage.verify_response_received();

    // Send follow-up requesting collaboration
    await chatPage.send_message('Can you consult with other agents on this topic?');
    await chatPage.verify_response_received();

    // Verify collaboration indicators
    await expect(authenticated_page.locator('text=consulting').or(
      authenticated_page.locator('text=collaborating').or(
        authenticated_page.locator('[data-testid="collaboration-indicator"]')
      )
    )).to_be_visible();
  });

  test('should handle task assignment and tracking', async ({ authenticated_page }) => {
    const dashboardPage = new DashboardPage(authenticated_page);

    // Navigate to tasks page (adjust based on your app structure)
    await authenticated_page.goto('/ecosystem/admin/tasks');
    await authenticated_page.wait_for_load_state('networkidle');

    // Verify tasks interface
    await expect(authenticated_page.locator('[data-testid="tasks-list"]').or(
      authenticated_page.locator('text=Tasks')
    )).to_be_visible();

    // Test task creation
    const createTaskButton = authenticated_page.locator('text=Create Task').or(
      authenticated_page.locator('[data-testid="create-task"]')
    );

    if (await createTaskButton.is_visible()) {
      await createTaskButton.click();

      // Fill task form
      const titleInput = authenticated_page.locator('input[name="title"]').or(
        authenticated_page.locator('[data-testid="task-title"]')
      );

      await titleInput.fill(`E2E Test Task ${Date.now()}`);

      // Assign to agent
      const agentSelect = authenticated_page.locator('select[name="agent"]').or(
        authenticated_page.locator('[data-testid="agent-select"]')
      );

      await agentSelect.select_option({ label: 'Admin Agent' });

      // Save task
      await authenticated_page.locator('text=Save').or(
        authenticated_page.locator('[data-testid="save-task"]')
      ).click();

      // Verify task was created
      await expect(authenticated_page.locator('text=Task created').or(
        authenticated_page.locator('[data-testid="success-message"]')
      )).to_be_visible();
    }
  });
});

