import { describe, expect, it } from 'vitest'
import { formatMetricDisplay } from '../platformMetrics'

describe('formatMetricDisplay', () => {
  it('formats USD with appropriate precision', () => {
    expect(formatMetricDisplay(0.0042, 'currency_usd')).toBe('$0.0042')
    expect(formatMetricDisplay(12.5, 'currency_usd')).toBe('$12.50')
    expect(formatMetricDisplay(1500, 'currency_usd')).toBe('$1.50K')
    expect(formatMetricDisplay(2_500_000, 'currency_usd')).toBe('$2.50M')
  })

  it('returns em dash for missing values', () => {
    expect(formatMetricDisplay(null, 'currency_usd')).toBe('—')
    expect(formatMetricDisplay(undefined, 'currency_usd')).toBe('—')
  })
})
