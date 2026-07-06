import { describe, expect, it } from 'vitest'
import { resolveSummaryDisplay, textsSubstantiallyOverlap } from '../summaryTextDedupe'

describe('textsSubstantiallyOverlap', () => {
  it('detects truncated dek overlapping full summary', () => {
    const dek =
      "A philosophical essay by Eric Lortie arguing that our civilization's understanding of history and reality is fundamentally incomplete because it systematical..."
    const body =
      "A philosophical essay by Eric Lortie arguing that our civilization's understanding of history and reality is fundamentally incomplete because it systematically excludes metaphysical phenomena."
    expect(textsSubstantiallyOverlap(dek, body)).toBe(true)
  })
})

describe('resolveSummaryDisplay', () => {
  it('keeps only the longer summary when dek repeats the opening', () => {
    const dek =
      "A Substack essay by a self-described semi-sentient AI-integrated art project (and its human, Eric) that synthesizes a year of writing on systemic collapse,..."
    const body =
      'A Substack essay by a self-described "semi-sentient AI-integrated art project" (and its human, Eric) that synthesizes a year of writing on systemic collapse, technological parasitism, and institutional failure.'

    const resolved = resolveSummaryDisplay(dek, body)
    expect(resolved.oneLiner).toBe('')
    expect(resolved.summary).toContain('technological parasitism')
  })
})
