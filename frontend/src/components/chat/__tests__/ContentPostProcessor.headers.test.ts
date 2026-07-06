import { describe, expect, it } from 'vitest'

import { processContent } from '../ContentPostProcessor'

/**
 * Header-depth clamp: CommonMark caps ATX headings at 6 `#`. Content sometimes
 * goes deeper (the Hipster Energy "Vibron" article uses 7), which would render
 * as a literal "####### …" line. The clamp turns 7+ into h6.
 */
describe('ContentPostProcessor — header depth clamp', () => {
  it('clamps a 7-hash header to h6', () => {
    const out = processContent('####### Heisenberg Uncertainty Principle\n\nbody')
    expect(out).toMatch(/^###### Heisenberg Uncertainty Principle/m)
    expect(out).not.toContain('#######')
  })

  it('clamps 8+ hashes to h6 too', () => {
    const out = processContent('######## Deeper\n\nbody')
    expect(out).toMatch(/^###### Deeper/m)
    expect(out).not.toMatch(/#######/)
  })

  it('leaves h5 and h6 headers unchanged', () => {
    const out = processContent('###### Six heading\n\n##### Five heading')
    expect(out).toContain('###### Six heading')
    expect(out).toContain('##### Five heading')
  })

  it('does not clamp a 7-hash line inside a fenced code block', () => {
    const out = processContent('```\n####### not a header\n```')
    expect(out).toContain('####### not a header')
  })
})
