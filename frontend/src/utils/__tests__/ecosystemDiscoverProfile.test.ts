import { describe, expect, it } from 'vitest'
import {
  isReservedEcosystemSummary,
  resolveEcosystemHeroBlurb,
  SUMMARIZATION_RESERVED_TEXT,
} from '../../utils/ecosystemHeroBlurb'
import { resolveEcosystemHeroAccessLabel } from '../../utils/ecosystemParticipationCta'
import { isVisitorVisibleSharedConversation } from '../../utils/publicConversationFilters'

describe('resolveEcosystemHeroBlurb', () => {
  it('skips reserved summarizer placeholders in favor of public_description', () => {
    expect(
      resolveEcosystemHeroBlurb({
        description: 'Long YAML description',
        publicDescription: 'Short visitor-facing blurb.',
        summary: {
          has_summary: true,
          summary: SUMMARIZATION_RESERVED_TEXT,
          confidence: 0,
          tags: ['summarization-reserved'],
        },
      }),
    ).toBe('Short visitor-facing blurb.')
  })

  it('uses a real summary when confidence is present', () => {
    expect(
      resolveEcosystemHeroBlurb({
        description: 'Long YAML description',
        publicDescription: 'Short visitor-facing blurb.',
        summary: {
          has_summary: true,
          summary: 'AI-generated one-liner.',
          confidence: 0.82,
        },
      }),
    ).toBe('AI-generated one-liner.')
  })

  it('falls back to description when no better copy exists', () => {
    expect(
      resolveEcosystemHeroBlurb({
        description: 'Fallback description.',
        summary: { has_summary: false },
      }),
    ).toBe('Fallback description.')
  })

  it('strips reserved text from public_description and description fallbacks', () => {
    expect(
      resolveEcosystemHeroBlurb({
        description: SUMMARIZATION_RESERVED_TEXT,
        publicDescription: SUMMARIZATION_RESERVED_TEXT,
        summary: { has_summary: false },
      }),
    ).toBe('')

    expect(
      resolveEcosystemHeroBlurb({
        description: 'Real ecosystem description.',
        publicDescription: SUMMARIZATION_RESERVED_TEXT,
        summary: { has_summary: false },
      }),
    ).toBe('Real ecosystem description.')
  })
})

describe('isReservedEcosystemSummary', () => {
  it('detects reserved placeholder rows', () => {
    expect(
      isReservedEcosystemSummary({
        has_summary: true,
        summary: SUMMARIZATION_RESERVED_TEXT,
        confidence: 0,
        tags: ['summarization-reserved'],
      }),
    ).toBe(true)
  })
})

describe('resolveEcosystemHeroAccessLabel', () => {
  it('avoids the sidebar Explore collision', () => {
    expect(
      resolveEcosystemHeroAccessLabel({
        participationState: {},
        canSelfJoin: false,
        joining: false,
      }),
    ).toBe('Sign in')
  })

  it('uses join copy when self-join is available', () => {
    expect(
      resolveEcosystemHeroAccessLabel({
        participationState: { state: 'join', can_join_directly: true },
        canSelfJoin: true,
        joining: false,
      }),
    ).toBe('Join')
  })
})

describe('isVisitorVisibleSharedConversation', () => {
  it('filters onboarding threads from stream strips', () => {
    expect(isVisitorVisibleSharedConversation('Onboarding: Uncertain Eric')).toBe(false)
    expect(isVisitorVisibleSharedConversation('The Vestibule')).toBe(true)
  })
})
