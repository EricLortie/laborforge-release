import { describe, expect, it } from 'vitest'
import type { GameFieldDefinition } from '../../../game/GameField'
import type { EditorContext, EditorSchema } from '../types'
import { validateField, validateSchema, visibleSections } from '../validation'

const field = (over: Partial<GameFieldDefinition>): GameFieldDefinition => ({
  name: 'f',
  label: 'F',
  fieldType: 'text',
  ...over,
})

const ctx = (variant?: string | null): EditorContext => ({
  entity: null,
  mode: 'edit',
  variant,
})

describe('validateField', () => {
  it('flags required-empty and passes when filled', () => {
    expect(validateField(field({ required: true }), '')).toMatch(/required/i)
    expect(validateField(field({ required: true }), 'x')).toBeNull()
    expect(validateField(field({ required: true, fieldType: 'multi_select' }), [])).toMatch(/required/i)
  })

  it('does not validate empty optional fields', () => {
    expect(validateField(field({ validation: { minLength: 5 } }), '')).toBeNull()
  })

  it('enforces number + string constraints', () => {
    expect(validateField(field({ fieldType: 'number', validation: { max: 10 } }), 11)).toMatch(/≤ 10/)
    expect(validateField(field({ validation: { minLength: 3 } }), 'ab')).toMatch(/at least 3/)
    expect(validateField(field({ validation: { pattern: '^[a-z]+$' } }), 'AB')).toMatch(/format/)
    expect(validateField(field({ validation: { pattern: '^[a-z]+$' } }), 'ab')).toBeNull()
  })

  it('ignores a malformed pattern instead of throwing', () => {
    expect(validateField(field({ validation: { pattern: '(' } }), 'x')).toBeNull()
  })
})

describe('visibleSections + validateSchema (variant gating)', () => {
  const schema: EditorSchema = {
    sections: [
      { id: 'identity', label: 'Identity', fields: [field({ name: 'name', label: 'Name', required: true })] },
      {
        id: 'models',
        label: 'Models',
        visibleWhen: (c) => c.variant !== 'instinct',
        fields: [field({ name: 'model', label: 'Model', required: true })],
      },
    ],
  }

  it('hides variant-gated sections', () => {
    expect(visibleSections(schema, ctx('standard')).map((s) => s.id)).toEqual(['identity', 'models'])
    expect(visibleSections(schema, ctx('instinct')).map((s) => s.id)).toEqual(['identity'])
  })

  it('never validates a hidden section (instinct can save without a model)', () => {
    const std = validateSchema(schema, ctx('standard'), { name: 'a' })
    expect(std.errors.model).toMatch(/required/i)
    expect(std.firstErrorSectionId).toBe('models')

    const inst = validateSchema(schema, ctx('instinct'), { name: 'a' })
    expect(inst.errors).toEqual({})
    expect(inst.firstErrorSectionId).toBeNull()
  })

  it('reports the first failing visible section for focus', () => {
    const r = validateSchema(schema, ctx('standard'), { name: '', model: '' })
    expect(r.firstErrorSectionId).toBe('identity')
    expect(r.errors.name).toBeTruthy()
  })

  it('merges section-level custom validation', () => {
    const withCustom: EditorSchema = {
      sections: [
        {
          id: 's',
          label: 'S',
          fields: [field({ name: 'a' })],
          validate: (v) => (v.a === 'bad' ? { a: 'no good' } : null),
        },
      ],
    }
    expect(validateSchema(withCustom, ctx(), { a: 'bad' }).errors.a).toBe('no good')
    expect(validateSchema(withCustom, ctx(), { a: 'ok' }).errors).toEqual({})
  })
})
