import { describe, expect, it } from 'vitest'

import {
  DATE_RANGE_PRESETS,
  isoDaysAgo,
  presetDays,
  presetForLowerBound,
  presetLowerBound,
} from '../dateRangePresets'

const NOW = new Date('2026-06-18T15:30:00.000Z')

describe('presetDays', () => {
  it('returns the window length for known tokens', () => {
    expect(presetDays('7d')).toBe(7)
    expect(presetDays('30d')).toBe(30)
    expect(presetDays('90d')).toBe(90)
  })

  it('returns null for all-time / unknown tokens', () => {
    expect(presetDays('')).toBeNull()
    expect(presetDays('bogus')).toBeNull()
  })
})

describe('presetLowerBound', () => {
  it('maps a token to its UTC lower-bound date', () => {
    expect(presetLowerBound('7d', NOW)).toBe('2026-06-11')
    expect(presetLowerBound('30d', NOW)).toBe('2026-05-19')
  })

  it('is undefined for all-time / unknown tokens', () => {
    expect(presetLowerBound('', NOW)).toBeUndefined()
    expect(presetLowerBound('nope', NOW)).toBeUndefined()
  })
})

describe('presetForLowerBound (reverse map for highlight)', () => {
  it('round-trips every bounded preset', () => {
    for (const preset of DATE_RANGE_PRESETS) {
      if (preset.days === null) continue
      const bound = presetLowerBound(preset.value, NOW)
      expect(presetForLowerBound(bound, NOW)).toBe(preset.value)
    }
  })

  it('tolerates a full ISO datetime, not just a date', () => {
    expect(presetForLowerBound('2026-06-11T00:00:00.000Z', NOW)).toBe('7d')
  })

  it('returns "" for an undefined bound (all time)', () => {
    expect(presetForLowerBound(undefined, NOW)).toBe('')
  })

  it('returns "" for a custom date matching no preset', () => {
    expect(presetForLowerBound('2026-06-13', NOW)).toBe('')
  })
})

describe('isoDaysAgo', () => {
  it('returns the UTC date N days before now, date-only', () => {
    expect(isoDaysAgo(7, NOW)).toBe('2026-06-11')
    expect(isoDaysAgo(1, NOW)).not.toContain('T')
  })
})
