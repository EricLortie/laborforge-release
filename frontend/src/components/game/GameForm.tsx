import React, { forwardRef, useCallback, useMemo } from 'react'
import { Box, Stack, Typography, styled } from '@mui/material'
import { GameButton } from './GameButton'
import { GameField, GameFieldDefinition } from './GameField'

// =============================================================================
// TYPES
// =============================================================================

export type GameFormLayout = 'stacked' | 'grid'

export interface GameFormProps {
  /** Field definitions (use `fieldFromArtifact` to adapt curator output) */
  fields: GameFieldDefinition[]
  /** Current values keyed by field.name */
  values: Record<string, unknown>
  /** Inline errors keyed by field.name */
  errors?: Record<string, string>
  /** Suggested values keyed by field.name (typically curator-inferred) */
  suggestedValues?: Record<string, unknown>
  /** Called whenever a field value changes */
  onChange: (name: string, value: unknown) => void
  /** Optional submit handler (omit to render a non-submitting form) */
  onSubmit?: (values: Record<string, unknown>) => void | Promise<void>
  /** Optional cancel handler */
  onCancel?: () => void
  /** Header title */
  title?: React.ReactNode
  /** Header description / context */
  description?: React.ReactNode
  /** Submit button label */
  submitLabel?: string
  /** Cancel button label */
  cancelLabel?: string
  /** Submit button variant */
  submitVariant?: 'primary' | 'success' | 'danger'
  /** Submitting state — disables form, shows loading on submit button */
  loading?: boolean
  /** Read-only mode — render values as chips, hide submit/cancel */
  readOnly?: boolean
  /** Layout: stacked (full-width column) or grid (uses field.width hints) */
  layout?: GameFormLayout
  /** Hide the action row (submit/cancel) */
  hideActions?: boolean

  // Agent accessibility
  agentId?: string
  agentSection?: string
  agentContext?: Record<string, string>
}

// =============================================================================
// LAYOUT
// =============================================================================

const FormRoot = styled('form')({
  display: 'flex',
  flexDirection: 'column',
  gap: '16px',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-primary)',
})

const Header = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  gap: '4px',
  paddingBottom: '8px',
  borderBottom: '1px solid var(--game-border-subtle)',
})

const Title = styled(Typography)({
  fontFamily: 'var(--game-font-heading)',
  fontSize: '1rem',
  fontWeight: 700,
  color: 'var(--game-text-primary)',
  letterSpacing: '0.02em',
})

const Description = styled(Typography)({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.85rem',
  color: 'var(--game-text-secondary)',
  lineHeight: 1.5,
})

const FieldsGrid = styled(Box)<{ $layout: GameFormLayout }>(({ $layout }) => ({
  display: 'flex',
  flexDirection: $layout === 'grid' ? 'row' : 'column',
  flexWrap: $layout === 'grid' ? 'wrap' : 'nowrap',
  gap: '16px',
}))

const ActionRow = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'flex-end',
  gap: '12px',
  paddingTop: '12px',
  borderTop: '1px solid var(--game-border-subtle)',
})

// =============================================================================
// COMPONENT
// =============================================================================

/**
 * GameForm — curator-friendly form layout.
 *
 * Renders a stack (or width-aware grid) of GameField inputs with an optional
 * header and a submit/cancel row. The contract maps directly onto a
 * `CustomFieldFormArtifact` from the curator agent, so a handler can pass
 * the artifact's `fields` (after `fieldFromArtifact`) plus a `values` state
 * dictionary and get a usable form for free.
 *
 * For agential UI: pair with `<GameDialog>` (size="md") to show a curator
 * form modal, or render inline alongside a conversation. The `readOnly`
 * mode is useful for displaying captured entity values without editing.
 */
export const GameForm = forwardRef<HTMLFormElement, GameFormProps>(
  function GameForm(
    {
      fields,
      values,
      errors,
      suggestedValues,
      onChange,
      onSubmit,
      onCancel,
      title,
      description,
      submitLabel = 'Submit',
      cancelLabel = 'Cancel',
      submitVariant = 'primary',
      loading = false,
      readOnly = false,
      layout = 'stacked',
      hideActions = false,
      agentId,
      agentSection,
      agentContext,
    },
    ref,
  ) {
    const handleSubmit = useCallback(
      (e: React.FormEvent<HTMLFormElement>) => {
        e.preventDefault()
        if (loading || readOnly) return
        if (onSubmit) onSubmit(values)
      },
      [onSubmit, values, loading, readOnly],
    )

    const hasErrors = useMemo(
      () => Boolean(errors && Object.keys(errors).length > 0),
      [errors],
    )

    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'form',
      'data-layout': layout,
      'data-loading': loading ? 'true' : 'false',
      'data-read-only': readOnly ? 'true' : 'false',
      'data-field-count': String(fields.length),
      ...(agentId && { 'data-agent-id': agentId }),
      ...(agentSection && { 'data-agent-section': agentSection }),
      ...Object.fromEntries(
        Object.entries(agentContext || {}).map(([k, v]) => [
          `data-agent-${k}`,
          v,
        ]),
      ),
    }

    return (
      <FormRoot
        ref={ref}
        onSubmit={handleSubmit}
        noValidate
        {...(agentDataAttrs as Record<string, string>)}
      >
        {(title || description) && (
          <Header>
            {title && (
              <Title component="h3">{title}</Title>
            )}
            {description && <Description>{description}</Description>}
          </Header>
        )}

        <FieldsGrid $layout={layout}>
          {fields.map((field) => (
            <GameField
              key={field.name}
              field={field}
              value={values[field.name] ?? field.defaultValue}
              onChange={(v) => onChange(field.name, v)}
              error={errors?.[field.name]}
              disabled={loading}
              readOnly={readOnly}
              suggestedValue={suggestedValues?.[field.name]}
              agentId={agentId ? `${agentId}-${field.name}` : undefined}
            />
          ))}
        </FieldsGrid>

        {!hideActions && !readOnly && (onSubmit || onCancel) && (
          <ActionRow>
            {onCancel && (
              <GameButton
                type="button"
                variant="ghost"
                size="md"
                onClick={onCancel}
                disabled={loading}
                agentAction="cancel"
              >
                {cancelLabel}
              </GameButton>
            )}
            {onSubmit && (
              <GameButton
                type="submit"
                variant={submitVariant}
                size="md"
                loading={loading}
                disabled={loading || hasErrors}
                agentAction="submit"
              >
                {submitLabel}
              </GameButton>
            )}
          </ActionRow>
        )}
      </FormRoot>
    )
  },
)

export default GameForm
