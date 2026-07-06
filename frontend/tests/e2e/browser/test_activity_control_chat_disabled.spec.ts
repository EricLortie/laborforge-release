import { test, expect } from '@playwright/test'

test.describe('Agential Activity Control (UI smoke)', () => {
  test('pausing a conversation disables interactive chat UI and shows a banner', async ({ page }) => {
    // Ensure local dev auth bypass is enabled; otherwise this suite is not runnable without credentials.
    const statusResp = await page.request.get('/api/auth/local/status').catch(() => null)
    const statusJson = statusResp ? await statusResp.json().catch(() => ({})) : {}
    if (!statusResp || statusResp.status() !== 200 || !statusJson?.enabled) {
      test.skip(true, 'Local auth bypass is not enabled; set config/local_auth_bypass.flag and run in dev mode.')
    }

    // Start a superadmin cookie session (dev-only).
    const startResp = await page.request.post('/api/auth/local/start', { data: { mode: 'superadmin' } })
    expect(startResp.status(), await startResp.text()).toBe(200)

    // Verify browser session is established (cookie-based).
    const meResp = await page.request.get('/api/auth/me', { headers: { 'X-Ecosystem-ID': '1' } })
    expect(meResp.status(), await meResp.text()).toBe(200)

    // Pick an agent in the admin ecosystem (ecosystem_id=1).
    const agentsResp = await page.request.get('/api/agents', { headers: { 'X-Ecosystem-ID': '1' } })
    expect(agentsResp.status(), await agentsResp.text()).toBe(200)
    const agents = (await agentsResp.json().catch(() => [])) as Array<any>
    const agent = agents.find((a) => a?.enabled !== false) ?? agents[0]
    expect(agent?.id, 'Expected at least one agent in ecosystem 1').toBeTruthy()

    // Create a conversation (no LLM call).
    const createConvResp = await page.request.post('/api/conversations', {
      headers: { 'X-Ecosystem-ID': '1' },
      data: { agent_id: agent.id, title: `E2E Activity Control Smoke ${Date.now()}` },
    })
    expect(createConvResp.status(), await createConvResp.text()).toBe(200)
    const conv = (await createConvResp.json()) as any
    expect(conv?.id).toBeTruthy()

    // Pause conversation execution (cost safety).
    const pauseResp = await page.request.put(`/api/conversations/${conv.id}/execution-pause`, {
      headers: { 'X-Ecosystem-ID': '1' },
      data: { paused: true, reason: 'E2E smoke pause' },
    })
    expect(pauseResp.status(), await pauseResp.text()).toBe(200)

    // Navigate to the conversation view page (renders ChatWindow).
    await page.goto(`/ecosystem/admin/conversation/${conv.id}/view`, { waitUntil: 'domcontentloaded', timeout: 60_000 })

    // Banner should appear (scope may vary if higher-level gates are active; we just assert the pause UX is visible).
    await expect(page.getByText(/Chat is paused \(/)).toBeVisible({ timeout: 20_000 })

    // Chat input should be disabled.
    const chatTextarea = page.locator('textarea[placeholder="Type your message..."]')
    await expect(chatTextarea).toBeVisible({ timeout: 20_000 })
    await expect(chatTextarea).toBeDisabled()
  })
})


