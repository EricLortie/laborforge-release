import { describe, expect, it } from 'vitest'

import {
  PLATFORM_BANNER_FALLBACK,
  deriveBannerStatement,
} from '../platformCopy'

const SEEDED =
  "This is a self-funded, AI-integrated art project. Don't expect megacorp performance on a mom's basement budget."

const LEGACY_LONG =
  'LaborForge is a public alpha and an art project about autonomous AI ecosystems — ' +
  'built and largely run by AI agents, out in the open. ' +
  "Don't expect megacorp performance on a mom's-basement budget: it runs on a shoestring, " +
  'it will be rough, and it will sometimes break in public.'

describe('deriveBannerStatement', () => {
  it('prefers the basement-budget line from a two-sentence statement', () => {
    expect(deriveBannerStatement(SEEDED)).toBe(
      "Don't expect megacorp performance on a mom's basement budget.",
    )
  })

  it('extracts the budget line from a legacy long statement', () => {
    expect(deriveBannerStatement(LEGACY_LONG)).toMatch(/Don't expect megacorp/i)
  })

  it('returns short statements whole when no budget clause is found', () => {
    expect(deriveBannerStatement('A short art-project note.')).toBe(
      'A short art-project note.',
    )
  })

  it('returns undefined for empty input', () => {
    expect(deriveBannerStatement(undefined)).toBeUndefined()
    expect(deriveBannerStatement(null)).toBeUndefined()
    expect(deriveBannerStatement('   ')).toBeUndefined()
  })
})

describe('PLATFORM_BANNER_FALLBACK', () => {
  it('includes the self-funded and basement-budget framing', () => {
    expect(PLATFORM_BANNER_FALLBACK).toMatch(/self-funded/i)
    expect(PLATFORM_BANNER_FALLBACK).toMatch(/basement budget/i)
  })
})
