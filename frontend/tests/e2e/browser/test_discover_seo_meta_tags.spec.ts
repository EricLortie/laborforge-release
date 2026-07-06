import { test, expect } from '@playwright/test'

test.describe('Discover SEO (OG/Twitter)', () => {
  test('GET /discover returns initial HTML with OG/Twitter tags', async ({ page }) => {
    // Dev-only: ensure local auth bypass is enabled so we can upsert deterministic overrides.
    const statusResp = await page.request.get('/api/auth/local/status').catch(() => null)
    const statusJson = statusResp ? await statusResp.json().catch(() => ({})) : {}
    if (!statusResp || statusResp.status() !== 200 || !statusJson?.enabled) {
      test.skip(true, 'Local auth bypass is not enabled; set config/local_auth_bypass.flag and run in dev mode.')
    }

    // Start a superadmin cookie session (dev-only).
    const startResp = await page.request.post('/api/auth/local/start', { data: { mode: 'superadmin' } })
    expect(startResp.status(), await startResp.text()).toBe(200)

    const title = `E2E Discover SEO Title ${Date.now()}`
    const description = 'E2E Discover SEO Description'

    // Set an override for the discover home page subject (discover_page:0).
    const putResp = await page.request.put('/api/seo-metadata/discover_page/0/override', {
      headers: { 'X-Ecosystem-ID': '1' },
      data: {
        subject_type: 'discover_page',
        subject_id: 0,
        override_title: title,
        override_description: description,
        override_type: 'website',
        override_canonical_path: '/discover',
      },
    })
    expect(putResp.status(), await putResp.text()).toBe(200)

    // Fetch the public HTML (this should be the bot-friendly response with tags injected).
    const htmlResp = await page.request.get('/discover')
    expect(htmlResp.status(), await htmlResp.text()).toBe(200)
    const html = await htmlResp.text()

    // OpenGraph
    expect(html).toContain('<meta property="og:title"')
    expect(html).toContain(`content="${title}"`)
    expect(html).toContain('<meta property="og:description"')
    expect(html).toContain(`content="${description}"`)

    // Twitter
    expect(html).toContain('<meta name="twitter:card"')
    expect(html).toContain('<meta name="twitter:title"')
    expect(html).toContain('<meta name="twitter:description"')

    // Basic HTML title/description should be updated too.
    expect(html).toContain(`<title>${title}</title>`)
    expect(html).toContain('<meta name="description"')
  })
})


