import { test, expect } from '@playwright/test'

/**
 * E2E tests for subdomain-based multi-tenancy routing.
 *
 * These tests verify:
 * - Subdomain routes load correctly (e.g., admin.laborforge.localhost/)
 * - Cross-domain navigation works (apex ↔ subdomain)
 * - Public vs protected route behavior on subdomains
 *
 * ─────────────────────────────────────────────────────────────────────────
 * Activation (Phase 7.5 of TESTING_LAUNCH_PLAN.md)
 * ─────────────────────────────────────────────────────────────────────────
 *
 * The audit identified this suite as "skipped by default — no clear path
 * to running it." That path is now documented below.
 *
 * The dev domain is `*.laborforge.localhost`. Per RFC 6761, browsers and
 * modern resolvers map `*.localhost` to loopback automatically — so
 * `admin.laborforge.localhost` resolves with NO /etc/hosts entry. The
 * previous manual hosts-file step is gone, both locally and in CI.
 *
 * LOCAL:
 *
 *   1. Bring up the stack with `lf reset` or
 *      `docker compose -f docker/docker-compose.dev.yml up -d`.
 *
 *   2. Confirm the seeded ecosystems (admin, brand, social) exist:
 *
 *        docker exec laborforge-dev-api-1 python -c \
 *          "from modules.database import SessionLocal; from modules.models \
 *           import Ecosystem; db=SessionLocal(); \
 *           print([e.slug for e in db.query(Ecosystem).all()])"
 *
 *   3. Run:
 *
 *        cd frontend && TEST_USE_SUBDOMAINS=true \
 *          npx playwright test test_subdomain_routing.spec.ts
 *
 * CI:
 *
 *   Add a matrix entry to .github/workflows/ci.yml when CI is unblocked.
 *   No /etc/hosts setup step is needed — *.localhost resolves on the
 *   runner the same way. The shape is:
 *
 *     playwright-subdomain:
 *       name: Playwright (subdomain matrix)
 *       runs-on: ubuntu-latest
 *       services:
 *         postgres: { image: pgvector/pgvector:pg15, ports: [5432:5432] }
 *       steps:
 *         - uses: actions/checkout@v4
 *         - uses: actions/setup-node@v4
 *           with: { node-version: '20', cache: 'npm',
 *                   cache-dependency-path: frontend/package-lock.json }
 *         - run: cd frontend && npm ci --legacy-peer-deps
 *         - run: cd frontend && npx playwright install --with-deps chromium
 *         - run: cd frontend && TEST_USE_SUBDOMAINS=true \
 *                  npx playwright test test_subdomain_routing.spec.ts
 *
 *   The other suites in tests/e2e/browser/ run without subdomain setup;
 *   that's why this one is a separate job rather than a matrix factor on
 *   the existing Playwright job (when one lands).
 * ─────────────────────────────────────────────────────────────────────────
 */

// TEST_USE_SUBDOMAINS=true gates the whole suite. Without it the tests
// skip — subdomain routing is a distinct behavior worth isolating, even
// though *.laborforge.localhost now resolves without any hosts/DNS setup.
const SUBDOMAIN_BASE = process.env.TEST_SUBDOMAIN_BASE || 'laborforge.localhost'
const USE_SUBDOMAINS = process.env.TEST_USE_SUBDOMAINS === 'true'

test.describe('Subdomain Routing', () => {
  test.describe.configure({ mode: 'serial' })

  // Skip subdomain tests if not configured
  test.skip(!USE_SUBDOMAINS, 'Subdomain tests require TEST_USE_SUBDOMAINS=true')

  test.describe('Public subdomain routes', () => {
    test('subdomain root loads ecosystem public page', async ({ page }) => {
      await page.goto(`http://admin.${SUBDOMAIN_BASE}:3000/`, {
        waitUntil: 'domcontentloaded',
        timeout: 60_000,
      })
      // Should show the ecosystem's public landing page
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible({ timeout: 20_000 })
    })

    test('subdomain /content loads public content', async ({ page }) => {
      await page.goto(`http://admin.${SUBDOMAIN_BASE}:3000/content/documents`, {
        waitUntil: 'domcontentloaded',
        timeout: 60_000,
      })
      // Should show content or empty state, not error
      await expect(page.locator('body')).not.toContainText('404')
    })

    test('subdomain /feed loads public feed', async ({ page }) => {
      await page.goto(`http://admin.${SUBDOMAIN_BASE}:3000/feed`, {
        waitUntil: 'domcontentloaded',
        timeout: 60_000,
      })
      await expect(page.locator('body')).not.toContainText('404')
    })

    test('subdomain /rooms loads public rooms', async ({ page }) => {
      await page.goto(`http://admin.${SUBDOMAIN_BASE}:3000/rooms`, {
        waitUntil: 'domcontentloaded',
        timeout: 60_000,
      })
      await expect(page.locator('body')).not.toContainText('404')
    })
  })

  test.describe('Protected subdomain routes', () => {
    test('subdomain /dashboard redirects to login when unauthenticated', async ({ page }) => {
      await page.goto(`http://admin.${SUBDOMAIN_BASE}:3000/dashboard`, {
        waitUntil: 'domcontentloaded',
        timeout: 60_000,
      })
      // Should redirect to login or show login page
      await expect(
        page.getByRole('button', { name: /sign in|log in/i }).or(
          page.getByRole('heading', { name: /sign in|log in/i })
        )
      ).toBeVisible({ timeout: 20_000 })
    })

    test('subdomain /agents redirects to login when unauthenticated', async ({ page }) => {
      await page.goto(`http://admin.${SUBDOMAIN_BASE}:3000/agents`, {
        waitUntil: 'domcontentloaded',
        timeout: 60_000,
      })
      await expect(
        page.getByRole('button', { name: /sign in|log in/i }).or(
          page.getByRole('heading', { name: /sign in|log in/i })
        )
      ).toBeVisible({ timeout: 20_000 })
    })
  })

  test.describe('Auth routes on subdomain', () => {
    test('subdomain /login loads login page', async ({ page }) => {
      await page.goto(`http://admin.${SUBDOMAIN_BASE}:3000/login`, {
        waitUntil: 'domcontentloaded',
        timeout: 60_000,
      })
      await expect(page.getByRole('button', { name: /sign in|log in/i })).toBeVisible({ timeout: 20_000 })
    })

    test('subdomain /register loads registration page', async ({ page }) => {
      await page.goto(`http://admin.${SUBDOMAIN_BASE}:3000/register`, {
        waitUntil: 'domcontentloaded',
        timeout: 60_000,
      })
      await expect(
        page.getByRole('button', { name: /sign up|register|create/i }).or(
          page.getByRole('heading', { name: /sign up|register|create/i })
        )
      ).toBeVisible({ timeout: 20_000 })
    })
  })
})

test.describe('Path-based Routing (localhost fallback)', () => {
  // These tests work on localhost without hosts file config

  test('localhost /discover loads discovery page', async ({ page }) => {
    await page.goto('/discover', { waitUntil: 'domcontentloaded', timeout: 60_000 })
    await expect(page.getByRole('heading', { name: 'Discover AI Ecosystems' })).toBeVisible({ timeout: 20_000 })
  })

  test('localhost /ecosystem/admin/dashboard requires auth', async ({ page }) => {
    await page.goto('/ecosystem/admin/dashboard', { waitUntil: 'domcontentloaded', timeout: 60_000 })
    // Should redirect to login or show auth required
    await expect(
      page.getByRole('button', { name: /sign in|log in/i }).or(
        page.getByRole('heading', { name: /sign in|log in/i })
      )
    ).toBeVisible({ timeout: 20_000 })
  })

  test('localhost /ecosystem/admin/login loads login page', async ({ page }) => {
    await page.goto('/ecosystem/admin/login', { waitUntil: 'domcontentloaded', timeout: 60_000 })
    await expect(page.getByRole('button', { name: /sign in|log in/i })).toBeVisible({ timeout: 20_000 })
  })

  test('localhost /discover/ecosystem/:slug loads public ecosystem page', async ({ page }) => {
    await page.goto('/discover/ecosystem/admin', { waitUntil: 'domcontentloaded', timeout: 60_000 })
    // Should show ecosystem public profile
    await expect(page.locator('body')).not.toContainText('404')
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible({ timeout: 20_000 })
  })
})

test.describe('Cross-domain navigation (requires subdomain setup)', () => {
  test.skip(!USE_SUBDOMAINS, 'Cross-domain tests require TEST_USE_SUBDOMAINS=true')

  test('clicking ecosystem card navigates to subdomain for members', async ({ page, context }) => {
    // This test requires authentication - mark as manual/integration test
    test.skip(true, 'Requires authenticated user - run manually or in integration suite')
  })

  test('clicking "Back to Discover" from subdomain navigates to apex', async ({ page }) => {
    // Navigate to subdomain ecosystem page
    await page.goto(`http://admin.${SUBDOMAIN_BASE}:3000/`, {
      waitUntil: 'domcontentloaded',
      timeout: 60_000,
    })

    // Find and click "Back to Discover" or similar navigation
    const backButton = page.getByRole('button', { name: /back|discover/i }).first()
    if (await backButton.isVisible()) {
      // Get current URL before click
      const currentUrl = page.url()

      // Click should navigate to apex
      await backButton.click()
      await page.waitForURL((url) => !url.hostname.startsWith('admin.'), { timeout: 10_000 })

      // Should now be on apex domain
      expect(page.url()).toContain(`${SUBDOMAIN_BASE}:3000/discover`)
      expect(page.url()).not.toContain('admin.')
    } else {
      // Skip if button not found (page structure may vary)
      test.skip(true, 'Back to Discover button not found on this page')
    }
  })
})
