/**
 * Voice-display helpers.
 *
 * Agents store the actual voice they speak with as `agent.settings.voice`,
 * which carries an opaque provider-side ID (`voice_id`) and — when the
 * provider exposes a friendly label — `voice_name`. The label is what the
 * UI should show; the ID is an internal handle.
 *
 * In practice some agents only have `voice_id` populated (provider didn't
 * publish a name, or the agent was created before the field existed). The
 * raw ID is a 16–32 character alphanumeric blob like `IKne3meq5aSn9XLyUdCD`
 * — useless to read, and worse, it tells a visitor "the team picked this
 * because they care about it" when actually it's a random handle.
 *
 * `formatVoiceLabel` is the canonical formatter: it prefers `voice_name`,
 * falls back to a friendlier rendering of the bare ID, and never returns the
 * raw 20-character blob.
 */

export interface VoiceLike {
  voice_name?: string | null
  voice_id?: string | null
  provider?: string | null
}

export interface VoiceLabelOptions {
  /** Suffix to append when the provider is known (e.g. " (elevenlabs)"). Default true. */
  includeProvider?: boolean
  /** Text shown when both name AND id are missing. Default "Default". */
  fallback?: string
  /** Text shown when ONLY id is available. Default "Custom voice". */
  customLabel?: string
}

const DEFAULT_OPTIONS: Required<VoiceLabelOptions> = {
  includeProvider: true,
  fallback: 'Default',
  customLabel: 'Custom voice',
}

/**
 * Format an agent voice configuration for display.
 *
 *   { voice_name: "Rachel" }                       → "Rachel"
 *   { voice_name: "Rachel", provider: "elevenlabs" } → "Rachel (elevenlabs)"
 *   { voice_id: "IKne3meq5aSn9XLyUdCD" }           → "Custom voice (…UdCD)"
 *   { voice_id: "IKne3meq5aSn9XLyUdCD", provider: "elevenlabs" }
 *                                                  → "Custom voice (…UdCD · elevenlabs)"
 *   {} or undefined                                → "Default"
 */
export function formatVoiceLabel(voice: VoiceLike | undefined | null, options?: VoiceLabelOptions): string {
  const { includeProvider, fallback, customLabel } = { ...DEFAULT_OPTIONS, ...options }
  if (!voice) return fallback

  const name = (voice.voice_name ?? '').trim()
  const id = (voice.voice_id ?? '').trim()
  const provider = (voice.provider ?? '').trim()

  if (name) {
    return includeProvider && provider ? `${name} (${provider})` : name
  }

  if (id) {
    const idSuffix = idTail(id)
    const parts: string[] = []
    if (idSuffix) parts.push(`…${idSuffix}`)
    if (includeProvider && provider) parts.push(provider)
    const annotation = parts.length ? ` (${parts.join(' · ')})` : ''
    return `${customLabel}${annotation}`
  }

  return includeProvider && provider ? `${fallback} (${provider})` : fallback
}

/**
 * Last 4 characters of an ID, or null when the ID is too short to be useful.
 * 4-char suffix is enough to disambiguate without leaking the full handle.
 */
function idTail(id: string): string | null {
  if (id.length <= 4) return null
  return id.slice(-4)
}
