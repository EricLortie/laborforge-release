import { describe, expect, it } from 'vitest'
import {
  formatEntityAge,
  formatEntityAgeFromOrigin,
  resolveEntityOrigin,
} from '../entityAge'

const NOW = new Date('2026-06-17T12:00:00.000Z').getTime()

function ago(ms: number): string {
  return new Date(NOW - ms).toISOString()
}

describe('resolveEntityOrigin', () => {
  it('prefers publication_date over uploaded_at', () => {
    expect(
      resolveEntityOrigin({
        publicationDate: '2020-01-01T00:00:00.000Z',
        uploadedAt: '2026-01-01T00:00:00.000Z',
      }),
    ).toEqual({ iso: '2020-01-01T00:00:00.000Z', kind: 'published' })
  })

  it('falls back to uploaded_at then created_at', () => {
    expect(resolveEntityOrigin({ uploadedAt: '2026-01-01T00:00:00.000Z' })).toEqual({
      iso: '2026-01-01T00:00:00.000Z',
      kind: 'uploaded',
    })
    expect(resolveEntityOrigin({ createdAt: '2026-01-01T00:00:00.000Z' })).toEqual({
      iso: '2026-01-01T00:00:00.000Z',
      kind: 'created',
    })
  })

  it('returns null when no timestamps', () => {
    expect(resolveEntityOrigin({})).toBeNull()
  })
})

describe('formatEntityAge', () => {
  it('returns null for missing iso', () => {
    expect(formatEntityAge(null, { now: NOW })).toBeNull()
  })

  it('labels brand new entities', () => {
    expect(formatEntityAge(ago(30_000), { now: NOW, tone: 'entity' })).toMatchObject({
      label: 'Brand new',
      isNew: true,
    })
  })

  it('labels hours and days for entity tone', () => {
    expect(formatEntityAge(ago(3 * 60 * 60_000), { now: NOW, tone: 'entity' })?.label).toBe(
      'About 3 hours old',
    )
    expect(formatEntityAge(ago(3 * 86_400_000), { now: NOW, tone: 'entity' })?.label).toBe(
      '3 days old',
    )
  })

  it('labels weeks and months for entity tone', () => {
    expect(formatEntityAge(ago(14 * 86_400_000), { now: NOW, tone: 'entity' })?.label).toBe(
      'About 2 weeks old',
    )
    expect(formatEntityAge(ago(120 * 86_400_000), { now: NOW, tone: 'entity' })?.label).toBe(
      'About 4 months old',
    )
  })

  it('labels multi-year seeded content', () => {
    const fiveYears = 5 * 365 * 86_400_000
    expect(formatEntityAge(ago(fiveYears), { now: NOW, tone: 'entity' })?.label).toBe('5 years old')
  })

  it('uses editorial phrasing', () => {
    expect(formatEntityAge(ago(86_400_000), { now: NOW, tone: 'editorial' })?.label).toBe(
      'Published yesterday',
    )
    const fiveYears = 5 * 365 * 86_400_000
    expect(formatEntityAge(ago(fiveYears), { now: NOW, tone: 'editorial' })?.label).toBe(
      'Published 5 years ago',
    )
  })

  it('includes absolute tooltip', () => {
    const result = formatEntityAge('2020-03-08T10:00:00.000Z', { now: NOW, tone: 'entity' })
    expect(result?.absoluteTooltip).toContain('2020')
    expect(result?.absoluteTooltip).toContain('March')
  })
})

describe('formatEntityAgeFromOrigin', () => {
  it('defaults to editorial tone when publication_date is set', () => {
    const result = formatEntityAgeFromOrigin(
      {
        publicationDate: ago(400 * 86_400_000),
        uploadedAt: ago(1 * 86_400_000),
      },
      { now: NOW },
    )
    expect(result?.origin.kind).toBe('published')
    expect(result?.label).toMatch(/^Published /)
  })
})
