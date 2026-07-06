import React, { forwardRef } from 'react'
import { Box, Stack, Typography, styled } from '@mui/material'
import { GameTextField } from './GameTextField'
import { GameTextArea } from './GameTextArea'
import { GameSelect } from './GameSelect'
import { GameSwitch } from './GameSwitch'
import { GameChip } from './GameChip'
import { GameKeyCapture } from './GameKeyCapture'
import { shouldForwardTransientProp } from '../../utils/styled'

// =============================================================================
// TYPES
// =============================================================================

/**
 * Field types supported by the universal renderer.
 *
 * These map 1:1 to `CustomFieldFormArtifact.data.fields[].field_type` so the
 * curator can emit a form and the frontend renders it without per-type code.
 */
export type GameFieldType =
  | 'text'
  | 'textarea'
  | 'number'
  | 'select'
  | 'multi_select'
  | 'boolean'
  | 'date'
  | 'datetime'
  | 'key_capture'

export type GameFieldWidth = 'full' | 'half' | 'third'

export interface GameFieldOption {
  value: string
  label: string
  /** Optional accent color (for select-rendered chips) */
  color?: string
}

export interface GameFieldValidation {
  min?: number
  max?: number
  pattern?: string
  minLength?: number
  maxLength?: number
}

export interface GameFieldDefinition {
  /** Field name / key in the values dictionary */
  name: string
  /** Display label */
  label: string
  /** Field type (drives which input is rendered) */
  fieldType: GameFieldType
  /** Helper text shown under the input */
  description?: string
  /** Mark as required (visual + form-level validation) */
  required?: boolean
  /** Default value when no current value is set */
  defaultValue?: unknown
  /** Options for select/multi_select */
  options?: GameFieldOption[]
  /** Validation constraints (frontend-side) */
  validation?: GameFieldValidation
  /** Layout width hint (used by GameForm grid) */
  width?: GameFieldWidth
  /** Input placeholder */
  placeholder?: string
}

export interface GameFieldProps {
  field: GameFieldDefinition
  value: unknown
  onChange: (value: unknown) => void
  /** Inline error message */
  error?: string
  disabled?: boolean
  /** Read-only display: render the value as a chip/label instead of an input */
  readOnly?: boolean
  /** Suggested value (if different from current) — surfaced as a hint */
  suggestedValue?: unknown

  // Agent accessibility
  agentId?: string
  agentContext?: Record<string, string>
}

// =============================================================================
// LAYOUT HELPERS
// =============================================================================

interface FieldRootProps {
  $width: GameFieldWidth
  $hasError: boolean
}

const FieldRoot = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<FieldRootProps>(({ $width }) => ({
  display: 'flex',
  flexDirection: 'column',
  gap: '4px',
  width: '100%',
  ...($width === 'half' && {
    flexBasis: 'calc(50% - 6px)',
    flexGrow: 1,
    minWidth: '240px',
  }),
  ...($width === 'third' && {
    flexBasis: 'calc(33.333% - 8px)',
    flexGrow: 1,
    minWidth: '180px',
  }),
}))

const Label = styled('label', {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $required: boolean }>(({ $required }) => ({
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.7rem',
  fontWeight: 600,
  letterSpacing: '0.05em',
  textTransform: 'uppercase',
  color: 'var(--game-text-muted)',

  ...($required && {
    '&::after': {
      content: '"*"',
      color: 'var(--game-danger, #ff3366)',
      marginLeft: '4px',
    },
  }),
}))

const HelperText = styled(Typography)<{ $error: boolean }>(({ $error }) => ({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.7rem',
  color: $error ? 'var(--game-danger, #ff3366)' : 'var(--game-text-muted)',
  marginTop: '2px',
}))

// =============================================================================
// PER-TYPE RENDERERS
// =============================================================================

const renderText = (
  field: GameFieldDefinition,
  value: unknown,
  onChange: (v: unknown) => void,
  disabled: boolean,
  hasError: boolean,
) => (
  <GameTextField
    fullWidth
    placeholder={field.placeholder}
    value={(value as string) ?? ''}
    onChange={(e) => onChange(e.target.value)}
    disabled={disabled}
    error={hasError}
    inputProps={{
      minLength: field.validation?.minLength,
      maxLength: field.validation?.maxLength,
      pattern: field.validation?.pattern,
    }}
  />
)

const renderNumber = (
  field: GameFieldDefinition,
  value: unknown,
  onChange: (v: unknown) => void,
  disabled: boolean,
  hasError: boolean,
) => (
  <GameTextField
    fullWidth
    type="number"
    placeholder={field.placeholder}
    value={value === undefined || value === null ? '' : String(value)}
    onChange={(e) => {
      const raw = e.target.value
      onChange(raw === '' ? null : Number(raw))
    }}
    disabled={disabled}
    error={hasError}
    inputProps={{
      min: field.validation?.min,
      max: field.validation?.max,
    }}
  />
)

const renderTextarea = (
  field: GameFieldDefinition,
  value: unknown,
  onChange: (v: unknown) => void,
  disabled: boolean,
  hasError: boolean,
) => (
  <GameTextArea
    fullWidth
    placeholder={field.placeholder}
    value={(value as string) ?? ''}
    onChange={(e) => onChange(e.target.value)}
    disabled={disabled}
    error={hasError}
    minRows={3}
    inputProps={{
      minLength: field.validation?.minLength,
      maxLength: field.validation?.maxLength,
    }}
  />
)

const renderSelect = (
  field: GameFieldDefinition,
  value: unknown,
  onChange: (v: unknown) => void,
  disabled: boolean,
  hasError: boolean,
) => {
  const baseOptions = (field.options ?? []).map((opt) => ({
    value: opt.value,
    label: opt.label,
  }))

  const optionsWithEmpty = field.required
    ? baseOptions
    : [
        { value: '', label: field.placeholder ?? 'Not set' },
        ...baseOptions,
      ]

  return (
    <GameSelect
      fullWidth
      value={(value as string) ?? ''}
      options={optionsWithEmpty}
      onChange={(v) => onChange(v)}
      disabled={disabled}
      error={hasError}
    />
  )
}

const renderMultiSelect = (
  field: GameFieldDefinition,
  value: unknown,
  onChange: (v: unknown) => void,
  disabled: boolean,
) => {
  const selected = Array.isArray(value) ? (value as string[]) : []
  const toggle = (optValue: string) => {
    if (disabled) return
    if (selected.includes(optValue)) {
      onChange(selected.filter((v) => v !== optValue))
    } else {
      onChange([...selected, optValue])
    }
  }

  return (
    <Stack direction="row" gap={1} flexWrap="wrap">
      {(field.options ?? []).map((opt) => {
        const isOn = selected.includes(opt.value)
        return (
          <GameChip
            key={opt.value}
            label={opt.label}
            color={isOn ? 'primary' : 'default'}
            variant={isOn ? 'filled' : 'outlined'}
            size="md"
            clickable={!disabled}
            onClick={() => toggle(opt.value)}
            glowColor={opt.color}
          />
        )
      })}
    </Stack>
  )
}

const renderBoolean = (
  field: GameFieldDefinition,
  value: unknown,
  onChange: (v: unknown) => void,
  disabled: boolean,
) => (
  <Stack direction="row" alignItems="center" gap={1}>
    <GameSwitch
      checked={Boolean(value)}
      onChange={(e) => onChange(e.target.checked)}
      disabled={disabled}
    />
    <Typography
      sx={{
        fontFamily: 'var(--game-font-body)',
        fontSize: '0.85rem',
        color: 'var(--game-text-secondary)',
      }}
    >
      {Boolean(value) ? 'Yes' : 'No'}
    </Typography>
  </Stack>
)

const renderDate = (
  field: GameFieldDefinition,
  value: unknown,
  onChange: (v: unknown) => void,
  disabled: boolean,
  hasError: boolean,
  withTime: boolean,
) => (
  <GameTextField
    fullWidth
    type={withTime ? 'datetime-local' : 'date'}
    value={(value as string) ?? ''}
    onChange={(e) => onChange(e.target.value)}
    disabled={disabled}
    error={hasError}
  />
)

const renderKeyCapture = (
  field: GameFieldDefinition,
  value: unknown,
  onChange: (v: unknown) => void,
  disabled: boolean,
  hasError: boolean,
) => (
  <GameKeyCapture
    value={(value as string) ?? ''}
    onChange={(combo) => onChange(combo)}
    disabled={disabled}
    hasError={hasError}
    placeholder={field.placeholder}
  />
)

const renderReadOnlyDisplay = (
  field: GameFieldDefinition,
  value: unknown,
) => {
  if (value === null || value === undefined || value === '') {
    return (
      <Typography
        sx={{
          fontFamily: 'var(--game-font-body)',
          fontSize: '0.85rem',
          color: 'var(--game-text-muted)',
          fontStyle: 'italic',
        }}
      >
        Not set
      </Typography>
    )
  }

  if (field.fieldType === 'multi_select' && Array.isArray(value)) {
    const opts = field.options ?? []
    return (
      <Stack direction="row" gap={1} flexWrap="wrap">
        {(value as string[]).map((v) => {
          const opt = opts.find((o) => o.value === v)
          return (
            <GameChip
              key={v}
              label={opt?.label ?? v}
              color="primary"
              variant="soft"
              size="sm"
              glowColor={opt?.color}
            />
          )
        })}
      </Stack>
    )
  }

  if (field.fieldType === 'select') {
    const opt = (field.options ?? []).find((o) => o.value === value)
    return (
      <GameChip
        label={opt?.label ?? String(value)}
        color="primary"
        variant="soft"
        size="md"
        glowColor={opt?.color}
      />
    )
  }

  if (field.fieldType === 'boolean') {
    return (
      <GameChip
        label={value ? 'Yes' : 'No'}
        color={value ? 'success' : 'default'}
        variant="soft"
        size="md"
      />
    )
  }

  return (
    <Typography
      sx={{
        fontFamily: 'var(--game-font-body)',
        fontSize: '0.9rem',
        color: 'var(--game-text-primary)',
      }}
    >
      {String(value)}
    </Typography>
  )
}

// =============================================================================
// COMPONENT
// =============================================================================

/**
 * GameField — universal field renderer.
 *
 * Renders the right Game* input for a `GameFieldDefinition`. The 8 supported
 * field types are 1:1 with `CustomFieldFormArtifact`, so a curator-authored
 * form maps cleanly onto a stack of GameFields.
 *
 * `readOnly` flips the field to a chip/label display — useful for surfacing
 * existing entity values without editing.
 */
export const GameField = forwardRef<HTMLDivElement, GameFieldProps>(
  function GameField(
    {
      field,
      value,
      onChange,
      error,
      disabled = false,
      readOnly = false,
      suggestedValue,
      agentId,
      agentContext,
    },
    ref,
  ) {
    const hasError = Boolean(error)
    const width: GameFieldWidth = field.width ?? 'full'

    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'field',
      'data-field-name': field.name,
      'data-field-type': field.fieldType,
      'data-required': field.required ? 'true' : 'false',
      ...(agentId && { 'data-agent-id': agentId }),
      ...Object.fromEntries(
        Object.entries(agentContext || {}).map(([k, v]) => [
          `data-agent-${k}`,
          v,
        ]),
      ),
    }

    const renderInput = () => {
      if (readOnly) return renderReadOnlyDisplay(field, value)
      switch (field.fieldType) {
        case 'text':
          return renderText(field, value, onChange, disabled, hasError)
        case 'number':
          return renderNumber(field, value, onChange, disabled, hasError)
        case 'textarea':
          return renderTextarea(field, value, onChange, disabled, hasError)
        case 'select':
          return renderSelect(field, value, onChange, disabled, hasError)
        case 'multi_select':
          return renderMultiSelect(field, value, onChange, disabled)
        case 'boolean':
          return renderBoolean(field, value, onChange, disabled)
        case 'date':
          return renderDate(field, value, onChange, disabled, hasError, false)
        case 'datetime':
          return renderDate(field, value, onChange, disabled, hasError, true)
        case 'key_capture':
          return renderKeyCapture(field, value, onChange, disabled, hasError)
        default:
          return null
      }
    }

    const helper = error || field.description
    const showSuggestion =
      suggestedValue !== undefined &&
      suggestedValue !== null &&
      suggestedValue !== value &&
      !readOnly

    return (
      <FieldRoot
        ref={ref}
        $width={width}
        $hasError={hasError}
        {...agentDataAttrs}
      >
        <Label htmlFor={field.name} $required={Boolean(field.required)}>
          {field.label}
        </Label>
        {renderInput()}
        {helper && (
          <HelperText component="span" $error={hasError}>
            {helper}
          </HelperText>
        )}
        {showSuggestion && (
          <Stack direction="row" gap={0.5} alignItems="center" mt={0.25}>
            <Typography
              component="span"
              sx={{
                fontFamily: 'var(--game-font-body)',
                fontSize: '0.7rem',
                color: 'var(--game-text-muted)',
              }}
            >
              Suggested:
            </Typography>
            <GameChip
              size="sm"
              variant="soft"
              color="info"
              label={String(suggestedValue)}
              clickable
              onClick={() => onChange(suggestedValue)}
            />
          </Stack>
        )}
      </FieldRoot>
    )
  },
)

// =============================================================================
// ARTIFACT ADAPTER
// =============================================================================

/**
 * Convert a snake_case field from `CustomFieldFormArtifact.data.fields[]` into
 * the camelCase `GameFieldDefinition` shape consumed by GameField/GameForm.
 *
 * Curator-emitted artifacts use the platform's data contract (snake_case);
 * frontend components prefer camelCase. This adapter lets both stay
 * idiomatic.
 */
export function fieldFromArtifact(field: {
  name: string
  label: string
  field_type: GameFieldType
  description?: string
  required?: boolean
  default_value?: unknown
  options?: GameFieldOption[]
  validation?: {
    min?: number
    max?: number
    pattern?: string
    min_length?: number
    max_length?: number
  }
}): GameFieldDefinition {
  return {
    name: field.name,
    label: field.label,
    fieldType: field.field_type,
    description: field.description,
    required: field.required,
    defaultValue: field.default_value,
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

export default GameField
