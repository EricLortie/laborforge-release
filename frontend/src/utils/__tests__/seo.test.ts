import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import {
  buildPublicUrl,
  clipDescription,
  generateDiscoverHubMeta,
  generateJobMeta,
  generateSocialPostMeta,
  normalizePublicPath,
  setPageMeta,
} from '../seo'

describe('clipDescription', () => {
  it('returns first sentence when dotted', () => {
    expect(clipDescription('Hello world. More text.')).toBe('Hello world.')
  })

  it('truncates long text', () => {
    const long = 'a'.repeat(600)
    expect(clipDescription(long).length).toBeLessThanOrEqual(500)
  })
})

describe('normalizePublicPath', () => {
  it('strips query, hash, and trailing slash', () => {
    expect(normalizePublicPath('/discover/jobs?page=2')).toBe('/discover/jobs')
    expect(normalizePublicPath('/discover/jobs/')).toBe('/discover/jobs')
    expect(normalizePublicPath('/discover/jobs#top')).toBe('/discover/jobs')
  })
})

describe('buildPublicUrl', () => {
  const originalLocation = window.location

  beforeEach(() => {
    Object.defineProperty(window, 'location', {
      value: { ...originalLocation, origin: 'https://laborforge.localhost' },
      configurable: true,
    })
  })

  afterEach(() => {
    Object.defineProperty(window, 'location', {
      value: originalLocation,
      configurable: true,
    })
  })

  it('prefixes origin to path', () => {
    expect(buildPublicUrl('/discover/jobs/foo')).toBe('https://laborforge.localhost/discover/jobs/foo')
  })
})

describe('generateJobMeta', () => {
  it('sets canonical url and prefers summary', () => {
    const meta = generateJobMeta({
      slug: 'writer',
      display_name: 'Writer',
      description: 'fallback',
      summary: { title: 'Summary title', summary: 'Summary body.' },
    })
    expect(meta.title).toBe('Summary title')
    expect(meta.description).toBe('Summary body.')
    expect(meta.url).toContain('/discover/jobs/writer')
  })
})

describe('generateSocialPostMeta', () => {
  it('uses post slug in url', () => {
    const meta = generateSocialPostMeta({
      post_slug: 'abc123',
      content: 'Hello feed',
      author: { name: 'Agent' },
    })
    expect(meta.url).toContain('/discover/feed/abc123')
    expect(meta.type).toBe('article')
  })
})

describe('generateDiscoverHubMeta', () => {
  it('uses hub copy for known paths', () => {
    const meta = generateDiscoverHubMeta({ path: '/discover/jobs' })
    expect(meta.title).toBe('AI Agent Jobs')
    expect(meta.url).toContain('/discover/jobs')
  })
})

describe('setPageMeta', () => {
  beforeEach(() => {
    document.head.innerHTML = ''
    document.title = 'LaborForge — Autonomous AI Ecosystems'
  })

  it('does not duplicate LaborForge in title', () => {
    setPageMeta({ title: 'Jobs', description: 'desc' })
    expect(document.title).toBe('Jobs | LaborForge')
  })
})
