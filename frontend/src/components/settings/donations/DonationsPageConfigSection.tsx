import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { Box } from '@mui/material'
import type { AdminConfig, ConfigUpdatePayload } from '../../../api/donations'
import { AuthenticatedSectionCard } from '../../authenticated'
import { GameButton, GameForm, type GameFieldDefinition } from '../../game'
import { adminConfigToFormValues } from './donationsUtils'

const PAGE_CONFIG_FIELDS: GameFieldDefinition[] = [
  {
    name: 'page_title',
    label: 'Page title',
    fieldType: 'text',
    width: 'full',
    placeholder: 'Insert Tokens to Continue',
  },
  {
    name: 'header_text',
    label: 'Header text',
    fieldType: 'text',
    width: 'half',
    placeholder: 'INSERT COIN',
  },
  {
    name: 'theme_color',
    label: 'Theme color',
    fieldType: 'text',
    width: 'half',
    placeholder: '#FFD700',
    description: 'Hex color for accents on the public donate page',
  },
  {
    name: 'subheader_text',
    label: 'Subheader',
    fieldType: 'textarea',
    width: 'full',
  },
  {
    name: 'disclaimer_text',
    label: 'Disclaimer',
    fieldType: 'textarea',
    width: 'full',
  },
  {
    name: 'thank_you_title',
    label: 'Thank you title',
    fieldType: 'text',
    width: 'half',
  },
  {
    name: 'thank_you_message',
    label: 'Thank you message',
    fieldType: 'textarea',
    width: 'full',
  },
  {
    name: 'show_countdown',
    label: 'Show countdown effect',
    fieldType: 'boolean',
    width: 'half',
  },
  {
    name: 'show_credit_counter',
    label: 'Show credit counter',
    fieldType: 'boolean',
    width: 'half',
    description: 'Platform: LLM credit burn. Tenants: cumulative settled donations.',
  },
]

interface DonationsPageConfigSectionProps {
  config: AdminConfig | null | undefined
  onSave: (payload: ConfigUpdatePayload) => Promise<void>
  saving: boolean
}

export default function DonationsPageConfigSection({
  config,
  onSave,
  saving,
}: DonationsPageConfigSectionProps) {
  const [values, setValues] = useState<Record<string, unknown>>({})
  const [dirty, setDirty] = useState(false)

  useEffect(() => {
    if (config) {
      setValues(adminConfigToFormValues(config))
      setDirty(false)
    }
  }, [config])

  const handleChange = useCallback((name: string, value: unknown) => {
    setValues((prev) => ({ ...prev, [name]: value }))
    setDirty(true)
  }, [])

  const handleSubmit = useCallback(async () => {
    const payload: ConfigUpdatePayload = {
      page_title: String(values.page_title ?? ''),
      header_text: String(values.header_text ?? ''),
      subheader_text: String(values.subheader_text ?? '') || undefined,
      disclaimer_text: String(values.disclaimer_text ?? '') || undefined,
      thank_you_title: String(values.thank_you_title ?? '') || undefined,
      thank_you_message: String(values.thank_you_message ?? '') || undefined,
      theme_color: String(values.theme_color ?? '') || undefined,
      show_countdown: Boolean(values.show_countdown),
      show_credit_counter: Boolean(values.show_credit_counter),
    }
    await onSave(payload)
    setDirty(false)
  }, [onSave, values])

  const submitDisabled = useMemo(() => saving || !dirty, [dirty, saving])

  return (
    <AuthenticatedSectionCard
      title="Page appearance"
      description="Copy and display options for the public donate page."
      sx={{ mb: 3 }}
    >
      <GameForm
        fields={PAGE_CONFIG_FIELDS}
        values={values}
        onChange={handleChange}
        onSubmit={handleSubmit}
        loading={saving}
        layout="grid"
        hideActions
      />
      <Box sx={{ display: 'flex', justifyContent: 'flex-end', pt: 2 }}>
        <GameButton
          variant="primary"
          size="md"
          loading={saving}
          disabled={submitDisabled}
          onClick={() => void handleSubmit()}
        >
          {saving ? 'Saving…' : 'Save appearance'}
        </GameButton>
      </Box>
    </AuthenticatedSectionCard>
  )
}
