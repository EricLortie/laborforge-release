import { defineConfig, devices } from '@playwright/test'

/**
 * Frontend-local Playwright config.
 *
 * Why this exists:
 * - The dev frontend container mounts only `frontend/` at `/app`
 * - Monorepo root E2E configs/tests are not visible inside that container
 *
 * Usage inside the frontend container:
 *   npx playwright test -c playwright.config.ts
 *
 * To run against the nginx stack URL from the host, set:
 *   PLAYWRIGHT_BASE_URL=https://laborforge.localhost:8081
 */
export default defineConfig({
  testDir: './tests/e2e/browser',
  // The frontend container often runs `npm install` before starting Vite, and the SPA may keep
  // long-lived connections open. Keep timeouts generous so the suite is runnable in docker.
  timeout: 120_000,
  expect: { timeout: 20_000 },
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: process.env.CI ? 1 : undefined,
  reporter: [['line']],
  use: {
    // Default to localhost for container-local runs (Vite binds to localhost, not 127.0.0.1).
    // To run against the nginx stack URL from the host, set:
    //   PLAYWRIGHT_BASE_URL=https://laborforge.localhost:8081
    baseURL: process.env.PLAYWRIGHT_BASE_URL || 'http://localhost:3000',
    navigationTimeout: 120_000,
    actionTimeout: 20_000,
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
    ignoreHTTPSErrors: true,
  },
  projects: [
    {
      name: 'chromium',
      use: {
        ...devices['Desktop Chrome'],
        // When exercising the nginx HTTPS URL (laborforge.localhost:8081), we sometimes see flaky
        // module fetches (net::ERR_FAILED) in headless Chromium. These flags are test-only and
        // do not affect the actual app.
        launchOptions:
          process.env.PLAYWRIGHT_NGINX_MODE === '1'
            ? {
                args: [
                  '--disable-http2',
                  '--disable-quic',
                  '--ignore-certificate-errors',
                ],
              }
            : undefined,
      },
    },
  ],
})


