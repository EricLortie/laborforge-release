import { describe, expect, it } from 'vitest'

import { formatFilenameAsTitle, looksLikeFilename, resolveContentTitle } from '../contentTitle'

describe('resolveContentTitle', () => {
  it('uses an editorial summary title verbatim', () => {
    expect(resolveContentTitle('Daily Report: The Lofts', 'daily-report-2026-06-22.md')).toBe(
      'Daily Report: The Lofts',
    )
  })

  it('humanizes the filename when the summary title is itself a filename', () => {
    // The summary pipeline sometimes stores the raw filename in summary.title
    // (the human title ends up in one_liner). We must not headline a "*.md" token.
    expect(resolveContentTitle('daily-report-2026-06-22.md', 'daily-report-2026-06-22.md')).toBe(
      'Daily Report 2026-06-22',
    )
  })

  it('humanizes the filename when the summary title is missing/blank', () => {
    expect(resolveContentTitle(null, 'the-church-of-earth.md')).toBe('The Church Of Earth')
    expect(resolveContentTitle(undefined, 'the-church-of-earth.md')).toBe('The Church Of Earth')
    expect(resolveContentTitle('   ', 'the-church-of-earth.md')).toBe('The Church Of Earth')
  })

  it('never returns a raw filename-with-extension', () => {
    const out = resolveContentTitle('report.pdf', 'report.pdf')
    expect(out).not.toMatch(/\.pdf$/i)
    expect(out).toBe('Report')
  })
})

describe('looksLikeFilename', () => {
  it('flags filename-shaped strings', () => {
    expect(looksLikeFilename('daily-report-2026-06-22.md')).toBe(true)
    expect(looksLikeFilename('cover.PNG')).toBe(true)
  })

  it('does not flag ordinary titles', () => {
    expect(looksLikeFilename('Daily Report: The Lofts')).toBe(false)
    expect(looksLikeFilename('Version 2.0 of the plan')).toBe(false)
  })
})

describe('formatFilenameAsTitle', () => {
  it('drops the extension and title-cases separators', () => {
    expect(formatFilenameAsTitle('the-church-of-earth.md')).toBe('The Church Of Earth')
  })

  it('keeps date / week-number hyphens intact instead of splitting them apart', () => {
    expect(formatFilenameAsTitle('daily-report-2026-06-22.md')).toBe('Daily Report 2026-06-22')
    expect(formatFilenameAsTitle('weekly-report-week-2026-24.md')).toBe('Weekly Report Week 2026-24')
  })
})
