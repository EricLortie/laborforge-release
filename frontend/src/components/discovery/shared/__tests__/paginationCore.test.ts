import { describe, expect, it } from 'vitest'

import {
  clampPage,
  pageToSkip,
  paginationFrom,
  skipToPage,
  totalPagesOf,
} from '../paginationCore'

describe('pageToSkip / skipToPage', () => {
  it('round-trips page → skip → page', () => {
    for (const page of [0, 1, 2, 7]) {
      expect(skipToPage(pageToSkip(page, 30), 30)).toBe(page)
    }
  })

  it('pageToSkip multiplies page by pageSize', () => {
    expect(pageToSkip(0, 30)).toBe(0)
    expect(pageToSkip(3, 30)).toBe(90)
  })

  it('skipToPage floors a mid-page offset to its page', () => {
    expect(skipToPage(0, 30)).toBe(0)
    expect(skipToPage(29, 30)).toBe(0)
    expect(skipToPage(30, 30)).toBe(1)
    expect(skipToPage(61, 30)).toBe(2)
  })

  it('guards against non-positive pageSize and negative inputs', () => {
    expect(pageToSkip(-2, 30)).toBe(0)
    expect(pageToSkip(2, 0)).toBe(0)
    expect(skipToPage(-5, 30)).toBe(0)
    expect(skipToPage(30, 0)).toBe(0)
  })
})

describe('totalPagesOf', () => {
  it('is 0 for an empty result set', () => {
    expect(totalPagesOf(0, 30)).toBe(0)
  })

  it('handles exact multiples and remainders', () => {
    expect(totalPagesOf(30, 30)).toBe(1)
    expect(totalPagesOf(60, 30)).toBe(2)
    expect(totalPagesOf(61, 30)).toBe(3)
    expect(totalPagesOf(1, 30)).toBe(1)
  })

  it('guards against non-positive pageSize', () => {
    expect(totalPagesOf(100, 0)).toBe(0)
  })
})

describe('clampPage', () => {
  it('keeps an in-range page', () => {
    expect(clampPage(1, 3)).toBe(1)
  })

  it('clamps a page past the end (e.g. results shrank under it)', () => {
    expect(clampPage(5, 2)).toBe(1)
  })

  it('clamps to 0 when there are no pages or negative input', () => {
    expect(clampPage(3, 0)).toBe(0)
    expect(clampPage(-1, 3)).toBe(0)
  })
})

describe('paginationFrom', () => {
  it('derives total + totalPages from a response', () => {
    expect(paginationFrom({ total: 61 }, 30)).toEqual({ total: 61, totalPages: 3 })
  })

  it('treats undefined (loading) as zero', () => {
    expect(paginationFrom(undefined, 30)).toEqual({ total: 0, totalPages: 0 })
  })
})
