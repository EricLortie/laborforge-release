import { describe, expect, it } from 'vitest'
import { formatMetricCount, formatNumber } from './formatters'

describe('formatNumber', () => {
  it('returns 0 for null/undefined (zero IS data)', () => {
    expect(formatNumber(null)).toBe('0')
    expect(formatNumber(undefined)).toBe('0')
  })

  it('formats positive numbers with thousands separators', () => {
    expect(formatNumber(1234567)).toBe('1,234,567')
  })

  it('keeps a real zero visible', () => {
    expect(formatNumber(0)).toBe('0')
  })
})

describe('formatMetricCount', () => {
  // The dash is U+2014 (em-dash) per the helper definition.
  const EM_DASH = '—'

  it('renders em-dash for the empty state', () => {
    expect(formatMetricCount(0)).toBe(EM_DASH)
    expect(formatMetricCount(null)).toBe(EM_DASH)
    expect(formatMetricCount(undefined)).toBe(EM_DASH)
  })

  it('formats positive numbers with thousands separators', () => {
    expect(formatMetricCount(1234567)).toBe('1,234,567')
  })

  it('formats negative numbers (unlikely but supported)', () => {
    expect(formatMetricCount(-5)).toBe('-5')
  })
})
