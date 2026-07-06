import { describe, expect, it } from 'vitest'
import {
  formatActivityDetail,
  formatActivityHeadline,
} from './formatActivitySummary'
import type { ActivityTableItem } from '../../../types/activity'

function item(partial: Partial<ActivityTableItem>): ActivityTableItem {
  return {
    id: 1,
    timestamp: '2026-06-20T12:00:00Z',
    event_type: 'social_reaction',
    event_label: 'Reacted',
    category: 'social',
    ...partial,
  }
}

describe('formatActivitySummary', () => {
  it('formats reactions without redundant title text', () => {
    const headline = formatActivityHeadline(
      item({
        event_type: 'social_reaction',
        metadata: { reaction_type: 'appreciate' },
        ecosystem_name: 'LaborForge',
      }),
    )
    expect(headline).toContain('appreciated a post')
    expect(headline).toContain('LaborForge')

    const detail = formatActivityDetail(
      item({
        description: 'Reacted with appreciate',
      }),
    )
    expect(detail).toBeNull()
  })

  it('shows post title as detail when present', () => {
    const detail = formatActivityDetail(
      item({
        event_type: 'social_reaction',
        metadata: { post_title: 'Weekly synthesis' },
      }),
    )
    expect(detail).toBe('Weekly synthesis')
  })

  it('formats social posts with type and ecosystem', () => {
    const headline = formatActivityHeadline(
      item({
        event_type: 'social_post_created',
        metadata: { post_type: 'discovery' },
        ecosystem_name: 'POLYGONE',
      }),
    )
    expect(headline).toBe('published a discovery · POLYGONE')
  })
})
