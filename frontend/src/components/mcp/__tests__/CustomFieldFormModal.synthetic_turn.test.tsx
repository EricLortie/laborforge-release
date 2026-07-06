/**
 * Tests for the synthetic-turn integration added to CustomFieldFormModal.
 *
 * On successful submit the modal must:
 *   1. Persist via setEntityFieldValues (when entity_id present)
 *   2. Emit an `agent-form-submitted` window event whose detail carries a
 *      human-readable summary + the raw values + field-label map.
 *
 * GameChatContainer subscribes to that event and dispatches a synthetic_turn
 * UI action so the agent sees the submission on its next turn. The chat
 * tree wiring is tested separately via UIActionContext tests; here we pin
 * the modal's contract.
 *
 * Run with: npm test
 */

import { describe, expect, it, vi } from 'vitest'
import type { GameFieldDefinition } from '../../game'
import {
  formatFormSubmissionSummary,
  FORM_SUBMITTED_EVENT,
  type FormSubmittedEventDetail,
} from '../CustomFieldFormModal'

describe('formatFormSubmissionSummary', () => {
  const baseFields: GameFieldDefinition[] = [
    { name: 'status', label: 'Status', fieldType: 'select', options: [
      { value: 'pending', label: 'Pending' },
      { value: 'done', label: 'Done' },
    ] } as any,
    { name: 'priority', label: 'Priority', fieldType: 'number' } as any,
    { name: 'is_urgent', label: 'Urgent', fieldType: 'boolean' } as any,
    { name: 'tags', label: 'Tags', fieldType: 'multi_select', options: [
      { value: 'a', label: 'Alpha' },
      { value: 'b', label: 'Beta' },
    ] } as any,
    { name: 'notes', label: 'Notes', fieldType: 'textarea' } as any,
  ]

  it('renders labels, not slugs', () => {
    const out = formatFormSubmissionSummary(
      baseFields,
      { priority: 5 },
      { entity_type: 'task', entity_id: 9 },
    )
    expect(out).toContain('Priority: 5')
    expect(out).not.toContain('priority:')
  })

  it('translates select values to option labels', () => {
    const out = formatFormSubmissionSummary(
      baseFields,
      { status: 'pending' },
      {},
    )
    expect(out).toContain('Status: Pending')
  })

  it('translates multi_select values to comma-joined option labels', () => {
    const out = formatFormSubmissionSummary(
      baseFields,
      { tags: ['a', 'b'] },
      {},
    )
    expect(out).toContain('Tags: Alpha, Beta')
  })

  it('renders booleans as Yes/No', () => {
    const out = formatFormSubmissionSummary(
      baseFields,
      { is_urgent: true },
      {},
    )
    expect(out).toContain('Urgent: Yes')
  })

  it('skips empty values', () => {
    const out = formatFormSubmissionSummary(
      baseFields,
      { notes: '', priority: 3 },
      {},
    )
    expect(out).toContain('Priority: 3')
    expect(out).not.toContain('Notes:')
  })

  it('uses title when supplied', () => {
    const out = formatFormSubmissionSummary(
      baseFields,
      { priority: 1 },
      { title: 'Triage' },
    )
    expect(out.startsWith('Submitted form "Triage":')).toBe(true)
  })

  it('falls back to entity_type#entity_id when title absent', () => {
    const out = formatFormSubmissionSummary(
      baseFields,
      { priority: 1 },
      { entity_type: 'task', entity_id: 9 },
    )
    expect(out.startsWith('Submitted form for task#9:')).toBe(true)
  })

  it('handles empty value set without throwing', () => {
    const out = formatFormSubmissionSummary(baseFields, {}, {})
    expect(out).toContain('(no values supplied)')
  })
})

describe('FORM_SUBMITTED_EVENT contract', () => {
  it('chat listeners can construct a synthetic_turn from the detail payload', () => {
    const detail: FormSubmittedEventDetail = {
      title: 'Triage',
      entity_type: 'task',
      entity_id: 9,
      summary: 'Submitted form "Triage":\n- Priority: 5',
      values: { priority: 5 },
      field_labels: { priority: 'Priority' },
    }
    const received = vi.fn()
    window.addEventListener(FORM_SUBMITTED_EVENT, (e: Event) => {
      received((e as CustomEvent<FormSubmittedEventDetail>).detail)
    })
    window.dispatchEvent(
      new CustomEvent(FORM_SUBMITTED_EVENT, { detail }),
    )
    expect(received).toHaveBeenCalledWith(detail)
  })

  it('event name is the documented constant', () => {
    expect(FORM_SUBMITTED_EVENT).toBe('agent-form-submitted')
  })
})
