/** Normalize whitespace for paragraph / overlap comparison. */
export function normalizeParagraphForDedupe(text: string): string {
  return text.replace(/\s+/g, ' ').trim().toLowerCase()
}

/** Strip trailing ellipsis markers from truncated dek lines. */
export function stripTrailingEllipsis(text: string): string {
  return text.replace(/\s*(\.{3}|…)\s*$/u, '').trim()
}

/** Collapse consecutive duplicate paragraphs (exact match after normalization). */
export function dedupeRepeatedParagraphs(text: string): string {
  if (!text.trim()) return text.trim()
  const blocks = text.split(/\n\s*\n/).map((b) => b.trim()).filter(Boolean)
  if (blocks.length <= 1) return text.trim()

  const out: string[] = []
  let prevNorm = ''
  for (const block of blocks) {
    const norm = normalizeParagraphForDedupe(block)
    if (norm && norm === prevNorm) continue
    prevNorm = norm
    out.push(block)
  }
  return out.join('\n\n')
}

function normalizeForOverlap(text: string): string {
  return normalizeParagraphForDedupe(stripTrailingEllipsis(text))
    .replace(/["'`]/g, '')
    .replace(/[^\p{L}\p{N}\s]/gu, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

function sharedWordPrefixCount(a: string, b: string): number {
  const wordsA = normalizeForOverlap(a).split(' ').filter(Boolean)
  const wordsB = normalizeForOverlap(b).split(' ').filter(Boolean)
  let count = 0
  while (
    count < wordsA.length &&
    count < wordsB.length &&
    wordsA[count] === wordsB[count]
  ) {
    count += 1
  }
  return count
}

/**
 * True when two blurbs are the same opening (e.g. truncated one_liner + full summary).
 */
export function textsSubstantiallyOverlap(a: string, b: string): boolean {
  const na = normalizeForOverlap(a)
  const nb = normalizeForOverlap(b)
  if (!na || !nb) return false
  if (na === nb) return true

  const shorter = na.length <= nb.length ? na : nb
  const longer = na.length <= nb.length ? nb : na
  if (longer.startsWith(shorter)) return true

  const window = Math.min(shorter.length, 120)
  if (window >= 48 && shorter.slice(0, window) === longer.slice(0, window)) return true

  // Truncated dek often matches the first sentence even when punctuation differs.
  return sharedWordPrefixCount(a, b) >= 8
}

export interface ResolvedSummaryDisplay {
  oneLiner: string
  summary: string
}

/**
 * Pick non-redundant one-liner + summary pair for card previews.
 */
export function resolveSummaryDisplay(
  oneLiner: string | null | undefined,
  summary: string | null | undefined,
): ResolvedSummaryDisplay {
  let cleanOneLiner = oneLiner?.trim() || ''
  let cleanSummary = dedupeRepeatedParagraphs(summary?.trim() || '')

  if (cleanOneLiner && cleanSummary && textsSubstantiallyOverlap(cleanOneLiner, cleanSummary)) {
    if (cleanSummary.length >= cleanOneLiner.length) {
      cleanOneLiner = ''
    } else {
      cleanSummary = cleanOneLiner
      cleanOneLiner = ''
    }
  }

  if (cleanSummary && cleanOneLiner) {
    const oneCore = stripTrailingEllipsis(cleanOneLiner)
    const summaryLower = cleanSummary.toLowerCase()
    const oneLower = oneCore.toLowerCase()
    if (summaryLower.startsWith(oneLower)) {
      cleanSummary = cleanSummary.slice(oneCore.length).trimStart()
      cleanSummary = dedupeRepeatedParagraphs(cleanSummary)
    } else if (textsSubstantiallyOverlap(cleanOneLiner, cleanSummary)) {
      cleanOneLiner = ''
    }
  }

  if (
    cleanSummary &&
    cleanOneLiner &&
    normalizeParagraphForDedupe(cleanSummary) === normalizeParagraphForDedupe(cleanOneLiner)
  ) {
    cleanSummary = ''
  }

  return { oneLiner: cleanOneLiner, summary: cleanSummary }
}
