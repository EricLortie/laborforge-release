/**
 * Resolve the visitor-facing hero blurb for public ecosystem profiles.
 *
 * Precedence: real AI summary → discoverability public_description → full
 * description. Reserved summarizer placeholders are skipped so operators
 * never see queue state above the fold.
 */

export const SUMMARIZATION_RESERVED_TEXT =
  'Summarization has been reserved and is waiting for the Summarizer workflow.'

export const SUMMARIZATION_RESERVED_TAG = 'summarization-reserved'

export interface EcosystemSummaryLike {
  has_summary?: boolean
  summary?: string | null
  confidence?: number | null
  tags?: string[] | null
}

export interface ResolveEcosystemHeroBlurbInput {
  description?: string | null
  publicDescription?: string | null
  summary?: EcosystemSummaryLike | null
}

export function isReservedEcosystemSummary(summary?: EcosystemSummaryLike | null): boolean {
  if (!summary?.has_summary) return false

  const text = (summary.summary || '').trim()
  if (!text) return false
  if (text === SUMMARIZATION_RESERVED_TEXT) return true
  if (text.toLowerCase().includes('waiting for the summarizer')) return true

  const tags = summary.tags || []
  if ((summary.confidence ?? 0) === 0 && tags.includes(SUMMARIZATION_RESERVED_TAG)) {
    return true
  }

  return false
}

/** Remove reserved summarizer queue copy from any text field. */
export function stripReservedSummarizationText(text?: string | null): string {
  const trimmed = (text || '').trim()
  if (!trimmed) return ''
  if (trimmed === SUMMARIZATION_RESERVED_TEXT) return ''
  if (trimmed.toLowerCase().includes('waiting for the summarizer')) return ''
  return trimmed
}

export function resolveEcosystemHeroBlurb(input: ResolveEcosystemHeroBlurbInput): string {
  const publicDescription = stripReservedSummarizationText(input.publicDescription)
  const description = stripReservedSummarizationText(input.description)

  if (input.summary?.has_summary && !isReservedEcosystemSummary(input.summary)) {
    const summaryText = stripReservedSummarizationText(input.summary.summary)
    if (summaryText) return summaryText
  }

  if (publicDescription) return publicDescription
  if (description) return description
  return ''
}
