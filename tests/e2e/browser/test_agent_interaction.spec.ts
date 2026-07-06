import { test, expect } from '@playwright/test';
import { LoginPage, DashboardPage, AgentsPage, ChatPage } from './utils/page_objects';

test.describe('Agent Interaction', () => {
  test('should create agent and chat successfully', async ({ authenticated_page, e2e_agent }) => {
    const dashboardPage = new DashboardPage(authenticated_page);
    const agentsPage = new AgentsPage(authenticated_page);
    const chatPage = new ChatPage(authenticated_page);

    // Navigate to agents page
    await dashboardPage.navigate_to_agents();
    await agentsPage.verify_loaded();

    // Create a new test agent
    const agentName = `Test Agent ${Date.now()}`;
    await agentsPage.create_agent(agentName, 'A helpful test agent for E2E testing');

    // Select the newly created agent
    await agentsPage.select_agent(agentName);

    // Start a conversation
    await chatPage.verify_loaded();

    // Send a test message
    await chatPage.send_message('Hello, can you help me with a simple task?');

    // Verify response is received
    await chatPage.verify_response_received();

    // Check that the response contains expected content
    const responseElement = authenticated_page.locator('[data-testid="message-response"]').last();
    await expect(responseElement).to_be_visible();
  });

  test('should handle agent capabilities', async ({ authenticated_page, e2e_agent }) => {
    const dashboardPage = new DashboardPage(authenticated_page);
    const agentsPage = new AgentsPage(authenticated_page);

    // Navigate to agents page
    await dashboardPage.navigate_to_agents();
    await agentsPage.verify_loaded();

    // Select existing agent
    await agentsPage.select_agent(e2e_agent['name']);

    // Verify agent details are displayed
    await expect(authenticated_page.locator('[data-testid="agent-capabilities"]').or(
      authenticated_page.locator('text=Capabilities')
    )).to_be_visible();
  });

  test('should handle agent memory and context', async ({ authenticated_page, e2e_agent }) => {
    const dashboardPage = new DashboardPage(authenticated_page);
    const chatPage = new ChatPage(authenticated_page);

    // Navigate to chat with existing agent
    await dashboardPage.navigate_to_chat();
    await chatPage.verify_loaded();

    // Send multiple messages to test memory
    await chatPage.send_message('My name is Alice');
    await chatPage.verify_response_received();

    await chatPage.send_message('What is my name?');
    await chatPage.verify_response_received();

    // Verify the agent remembers the name
    const lastResponse = authenticated_page.locator('[data-testid="message-response"]').last();
    await expect(lastResponse).toContainText('Alice');
  });
});

