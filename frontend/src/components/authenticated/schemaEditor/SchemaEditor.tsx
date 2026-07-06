import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { GamePanel, GameForm, GameButton, GameDialog } from '../../game'
import type { EditorContext, EditorSchema, EditorValues } from './types'
import { validateSchema, visibleSections } from './validation'

/**
 * SchemaEditor — the one generic renderer for the authenticated editor
 * framework. Turns an `EditorSchema` into a GameTheme tabbed form: visible
 * sections become tabs, declarative fields render through `GameForm`
 * (`GameField`), and rich sub-editors plug in via a section's `render`.
 *
 * It owns ONLY presentation + form mechanics: tabs, visibility, validation
 * aggregation, dirty tracking, the unsaved-changes guard, and the footer. The
 * host page owns the data: loading the entity, building `initialValues`, and
 * implementing `onSubmit`.
 *
 * GameTheme only — no raw MUI. Agent accessibility is inherited from the Game
 * primitives (every field/form/panel carries `data-*` attributes the WebMCP
 * bridge drives), so the same editor is operable by humans and agents.
 *
 * See docs/architecture/AUTHENTICATED_EDITOR_FRAMEWORK.md.
 */
export interface SchemaEditorProps<
  V = EditorValues,
  E = unknown,
> {
  schema: EditorSchema<V, E>
  context: EditorContext<E>
  initialValues: V
  onSubmit: (values: V) => void | Promise<void>
  onCancel?: () => void
  submitLabel?: string
  /** Submitting state — disables the form and shows the submit button loading. */
  loading?: boolean
  /** Root agent id for the WebMCP bridge. */
  agentId?: string
}

export function SchemaEditor<
  V = EditorValues,
  E = unknown,
>({
  schema,
  context,
  initialValues,
  onSubmit,
  onCancel,
  submitLabel = 'Save',
  loading = false,
  agentId,
}: SchemaEditorProps<V, E>) {
  const sections = useMemo(
    () => visibleSections(schema, context),
    [schema, context],
  )

  const [values, setValuesState] = useState<V>(initialValues)
  const [initialSnapshot, setInitialSnapshot] = useState<V>(initialValues)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [activeTab, setActiveTab] = useState<string>(sections[0]?.id ?? '')
  const [confirmCancel, setConfirmCancel] = useState(false)

  // Re-sync when async-loaded initial data arrives (e.g. a job stack). The
  // dirty check compares against this snapshot.
  useEffect(() => {
    setValuesState(initialValues)
    setInitialSnapshot(initialValues)
    setErrors({})
  }, [initialValues])

  // Keep the active tab valid if visibility changes underneath it.
  useEffect(() => {
    if (sections.length && !sections.some((s) => s.id === activeTab)) {
      setActiveTab(sections[0].id)
    }
  }, [sections, activeTab])

  const dirty = useMemo(
    () => JSON.stringify(values) !== JSON.stringify(initialSnapshot),
    [values, initialSnapshot],
  )

  // Warn on tab/window close with unsaved changes.
  useEffect(() => {
    const handler = (e: BeforeUnloadEvent) => {
      if (dirty) {
        e.preventDefault()
        e.returnValue = ''
      }
    }
    window.addEventListener('beforeunload', handler)
    return () => window.removeEventListener('beforeunload', handler)
  }, [dirty])

  const setValue = useCallback((name: string, value: unknown) => {
    setValuesState((prev) => ({ ...(prev as Record<string, unknown>), [name]: value }) as V)
    setErrors((prev) => {
      if (!prev[name]) return prev
      const next = { ...prev }
      delete next[name]
      return next
    })
  }, [])

  const setValues = useCallback((patch: Partial<V>) => {
    setValuesState((prev) => ({ ...(prev as Record<string, unknown>), ...(patch as Record<string, unknown>) }) as V)
  }, [])

  const handleSubmit = useCallback(async () => {
    const { errors: errs, firstErrorSectionId } = validateSchema(
      schema,
      context,
      values,
    )
    setErrors(errs)
    if (Object.keys(errs).length > 0) {
      if (firstErrorSectionId) setActiveTab(firstErrorSectionId)
      return
    }
    await onSubmit(values)
  }, [schema, context, values, onSubmit])

  const requestCancel = useCallback(() => {
    if (dirty) setConfirmCancel(true)
    else onCancel?.()
  }, [dirty, onCancel])

  const active = sections.find((s) => s.id === activeTab) ?? sections[0]
  const multiTab = sections.length > 1

  const footer = (
    <div
      style={{
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        gap: 12,
      }}
    >
      <GameButton variant="ghost" onClick={requestCancel} disabled={loading}>
        Cancel
      </GameButton>
      <div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
        {dirty && (
          <span style={{ fontSize: 12, color: 'var(--game-text-muted)' }}>
            Unsaved changes
          </span>
        )}
        <GameButton
          variant="primary"
          onClick={handleSubmit}
          loading={loading}
          disabled={loading}
        >
          {submitLabel}
        </GameButton>
      </div>
    </div>
  )

  return (
    <>
      <GamePanel
        tabs={multiTab ? sections.map((s) => ({ id: s.id, label: s.label, icon: s.icon })) : undefined}
        activeTab={multiTab ? activeTab : undefined}
        onTabChange={multiTab ? setActiveTab : undefined}
        title={multiTab ? undefined : active?.label}
        subtitle={active?.description}
        footer={footer}
        agentId={agentId}
        agentSection="schema-editor"
      >
        {active &&
          (active.render
            ? active.render({ values, ctx: context, errors, setValue, setValues })
            : (
              <GameForm
                fields={active.fields ?? []}
                values={values as unknown as Record<string, unknown>}
                errors={errors}
                onChange={setValue}
                layout={active.layout ?? 'stacked'}
                hideActions
                agentId={agentId}
                agentSection={active.id}
              />
            ))}
      </GamePanel>

      <GameDialog
        open={confirmCancel}
        onClose={() => setConfirmCancel(false)}
        title="Discard unsaved changes?"
        description="You have unsaved changes. Leaving now will discard them."
        actions={
          <>
            <GameButton variant="ghost" onClick={() => setConfirmCancel(false)}>
              Keep editing
            </GameButton>
            <GameButton
              variant="danger"
              onClick={() => {
                setConfirmCancel(false)
                onCancel?.()
              }}
            >
              Discard
            </GameButton>
          </>
        }
      />
    </>
  )
}

export default SchemaEditor
