import { describe, expect, it } from 'vitest'
import { formatVoiceLabel } from '../voiceDisplay'

describe('formatVoiceLabel', () => {
  it('returns the friendly name when present', () => {
    expect(formatVoiceLabel({ voice_name: 'Rachel' })).toBe('Rachel')
  })

  it('appends the provider after the name', () => {
    expect(formatVoiceLabel({ voice_name: 'Rachel', provider: 'elevenlabs' })).toBe('Rachel (elevenlabs)')
  })

  it('honours includeProvider=false', () => {
    expect(formatVoiceLabel({ voice_name: 'Rachel', provider: 'elevenlabs' }, { includeProvider: false })).toBe('Rachel')
  })

  it('replaces the raw id with a Custom voice label + 4-char tail', () => {
    expect(formatVoiceLabel({ voice_id: 'IKne3meq5aSn9XLyUdCD' })).toBe('Custom voice (…UdCD)')
  })

  it('adds provider after the id-tail when present', () => {
    expect(formatVoiceLabel({ voice_id: 'IKne3meq5aSn9XLyUdCD', provider: 'elevenlabs' })).toBe(
      'Custom voice (…UdCD · elevenlabs)',
    )
  })

  it('omits the id-tail when the id is too short', () => {
    expect(formatVoiceLabel({ voice_id: 'abc' })).toBe('Custom voice')
  })

  it('falls back to Default when nothing is set', () => {
    expect(formatVoiceLabel({})).toBe('Default')
    expect(formatVoiceLabel(null)).toBe('Default')
    expect(formatVoiceLabel(undefined)).toBe('Default')
  })

  it('honours custom fallback / customLabel options', () => {
    expect(formatVoiceLabel({}, { fallback: 'No voice' })).toBe('No voice')
    expect(formatVoiceLabel({ voice_id: 'abcdef1234' }, { customLabel: 'Provider voice' })).toBe(
      'Provider voice (…1234)',
    )
  })

  it('treats whitespace-only name/id as absent', () => {
    expect(formatVoiceLabel({ voice_name: '   ', voice_id: 'IKne3meq5aSn9XLyUdCD' })).toBe(
      'Custom voice (…UdCD)',
    )
    expect(formatVoiceLabel({ voice_name: '   ', voice_id: '   ' })).toBe('Default')
  })
})
