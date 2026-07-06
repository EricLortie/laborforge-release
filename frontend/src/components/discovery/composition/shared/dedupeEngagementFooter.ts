/**
 * Dedupe engagement footer when the same signal already appears in the signal line.
 */
export function dedupeEngagementFooter(input: {
  compact: boolean
  surface: string
  signalLine: string | null
  engagementLine: string | null
  hasEngagementNumbers: boolean
}): boolean {
  const { compact, surface, signalLine, engagementLine, hasEngagementNumbers } = input
  if (!hasEngagementNumbers) return false
  if (compact && surface === 'landing' && engagementLine && signalLine === engagementLine) {
    return false
  }
  return true
}
