/**
 * @deprecated Prefer deriveBannerStatement from platformCopy for the alpha banner.
 * Kept for any legacy callers that need the first-clause trim.
 */
export function deriveGuidanceLede(statement?: string | null): string | undefined {
  const text = statement?.trim()
  if (!text) return undefined
  const firstSentence = text.split('. ')[0]
  const firstClause = firstSentence.split(/\s[—–-]\s/)[0]
  return `${firstClause.replace(/[.\s]+$/, '')}.`
}

export {
  PLATFORM_AI_DISCLOSURE,
  PLATFORM_BANNER_FALLBACK,
  PLATFORM_BANNER_FALLBACK_SHORT,
  deriveBannerStatement,
} from './platformCopy'
