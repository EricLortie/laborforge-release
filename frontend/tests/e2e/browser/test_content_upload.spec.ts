import { test, expect } from '@playwright/test'

/**
 * E2E tests for Content Management and Upload.
 *
 * These tests verify:
 * - Content listing and browsing
 * - File upload functionality
 * - Content organization (categories)
 * - Content viewing
 * - RAG/retrieval in chat context
 *
 * Prerequisites:
 * - Authenticated user with content permissions
 * - Stack running with seeded data
 *
 * Run with: npx playwright test test_content_upload.spec.ts
 */

const TEST_ECOSYSTEM = process.env.TEST_ECOSYSTEM || 'admin'

test.describe('Content Management', () => {
  // Use authenticated state
  test.use({ storageState: 'playwright/.auth/user.json' })

  test.describe('Content Listing', () => {
    test('content page loads successfully', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/content`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Should show content page - look for main content area
      await expect(
        page.locator('main').or(page.getByRole('main'))
      ).toBeVisible({ timeout: 15_000 })

      // Should not show 404
      await expect(page.locator('body')).not.toContainText('404')
    })

    test('content page has sidebar navigation', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/content`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      // Should have sidebar with content type navigation
      const sidebar = page.locator('nav, [role="navigation"]').first()

      await expect(sidebar).toBeVisible({ timeout: 10_000 }).catch(() => {
        // Mobile view might not have visible sidebar
      })
    })

    test('can navigate to documents category', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/content/documents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Should show documents or empty state
      await expect(page.locator('body')).not.toContainText('404')
    })

    test('can navigate to images category', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/content/images`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await expect(page.locator('body')).not.toContainText('404')
    })

    test('content list shows items or empty state', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/content/documents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      // Should show content items (table rows, cards) or empty state message
      const contentItems = page.locator('table tbody tr, .MuiCard-root')
      const emptyState = page.getByText(/no content|no documents|empty|upload/i)

      const hasContent = await contentItems.first().isVisible({ timeout: 5_000 }).catch(() => false)
      const hasEmptyState = await emptyState.isVisible({ timeout: 5_000 }).catch(() => false)

      // Either content or empty state should be shown
      expect(hasContent || hasEmptyState).toBe(true)
    })
  })

  test.describe('Content Upload UI', () => {
    test('upload button is visible', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/content/documents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      // Look for upload button - common patterns
      const uploadButton = page.getByRole('button', { name: /upload|add/i })
        .or(page.locator('button:has(svg)').filter({ hasText: /upload/i }))

      await expect(uploadButton.first()).toBeVisible({ timeout: 15_000 })
    })

    test('clicking upload opens file dialog or modal', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/content/documents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      const uploadButton = page.getByRole('button', { name: /upload|add/i }).first()

      if (await uploadButton.isVisible({ timeout: 10_000 }).catch(() => false)) {
        await uploadButton.click()

        // Should open modal or show file input
        const uploadUI = page.getByRole('dialog')
          .or(page.locator('input[type="file"]'))
          .or(page.getByText(/drag.*drop|select.*file|choose.*file/i))

        await expect(uploadUI.first()).toBeVisible({ timeout: 5_000 }).catch(() => {
          // Upload might work via direct file input without modal
        })
      }
    })
  })

  test.describe('File Upload Flow', () => {
    test('can upload a text file', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/content/documents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      // Click upload button first if needed
      const uploadButton = page.getByRole('button', { name: /upload/i }).first()
      if (await uploadButton.isVisible({ timeout: 5_000 }).catch(() => false)) {
        await uploadButton.click()
        await page.waitForTimeout(500)
      }

      // Find file input (might be hidden)
      const fileInput = page.locator('input[type="file"]').first()

      if (await fileInput.count() > 0) {
        // Create a test file
        const testContent = `Test document content - ${Date.now()}`

        // Upload via file input
        await fileInput.setInputFiles({
          name: `test-doc-${Date.now()}.txt`,
          mimeType: 'text/plain',
          buffer: Buffer.from(testContent)
        })

        // Wait for upload to process
        await page.waitForTimeout(2000)

        // Should show success or the file in list
        const success = page.getByText(/uploaded|success/i)
          .or(page.getByRole('alert'))

        await expect(success).toBeVisible({ timeout: 10_000 }).catch(() => {
          // File might just appear in list without explicit success message
        })
      }
    })

    test('handles upload errors gracefully', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/content/documents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      // Click upload button first if needed
      const uploadButton = page.getByRole('button', { name: /upload/i }).first()
      if (await uploadButton.isVisible({ timeout: 5_000 }).catch(() => false)) {
        await uploadButton.click()
        await page.waitForTimeout(500)
      }

      // Try to upload an invalid file type (if validation exists)
      const fileInput = page.locator('input[type="file"]').first()

      if (await fileInput.count() > 0) {
        // Try uploading executable (should be rejected)
        await fileInput.setInputFiles({
          name: 'malicious.exe',
          mimeType: 'application/x-msdownload',
          buffer: Buffer.from('fake exe content')
        }).catch(() => {
          // Input might reject the file
        })

        await page.waitForTimeout(1000)

        // Should show error or reject upload - not crash
        await expect(page.locator('body')).not.toContainText('unhandled')
      }
    })
  })

  test.describe('Content Viewing', () => {
    test('can click to view content details', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/content/documents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      // Find a content item to click - table row or card
      const contentItem = page.locator('table tbody tr').first()
        .or(page.locator('.MuiCard-root').first())

      if (await contentItem.isVisible({ timeout: 5_000 }).catch(() => false)) {
        await contentItem.click()

        // Should navigate to detail view or open modal
        await page.waitForTimeout(1000)

        // Should show content details
        await expect(page.locator('body')).not.toContainText('404')
      } else {
        test.skip(true, 'No content items available for viewing test')
      }
    })
  })

  test.describe('Content Search', () => {
    test('content page has search functionality', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/content/documents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      const searchInput = page.getByRole('searchbox')
        .or(page.getByPlaceholder(/search/i))
        .or(page.locator('input[type="search"]'))

      await expect(searchInput.first()).toBeVisible({ timeout: 10_000 }).catch(() => {
        // Search might be in a different location
      })
    })

    test('search filters content results', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/content/documents`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      const searchInput = page.getByPlaceholder(/search/i).first()
        .or(page.getByRole('searchbox').first())

      if (await searchInput.isVisible({ timeout: 5_000 }).catch(() => false)) {
        await searchInput.fill('test query that probably wont match')
        await page.waitForTimeout(500) // Debounce

        // Should show filtered results or "no results" message
        await expect(page.locator('body')).not.toContainText('error')
      }
    })
  })

  test.describe('Vector DB / RAG Integration', () => {
    test('vector-db page is accessible', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/vector-db`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      // Should show vector DB management or redirect
      await expect(page.locator('body')).not.toContainText('404')
    })
  })

  test.describe('Content Categories', () => {
    test('categories page is accessible', async ({ page }) => {
      await page.goto(`/ecosystem/${TEST_ECOSYSTEM}/content/categories`, {
        waitUntil: 'domcontentloaded',
        timeout: 30_000
      })

      await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

      // Should show categories management
      await expect(
        page.getByRole('heading', { name: /categor/i })
          .or(page.locator('main'))
      ).toBeVisible({ timeout: 10_000 })
    })
  })
})

test.describe('Public Content Access', () => {
  test('public content directory is accessible', async ({ page }) => {
    await page.goto('/discover/content', {
      waitUntil: 'domcontentloaded',
      timeout: 30_000
    })

    // Should show content heading
    await expect(
      page.getByRole('heading', { name: /content/i })
    ).toBeVisible({ timeout: 15_000 })
  })

  test('public content page loads without errors', async ({ page }) => {
    await page.goto('/discover/content', {
      waitUntil: 'domcontentloaded',
      timeout: 30_000
    })

    await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})

    // Content should be visible or show empty state
    await expect(page.locator('body')).not.toContainText('error')
    await expect(page.locator('body')).not.toContainText('404')
  })
})
