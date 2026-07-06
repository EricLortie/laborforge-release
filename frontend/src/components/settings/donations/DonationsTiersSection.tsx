import React, { useCallback, useMemo, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import { Alert, Grid, Typography } from '@mui/material'
import type {
  AdminTier,
  TierCreatePayload,
  TierUpdatePayload,
} from '../../../api/donations'
import { AuthenticatedSectionCard } from '../../authenticated'
import { ProviderCard } from '../../card/ProviderCard'
import { GameButton, GameDialog, GameForm, type GameFieldDefinition } from '../../game'
import { validatePaymentUrl, validateTierSlug } from './donationsUtils'

const TIER_ICON_OPTIONS = [
  { value: 'coin', label: 'Coin' },
  { value: 'bolt', label: 'Bolt' },
  { value: 'sparkle', label: 'Sparkle' },
  { value: 'rocket', label: 'Rocket' },
]

const defaultTierValues: Record<string, unknown> = {
  slug: '',
  name: '',
  amount: '5',
  currency: 'USD',
  description: '',
  tagline: '',
  icon: 'coin',
  color: '#FFD700',
  payment_url: '',
  stripe_price_id: '',
  sort_order: '0',
  is_popular: false,
  is_enabled: true,
}

function tierToFormValues(tier: AdminTier): Record<string, unknown> {
  return {
    slug: tier.slug,
    name: tier.name,
    amount: String(tier.amount),
    currency: tier.currency,
    description: tier.description ?? '',
    tagline: tier.tagline ?? '',
    icon: tier.icon,
    color: tier.color,
    payment_url: tier.payment_url ?? '',
    stripe_price_id: tier.stripe_price_id ?? '',
    sort_order: String(tier.sort_order),
    is_popular: tier.is_popular,
    is_enabled: tier.is_enabled,
  }
}

const TIER_FORM_FIELDS: GameFieldDefinition[] = [
  { name: 'slug', label: 'Slug', fieldType: 'text', width: 'half', required: true, placeholder: 'bronze' },
  { name: 'name', label: 'Name', fieldType: 'text', width: 'half', required: true, placeholder: 'Bronze Token' },
  { name: 'amount', label: 'Amount', fieldType: 'number', width: 'half', required: true, validation: { min: 0.01 } },
  { name: 'currency', label: 'Currency', fieldType: 'text', width: 'half', placeholder: 'USD' },
  { name: 'description', label: 'Description', fieldType: 'textarea', width: 'full' },
  { name: 'tagline', label: 'Tagline', fieldType: 'text', width: 'full', placeholder: '1 CREDIT' },
  {
    name: 'icon',
    label: 'Icon',
    fieldType: 'select',
    width: 'half',
    options: TIER_ICON_OPTIONS,
  },
  { name: 'color', label: 'Color', fieldType: 'text', width: 'half', placeholder: '#FFD700' },
  {
    name: 'payment_url',
    label: 'Payment URL',
    fieldType: 'text',
    width: 'full',
    placeholder: 'https://buy.stripe.com/...',
    description: 'Tier clicks open this URL. Required unless platform Stripe Checkout is wired.',
  },
  {
    name: 'stripe_price_id',
    label: 'Stripe price ID',
    fieldType: 'text',
    width: 'full',
    placeholder: 'price_...',
    description: 'Optional. Used when dynamic Stripe Checkout is enabled.',
  },
  { name: 'sort_order', label: 'Sort order', fieldType: 'number', width: 'half' },
  { name: 'is_popular', label: 'Mark as popular', fieldType: 'boolean', width: 'half' },
  { name: 'is_enabled', label: 'Enabled', fieldType: 'boolean', width: 'half' },
]

interface DonationsTiersSectionProps {
  tiers: AdminTier[] | undefined
  isPageEnabled: boolean
  onCreate: (payload: TierCreatePayload) => Promise<void>
  onUpdate: (id: number, payload: TierUpdatePayload) => Promise<void>
  onDelete: (id: number) => Promise<void>
  mutating: boolean
}

export default function DonationsTiersSection({
  tiers,
  isPageEnabled,
  onCreate,
  onUpdate,
  onDelete,
  mutating,
}: DonationsTiersSectionProps) {
  const [dialogOpen, setDialogOpen] = useState(false)
  const [editingTier, setEditingTier] = useState<AdminTier | null>(null)
  const [formValues, setFormValues] = useState<Record<string, unknown>>(defaultTierValues)
  const [formErrors, setFormErrors] = useState<Record<string, string>>({})
  const [deleteTarget, setDeleteTarget] = useState<AdminTier | null>(null)

  const openCreate = useCallback(() => {
    setEditingTier(null)
    setFormValues({ ...defaultTierValues })
    setFormErrors({})
    setDialogOpen(true)
  }, [])

  const openEdit = useCallback((tier: AdminTier) => {
    setEditingTier(tier)
    setFormValues(tierToFormValues(tier))
    setFormErrors({})
    setDialogOpen(true)
  }, [])

  const closeDialog = useCallback(() => {
    setDialogOpen(false)
    setEditingTier(null)
    setFormErrors({})
  }, [])

  const validateForm = useCallback((): boolean => {
    const errors: Record<string, string> = {}
    const slugErr = validateTierSlug(String(formValues.slug ?? ''))
    if (slugErr) errors.slug = slugErr
    if (!String(formValues.name ?? '').trim()) {
      errors.name = 'Name is required'
    }
    const amount = parseFloat(String(formValues.amount ?? ''))
    if (Number.isNaN(amount) || amount <= 0) {
      errors.amount = 'Amount must be greater than zero'
    }
    const urlErr = validatePaymentUrl(String(formValues.payment_url ?? ''), false)
    if (urlErr) errors.payment_url = urlErr
    setFormErrors(errors)
    return Object.keys(errors).length === 0
  }, [formValues])

  const handleSave = useCallback(async () => {
    if (!validateForm()) return
    const base = {
      slug: String(formValues.slug).trim(),
      name: String(formValues.name).trim(),
      amount: parseFloat(String(formValues.amount)),
      currency: String(formValues.currency || 'USD').trim(),
      description: String(formValues.description ?? '').trim() || undefined,
      tagline: String(formValues.tagline ?? '').trim() || undefined,
      icon: String(formValues.icon ?? 'coin'),
      color: String(formValues.color ?? '#FFD700'),
      payment_url: String(formValues.payment_url ?? '').trim() || undefined,
      stripe_price_id: String(formValues.stripe_price_id ?? '').trim() || undefined,
      sort_order: parseInt(String(formValues.sort_order ?? '0'), 10) || 0,
      is_popular: Boolean(formValues.is_popular),
    }
    if (editingTier) {
      await onUpdate(editingTier.id, {
        ...base,
        is_enabled: Boolean(formValues.is_enabled),
      })
    } else {
      await onCreate(base)
    }
    closeDialog()
  }, [closeDialog, editingTier, formValues, onCreate, onUpdate, validateForm])

  const sortedTiers = useMemo(
    () => [...(tiers ?? [])].sort((a, b) => a.sort_order - b.sort_order),
    [tiers],
  )

  return (
    <AuthenticatedSectionCard
      title="Donation tiers"
      description="Preset amounts shown on the public donate page."
      actions={
        <GameButton variant="primary" size="sm" startIcon={<AddIcon />} onClick={openCreate}>
          Add tier
        </GameButton>
      }
      sx={{ mb: 3 }}
    >
      {isPageEnabled && sortedTiers.length === 0 && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          No tiers configured. Add at least one tier with a payment URL, or configure payment methods below.
        </Alert>
      )}

      {sortedTiers.length === 0 ? (
        <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
          No donation tiers yet.
        </Typography>
      ) : (
        <Grid container spacing={2}>
          {sortedTiers.map((tier) => (
            <Grid item xs={12} sm={6} md={4} key={tier.id}>
              <ProviderCard
                name={tier.name}
                description={tier.description ?? undefined}
                unavailable={!tier.is_enabled}
                borderColor={tier.is_popular ? tier.color : undefined}
                leftBadges={[
                  {
                    label: tier.is_enabled ? 'On' : 'Off',
                    color: tier.is_enabled ? 'success' : 'default',
                    variant: 'filled',
                  },
                  ...(tier.is_popular
                    ? [{ label: 'Popular', color: 'primary' as const, variant: 'filled' as const }]
                    : []),
                ]}
                rightBadges={[
                  {
                    label: tier.payment_url ? 'URL set' : 'Missing URL',
                    color: tier.payment_url ? 'success' : 'warning',
                    variant: 'outlined',
                  },
                ]}
                infoFields={[
                  { label: 'Amount', value: `$${tier.amount} ${tier.currency}` },
                  { label: 'Slug', value: tier.slug, monospace: true },
                  { label: 'Tagline', value: tier.tagline ?? '—' },
                ]}
                actions={[
                  {
                    label: 'Edit',
                    icon: <EditIcon />,
                    onClick: () => openEdit(tier),
                    variant: 'outlined',
                  },
                  {
                    label: 'Delete',
                    icon: <DeleteIcon />,
                    onClick: () => setDeleteTarget(tier),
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
        title={editingTier ? 'Edit tier' : 'Add tier'}
        size="md"
        disableAnimations
        actions={
          <>
            <GameButton variant="ghost" size="md" onClick={closeDialog} disabled={mutating}>
              Cancel
            </GameButton>
            <GameButton variant="primary" size="md" loading={mutating} onClick={() => void handleSave()}>
              {editingTier ? 'Update' : 'Create'}
            </GameButton>
          </>
        }
      >
        <GameForm
          fields={TIER_FORM_FIELDS}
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
        title="Delete tier"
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
          Delete tier &quot;{deleteTarget?.name}&quot;? This cannot be undone.
        </Typography>
      </GameDialog>
    </AuthenticatedSectionCard>
  )
}
