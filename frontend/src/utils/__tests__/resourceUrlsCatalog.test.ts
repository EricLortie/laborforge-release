import { describe, expect, it } from 'vitest'

import { buildResourceUrl, buildUrlFromReference } from '../resourceUrls'

/**
 * Parity tests for the discovery-catalog branches of the canonical FE link
 * builder (Workstream A). Skills/jobs/projects resolve to absolute global
 * /discover paths and must NOT be prefixed with an ecosystem.
 */
describe('resourceUrls — discovery catalog types', () => {
  it('builds absolute /discover paths for skill/job/project', () => {
    expect(buildResourceUrl('skill', 'data-cleaner', 'admin')).toBe('/discover/skills/data-cleaner')
    expect(buildResourceUrl('job', 'daily-digest', 'admin')).toBe('/discover/jobs/daily-digest')
    expect(buildResourceUrl('project', 'LF', 'admin')).toBe('/discover/projects/LF')
  })

  it('never prefixes the ecosystem onto a catalog path', () => {
    const url = buildResourceUrl('skill', 'x', 'some-eco')
    expect(url.startsWith('/discover/')).toBe(true)
    expect(url).not.toContain('/ecosystem/')
  })

  it('returns a backend absolute /discover urlPath verbatim (no ecosystem prefix)', () => {
    const url = buildUrlFromReference(
      { type: 'skill', id: 5, displayName: 'Data Cleaner', urlPath: '/discover/skills/data-cleaner' },
      'admin',
    )
    expect(url).toBe('/discover/skills/data-cleaner')
  })

  it('leaves ecosystem-relative types unaffected', () => {
    expect(buildResourceUrl('content', 42, 'admin')).toContain('/content/42')
  })
})
