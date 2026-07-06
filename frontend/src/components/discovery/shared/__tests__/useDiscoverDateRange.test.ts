import { describe, expect, it } from 'vitest'

import {
  DATE_RANGE_PRESETS,
  dateRangeApiParams,
  isoDaysAgo,
} from '../useDiscoverDateRange'

// A fixed "now" so the relative date math is deterministic.
const NOW = new Date('2026-06-18T15:30:00.000Z')

describe('isoDaysAgo', () => {
  it('returns the UTC date N days before now', () => {
    expect(isoDaysAgo(7, NOW)).toBe('2026-06-11')
    expect(isoDaysAgo(30, NOW)).toBe('2026-05-19')
    expect(isoDaysAgo(90, NOW)).toBe('2026-03-20')
  })

  it('crosses month and year boundaries', () => {
    expect(isoDaysAgo(20, new Date('2026-01-05T00:00:00.000Z'))).toBe('2025-12-16')
  })

  it('drops the time component (date only)', () => {
    expect(isoDaysAgo(1, NOW)).toBe('2026-06-17')
    expect(isoDaysAgo(1, NOW)).not.toContain('T')
  })
})

describe('dateRangeApiParams', () => {
  it('maps known preset tokens to a lower bound only', () => {
    expect(dateRangeApiParams('7d', NOW)).toEqual({ date_from: '2026-06-11' })
    expect(dateRangeApiParams('30d', NOW)).toEqual({ date_from: '2026-05-19' })
    expect(dateRangeApiParams('90d', NOW)).toEqual({ date_from: '2026-03-20' })
  })

  it('never sets an upper bound for presets (reserved for custom range)', () => {
    expect(dateRangeApiParams('7d', NOW).date_to).toBeUndefined()
  })

  it('treats empty / unknown tokens as all-time (no bounds)', () => {
    expect(dateRangeApiParams('', NOW)).toEqual({})
    expect(dateRangeApiParams('bogus', NOW)).toEqual({})
    expect(dateRangeApiParams('1y', NOW)).toEqual({})
  })
})

describe('DATE_RANGE_PRESETS', () => {
  it('leads with the all-time base state and carries the bounded windows', () => {
    expect(DATE_RANGE_PRESETS[0]).toEqual({ value: '', label: 'All time', days: null })
    expect(DATE_RANGE_PRESETS.map((p) => p.value)).toEqual(['', '7d', '30d', '90d'])
  })

  it('every bounded preset round-trips through dateRangeApiParams', () => {
    for (const preset of DATE_RANGE_PRESETS) {
      const params = dateRangeApiParams(preset.value, NOW)
      if (preset.days === null) {
        expect(params).toEqual({})
      } else {
        expect(params.date_from).toBe(isoDaysAgo(preset.days, NOW))
      }
    }
  })
})
