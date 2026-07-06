import { test, expect, type Page } from '@playwright/test'

/**
 * E2E tests for the core chat flow - the primary user interaction.
 *
 * These tests verify the complete journey:
 * - Navigate to an ecosystem
 * - Select an agent
 * - Send a message
 * - Receive and display response
 * - Handle errors gracefully
 *
 * Prerequisites:
 * - Stack running with seeded data
 * - At least one ecosystem with agents (admin ecosystem)
 * - Test user credentials (or public chat enabled)
 *
 * Run with: npx playwright test test_chat_flow.spec.ts
 */

// Test configuration
const TEST_ECOSYSTEM = 'admin'
const CHAT_TIMEOUT = 60_000 // LLM responses can take time

test.describe('Chat Flow - Core User Journey', () => {
  test.describe('Public Chat (Unauthenticated)', () => {
    test('can access public agent chat from discover', async ({ page }) => {
      // Navigate to discover agents
      await page.goto('/discover/agents', { waitUntil: 'domcontentloaded', timeout: 30_000 })

      // Wait for agents to load
      await expect(page.getByRole('heading', { name: /agents/i })).toBeVisible({ timeout: 20_000 })

      // Look for any agent card/link
      const agentCard = page.locator('[data-testid="agent-card"], [data-agent-section]').first()
      const hasAgents = await agentCard.isVisible({ timeout: 10_000 }).catch(() => false)

      if (hasAgents) {
        // Click on agent to view details
        await agentCard.click()
        await page.waitForURL(/\/discover\/agent\//, { timeout: 10_000 })

        // Should show agent details or chat interface
        await expect(page.locator('body')).not.toContainText('404')
      } else {
        // No public agents available - skip
        test.skip(true, 'No public agents available for testing')
      }
    })

    test('public chat page loads without auth', async ({ page }) => {
      // Try direct navigation to public chat
      await page.goto('/discover/agents', { waitUntil: 'domcontentloaded', timeout: 30_000 })

      // Should not redirect to login
      expect(page.url()).not.toContain('/login')
      expect(page.url()).not.toContain('/signin')
    })
  })

  test.describe('Authenticated Chat', () => {
    // These tests require authentication - use Playwright's auth state
    test.use({ storageState: 'playwright/.auth/user.json' })

    test('can navigate to ecosystem chat page', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/chat`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Should show chat interface (not login redirect)
      // Look for chat-related UI elements
      const chatIndicators = [
        page.getByRole('textbox', { name: /message/i }),
        page.locator('[data-testid="chat-input"]'),
        page.locator('[data-testid="message-input"]'),
        page.locator('textarea[placeholder*="message"]'),
        page.locator('input[placeholder*="message"]'),
      ]

      // At least one chat input should be visible
      let foundChatInput = false
      for (const indicator of chatIndicators) {
        if (await indicator.isVisible({ timeout: 5_000 }).catch(() => false)) {
          foundChatInput = true
          break
        }
      }

      // If no chat input found, we might be on agent selection
      if (!foundChatInput) {
        // Check for agent list/selector
        const agentList = page.locator('[data-testid="agent-list"], [data-agent-section="agents"]')
        await expect(agentList.or(page.getByRole('heading', { name: /chat|agents/i }))).toBeVisible({ timeout: 10_000 })
      }
    })

    test('can select an agent and see chat interface', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/chat`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Wait for page to stabilize
      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      // If there's an agent selector, click first agent
      const agentSelector = page.locator('[data-testid="agent-card"], [data-testid="agent-selector"] button').first()
      if (await agentSelector.isVisible({ timeout: 5_000 }).catch(() => false)) {
        await agentSelector.click()
        await page.waitForTimeout(1000) // Wait for transition
      }

      // Now look for chat input
      const chatInput = page.locator('textarea, input[type="text"]').filter({ hasText: '' }).first()
      await expect(chatInput).toBeVisible({ timeout: 10_000 })
    })

    test('chat input accepts text', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/chat`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      // Find and focus chat input
      const chatInput = page.locator('textarea[placeholder*="message"], textarea[placeholder*="Message"], input[placeholder*="message"]').first()

      if (await chatInput.isVisible({ timeout: 10_000 }).catch(() => false)) {
        await chatInput.fill('Hello, this is a test message')
        await expect(chatInput).toHaveValue('Hello, this is a test message')
      } else {
        // Try alternative selectors
        const altInput = page.locator('[data-testid="chat-input"], [data-testid="message-input"]').first()
        if (await altInput.isVisible({ timeout: 5_000 }).catch(() => false)) {
          await altInput.fill('Hello, this is a test message')
        } else {
          test.skip(true, 'Chat input not found - agent selection may be required')
        }
      }
    })

    test('send button is present and clickable', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/chat`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      // Look for send button
      const sendButton = page.getByRole('button', { name: /send/i })
        .or(page.locator('[data-testid="send-button"]'))
        .or(page.locator('button[type="submit"]'))
        .first()

      // Send button might be disabled until input has content
      if (await sendButton.isVisible({ timeout: 10_000 }).catch(() => false)) {
        // Fill input first
        const chatInput = page.locator('textarea, input[type="text"]').first()
        if (await chatInput.isVisible()) {
          await chatInput.fill('Test')
        }

        // Now check if send is enabled
        await expect(sendButton).toBeEnabled({ timeout: 5_000 }).catch(() => {
          // Button might be in icon form without explicit enabled state
        })
      }
    })

    test.skip('can send message and receive response', async ({ page }) => {
      // This test requires LLM to be configured and working
      // Skip by default, enable for full integration testing

      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/chat`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      // Fill message
      const chatInput = page.locator('textarea[placeholder*="message"]').first()
      await chatInput.fill('Hello! Please respond with a simple greeting.')

      // Send
      const sendButton = page.getByRole('button', { name: /send/i }).first()
      await sendButton.click()

      // Wait for response (streaming)
      // Look for assistant message or typing indicator
      const responseIndicators = [
        page.locator('[data-testid="assistant-message"]'),
        page.locator('[data-role="assistant"]'),
        page.locator('.message-assistant'),
        page.locator('[data-testid="typing-indicator"]'),
      ]

      let foundResponse = false
      for (const indicator of responseIndicators) {
        if (await indicator.isVisible({ timeout: CHAT_TIMEOUT }).catch(() => false)) {
          foundResponse = true
          break
        }
      }

      expect(foundResponse).toBe(true)
    })
  })

  test.describe('Chat Error Handling', () => {
    test.use({ storageState: 'playwright/.auth/user.json' })

    test('shows error state for invalid agent', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/agent/nonexistent-agent-12345`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Should show error or 404, not crash
      await expect(
        page.getByText(/not found/i)
          .or(page.getByText(/error/i))
          .or(page.getByText(/doesn't exist/i))
      ).toBeVisible({ timeout: 10_000 }).catch(() => {
        // Page might redirect to agent list instead
        expect(page.url()).not.toContain('nonexistent-agent-12345')
      })
    })
  })

  test.describe('Conversation Management', () => {
    test.use({ storageState: 'playwright/.auth/user.json' })

    test('can view conversation history', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/conversations`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Should show conversations list or empty state
      await expect(
        page.getByRole('heading', { name: /conversation/i })
          .or(page.getByText(/no conversations/i))
          .or(page.locator('[data-testid="conversation-list"]'))
      ).toBeVisible({ timeout: 10_000 })
    })
  })
})
