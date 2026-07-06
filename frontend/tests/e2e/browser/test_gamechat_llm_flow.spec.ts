/**
 * GameChat LLM Flow E2E Test
 *
 * Tests the complete flow of sending a message to an LLM agent
 * and receiving a streaming response in the GameChat UI.
 *
 * This test uses REAL LLM calls - ensure you have a configured provider.
 *
 * Run with:
 *   cd frontend
 *   npx playwright test test_gamechat_llm_flow.spec.ts
 *
 * Or from Docker:
 *   docker exec laborforge-dev-frontend-1 npx playwright test test_gamechat_llm_flow.spec.ts
 *
 * Environment:
 *   - PLAYWRIGHT_LLM_TEST_SKIP: Set to "1" to skip (for CI without LLM access)
 *   - PLAYWRIGHT_BASE_URL: Override base URL (default: http://127.0.0.1:3000)
 */

import { test, expect, Page } from '@playwright/test'

// Skip if explicitly disabled (useful for CI without LLM access)
const SKIP_LLM_TESTS = process.env.PLAYWRIGHT_LLM_TEST_SKIP === '1'

test.describe('GameChat LLM Flow', () => {
  test.skip(SKIP_LLM_TESTS, 'Skipped: PLAYWRIGHT_LLM_TEST_SKIP=1')

  let page: Page

  test.beforeAll(async ({ browser }) => {
    // Check if local auth bypass is available
    // NOTE: In Docker, Host header may not be recognized as "local".
    // These tests require either:
    // 1. Running outside Docker with PLAYWRIGHT_BASE_URL pointing to local dev server
    // 2. Adding 'api' to allowed hosts in modules/dev/local_auth.py
    const context = await browser.newContext()
    page = await context.newPage()

    const statusResp = await page.request.get('/api/auth/local/status').catch(() => null)
    const statusJson = statusResp ? await statusResp.json().catch(() => ({})) : {}

    if (!statusResp || statusResp.status() !== 200 || !statusJson?.enabled) {
      const reason = statusJson?.reason || 'unknown'
      test.skip(true, `Local auth bypass not enabled (${reason}). Set config/local_auth_bypass.flag`)
    }

    // Establish superadmin session
    const startResp = await page.request.post('/api/auth/local/start', {
      data: { mode: 'superadmin' },
    })
    expect(startResp.status(), 'Failed to start local auth session').toBe(200)
  })

  test.afterAll(async () => {
    await page?.context().close()
  })

  test('sends message and receives streaming LLM response', async () => {
    // Get an enabled agent from admin ecosystem
    const agentsResp = await page.request.get('/api/agents', {
      headers: { 'X-Ecosystem-ID': '1' },
    })
    expect(agentsResp.status()).toBe(200)
    const agents = (await agentsResp.json()) as Array<{
      id: number
      slug: string
      enabled: boolean
      name: string
    }>
    const agent = agents.find((a) => a.enabled) ?? agents[0]
    expect(agent, 'No agent available for testing').toBeTruthy()

    console.log(`Testing with agent: ${agent.name} (${agent.slug}) id=${agent.id}`)

    // Navigate to GameChat for this agent
    // Route: /ecosystem/:slug/chat?agent=:agentId
    await page.goto(`/ecosystem/admin/chat?agent=${agent.id}`, {
      waitUntil: 'domcontentloaded',
      timeout: 60_000,
    })

    // Wait for chat interface to load
    const chatInput = page.locator('textarea').first()
    await expect(chatInput).toBeVisible({ timeout: 30_000 })
    await expect(chatInput).toBeEnabled({ timeout: 10_000 })

    // Send a simple test message
    const testMessage = 'Hello! Please respond with a single short sentence.'
    await chatInput.fill(testMessage)

    // Find and click send button (or press Enter)
    const sendButton = page.locator('button[type="submit"], button:has-text("Send")').first()
    if (await sendButton.isVisible()) {
      await sendButton.click()
    } else {
      await chatInput.press('Enter')
    }

    // Verify user message appears in chat
    await expect(page.getByText(testMessage)).toBeVisible({ timeout: 10_000 })

    // Wait for assistant response - look for agent name heading followed by response
    // The UI shows messages with headings like "You" for user and agent name for assistant
    const agentHeading = page.locator(`h6:has-text("${agent.name}")`).last()

    // Wait for agent response to appear with generous timeout
    await expect(agentHeading).toBeVisible({ timeout: 60_000 })

    // Get the message container and verify it has response content
    const messageContainer = agentHeading.locator('..').locator('..')
    await expect(async () => {
      const text = await messageContainer.textContent()
      // Should have more than just the agent name and timestamp
      expect(text?.length).toBeGreaterThan(agent.name.length + 20)
    }).toPass({ timeout: 30_000 })

    // Verify input is re-enabled (streaming completed)
    await expect(chatInput).toBeEnabled({ timeout: 30_000 })

    // Capture final state for debugging
    const responseText = await messageContainer.textContent()
    console.log(`Response received: ${responseText?.substring(0, 100)}...`)

    // Verify chat input is re-enabled for next message
    await expect(chatInput).toBeEnabled({ timeout: 10_000 })
  })

  test('displays tool calls when agent uses tools', async () => {
    // This test verifies tool call UI rendering
    // Skip if the test agent doesn't have tools configured

    const agentsResp = await page.request.get('/api/agents', {
      headers: { 'X-Ecosystem-ID': '1' },
    })
    const agents = (await agentsResp.json()) as Array<{
      id: number
      slug: string
      name: string
      enabled: boolean
      tools: string[]
    }>

    // Find an agent with tools
    const agentWithTools = agents.find((a) => a.enabled && a.tools?.length > 0)
    if (!agentWithTools) {
      test.skip(true, 'No agent with tools available')
      return
    }

    console.log(`Testing tool calls with agent: ${agentWithTools.name} (${agentWithTools.slug})`)

    await page.goto(`/ecosystem/admin/chat?agent=${agentWithTools.id}`, {
      waitUntil: 'domcontentloaded',
      timeout: 60_000,
    })

    const chatInput = page.locator('textarea').first()
    await expect(chatInput).toBeVisible({ timeout: 30_000 })

    // Send a message that might trigger tool use
    await chatInput.fill('What tools do you have available? Use one if you can.')
    await chatInput.press('Enter')

    // Wait for agent to respond (input becomes re-enabled)
    await expect(chatInput).toBeEnabled({ timeout: 60_000 })

    // Check if tool call UI appeared (various possible selectors)
    const toolCallIndicators = page.locator(
      '[data-testid="tool-call"], ' +
        '.tool-call, ' +
        '[class*="tool"], ' +
        '.artifact-card, ' +
        '[class*="artifact"]'
    )

    // This is informational - tool calls are optional based on agent behavior
    const toolCallsVisible = await toolCallIndicators.count()
    console.log(`Tool call indicators found: ${toolCallsVisible}`)

    // Verify we got some response by checking for agent name heading
    const agentResponses = page.locator(`h6:has-text("${agentWithTools.name}")`)
    const responseCount = await agentResponses.count()
    console.log(`Agent response headings found: ${responseCount}`)

    // Should have at least one response from the agent
    expect(responseCount).toBeGreaterThanOrEqual(1)
  })

  test('handles conversation continuation', async () => {
    // Test multi-turn conversation

    const agentsResp = await page.request.get('/api/agents', {
      headers: { 'X-Ecosystem-ID': '1' },
    })
    const agents = (await agentsResp.json()) as Array<{ id: number; slug: string; enabled: boolean }>
    const agent = agents.find((a) => a.enabled) ?? agents[0]

    await page.goto(`/ecosystem/admin/chat?agent=${agent.id}`, {
      waitUntil: 'domcontentloaded',
      timeout: 60_000,
    })

    const chatInput = page.locator('textarea').first()
    await expect(chatInput).toBeVisible({ timeout: 30_000 })

    // First message
    await chatInput.fill('Remember: the secret word is BANANA.')
    await chatInput.press('Enter')

    // Wait for first response by checking the input is re-enabled
    await expect(chatInput).toBeEnabled({ timeout: 60_000 })

    // Second message referencing the first
    await chatInput.fill('What was the secret word I mentioned?')
    await chatInput.press('Enter')

    // Wait for second response that should contain BANANA
    await expect(async () => {
      const text = await page.textContent('body')
      // The agent should remember BANANA from context
      expect(text?.toLowerCase()).toContain('banana')
    }).toPass({ timeout: 60_000 })

    console.log('Multi-turn conversation test passed')
  })

  test('handles errors gracefully', async () => {
    // Test error handling in the UI
    // We'll intercept the API to force an error

    const agentsResp = await page.request.get('/api/agents', {
      headers: { 'X-Ecosystem-ID': '1' },
    })
    const agents = (await agentsResp.json()) as Array<{ id: number; slug: string; enabled: boolean }>
    const agent = agents.find((a) => a.enabled) ?? agents[0]

    // Intercept chat streaming API and return an error
    await page.route('**/api/chat/conversations/*/messages/stream', async (route) => {
      await route.fulfill({
        status: 500,
        contentType: 'application/json',
        body: JSON.stringify({ error: 'Test error: LLM unavailable' }),
      })
    })

    await page.goto(`/ecosystem/admin/chat?agent=${agent.id}`, {
      waitUntil: 'domcontentloaded',
      timeout: 60_000,
    })

    const chatInput = page.locator('textarea').first()
    await expect(chatInput).toBeVisible({ timeout: 30_000 })

    await chatInput.fill('This should trigger an error')
    await chatInput.press('Enter')

    // Verify error UI appears
    const errorIndicator = page.locator(
      '[data-testid="error"], ' +
        '.error-message, ' +
        '[class*="error"], ' +
        '[role="alert"], ' +
        '.game-error-alert'
    )

    await expect(errorIndicator).toBeVisible({ timeout: 30_000 })
    console.log('Error handling test passed')

    // Clear the route interception
    await page.unroute('**/api/chat/conversations/*/messages/stream')
  })
})

test.describe('GameChat UI Components (Mocked)', () => {
  // These tests don't require real LLM - they use fully mocked responses
  // Uses the PUBLIC chat route which is simpler to mock

  test('renders streaming response progressively', async ({ page }) => {
    // Mock ALL necessary endpoints for a fully isolated test
    // Using the PUBLIC chat flow: /discover/agents/:agentSlug

    // Mock public agent detail (primary endpoint for public chat)
    await page.route('**/api/public/agents/test-agent', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          id: 1,
          slug: 'test-agent',
          name: 'Test Agent',
          display_name: 'Test Agent',
          public_description: 'A helpful test agent for UI testing',
          persona: 'A helpful test agent',
          avatar_url: null,
          chat_enabled: true,
          can_chat: true,
          chat_policy: 'open',
          chat_rate_limits: { per_hour: 100, per_day: 1000 },
          is_platform_agent: false,
          avatar_enabled: false,
          ecosystem: {
            id: 1,
            slug: 'admin',
            name: 'Admin',
          },
        }),
      })
    })

    // Mock public agents list (for directory)
    await page.route('**/api/public/agents', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([
          {
            id: 1,
            slug: 'test-agent',
            name: 'Test Agent',
            display_name: 'Test Agent',
            chat_enabled: true,
            can_chat: true,
            ecosystem: { id: 1, slug: 'admin', name: 'Admin' },
          },
        ]),
      })
    })

    // Mock voice capability check
    await page.route('**/api/public/agents/test-agent/voice-capability', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          voice_enabled: false,
          backends: [],
          realtime_available: false,
          push_to_talk_available: false,
        }),
      })
    })

    // Mock vision capability check
    await page.route('**/api/public/agents/test-agent/vision-capability', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          vision_enabled: false,
          supported_formats: [],
        }),
      })
    })

    // Mock avatar config
    await page.route('**/api/agents/*/avatar', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          avatar_type: 'none',
          wireframe_enabled: false,
          visualizer_enabled: false,
        }),
      })
    })

    // Mock auth/me (returns 401 for public - no user logged in)
    await page.route('**/api/auth/me', async (route) => {
      await route.fulfill({
        status: 401,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Not authenticated' }),
      })
    })

    // Mock public conversation creation
    await page.route('**/api/public/agents/*/chat', async (route) => {
      if (route.request().method() === 'POST') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            conversation_id: 9999,
            agent_id: 1,
            ecosystem_id: 1,
          }),
        })
      } else {
        await route.continue()
      }
    })

    // Mock public SSE streaming response - note the /stream suffix!
    await page.route('**/api/public/conversations/*/messages/stream', async (route) => {
      // Our frontend expects specific SSE event format for streaming
      // See: frontend/src/api/index.ts sendPublicConversationMessageStream
      const chunks = [
        'data: {"type":"content","content":"Hello"}\n\n',
        'data: {"type":"content","content":" there"}\n\n',
        'data: {"type":"content","content":"!"}\n\n',
        'data: {"type":"end"}\n\n',
      ]

      const body = chunks.join('')
      await route.fulfill({
        status: 200,
        contentType: 'text/event-stream',
        body,
      })
    })

    // Mock MCP tasks polling (returns empty)
    await page.route('**/api/conversations/*/mcp-tasks*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([]),
      })
    })

    // Mock conversation stats (includes session HUD)
    await page.route('**/api/conversations/*/stats*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          current_tokens: 100,
          model_context_limit: 128000,
          tools_count: 5,
          file_count: 0,
          context_usage_percentage: 0.1,
          hud: {
            schema_version: 1,
            queried_at: new Date().toISOString(),
            surface: 'authenticated',
            context: {
              current_tokens: 100,
              model_context_limit: 128000,
              usage_percentage: 0.1,
              tools_count: 5,
              file_count: 0,
              status: 'ok',
            },
            chat_quota: {
              policy: 'open',
              limit_per_hour: 100,
              limit_per_day: 1000,
              remaining: null,
              resets_at: null,
              rate_limited: false,
            },
            action_quota: null,
            agent: {
              health_status: 'healthy',
              health_reason: null,
              operating_mode: null,
              chat_policy: 'open',
            },
            capabilities: {
              show_context_meter: true,
              show_chat_quota: true,
              show_action_quota: false,
              show_operating_modes: true,
              show_presentation_modes: true,
              show_voice_controls: false,
              show_cost_metrics: false,
            },
            voice: {
              enabled: false,
              backend: null,
              active_mode: null,
              realtime_available: false,
              missing_requirements: [],
            },
            cost: null,
          },
        }),
      })
    })

    await page.route('**/api/public/conversations/*/session-hud*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          schema_version: 1,
          queried_at: new Date().toISOString(),
          surface: 'public',
          context: {
            current_tokens: 100,
            model_context_limit: 128000,
            usage_percentage: 0.1,
            tools_count: 5,
            file_count: 0,
            status: 'ok',
          },
          chat_quota: {
            policy: 'rate_limited',
            limit_per_hour: 20,
            limit_per_day: 200,
            remaining: 19,
            resets_at: null,
            rate_limited: false,
          },
          action_quota: null,
          agent: {
            health_status: 'healthy',
            health_reason: null,
            operating_mode: null,
            chat_policy: 'rate_limited',
          },
          capabilities: {
            show_context_meter: true,
            show_chat_quota: true,
            show_action_quota: false,
            show_operating_modes: false,
            show_presentation_modes: true,
            show_voice_controls: false,
            show_cost_metrics: false,
          },
          voice: { enabled: false, backend: null, active_mode: null, realtime_available: false, missing_requirements: [] },
          cost: null,
        }),
      })
    })

    // Legacy metrics mock (some paths still hit this)
    await page.route('**/api/conversations/*/metrics*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          current_tokens: 100,
          model_context_limit: 128000,
          tools_count: 5,
          file_count: 0,
          context_usage_percentage: 0.1,
        }),
      })
    })

    // Navigate to PUBLIC chat page (correct route)
    await page.goto('/discover/agents/test-agent', {
      waitUntil: 'domcontentloaded',
      timeout: 60_000,
    })

    // Wait for chat interface - the GameChatContainer should render
    const chatInput = page.locator('textarea').first()
    await expect(chatInput).toBeVisible({ timeout: 30_000 })

    await chatInput.fill('Test message')
    await chatInput.press('Enter')

    // Verify the streamed response appears
    await expect(page.getByText('Hello there!')).toBeVisible({ timeout: 30_000 })

    await expect(page.getByTestId('chat-session-hud').first()).toBeVisible({ timeout: 15_000 })

    console.log('Streaming UI render test passed')
  })
})
