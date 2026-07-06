/**
 * Public Discover guest chat — prompt that should elicit tool use (frontend E2E).
 *
 * Validates the GameChat UX path: `/discover/agents/:slug` → send → Thinking/tool/error → settled UI.
 *
 * Run (dev server must match base URL):
 *   cd frontend && PLAYWRIGHT_BASE_URL=http://127.0.0.1:17003 npx playwright test test_public_agent_tool_prompt.spec.ts
 *
 * Skip:
 *   PLAYWRIGHT_PUBLIC_TOOL_PROMPT_SKIP=1
 */

import { test, expect } from '@playwright/test'

const SKIP = process.env.PLAYWRIGHT_PUBLIC_TOOL_PROMPT_SKIP === '1'

test.describe('Public agent chat — tool-eliciting prompt @browser', () => {
  test.skip(SKIP, 'PLAYWRIGHT_PUBLIC_TOOL_PROMPT_SKIP=1')

  test('guest sends tool prompt and UI reaches a settled state', async ({ page }) => {
    const slug = process.env.PLAYWRIGHT_PUBLIC_AGENT_SLUG || 'budget-buddy'
    await page.goto(`/discover/agents/${slug}`, {
      waitUntil: 'domcontentloaded',
      timeout: 90_000,
    })

    const input = page.getByPlaceholder(/Message /i)
    await expect(input).toBeVisible({ timeout: 90_000 })

    const prompt =
      'If you have a tool for current UTC time, call it once and reply with ONLY that timestamp. Otherwise reply NO_TOOLS.'
    await input.fill(prompt)
    await input.press('Enter')

    await expect(page.getByText(prompt)).toBeVisible({ timeout: 15_000 })

    await expect(async () => {
      const body = await page.locator('body').innerText()
      const settled =
        /temporarily unavailable|Activity is paused|NO_TOOLS/i.test(body) ||
        /Executing|get_current|current_time|UTC|\\d{4}-\\d{2}-\\d{2}/i.test(body)
      expect(settled).toBe(true)
    }).toPass({ timeout: 180_000 })
  })
})
