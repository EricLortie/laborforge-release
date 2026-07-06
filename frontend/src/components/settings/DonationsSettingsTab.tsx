import React, { useCallback, useMemo, useState } from 'react'
import { Alert, Box, CircularProgress, Snackbar } from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ConfigUpdatePayload,
  ProviderCreatePayload,
  ProviderUpdatePayload,
  TierCreatePayload,
  TierUpdatePayload,
  createProvider,
  createTier,
  deleteProvider,
  deleteTier,
  getAdminConfig,
  getStats,
  listProviders,
  listTiers,
  updateConfig,
  updateProvider,
  updateTier,
} from '../../api/donations'
import { isAdminEcosystem } from '../../constants/ecosystems'
import { DiscoveryPageHeader } from '../common'
import { useEcosystem } from '../EcosystemProvider'
import DonationsHelpSection from './donations/DonationsHelpSection'
import DonationsOverviewSection from './donations/DonationsOverviewSection'
import DonationsPageConfigSection from './donations/DonationsPageConfigSection'
import DonationsProvidersSection from './donations/DonationsProvidersSection'
import DonationsTiersSection from './donations/DonationsTiersSection'
import { computeDonationLiveStatus } from './donations/donationsUtils'

type SnackbarState = {
  open: boolean
  message: string
  severity: 'success' | 'error'
}

/**
 * Donations settings — configure the public support/donate page per ecosystem.
 */
export default function DonationsSettingsTab() {
  const queryClient = useQueryClient()
  const { slug, id: ecosystemId } = useEcosystem()
  const [snackbar, setSnackbar] = useState<SnackbarState>({
    open: false,
    message: '',
    severity: 'success',
  })

  const showSuccess = useCallback((message: string) => {
    setSnackbar({ open: true, message, severity: 'success' })
  }, [])

  const showError = useCallback((message: string) => {
    setSnackbar({ open: true, message, severity: 'error' })
  }, [])

  const invalidateDonations = useCallback(() => {
    queryClient.invalidateQueries({ queryKey: ['donations'] })
  }, [queryClient])

  const { data: config, isLoading: configLoading } = useQuery({
    queryKey: ['donations', 'admin-config'],
    queryFn: getAdminConfig,
  })

  const { data: tiers, isLoading: tiersLoading } = useQuery({
    queryKey: ['donations', 'admin-tiers'],
    queryFn: () => listTiers(true),
  })

  const { data: providers, isLoading: providersLoading } = useQuery({
    queryKey: ['donations', 'admin-providers'],
    queryFn: () => listProviders(true),
  })

  const { data: stats } = useQuery({
    queryKey: ['donations', 'admin-stats'],
    queryFn: () => getStats(),
  })

  const configMutation = useMutation({
    mutationFn: (payload: ConfigUpdatePayload) => updateConfig(payload),
    onSuccess: () => {
      invalidateDonations()
      showSuccess('Donation settings saved')
    },
    onError: () => showError('Failed to save donation settings'),
  })

  const tierCreateMutation = useMutation({
    mutationFn: (payload: TierCreatePayload) => createTier(payload),
    onSuccess: () => {
      invalidateDonations()
      showSuccess('Tier created')
    },
    onError: () => showError('Failed to create tier'),
  })

  const tierUpdateMutation = useMutation({
    mutationFn: ({ id, payload }: { id: number; payload: TierUpdatePayload }) =>
      updateTier(id, payload),
    onSuccess: () => {
      invalidateDonations()
      showSuccess('Tier updated')
    },
    onError: () => showError('Failed to update tier'),
  })

  const tierDeleteMutation = useMutation({
    mutationFn: (id: number) => deleteTier(id),
    onSuccess: () => {
      invalidateDonations()
      showSuccess('Tier deleted')
    },
    onError: () => showError('Failed to delete tier'),
  })

  const providerCreateMutation = useMutation({
    mutationFn: (payload: ProviderCreatePayload) => createProvider(payload),
    onSuccess: () => {
      invalidateDonations()
      showSuccess('Payment method created')
    },
    onError: () => showError('Failed to create payment method'),
  })

  const providerUpdateMutation = useMutation({
    mutationFn: ({ id, payload }: { id: number; payload: ProviderUpdatePayload }) =>
      updateProvider(id, payload),
    onSuccess: () => {
      invalidateDonations()
      showSuccess('Payment method updated')
    },
    onError: () => showError('Failed to update payment method'),
  })

  const providerDeleteMutation = useMutation({
    mutationFn: (id: number) => deleteProvider(id),
    onSuccess: () => {
      invalidateDonations()
      showSuccess('Payment method deleted')
    },
    onError: () => showError('Failed to delete payment method'),
  })

  const handleToggleEnabled = useCallback(() => {
    configMutation.mutate({ is_enabled: !config?.is_enabled })
  }, [config?.is_enabled, configMutation])

  const handleSavePageConfig = useCallback(
    async (payload: ConfigUpdatePayload) => {
      await configMutation.mutateAsync(payload)
    },
    [configMutation],
  )

  const liveStatus = useMemo(
    () =>
      computeDonationLiveStatus(
        Boolean(config?.is_enabled),
        tiers ?? [],
        providers ?? [],
      ),
    [config?.is_enabled, providers, tiers],
  )

  const secretsSettingsPath = slug ? `/ecosystem/${slug}/settings/secrets` : '/settings/secrets'
  const showStripeReadiness = isAdminEcosystem(ecosystemId, slug)

  const tierMutating =
    tierCreateMutation.isPending ||
    tierUpdateMutation.isPending ||
    tierDeleteMutation.isPending

  const providerMutating =
    providerCreateMutation.isPending ||
    providerUpdateMutation.isPending ||
    providerDeleteMutation.isPending

  if (configLoading || tiersLoading || providersLoading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', py: 8 }}>
        <CircularProgress />
      </Box>
    )
  }

  return (
    <Box sx={{ p: 3, maxWidth: 1200, mx: 'auto' }}>
      <DiscoveryPageHeader
        title="Donations"
        description="Configure the public support page, tiers, and payment methods for this ecosystem."
        size="sm"
        marginBottom={3}
      />

      <DonationsOverviewSection
        isEnabled={Boolean(config?.is_enabled)}
        liveStatus={liveStatus}
        stats={stats}
        ecosystemSlug={slug}
        ecosystemId={ecosystemId}
        showStripeReadiness={showStripeReadiness}
        secretsSettingsPath={secretsSettingsPath}
        onToggleEnabled={handleToggleEnabled}
        togglePending={configMutation.isPending}
      />

      <DonationsPageConfigSection
        config={config}
        onSave={handleSavePageConfig}
        saving={configMutation.isPending}
      />

      <DonationsTiersSection
        tiers={tiers}
        isPageEnabled={Boolean(config?.is_enabled)}
        mutating={tierMutating}
        onCreate={(payload) => tierCreateMutation.mutateAsync(payload)}
        onUpdate={(id, payload) => tierUpdateMutation.mutateAsync({ id, payload })}
        onDelete={(id) => tierDeleteMutation.mutateAsync(id)}
      />

      <DonationsProvidersSection
        providers={providers}
        isPageEnabled={Boolean(config?.is_enabled)}
        mutating={providerMutating}
        onCreate={(payload) => providerCreateMutation.mutateAsync(payload)}
        onUpdate={(id, payload) => providerUpdateMutation.mutateAsync({ id, payload })}
        onDelete={(id) => providerDeleteMutation.mutateAsync(id)}
      />

      <DonationsHelpSection />

      <Snackbar
        open={snackbar.open}
        autoHideDuration={4000}
        onClose={() => setSnackbar((s) => ({ ...s, open: false }))}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      >
        <Alert
          severity={snackbar.severity}
          onClose={() => setSnackbar((s) => ({ ...s, open: false }))}
          sx={{ width: '100%' }}
        >
          {snackbar.message}
        </Alert>
      </Snackbar>
    </Box>
  )
}
