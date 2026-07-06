import React, { useEffect, useMemo, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Grid,
  MenuItem,
  Stack,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import type { KnowledgeVaultConfig, KnowledgeVaultProviderType, KnowledgeVaultRun } from '../../types'
import { useEcosystem } from '../EcosystemProvider'
import { getIntegrationReadiness, IntegrationSurfaceHeader } from './IntegrationContract'
import { GameChip } from '../game'

interface ConfigResponse {
  config: KnowledgeVaultConfig
  source: string
  is_inherited: boolean
  health: { status: string; details?: Record<string, unknown> }
  capabilities: Record<string, unknown>
  recent_runs: KnowledgeVaultRun[]
}

interface AvailableTypesResponse {
  providers: KnowledgeVaultProviderType[]
}

export default function KnowledgeVaultTab() {
  const queryClient = useQueryClient()
  const { slug } = useEcosystem()
  const [formData, setFormData] = useState<KnowledgeVaultConfig | null>(null)
  const [frontmatterJson, setFrontmatterJson] = useState('{}')
  const [linkJson, setLinkJson] = useState('{}')
  const [dryRunResult, setDryRunResult] = useState<Record<string, any> | null>(null)
  const [saveError, setSaveError] = useState<string | null>(null)

  const { data: configResponse, isLoading, error } = useQuery({
    queryKey: ['knowledge-vault-config'],
    queryFn: async () => (await api.get('/api/vault-providers/config')).data as ConfigResponse,
  })

  const { data: availableTypesResponse } = useQuery({
    queryKey: ['knowledge-vault-types'],
    queryFn: async () => (await api.get('/api/vault-providers/available/types')).data as AvailableTypesResponse,
  })

  useEffect(() => {
    if (!configResponse?.config) return
    setFormData(configResponse.config)
    setFrontmatterJson(JSON.stringify(configResponse.config.frontmatter_mapping || {}, null, 2))
    setLinkJson(JSON.stringify(configResponse.config.link_mapping || {}, null, 2))
  }, [configResponse])

  const saveMutation = useMutation({
    mutationFn: async (value: KnowledgeVaultConfig) =>
      (await api.put('/api/vault-providers/config', { value })).data as ConfigResponse,
    onSuccess: () => {
      setSaveError(null)
      queryClient.invalidateQueries({ queryKey: ['knowledge-vault-config'] })
    },
    onError: (mutationError: any) => {
      setSaveError(mutationError?.response?.data?.detail || 'Failed to save knowledge vault settings.')
    },
  })

  const testMutation = useMutation({
    mutationFn: async () => (await api.post('/api/vault-providers/test')).data,
  })

  const dryRunMutation = useMutation({
    mutationFn: async () => (await api.post('/api/vault-providers/sync/dry-run', { limit: 50 })).data,
    onSuccess: (result) => setDryRunResult(result),
  })

  const syncMutation = useMutation({
    mutationFn: async () => (await api.post('/api/vault-providers/sync', { limit: 100 })).data,
    onSuccess: (result) => {
      setDryRunResult(result)
      queryClient.invalidateQueries({ queryKey: ['knowledge-vault-config'] })
    },
  })

  const providerOptions = useMemo(
    () => availableTypesResponse?.providers || [],
    [availableTypesResponse],
  )

  if (isLoading || !formData) {
    return <Box sx={{ p: 3 }}><Typography>Loading knowledge vault settings...</Typography></Box>
  }

  if (error) {
    return <Box sx={{ p: 3 }}><Alert severity="error">Failed to load knowledge vault settings.</Alert></Box>
  }

  const healthStatus = configResponse?.health?.status || 'unknown'

  const updateForm = (patch: Partial<KnowledgeVaultConfig>) => {
    setFormData((current) => (current ? { ...current, ...patch } : current))
  }

  const handleSave = () => {
    try {
      saveMutation.mutate({
        ...formData,
        frontmatter_mapping: JSON.parse(frontmatterJson),
        link_mapping: JSON.parse(linkJson),
      })
    } catch {
      setSaveError('Frontmatter and link mapping must be valid JSON.')
    }
  }

  return (
    <Box>
      <IntegrationSurfaceHeader
        title="Knowledge Vault"
        description="Optional Obsidian-style vault sync that imports into LaborForge’s existing content, vector, ontology, and native memory systems."
        readiness={getIntegrationReadiness({
          catalogCount: providerOptions.length,
          configuredCount: formData.enabled ? 1 : 0,
          connectedCount: healthStatus === 'ok' ? 1 : 0,
        })}
        lifecycle={{
          catalogCount: providerOptions.length,
          configuredCount: formData.enabled ? 1 : 0,
          connectedCount: healthStatus === 'ok' ? 1 : 0,
        }}
        connectionModel="Select an optional vault provider, point it at a local path, git-backed checkout, or bridge endpoint, then dry-run before syncing."
        verificationModel="Treat the vault as ready only after health check succeeds and dry-run shows the expected note and attachment set."
        agentHandoff="Vault sync imports into existing document, ontology, and memory pathways instead of creating a separate query surface."
        note="Native memory and ontology remain canonical; this tab only controls additive import/export behavior."
        hubPath={`/ecosystem/${slug}/settings/integrations`}
      />

      <Stack spacing={2} sx={{ p: 3 }}>
        {saveError ? <Alert severity="error">{saveError}</Alert> : null}
        {testMutation.data ? (
          <Alert severity={testMutation.data.health?.status === 'ok' ? 'success' : 'warning'}>
            Health status: {testMutation.data.health?.status || 'unknown'}
          </Alert>
        ) : null}

        <Grid container spacing={2}>
          <Grid item xs={12} md={6}>
            <TextField
              select
              fullWidth
              label="Provider"
              value={formData.provider}
              onChange={(event) => updateForm({ provider: event.target.value })}
            >
              {providerOptions.map((provider) => (
                <MenuItem key={provider.type} value={provider.type}>
                  {provider.display_name}
                </MenuItem>
              ))}
            </TextField>
          </Grid>
          <Grid item xs={12} md={3}>
            <TextField
              select
              fullWidth
              label="Connection Mode"
              value={formData.connection_mode}
              onChange={(event) => updateForm({ connection_mode: event.target.value })}
            >
              {['local', 'git', 'plugin_api'].map((mode) => (
                <MenuItem key={mode} value={mode}>{mode}</MenuItem>
              ))}
            </TextField>
          </Grid>
          <Grid item xs={12} md={3}>
            <TextField
              select
              fullWidth
              label="Sync Mode"
              value={formData.sync_mode}
              onChange={(event) => updateForm({ sync_mode: event.target.value })}
            >
              <MenuItem value="sync_only">sync_only</MenuItem>
              <MenuItem value="documents_plus_ontology">documents_plus_ontology</MenuItem>
              <MenuItem value="documents_plus_ontology_plus_memory">documents_plus_ontology_plus_memory</MenuItem>
            </TextField>
          </Grid>
          <Grid item xs={12} md={3}>
            <TextField
              fullWidth
              label="Root Path"
              value={formData.connection_config?.root_path || ''}
              onChange={(event) => updateForm({
                connection_config: { ...formData.connection_config, root_path: event.target.value },
              })}
            />
          </Grid>
          <Grid item xs={12} md={3}>
            <TextField
              fullWidth
              label="Git Root Path"
              value={formData.connection_config?.git_root_path || ''}
              onChange={(event) => updateForm({
                connection_config: { ...formData.connection_config, git_root_path: event.target.value },
              })}
            />
          </Grid>
          <Grid item xs={12} md={3}>
            <TextField
              fullWidth
              label="Bridge URL"
              value={formData.connection_config?.bridge_url || ''}
              onChange={(event) => updateForm({
                connection_config: { ...formData.connection_config, bridge_url: event.target.value },
              })}
            />
          </Grid>
          <Grid item xs={12} md={3}>
            <TextField
              fullWidth
              label="Git Branch"
              value={formData.connection_config?.branch || ''}
              onChange={(event) => updateForm({
                connection_config: { ...formData.connection_config, branch: event.target.value },
              })}
            />
          </Grid>
          <Grid item xs={12} md={3}>
            <Stack direction="row" spacing={1} alignItems="center">
              <Typography>Enabled</Typography>
              <Switch checked={formData.enabled} onChange={(_, checked) => updateForm({ enabled: checked })} />
            </Stack>
          </Grid>
          <Grid item xs={12} md={3}>
            <Stack direction="row" spacing={1} alignItems="center">
              <Typography>Import Documents</Typography>
              <Switch
                checked={formData.import.documents}
                onChange={(_, checked) => updateForm({ import: { ...formData.import, documents: checked } })}
              />
            </Stack>
          </Grid>
          <Grid item xs={12} md={3}>
            <Stack direction="row" spacing={1} alignItems="center">
              <Typography>Import Ontology</Typography>
              <Switch
                checked={formData.import.ontology}
                onChange={(_, checked) => updateForm({ import: { ...formData.import, ontology: checked } })}
              />
            </Stack>
          </Grid>
          <Grid item xs={12} md={3}>
            <Stack direction="row" spacing={1} alignItems="center">
              <Typography>Import Memory</Typography>
              <Switch
                checked={formData.import.memory}
                onChange={(_, checked) => updateForm({ import: { ...formData.import, memory: checked } })}
              />
            </Stack>
          </Grid>
          <Grid item xs={12} md={3}>
            <Stack direction="row" spacing={1} alignItems="center">
              <Typography>Import Attachments</Typography>
              <Switch
                checked={Boolean(formData.import.attachments)}
                onChange={(_, checked) => updateForm({ import: { ...formData.import, attachments: checked } })}
              />
            </Stack>
          </Grid>
          <Grid item xs={12} md={3}>
            <Stack direction="row" spacing={1} alignItems="center">
              <Typography>Export Notes</Typography>
              <Switch
                checked={formData.export.notes}
                onChange={(_, checked) => updateForm({ export: { ...formData.export, notes: checked } })}
              />
            </Stack>
          </Grid>
          <Grid item xs={12} md={3}>
            <Stack direction="row" spacing={1} alignItems="center">
              <Typography>Allow Writes</Typography>
              <Switch
                checked={Boolean(formData.connection_config?.write_enabled)}
                onChange={(_, checked) => updateForm({
                  connection_config: { ...formData.connection_config, write_enabled: checked },
                })}
              />
            </Stack>
          </Grid>
          <Grid item xs={12} md={6}>
            <TextField
              fullWidth
              label="Include Filters"
              helperText="Comma-separated glob patterns"
              value={(formData.path_filters?.include || []).join(', ')}
              onChange={(event) => updateForm({
                path_filters: {
                  ...formData.path_filters,
                  include: event.target.value.split(',').map((item) => item.trim()).filter(Boolean),
                },
              })}
            />
          </Grid>
          <Grid item xs={12} md={6}>
            <TextField
              fullWidth
              label="Exclude Filters"
              helperText="Comma-separated glob patterns"
              value={(formData.path_filters?.exclude || []).join(', ')}
              onChange={(event) => updateForm({
                path_filters: {
                  ...formData.path_filters,
                  exclude: event.target.value.split(',').map((item) => item.trim()).filter(Boolean),
                },
              })}
            />
          </Grid>
          <Grid item xs={12} md={6}>
            <TextField
              fullWidth
              multiline
              minRows={8}
              label="Frontmatter Mapping JSON"
              value={frontmatterJson}
              onChange={(event) => setFrontmatterJson(event.target.value)}
            />
          </Grid>
          <Grid item xs={12} md={6}>
            <TextField
              fullWidth
              multiline
              minRows={8}
              label="Link Mapping JSON"
              value={linkJson}
              onChange={(event) => setLinkJson(event.target.value)}
            />
          </Grid>
        </Grid>

        <Stack direction="row" spacing={1} flexWrap="wrap">
          <Button variant="contained" onClick={handleSave} disabled={saveMutation.isPending}>Save</Button>
          <Button variant="outlined" onClick={() => testMutation.mutate()} disabled={testMutation.isPending}>Test Connection</Button>
          <Button variant="outlined" onClick={() => dryRunMutation.mutate()} disabled={dryRunMutation.isPending}>Dry Run</Button>
          <Button variant="outlined" color="secondary" onClick={() => syncMutation.mutate()} disabled={syncMutation.isPending}>Sync Now</Button>
          <GameChip label={`Source: ${configResponse?.source || 'unknown'}`} />
          <GameChip label={`Health: ${healthStatus}`} color={healthStatus === 'ok' ? 'success' : 'default'} />
        </Stack>

        {dryRunResult ? (
          <Alert severity={dryRunResult.status === 'error' ? 'error' : 'info'}>
            <Stack spacing={0.5}>
              <Typography variant="body2">
                Notes: {dryRunResult.notes_total ?? dryRunResult.documents_created ?? 0} | Attachments: {dryRunResult.attachments_total ?? dryRunResult.attachments_created ?? 0}
              </Typography>
              {dryRunResult.errors?.length ? (
                <Typography variant="body2">{dryRunResult.errors.join(', ')}</Typography>
              ) : null}
            </Stack>
          </Alert>
        ) : null}

        {configResponse?.recent_runs?.length ? (
          <Box>
            <Typography component="h3" variant="h6" sx={{ mb: 1 }}>Recent Runs</Typography>
            <Stack spacing={1}>
              {configResponse.recent_runs.map((run) => (
                <Box key={run.id} sx={{ border: 1, borderColor: 'divider', borderRadius: 1, p: 2 }}>
                  <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 0.5 }}>
                    <GameChip size="small" label={run.success ? 'success' : 'error'} color={run.success ? 'success' : 'error'} />
                    <Typography variant="body2">{run.timestamp || 'unknown time'}</Typography>
                    <Typography variant="body2" color="text.secondary">
                      {Math.round(run.duration_ms || 0)}ms
                    </Typography>
                  </Stack>
                  <Typography variant="body2">{run.message}</Typography>
                </Box>
              ))}
            </Stack>
          </Box>
        ) : null}
      </Stack>
    </Box>
  )
}
