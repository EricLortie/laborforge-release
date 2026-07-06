/**
 * Tests for the typed message_metadata accessors.
 *
 * Pin down the shape contract so backend renames break loudly here
 * (one place to fix) instead of silently across four renderers.
 */
import { describe, expect, test } from 'vitest'

import {
  getArtifacts,
  getAttachments,
  getMetadata,
  getRoutedAgentLabel,
  getVideoPayload,
  isFailureIntercepted,
  isVoiceMessage,
  normalizeAttachments,
} from '../messageMetadata'


describe('getMetadata', () => {
  test('reads from `metadata` (API serializer field name)', () => {
    expect(getMetadata({ metadata: { is_voice_message: true } })).toEqual({
      is_voice_message: true,
    })
  })

  test('falls back to `message_metadata` (ORM column name)', () => {
    expect(getMetadata({ message_metadata: { error: true } })).toEqual({ error: true })
  })

  test('returns empty object for missing/null/non-object metadata', () => {
    expect(getMetadata(null)).toEqual({})
    expect(getMetadata(undefined)).toEqual({})
    expect(getMetadata({})).toEqual({})
    expect(getMetadata({ metadata: null })).toEqual({})
  })
})


describe('normalizeAttachments', () => {
  test('passes arrays through', () => {
    const items = [{ url: 'a' }, { url: 'b' }]
    expect(normalizeAttachments(items)).toEqual(items)
  })

  test('wraps a singleton in an array', () => {
    expect(normalizeAttachments({ url: 'a' })).toEqual([{ url: 'a' }])
  })

  test('returns empty array for undefined', () => {
    expect(normalizeAttachments(undefined)).toEqual([])
  })
})


describe('getAttachments', () => {
  test('combines attachments + images + files (all legacy variants)', () => {
    const msg = {
      metadata: {
        attachments: [{ url: 'a' }],
        images: { url: 'i' },
        files: [{ url: 'f1' }, { url: 'f2' }],
      },
    }
    expect(getAttachments(msg)).toEqual([
      { url: 'a' },
      { url: 'i' },
      { url: 'f1' },
      { url: 'f2' },
    ])
  })

  test('returns empty when no attachment keys are present', () => {
    expect(getAttachments({ metadata: {} })).toEqual([])
  })
})


describe('getArtifacts', () => {
  test('combines artifacts and contextual_artifacts', () => {
    expect(
      getArtifacts({
        metadata: { artifacts: ['a1'], contextual_artifacts: ['c1', 'c2'] },
      }),
    ).toEqual(['a1', 'c1', 'c2'])
  })

  test('handles singleton (non-array) values', () => {
    expect(
      getArtifacts({ metadata: { artifacts: 'single', contextual_artifacts: 'also' } }),
    ).toEqual(['single', 'also'])
  })
})


describe('getRoutedAgentLabel', () => {
  test('returns the agent name from routed_agent.agent_name', () => {
    expect(
      getRoutedAgentLabel({
        metadata: { routed_agent: { agent_name: 'Harmonizer' } },
      }),
    ).toBe('Harmonizer')
  })

  test('returns undefined when no routing happened', () => {
    expect(getRoutedAgentLabel({ metadata: {} })).toBeUndefined()
  })
})


describe('getVideoPayload', () => {
  test('returns a structured payload when video_id is set', () => {
    expect(
      getVideoPayload({
        metadata: {
          video_id: 'vid_1',
          video_url: 'http://x',
          thumbnail_url: 'http://thumb',
          video_status: 'ready',
        },
      }),
    ).toEqual({
      videoId: 'vid_1',
      videoUrl: 'http://x',
      thumbnailUrl: 'http://thumb',
      status: 'ready',
    })
  })

  test('returns undefined for non-video messages', () => {
    expect(getVideoPayload({ metadata: {} })).toBeUndefined()
  })
})


describe('isFailureIntercepted', () => {
  test('true when the model-layer hook tagged the row', () => {
    expect(
      isFailureIntercepted({
        metadata: { failure_intercepted: true, failure_class: 'rate_limited' },
      }),
    ).toBe(true)
  })

  test('false otherwise', () => {
    expect(isFailureIntercepted({ metadata: {} })).toBe(false)
    expect(isFailureIntercepted(null)).toBe(false)
  })
})


describe('isVoiceMessage', () => {
  test('true via legacy is_voice_message flag', () => {
    expect(isVoiceMessage({ metadata: { is_voice_message: true } })).toBe(true)
  })

  test('true via newer modality field', () => {
    expect(isVoiceMessage({ metadata: { modality: 'voice' } })).toBe(true)
  })

  test('false for text messages', () => {
    expect(isVoiceMessage({ metadata: { modality: 'text' } })).toBe(false)
    expect(isVoiceMessage({ metadata: {} })).toBe(false)
  })
})
