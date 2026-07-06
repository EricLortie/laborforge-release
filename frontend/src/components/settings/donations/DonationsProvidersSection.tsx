import React, { useCallback, useMemo, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import PaymentIcon from '@mui/icons-material/Payment'
import { Alert, Grid, Typography } from '@mui/material'
import type {
  AdminProvider,
  ProviderCreatePayload,
  ProviderUpdatePayload,
} from '../../../api/donations'
import { AuthenticatedSectionCard } from '../../authenticated'
import { ProviderCard } from '../../card/ProviderCard'
import { GameButton, GameDialog, GameForm, type GameFieldDefinition } from '../../game'
import {
  DONATION_PROVIDER_TYPES,
  isExternalProviderType,
  validatePaymentUrl,
} from './donationsUtils'

const defaultProviderValues: Record<string, unknown> = {
  provider_type: 'kofi',
  name: '',
  payment_url: '',
  button_text: '',
  icon: 'coffee',
  color: '#FF5E5B',
  sort_order: '0',
  is_primary: false,
  is_enabled: true,
}

function providerToFormValues(provider: AdminProvider): Record<string, unknown> {
  return {
    provider_type: provider.provider_type,
    name: provider.name,
    payment_url: provider.payment_url ?? '',
    button_text: provider.button_text ?? '',
    icon: provider.icon ?? 'card',
    color: provider.color ?? '#607D8B',
    sort_order: String(provider.sort_order),
    is_primary: provider.is_primary,
    is_enabled: provider.is_enabled,
  }
}

function buildProviderFormFields(providerType: string): GameFieldDefinition[] {
  const external = isExternalProviderType(providerType)
  const fields: GameFieldDefinition[] = [
    {
      name: 'provider_type',
      label: 'Provider type',
      fieldType: 'select',
      width: 'half',
      required: true,
      options: DONATION_PROVIDER_TYPES.map((t) => ({ value: t.value, label: t.label })),
    },
    {
      name: 'name',
      label: 'Display name',
      fieldType: 'text',
      width: 'half',
      required: true,
      placeholder: 'Ko-fi',
    },
    {
      name: 'payment_url',
      label: 'Payment URL',
      fieldType: 'text',
      width: 'full',
      placeholder: external ? 'https://ko-fi.com/yourname' : 'https://buy.stripe.com/...',
      description: external
        ? 'Donors are sent to this external URL.'
        : 'Optional Payment Link URL, or leave empty when platform Stripe Checkout handles payment.',
      required: external,
    },
    {
      name: 'button_text',
      label: 'Button text',
      fieldType: 'text',
      width: 'full',
      placeholder: 'Support on Ko-fi',
    },
    { name: 'icon', label: 'Icon key', fieldType: 'text', width: 'half', placeholder: 'coffee' },
    { name: 'color', label: 'Brand color', fieldType: 'text', width: 'half', placeholder: '#FF5E5B' },
    { name: 'sort_order', label: 'Sort order', fieldType: 'number', width: 'half' },
    { name: 'is_primary', label: 'Primary provider', fieldType: 'boolean', width: 'half' },
    { name: 'is_enabled', label: 'Enabled', fieldType: 'boolean', width: 'half' },
  ]
  return fields
}

interface DonationsProvidersSectionProps {
  providers: AdminProvider[] | undefined
  isPageEnabled: boolean
  onCreate: (payload: ProviderCreatePayload) => Promise<void>
  onUpdate: (id: number, payload: ProviderUpdatePayload) => Promise<void>
  onDelete: (id: number) => Promise<void>
  mutating: boolean
}

export default function DonationsProvidersSection({
  providers,
  isPageEnabled,
  onCreate,
  onUpdate,
  onDelete,
  mutating,
}: DonationsProvidersSectionProps) {
  const [dialogOpen, setDialogOpen] = useState(false)
  const [editingProvider, setEditingProvider] = useState<AdminProvider | null>(null)
  const [formValues, setFormValues] = useState<Record<string, unknown>>(defaultProviderValues)
  const [formErrors, setFormErrors] = useState<Record<string, string>>({})
  const [deleteTarget, setDeleteTarget] = useState<AdminProvider | null>(null)

  const providerType = String(formValues.provider_type ?? 'kofi')
  const formFields = useMemo(() => buildProviderFormFields(providerType), [providerType])

  const primaryCount = useMemo(
    () => (providers ?? []).filter((p) => p.is_primary && p.is_enabled).length,
    [providers],
  )

  const openCreate = useCallback(() => {
    setEditingProvider(null)
    setFormValues({ ...defaultProviderValues })
    setFormErrors({})
    setDialogOpen(true)
  }, [])

  const openEdit = useCallback((provider: AdminProvider) => {
    setEditingProvider(provider)
    setFormValues(providerToFormValues(provider))
    setFormErrors({})
    setDialogOpen(true)
  }, [])

  const closeDialog = useCallback(() => {
    setDialogOpen(false)
    setEditingProvider(null)
    setFormErrors({})
  }, [])

  const validateForm = useCallback((): boolean => {
    const errors: Record<string, string> = {}
    if (!String(formValues.name ?? '').trim()) {
      errors.name = 'Display name is required'
    }
    if (!String(formValues.provider_type ?? '').trim()) {
      errors.provider_type = 'Provider type is required'
    }
    const urlRequired = isExternalProviderType(String(formValues.provider_type ?? ''))
    const urlErr = validatePaymentUrl(String(formValues.payment_url ?? ''), urlRequired)
    if (urlErr) errors.payment_url = urlErr
    setFormErrors(errors)
    return Object.keys(errors).length === 0
  }, [formValues])

  const handleSave = useCallback(async () => {
    if (!validateForm()) return
    const base = {
      provider_type: String(formValues.provider_type).trim(),
      name: String(formValues.name).trim(),
      payment_url: String(formValues.payment_url ?? '').trim() || undefined,
      icon: String(formValues.icon ?? '').trim() || undefined,
      color: String(formValues.color ?? '').trim() || undefined,
      button_text: String(formValues.button_text ?? '').trim() || undefined,
      is_primary: Boolean(formValues.is_primary),
      sort_order: parseInt(String(formValues.sort_order ?? '0'), 10) || 0,
    }
    if (editingProvider) {
      await onUpdate(editingProvider.id, {
        ...base,
        is_enabled: Boolean(formValues.is_enabled),
      })
    } else {
      await onCreate(base)
    }
    closeDialog()
  }, [closeDialog, editingProvider, formValues, onCreate, onUpdate, validateForm])

  const sortedProviders = useMemo(
    () => [...(providers ?? [])].sort((a, b) => a.sort_order - b.sort_order),
    [providers],
  )

  return (
    <AuthenticatedSectionCard
      title="Payment methods"
      description="External payout links and alternative ways to support this ecosystem."
      actions={
        <GameButton variant="primary" size="sm" startIcon={<AddIcon />} onClick={openCreate}>
          Add method
        </GameButton>
      }
      sx={{ mb: 3 }}
    >
      {primaryCount > 1 && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          Multiple primary payment methods are marked. Only one should be primary for custom amounts.
        </Alert>
      )}

      {isPageEnabled && sortedProviders.length === 0 && (
        <Alert severity="info" sx={{ mb: 2 }}>
          Add Ko-fi, GitHub Sponsors, or another payment URL so donors can contribute.
        </Alert>
      )}

      {sortedProviders.length === 0 ? (
        <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
          No payment methods configured.
        </Typography>
      ) : (
        <Grid container spacing={2}>
          {sortedProviders.map((provider) => (
            <Grid item xs={12} sm={6} md={4} key={provider.id}>
              <ProviderCard
                name={provider.name}
                icon={<PaymentIcon sx={{ color: provider.color ?? 'var(--game-text-muted)' }} />}
                unavailable={!provider.is_enabled}
                leftBadges={[
                  {
                    label: provider.is_enabled ? 'On' : 'Off',
                    color: provider.is_enabled ? 'success' : 'default',
                    variant: 'filled',
                  },
                  ...(provider.is_primary
                    ? [{ label: 'Primary', color: 'primary' as const, variant: 'filled' as const }]
                    : []),
                ]}
                rightBadges={[
                  { label: provider.provider_type, variant: 'outlined' },
                  {
                    label: provider.payment_url ? 'URL set' : 'Missing URL',
                    color: provider.payment_url ? 'success' : 'warning',
                    variant: 'outlined',
                  },
                ]}
                infoFields={[
                  { label: 'Button', value: provider.button_text ?? provider.name },
                  {
                    label: 'URL',
                    value: provider.payment_url ?? 'Not set',
                    monospace: Boolean(provider.payment_url),
                  },
                ]}
                actions={[
                  {
                    label: 'Edit',
                    icon: <EditIcon />,
                    onClick: () => openEdit(provider),
                    variant: 'outlined',
                  },
                  {
                    label: 'Delete',
                    icon: <DeleteIcon />,
                    onClick: () => setDeleteTarget(provider),
                    variant: 'outlined',
                    color: 'error',
                  },
                ]}
              />
            </Grid>
          ))}
        </Grid>
      )}

      <GameDialog
        open={dialogOpen}
        onClose={closeDialog}
        title={editingProvider ? 'Edit payment method' : 'Add payment method'}
        size="md"
        disableAnimations
        actions={
          <>
            <GameButton variant="ghost" size="md" onClick={closeDialog} disabled={mutating}>
              Cancel
            </GameButton>
            <GameButton variant="primary" size="md" loading={mutating} onClick={() => void handleSave()}>
              {editingProvider ? 'Update' : 'Create'}
            </GameButton>
          </>
        }
      >
        <GameForm
          fields={formFields}
          values={formValues}
          errors={formErrors}
          onChange={(name, value) => setFormValues((prev) => ({ ...prev, [name]: value }))}
          hideActions
          layout="grid"
        />
      </GameDialog>

      <GameDialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        title="Delete payment method"
        variant="danger"
        size="sm"
        disableAnimations
        actions={
          <>
            <GameButton variant="ghost" size="md" onClick={() => setDeleteTarget(null)} disabled={mutating}>
              Cancel
            </GameButton>
            <GameButton
              variant="danger"
              size="md"
              loading={mutating}
              onClick={() => {
                if (deleteTarget) {
                  void onDelete(deleteTarget.id).then(() => setDeleteTarget(null))
                }
              }}
            >
              Delete
            </GameButton>
          </>
        }
      >
        <Typography sx={{ color: 'var(--game-text-secondary)' }}>
          Delete payment method &quot;{deleteTarget?.name}&quot;? This cannot be undone.
        </Typography>
      </GameDialog>
    </AuthenticatedSectionCard>
  )
}
