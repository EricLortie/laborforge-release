import { describe, it, expect } from 'vitest'
import { donateHrefForDegradation } from '../SitewideNoticeBanner'

describe('donateHrefForDegradation', () => {
  it('routes an ecosystem-scoped money degradation to that ecosystem donate page', () => {
    expect(donateHrefForDegradation('ecosystem', 'hipster-energy')).toBe(
      '/discover/hipster-energy/insert-tokens',
    )
  })

  it('routes a platform-scoped degradation to the platform donate page', () => {
    expect(donateHrefForDegradation('platform', null)).toBe('/insert-tokens-to-continue')
  })

  it('falls back to the platform donate page when an ecosystem scope has no slug', () => {
    expect(donateHrefForDegradation('ecosystem', undefined)).toBe('/insert-tokens-to-continue')
    expect(donateHrefForDegradation('ecosystem', '')).toBe('/insert-tokens-to-continue')
  })

  it('defaults to the platform donate page for provider/unknown scope', () => {
    expect(donateHrefForDegradation('provider', 'x')).toBe('/insert-tokens-to-continue')
    expect(donateHrefForDegradation(undefined, undefined)).toBe('/insert-tokens-to-continue')
  })
})
