import { describe, expect, it } from 'vitest'
import {
  ACTIVITY_CATEGORY_OPTIONS,
  ACTIVITY_WINDOW_OPTIONS,
  activityCategoryColor,
  activityCategoryLabel,
  activityStatusTone,
  humanize,
} from './activityMeta'

describe('activityMeta', () => {
  it('maps known categories to GameChip colors', () => {
    expect(activityCategoryColor('tool')).toBe('secondary')
    expect(activityCategoryColor('degradation')).toBe('danger')
    expect(activityCategoryColor('memory')).toBe('success')
  })

  it('falls back to a neutral chip for unknown categories', () => {
    expect(activityCategoryColor('totally_unknown')).toBe('default')
  })

  it('labels categories, humanizing unknown ones', () => {
    expect(activityCategoryLabel('workflow')).toBe('Workflow')
    expect(activityCategoryLabel('some_new_thing')).toBe('Some New Thing')
  })

  it('maps statuses to status-dot tones and fails soft to neutral', () => {
    expect(activityStatusTone('completed')).toBe('success')
    expect(activityStatusTone('failed')).toBe('error')
    expect(activityStatusTone('running')).toBe('info')
    expect(activityStatusTone('pending')).toBe('warning')
    expect(activityStatusTone(null)).toBe('neutral')
    expect(activityStatusTone('weird')).toBe('neutral')
  })

  it('humanizes snake_case identifiers', () => {
    expect(humanize('tool_completed')).toBe('Tool Completed')
  })

  it('exposes curated filter options', () => {
    expect(ACTIVITY_CATEGORY_OPTIONS.length).toBeGreaterThan(5)
    expect(ACTIVITY_CATEGORY_OPTIONS.every((o) => o.value && o.label)).toBe(true)
    expect(ACTIVITY_WINDOW_OPTIONS[0]).toEqual({ value: 'all', label: 'All time' })
  })
})
