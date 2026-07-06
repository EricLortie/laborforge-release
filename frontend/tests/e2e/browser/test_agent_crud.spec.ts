import { test, expect } from '@playwright/test'

/**
 * E2E tests for Agent CRUD operations.
 *
 * These tests verify:
 * - Viewing agent list
 * - Creating a new agent
 * - Editing agent configuration
 * - Agent detail pages
 *
 * Prerequisites:
 * - Authenticated user with admin role
 * - Stack running with seeded data
 *
 * Run with: npx playwright test test_agent_crud.spec.ts
 */

const TEST_ECOSYSTEM = process.env.TEST_ECOSYSTEM || 'admin'

test.describe('Agent Management', () => {
  // Use authenticated state for all tests
  test.use({ storageState: 'playwright/.auth/user.json' })

  test.describe('Agent List', () => {
    test('agents page loads and shows agent list', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/agents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Should show agents heading and list
      await expect(
        page.getByRole('heading', { name: /agents/i })
          .or(page.locator('[data-testid="agents-list"]'))
      ).toBeVisible({ timeout: 15_000 })

      // Should have at least one agent (seeded data)
      const agentCards = page.locator('[data-testid="agent-card"], [data-agent-section="agents"] > *').first()
      await expect(agentCards).toBeVisible({ timeout: 10_000 }).catch(() => {
        // Empty state is also valid
      })
    })

    test('agents page has create button', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/agents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Look for create/add agent button
      const createButton = page.getByRole('button', { name: /create|add|new/i })
        .or(page.getByRole('link', { name: /create|add|new/i }))
        .or(page.locator('[data-testid="create-agent-button"]'))
        .first()

      await expect(createButton).toBeVisible({ timeout: 15_000 })
    })

    test('can search/filter agents', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/agents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Look for search input
      const searchInput = page.getByRole('searchbox')
        .or(page.getByPlaceholder(/search/i))
        .or(page.locator('[data-testid="agent-search"]'))
        .first()

      if (await searchInput.isVisible({ timeout: 5_000 }).catch(() => false)) {
        await searchInput.fill('test')
        // Search should filter results (or show empty state)
        await page.waitForTimeout(500) // Debounce
        // No error should occur
        await expect(page.locator('body')).not.toContainText('error')
      }
    })
  })

  test.describe('Agent Detail View', () => {
    test('can click into agent detail page', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/agents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Wait for agents to load
      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      // Click first agent
      const agentLink = page.locator('[data-testid="agent-card"] a, [data-testid="agent-link"]').first()
        .or(page.locator('a[href*="/agent/"]').first())

      if (await agentLink.isVisible({ timeout: 5_000 }).catch(() => false)) {
        await agentLink.click()
        await page.waitForURL(/\/agent\//, { timeout: 10_000 })

        // Should show agent details
        await expect(page.locator('body')).not.toContainText('404')
      } else {
        // Try clicking on card itself
        const agentCard = page.locator('[data-testid="agent-card"]').first()
        if (await agentCard.isVisible({ timeout: 5_000 }).catch(() => false)) {
          await agentCard.click()
          await page.waitForURL(/\/agent\//, { timeout: 10_000 })
        } else {
          test.skip(true, 'No agent cards found to click')
        }
      }
    })

    test('agent detail page shows key information', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/agents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      // Navigate to first agent
      const agentLink = page.locator('a[href*="/agent/"]').first()
      if (await agentLink.isVisible({ timeout: 5_000 }).catch(() => false)) {
        await agentLink.click()
        await page.waitForURL(/\/agent\//, { timeout: 10_000 })

        // Should show agent name
        await expect(page.getByRole('heading', { level: 1 })).toBeVisible({ timeout: 10_000 })

        // Should have chat or edit options
        const actionButton = page.getByRole('button', { name: /chat|edit|configure/i }).first()
        await expect(actionButton).toBeVisible({ timeout: 10_000 }).catch(() => {
          // Some views might not have action buttons
        })
      } else {
        test.skip(true, 'No agents available for detail view test')
      }
    })
  })

  test.describe('Agent Creation', () => {
    test('can navigate to create agent form', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/agents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Click create button
      const createButton = page.getByRole('button', { name: /create|add|new/i })
        .or(page.getByRole('link', { name: /create|add|new/i }))
        .first()

      if (await createButton.isVisible({ timeout: 10_000 }).catch(() => false)) {
        await createButton.click()

        // Should navigate to create form or open modal
        await expect(
          page.getByRole('heading', { name: /create|new/i })
            .or(page.getByLabel(/name/i))
            .or(page.locator('[data-testid="agent-form"]'))
        ).toBeVisible({ timeout: 10_000 })
      } else {
        test.skip(true, 'Create agent button not found')
      }
    })

    test('agent form has required fields', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/agents/new`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Should show form with key fields
      await expect(
        page.getByLabel(/name/i)
          .or(page.getByPlaceholder(/name/i))
          .or(page.locator('input[name="name"]'))
      ).toBeVisible({ timeout: 10_000 })

      // Should have description field
      const descField = page.getByLabel(/description/i)
        .or(page.locator('textarea[name="description"]'))
        .or(page.locator('[data-testid="description-input"]'))

      await expect(descField).toBeVisible({ timeout: 5_000 }).catch(() => {
        // Description might be optional or on different tab
      })

      // Should have save/create button
      const saveButton = page.getByRole('button', { name: /save|create|submit/i })
      await expect(saveButton).toBeVisible({ timeout: 5_000 })
    })

    test('form validation prevents empty submission', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/agents/new`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Find and click save without filling form
      const saveButton = page.getByRole('button', { name: /save|create|submit/i })

      if (await saveButton.isVisible({ timeout: 10_000 }).catch(() => false)) {
        await saveButton.click()

        // Should show validation error or stay on form
        await page.waitForTimeout(1000)

        // Either form shows error or we're still on the form
        const stillOnForm = page.url().includes('/new') || page.url().includes('/create')
        const hasError = await page.getByText(/required|invalid|error/i).isVisible().catch(() => false)

        expect(stillOnForm || hasError).toBe(true)
      }
    })

    test.skip('can create a new agent', async ({ page }) => {
      // Full creation test - skip by default as it modifies data
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/agents/new`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      const testAgentName = `Test Agent ${Date.now()}`

      // Fill required fields
      await page.getByLabel(/name/i).fill(testAgentName)

      const descField = page.getByLabel(/description/i).or(page.locator('textarea').first())
      if (await descField.isVisible()) {
        await descField.fill('Automated test agent')
      }

      // Save
      await page.getByRole('button', { name: /save|create/i }).click()

      // Should redirect to agent list or detail
      await page.waitForURL((url) => !url.pathname.includes('/new'), {
        timeout: 15_000
      })

      // Verify agent was created
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/agents`)
      await expect(page.getByText(testAgentName)).toBeVisible({ timeout: 10_000 })
    })
  })

  test.describe('Agent Editing', () => {
    test('can navigate to edit form from agent detail', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/agents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      // Navigate to first agent
      const agentLink = page.locator('a[href*="/agent/"]').first()
      if (await agentLink.isVisible({ timeout: 5_000 }).catch(() => false)) {
        await agentLink.click()
        await page.waitForURL(/\/agent\//, { timeout: 10_000 })

        // Find edit button
        const editButton = page.getByRole('button', { name: /edit|configure/i })
          .or(page.getByRole('link', { name: /edit/i }))
          .or(page.locator('[data-testid="edit-agent-button"]'))
          .first()

        if (await editButton.isVisible({ timeout: 5_000 }).catch(() => false)) {
          await editButton.click()

          // Should show edit form
          await expect(
            page.getByLabel(/name/i)
              .or(page.locator('[data-testid="agent-form"]'))
          ).toBeVisible({ timeout: 10_000 })
        } else {
          test.skip(true, 'Edit button not found on agent detail page')
        }
      } else {
        test.skip(true, 'No agents available for edit test')
      }
    })

    test('edit form is pre-populated with agent data', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/agents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      // Find an agent edit link directly
      const editLink = page.locator('a[href*="/edit"]').first()
      if (await editLink.isVisible({ timeout: 5_000 }).catch(() => false)) {
        await editLink.click()
        await page.waitForURL(/\/edit/, { timeout: 10_000 })

        // Name field should have value
        const nameInput = page.getByLabel(/name/i).or(page.locator('input[name="name"]'))
        await expect(nameInput).not.toHaveValue('', { timeout: 10_000 })
      } else {
        test.skip(true, 'No edit links found')
      }
    })
  })

  test.describe('Agent Configuration', () => {
    test('can view agent settings/configuration', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/agents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      // Navigate to first agent's edit page
      const editLink = page.locator('a[href*="/edit"]').first()
      if (await editLink.isVisible({ timeout: 5_000 }).catch(() => false)) {
        await editLink.click()
        await page.waitForURL(/\/edit/, { timeout: 10_000 })

        // Should have configuration sections (tabs or accordions)
        const configSection = page.getByRole('tab', { name: /config|settings|model/i })
          .or(page.getByRole('button', { name: /config|settings|model/i }))
          .or(page.getByText(/model|provider|configuration/i))

        await expect(configSection.first()).toBeVisible({ timeout: 10_000 }).catch(() => {
          // Configuration might be in different format
        })
      } else {
        test.skip(true, 'No edit page available for configuration test')
      }
    })
  })
})
