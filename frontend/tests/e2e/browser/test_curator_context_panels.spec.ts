import { test, expect } from '@playwright/test'

test.describe('Curator Context Panels (UI smoke)', () => {
  test('conversation view surfaces Curator context badge and opens context panel', async ({ page }) => {
    // Ensure local dev auth bypass is enabled; otherwise this suite is not runnable without credentials.
    const statusResp = await page.request.get('/api/auth/local/status').catch(() => null)
    const statusJson = statusResp ? await statusResp.json().catch(() => ({})) : {}
    if (!statusResp || statusResp.status() !== 200 || !statusJson?.enabled) {
      test.skip(true, 'Local auth bypass is not enabled; set config/local_auth_bypass.flag and run in dev mode.')
    }

    // Start a superadmin cookie session (dev-only).
    const startResp = await page.request.post('/api/auth/local/start', { data: { mode: 'superadmin' } })
    expect(startResp.status(), await startResp.text()).toBe(200)

    // Pick an enabled agent in the admin ecosystem (ecosystem_id=1).
    const agentsResp = await page.request.get('/api/agents', { headers: { 'X-Ecosystem-ID': '1' } })
    expect(agentsResp.status(), await agentsResp.text()).toBe(200)
    const agents = (await agentsResp.json().catch(() => [])) as Array<any>
    const agent = agents.find((a) => a?.enabled !== false && a?.slug !== 'curator') ?? agents[0]
    expect(agent?.id, 'Expected at least one agent in ecosystem 1').toBeTruthy()

    // Create a conversation (no LLM call).
    const createConvResp = await page.request.post('/api/conversations', {
      headers: { 'X-Ecosystem-ID': '1' },
      data: { agent_id: agent.id, title: `E2E Curator Context Smoke ${Date.now()}` },
    })
    expect(createConvResp.status(), await createConvResp.text()).toBe(200)
    const conv = (await createConvResp.json()) as any
    expect(conv?.id).toBeTruthy()

    // Insert a deterministic Curator context message (TEST_MODE only).
    const insertResp = await page.request.post(`/api/conversations/${conv.id}/_test/insert-curator-context`, {
      headers: { 'X-Ecosystem-ID': '1' },
      data: {
        keywords: ['workflow', 'agent'],
        artifacts: [
          {
            artifact_id: 'def-workflow-1',
            display_type: 'definition',
            version: '1.0',
            title: 'Workflow',
            data: {
              term: 'Workflow',
              definition: 'A structured automation graph or sequence of steps.',
              source: 'Internal',
              source_url: 'https://example.local/workflow',
            },
            metadata: { source: 'curator', relevance_score: 0.9 },
            priority: 0,
          },
        ],
      },
    })
    expect(insertResp.status(), await insertResp.text()).toBe(200)

    // Navigate to the conversation view page (renders ChatWindow).
    await page.goto(`/ecosystem/admin/conversation/${conv.id}/view`, { waitUntil: 'domcontentloaded', timeout: 60_000 })

    // The Curator context badge toggle should appear.
    const contextBtn = page.getByLabel('Open context')
    await expect(contextBtn).toBeVisible({ timeout: 20_000 })

    // Click to open the drawer (mobile/tablet) or toggle panel (desktop).
    await contextBtn.click()

    // We assert that the Context panel header appears somewhere.
    await expect(page.getByText('Context', { exact: false })).toBeVisible({ timeout: 20_000 })
    await expect(page.getByText('Workflow', { exact: false })).toBeVisible({ timeout: 20_000 })
  })
})


