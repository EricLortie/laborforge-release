/**
 * CustomFieldFormModal - Dynamic form for custom field data capture
 *
 * Listens for 'agent-open-custom-field-form' events and renders a
 * GameDialog containing a GameForm (with GameField primitives) for the
 * fields the curator agent emits. The modal is the canonical surface for
 * the `custom_field_form` artifact contract.
 *
 * Refactored to ride on the GameForm + GameField primitives rather than
 * hand-rolled MUI inputs. The shape of `FieldDefinition` (snake_case)
 * comes from the backend API; we adapt it to the frontend's
 * camelCase `GameFieldDefinition` via a tiny adapter so both layers stay
 * idiomatic.
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { Box, Stack, Typography } from '@mui/material'
import InfoIcon from '@mui/icons-material/Info'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useToast } from '../ToastContext'
import {
  getFieldDefinitions,
  getEntityFieldValues,
  setEntityFieldValues,
  type FieldDefinition,
} from '../../api/customFields'
import {
  GameDialog,
  GameForm,
  type GameFieldDefinition,
  type GameFieldType,
} from '../game'

// =============================================================================
// Types
// =============================================================================

interface CustomFieldFormData {
  entity_type: string
  entity_id?: number
  title?: string
  context_message?: string
  fields?: FieldDefinition[]
  field_names?: string[]
  current_values?: Record<string, unknown>
  suggested_values?: Record<string, unknown>
  ecosystem_id?: number
}

interface CustomFieldFormModalProps {
  /** If true, the modal is controlled externally */
  open?: boolean
  /** Called when modal should close */
  onClose?: () => void
  /** Form data when controlled externally */
  formData?: CustomFieldFormData
  /** Called when form is submitted successfully */
  onSuccess?: (values: Record<string, unknown>) => void
}

// =============================================================================
// Adapter: FieldDefinition (snake_case) → GameFieldDefinition (camelCase)
// =============================================================================

function adaptFieldDefinition(field: FieldDefinition): GameFieldDefinition {
  return {
    name: field.name,
    label: field.label,
    fieldType: field.type as GameFieldType,
    description: field.description,
    required: field.required,
    defaultValue: field.default,
    options: field.options,
    validation: field.validation && {
      min: field.validation.min,
      max: field.validation.max,
      pattern: field.validation.pattern,
      minLength: field.validation.min_length,
      maxLength: field.validation.max_length,
    },
  }
}

function defaultValueForType(field: GameFieldDefinition): unknown {
  if (field.defaultValue !== undefined) return field.defaultValue
  switch (field.fieldType) {
    case 'boolean':
      return false
    case 'multi_select':
      return []
    case 'number':
      return null
    default:
      return ''
  }
}

/**
 * Resolve the human-readable label for an option value (select / multi-select).
 * Falls back to the raw value when no matching option is found.
 */
function labelForOptionValue(
  field: GameFieldDefinition,
  value: unknown,
): string {
  if (!field.options || !field.options.length) return String(value)
  const match = field.options.find((opt) => opt.value === value)
  return match?.label ?? String(value)
}

/**
 * Format `{ field_name: value }` as a human-readable summary the agent can
 * read on its next turn. We use field labels (not slugs) because the agent
 * sees the same display strings the user did.
 */
export function formatFormSubmissionSummary(
  fields: GameFieldDefinition[],
  values: Record<string, unknown>,
  context: { entity_type?: string; entity_id?: number; title?: string },
): string {
  const labelByName = new Map(fields.map((f) => [f.name, f]))
  const lines: string[] = []
  for (const [name, value] of Object.entries(values)) {
    if (value === undefined || value === null || value === '') continue
    const field = labelByName.get(name)
    const label = field?.label || name
    let formatted: string
    if (Array.isArray(value)) {
      if (field?.fieldType === 'multi_select') {
        formatted = value
          .map((v) => labelForOptionValue(field, v))
          .join(', ')
      } else {
        formatted = value.map((v) => String(v)).join(', ')
      }
    } else if (field?.fieldType === 'select') {
      formatted = labelForOptionValue(field, value)
    } else if (typeof value === 'boolean') {
      formatted = value ? 'Yes' : 'No'
    } else {
      formatted = String(value)
    }
    lines.push(`- ${label}: ${formatted}`)
  }
  const header = context.title
    ? `Submitted form "${context.title}":`
    : context.entity_type && context.entity_id
      ? `Submitted form for ${context.entity_type}#${context.entity_id}:`
      : 'Submitted form:'
  return lines.length > 0
    ? `${header}\n${lines.join('\n')}`
    : `${header} (no values supplied)`
}

/**
 * Window-event name the chat tree listens for to inject a synthetic
 * conversation turn after a form submission. Exported for tests and for
 * any other host that wants to participate.
 */
export const FORM_SUBMITTED_EVENT = 'agent-form-submitted'

export interface FormSubmittedEventDetail {
  /** Display title from the original form artifact, if any. */
  title?: string
  entity_type?: string
  entity_id?: number
  /** Human-readable summary suitable for sendMessage. */
  summary: string
  /** Raw values submitted (after empty-value stripping). */
  values: Record<string, unknown>
  /** Field labels keyed by field name, for downstream consumers. */
  field_labels: Record<string, string>
}

// =============================================================================
// Component
// =============================================================================

export const CustomFieldFormModal: React.FC<CustomFieldFormModalProps> = ({
  open: controlledOpen,
  onClose: controlledOnClose,
  formData: controlledFormData,
  onSuccess,
}) => {
  const { showToast } = useToast()

  // State for event-driven mode
  const [eventOpen, setEventOpen] = useState(false)
  const [eventFormData, setEventFormData] = useState<CustomFieldFormData | null>(null)

  // Determine if controlled or event-driven
  const isControlled = controlledOpen !== undefined
  const open = isControlled ? controlledOpen : eventOpen
  const formData = isControlled ? controlledFormData : eventFormData

  // Form state
  const [values, setValues] = useState<Record<string, unknown>>({})
  const [errors, setErrors] = useState<Record<string, string>>({})

  // Listen for events (event-driven mode)
  useEffect(() => {
    if (isControlled) return

    const handleOpenForm = (event: CustomEvent<CustomFieldFormData>) => {
      setEventFormData(event.detail)
      setEventOpen(true)
    }

    window.addEventListener(
      'agent-open-custom-field-form',
      handleOpenForm as EventListener,
    )
    return () => {
      window.removeEventListener(
        'agent-open-custom-field-form',
        handleOpenForm as EventListener,
      )
    }
  }, [isControlled])

  // Fetch field definitions if not provided
  const { data: fetchedDefinitions } = useQuery({
    queryKey: ['customFieldDefinitions', formData?.entity_type],
    queryFn: () => getFieldDefinitions(formData?.entity_type || ''),
    enabled: open && !!formData?.entity_type && !formData?.fields,
  })

  // Fetch current values if entity_id provided but values not included
  const { data: fetchedValues } = useQuery({
    queryKey: ['customFieldValues', formData?.entity_type, formData?.entity_id],
    queryFn: () =>
      getEntityFieldValues(formData?.entity_type || '', formData?.entity_id || 0),
    enabled:
      open &&
      !!formData?.entity_type &&
      !!formData?.entity_id &&
      !formData?.current_values,
  })

  // Resolve effective definitions (controlled > fetched > empty)
  const rawDefinitions = formData?.fields || fetchedDefinitions || []
  const filteredRawDefinitions = formData?.field_names
    ? rawDefinitions.filter((d) => formData.field_names?.includes(d.name))
    : rawDefinitions

  // Adapt to GameFieldDefinition once
  const fields = useMemo(
    () => filteredRawDefinitions.map(adaptFieldDefinition),
    // filteredRawDefinitions identity changes per render; depend on length+entity
    // for cheap stability without a deep diff.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [filteredRawDefinitions.length, formData?.entity_type, formData?.field_names?.join(',')],
  )

  const currentValues = formData?.current_values || fetchedValues || {}
  const suggestedValues = formData?.suggested_values || {}

  // Initialize form values when opens / data changes
  useEffect(() => {
    if (!open) return

    const initial: Record<string, unknown> = {}
    fields.forEach((field) => {
      if (currentValues[field.name] !== undefined) {
        initial[field.name] = currentValues[field.name]
      } else if (suggestedValues[field.name] !== undefined) {
        initial[field.name] = suggestedValues[field.name]
      } else {
        initial[field.name] = defaultValueForType(field)
      }
    })
    setValues(initial)
    setErrors({})
  }, [open, fields.length, JSON.stringify(currentValues), JSON.stringify(suggestedValues)])

  // Submit mutation
  const emitFormSubmittedEvent = useCallback(
    (submittedValues: Record<string, unknown>) => {
      try {
        const fieldLabels: Record<string, string> = {}
        fields.forEach((f) => {
          fieldLabels[f.name] = f.label
        })
        const summary = formatFormSubmissionSummary(fields, submittedValues, {
          entity_type: formData?.entity_type,
          entity_id: formData?.entity_id,
          title: formData?.title,
        })
        const detail: FormSubmittedEventDetail = {
          title: formData?.title,
          entity_type: formData?.entity_type,
          entity_id: formData?.entity_id,
          summary,
          values: submittedValues,
          field_labels: fieldLabels,
        }
        window.dispatchEvent(
          new CustomEvent<FormSubmittedEventDetail>(FORM_SUBMITTED_EVENT, {
            detail,
          }),
        )
      } catch {
        // Event emission is a "nice to have" — never fail the submit on it.
      }
    },
    [fields, formData?.entity_type, formData?.entity_id, formData?.title],
  )

  const submitMutation = useMutation({
    mutationFn: (submitValues: Record<string, unknown>) =>
      setEntityFieldValues(
        formData?.entity_type || '',
        formData?.entity_id || 0,
        submitValues,
      ),
    onSuccess: (response, submittedValues) => {
      if (response.success) {
        showToast('Custom fields saved successfully', 'success')
        emitFormSubmittedEvent(submittedValues)
        onSuccess?.(values)
        handleClose()
      } else {
        showToast(response.errors?.join(', ') || 'Failed to save', 'error')
      }
    },
    onError: (error: Error) => {
      showToast(error.message || 'Failed to save custom fields', 'error')
    },
  })

  const handleClose = useCallback(() => {
    if (isControlled) {
      controlledOnClose?.()
    } else {
      setEventOpen(false)
      setEventFormData(null)
    }
    setValues({})
    setErrors({})
  }, [isControlled, controlledOnClose])

  const handleChange = useCallback(
    (fieldName: string, value: unknown) => {
      setValues((prev) => ({ ...prev, [fieldName]: value }))
      if (errors[fieldName]) {
        setErrors((prev) => {
          const { [fieldName]: _, ...rest } = prev
          return rest
        })
      }
    },
    [errors],
  )

  const validate = useCallback((): boolean => {
    const newErrors: Record<string, string> = {}

    fields.forEach((field) => {
      const value = values[field.name]

      if (field.required) {
        if (
          value === undefined ||
          value === null ||
          value === '' ||
          (Array.isArray(value) && value.length === 0)
        ) {
          newErrors[field.name] = `${field.label} is required`
          return
        }
      }

      if (value === undefined || value === null || value === '') return

      const v = field.validation
      if (!v) return

      if (field.fieldType === 'text' || field.fieldType === 'textarea') {
        const s = String(value)
        if (v.minLength && s.length < v.minLength) {
          newErrors[field.name] = `Minimum ${v.minLength} characters`
        }
        if (v.maxLength && s.length > v.maxLength) {
          newErrors[field.name] = `Maximum ${v.maxLength} characters`
        }
        if (v.pattern && !new RegExp(v.pattern).test(s)) {
          newErrors[field.name] = 'Invalid format'
        }
      }

      if (field.fieldType === 'number') {
        const n = Number(value)
        if (v.min !== undefined && n < v.min) {
          newErrors[field.name] = `Minimum value is ${v.min}`
        }
        if (v.max !== undefined && n > v.max) {
          newErrors[field.name] = `Maximum value is ${v.max}`
        }
      }
    })

    setErrors(newErrors)
    return Object.keys(newErrors).length === 0
  }, [fields, values])

  const handleSubmit = useCallback(() => {
    if (!validate()) return

    const payload: Record<string, unknown> = {}
    Object.entries(values).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== '') {
        payload[key] = value
      }
    })

    if (formData?.entity_id) {
      submitMutation.mutate(payload)
    } else {
      // No entity_id means we're just collecting values for the agent — there
      // is no backend persist step. Still emit the synthetic-turn event so
      // the conversation sees what the user filled in.
      emitFormSubmittedEvent(payload)
      onSuccess?.(payload)
      handleClose()
    }
  }, [
    validate,
    values,
    formData?.entity_id,
    submitMutation,
    onSuccess,
    handleClose,
    emitFormSubmittedEvent,
  ])

  if (!formData) return null

  const headerContext = formData.context_message ? (
    <Box
      sx={{
        display: 'flex',
        gap: 1,
        p: 1.5,
        mb: 2,
        borderRadius: 'var(--game-radius-sm)',
        bgcolor: 'var(--game-info-glow)',
        color: 'var(--game-info)',
        border: '1px solid var(--game-info)',
      }}
    >
      <InfoIcon fontSize="small" />
      <Typography variant="body2">{formData.context_message}</Typography>
    </Box>
  ) : null

  const emptyState =
    fields.length === 0 ? (
      <Typography
        sx={{
          color: 'var(--game-text-muted)',
          textAlign: 'center',
          py: 2,
          fontFamily: 'var(--game-font-body)',
        }}
      >
        No fields available for this entity type.
      </Typography>
    ) : null

  return (
    <GameDialog
      open={open ?? false}
      onClose={handleClose}
      title={formData.title || `${formData.entity_type} Details`}
      description={
        formData.entity_id
          ? `Captured against ${formData.entity_type} #${formData.entity_id}`
          : undefined
      }
      variant="primary"
      size="md"
      agentId="custom-field-form"
      agentSection={formData.entity_type}
    >
      <Stack spacing={2}>
        {headerContext}
        {emptyState ?? (
          <GameForm
            fields={fields}
            values={values}
            errors={errors}
            suggestedValues={suggestedValues}
            onChange={handleChange}
            onSubmit={handleSubmit}
            onCancel={handleClose}
            submitLabel={submitMutation.isPending ? 'Saving…' : 'Save'}
            cancelLabel="Cancel"
            loading={submitMutation.isPending}
            agentId="custom-field-form-body"
          />
        )}
      </Stack>
    </GameDialog>
  )
}

export default CustomFieldFormModal
