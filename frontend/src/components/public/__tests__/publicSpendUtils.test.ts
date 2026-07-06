import { describe, expect, it } from 'vitest'
import {
  formatTrackedSpend24h,
  isPublicCostAvailable,
  publicSpendHelperText,
} from '../publicSpendUtils'
import type { CostMetrics } from '../../../types/platformMetrics'

describe('publicSpendUtils', () => {
  it('treats unavailable costs as not public', () => {
    expect(isPublicCostAvailable({ available: false } as CostMetrics)).toBe(false)
    expect(isPublicCostAvailable(undefined)).toBe(false)
  })

  it('formats tracked spend when available', () => {
    const costs: CostMetrics = {
      available: true,
      trackedUsd24h: 1.5,
      trackedUsd7d: 9.25,
      recordCount24h: 42,
    }
    expect(formatTrackedSpend24h(costs)).toBe('$1.50')
    expect(publicSpendHelperText(costs)).toContain('$9.25')
    expect(publicSpendHelperText(costs)).toContain('42')
  })
})
