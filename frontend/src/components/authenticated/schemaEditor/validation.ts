import type { GameFieldDefinition } from '../../game/GameField'
import type {
  EditorContext,
  EditorSchema,
  EditorSectionSpec,
  EditorValues,
} from './types'

/**
 * Pure validation + visibility logic for the schema editor. Kept free of React
 * so it is unit-testable in isolation.
 */

export function visibleSections<V, E>(
  schema: EditorSchema<V, E>,
  ctx: EditorContext<E>,
): EditorSectionSpec<V, E>[] {
  return schema.sections.filter((s) => !s.visibleWhen || s.visibleWhen(ctx))
}

function isEmpty(v: unknown): boolean {
  return (
    v === null ||
    v === undefined ||
    v === '' ||
    (Array.isArray(v) && v.length === 0)
  )
}

/** Validate a single field against its required flag + GameFieldValidation. */
export function validateField(
  field: GameFieldDefinition,
  value: unknown,
): string | null {
  if (field.required && isEmpty(value)) return `${field.label} is required`
  if (isEmpty(value)) return null

  const v = field.validation
  if (!v) return null

  if (typeof value === 'number') {
    if (v.min !== undefined && value < v.min) return `${field.label} must be ≥ ${v.min}`
    if (v.max !== undefined && value > v.max) return `${field.label} must be ≤ ${v.max}`
  }
  if (typeof value === 'string') {
    if (v.minLength !== undefined && value.length < v.minLength) {
      return `${field.label} must be at least ${v.minLength} characters`
    }
    if (v.maxLength !== undefined && value.length > v.maxLength) {
      return `${field.label} must be at most ${v.maxLength} characters`
    }
    if (v.pattern) {
      try {
        if (!new RegExp(v.pattern).test(value)) {
          return `${field.label} is not in the expected format`
        }
      } catch {
        // Malformed pattern in the schema — don't block the user on it.
      }
    }
  }
  return null
}

export interface ValidationResult {
  /** Errors keyed by field name (and section id for section-level messages). */
  errors: Record<string, string>
  /** Id of the first visible section with an error — for focusing on submit. */
  firstErrorSectionId: string | null
}

/**
 * Validate every VISIBLE section. Hidden sections are skipped entirely, so a
 * field that doesn't apply to this variant (e.g. an Instinct's model) can never
 * block submission — visibility and validation are the same predicate.
 */
export function validateSchema<V, E>(
  schema: EditorSchema<V, E>,
  ctx: EditorContext<E>,
  values: V,
): ValidationResult {
  const errors: Record<string, string> = {}
  let firstErrorSectionId: string | null = null

  for (const section of visibleSections(schema, ctx)) {
    let sectionHasError = false

    for (const field of section.fields ?? []) {
      const msg = validateField(field, (values as unknown as EditorValues)[field.name])
      if (msg && !errors[field.name]) {
        errors[field.name] = msg
        sectionHasError = true
      }
    }

    const custom = section.validate?.(values, ctx)
    if (custom) {
      for (const [key, msg] of Object.entries(custom)) {
        if (msg && !errors[key]) {
          errors[key] = msg
          sectionHasError = true
        }
      }
    }

    if (sectionHasError && !firstErrorSectionId) firstErrorSectionId = section.id
  }

  return { errors, firstErrorSectionId }
}
