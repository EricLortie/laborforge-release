import React, { useEffect, useMemo, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Divider,
  Grid,
  Paper,
  Stack,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import CampaignIcon from '@mui/icons-material/Campaign'
import NotificationsActiveIcon from '@mui/icons-material/NotificationsActive'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import RefreshIcon from '@mui/icons-material/Refresh'
import RestoreIcon from '@mui/icons-material/Restore'
import SaveIcon from '@mui/icons-material/Save'
import {
  getCommsStrategySummary,
  resetCommsStrategyConfig,
  runCommsStrategyNow,
  updateCommsStrategyConfig,
  type CommsStrategyExecutionRecord,
} from '../../api'
import { DiscoveryPageHeader } from '../common'
import { useEcosystem } from '../EcosystemProvider'
import { GameChip } from '../game'

function formatJson(value: unknown): string {
  return JSON.stringify(value, null, 2)
}

export default function CommsStrategyTab() {
  const { slug } = useEcosystem()
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [jsonValue, setJsonValue] = useState('{}')
  const [summary, setSummary] = useState<Awaited<ReturnType<typeof getCommsStrategySummary>> | null>(null)

  const loadSummary = async () => {
    try {
      setLoading(true)
      setError(null)
      const data = await getCommsStrategySummary()
      setSummary(data)
      setJsonValue(formatJson(data.config))
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Failed to load comms strategy')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadSummary()
  }, [slug])

  const parsedConfig = useMemo(() => {
    try {
      return JSON.parse(jsonValue)
    } catch {
      return null
    }
  }, [jsonValue])

  const handleSave = async () => {
    if (!parsedConfig) {
      setError('Configuration JSON is invalid')
      return
    }

    try {
      setSaving(true)
      setError(null)
      const updated = await updateCommsStrategyConfig(parsedConfig)
      setSuccess('Comms strategy saved')
      setJsonValue(formatJson(updated.config))
      await loadSummary()
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Failed to save comms strategy')
    } finally {
      setSaving(false)
    }
  }

  const handleReset = async () => {
    try {
      setSaving(true)
      setError(null)
      await resetCommsStrategyConfig()
      setSuccess('Comms strategy reset to inherited defaults')
      await loadSummary()
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Failed to reset comms strategy')
    } finally {
      setSaving(false)
    }
  }

  const handleRun = async (dispatch: boolean) => {
    try {
      setRunning(true)
      setError(null)
      const result = await runCommsStrategyNow(dispatch)
      setSuccess(
        dispatch
          ? `Evaluated due lanes and produced ${result.result_count} execution records`
          : `Previewed due lanes and found ${result.result_count} due records`,
      )
      await loadSummary()
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Failed to run comms strategy')
    } finally {
      setRunning(false)
    }
  }

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', py: 8 }}>
        <CircularProgress />
      </Box>
    )
  }

  const active = Boolean(summary?.config?.enabled)
  const preview = summary?.preview?.intents || []
  const recentExecutions = summary?.recent_executions || []

  return (
    <Box sx={{ p: 3, maxWidth: 1200, mx: 'auto' }}>
      <DiscoveryPageHeader
        title="Comms Strategy"
        description="Configure launch-phase communication behavior, preview due lanes, and observe recent strategy executions."
        size="sm"
        marginBottom={2}
      />

      {error && (
        <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError(null)}>
          {error}
        </Alert>
      )}
      {success && (
        <Alert severity="success" sx={{ mb: 2 }} onClose={() => setSuccess(null)}>
          {success}
        </Alert>
      )}

      {summary?.is_inherited && (
        <Alert severity="info" sx={{ mb: 2 }}>
          This ecosystem is currently inheriting `comms_strategy` from `{summary.source}`.
        </Alert>
      )}

      <Grid container spacing={2} sx={{ mb: 3 }}>
        <Grid item xs={12} md={3}>
          <Paper sx={{ p: 2 }}>
            <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 1 }}>
              <CampaignIcon color="primary" />
              <Typography variant="subtitle2">Strategy</Typography>
            </Stack>
            <Typography component="h3" variant="h6">{summary?.config?.display_name || 'Unnamed'}</Typography>
            <Typography variant="body2" color="text.secondary">
              {summary?.config?.strategy_slug}
            </Typography>
          </Paper>
        </Grid>
        <Grid item xs={12} md={3}>
          <Paper sx={{ p: 2 }}>
            <Typography variant="subtitle2" sx={{ mb: 1 }}>
              Status
            </Typography>
            <GameChip
              label={active ? 'Enabled' : 'Disabled'}
              color={active ? 'success' : 'default'}
              size="small"
              sx={{ mr: 1 }}
            />
            <GameChip
              label={summary?.config?.phase || 'steady_state'}
              color="primary"
              size="small"
            />
          </Paper>
        </Grid>
        <Grid item xs={12} md={3}>
          <Paper sx={{ p: 2 }}>
            <Typography variant="subtitle2" sx={{ mb: 1 }}>
              Preview
            </Typography>
            <Typography variant="h5">{summary?.preview?.due_count || 0}</Typography>
            <Typography variant="body2" color="text.secondary">
              due lane(s) right now
            </Typography>
          </Paper>
        </Grid>
        <Grid item xs={12} md={3}>
          <Paper sx={{ p: 2 }}>
            <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 1 }}>
              <NotificationsActiveIcon color={summary?.degradation?.active ? 'warning' : 'success'} />
              <Typography variant="subtitle2">Degradation</Typography>
            </Stack>
            <Typography variant="body2">
              {summary?.degradation?.active ? 'Active degradation shaping is in effect.' : 'No active degradation shaping.'}
            </Typography>
          </Paper>
        </Grid>
      </Grid>

      <Paper sx={{ p: 2, mb: 3 }}>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} sx={{ mb: 2 }}>
          <Button variant="contained" startIcon={<SaveIcon />} onClick={handleSave} disabled={saving || !parsedConfig}>
            Save Override
          </Button>
          <Button variant="outlined" startIcon={<RestoreIcon />} onClick={handleReset} disabled={saving}>
            Reset To Inherited
          </Button>
          <Button variant="outlined" startIcon={<PlayArrowIcon />} onClick={() => handleRun(true)} disabled={running}>
            Run Due Lanes
          </Button>
          <Button variant="outlined" startIcon={<RefreshIcon />} onClick={() => handleRun(false)} disabled={running}>
            Preview Run
          </Button>
          <Button variant="text" onClick={loadSummary} disabled={loading}>
            Refresh
          </Button>
        </Stack>

        <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 2 }}>
          <Typography variant="subtitle2">Enabled</Typography>
          <Switch
            checked={Boolean(parsedConfig?.enabled)}
            onChange={(event) => {
              if (!parsedConfig) return
              setJsonValue(formatJson({ ...parsedConfig, enabled: event.target.checked }))
            }}
          />
          <Typography variant="body2" color="text.secondary">
            Quick toggle for the current JSON editor state.
          </Typography>
        </Stack>

        <TextField
          label="Comms Strategy JSON"
          value={jsonValue}
          onChange={(event) => setJsonValue(event.target.value)}
          multiline
          minRows={22}
          fullWidth
          error={!parsedConfig}
          helperText={!parsedConfig ? 'JSON must be valid before saving.' : 'Edit the cascaded comms strategy override directly.'}
          sx={{ '& .MuiInputBase-input': { fontFamily: 'monospace', fontSize: 13 } }}
        />
      </Paper>

      <Grid container spacing={2}>
        <Grid item xs={12} lg={6}>
          <Paper sx={{ p: 2, height: '100%' }}>
            <Typography component="h3" variant="h6" sx={{ mb: 2 }}>
              Executor Registry
            </Typography>
            <Stack spacing={1.5}>
              {Object.entries(summary?.executors || {}).map(([channel, executor]) => (
                <Box key={channel}>
                  <Typography variant="subtitle2">{channel}</Typography>
                  <Typography variant="body2" color="text.secondary">
                    {(executor as any).delivery_mode} via {(executor as any).executor}
                  </Typography>
                  <Typography variant="caption" color="text.secondary">
                    {(executor as any).notes}
                  </Typography>
                </Box>
              ))}
            </Stack>
          </Paper>
        </Grid>
        <Grid item xs={12} lg={6}>
          <Paper sx={{ p: 2, height: '100%' }}>
            <Typography component="h3" variant="h6" sx={{ mb: 2 }}>
              Due Lane Preview
            </Typography>
            <Stack spacing={1.5}>
              {preview.length === 0 && (
                <Typography variant="body2" color="text.secondary">
                  No preview intents were generated.
                </Typography>
              )}
              {preview.map((intent) => (
                <CommsExecutionCard key={intent.intent_id || intent.lane_key} record={intent} />
              ))}
            </Stack>
          </Paper>
        </Grid>
      </Grid>

      <Paper sx={{ p: 2, mt: 3 }}>
        <Typography component="h3" variant="h6" sx={{ mb: 2 }}>
          Recent Execution Records
        </Typography>
        <Stack spacing={1.5}>
          {recentExecutions.length === 0 && (
            <Typography variant="body2" color="text.secondary">
              No comms strategy executions have been recorded yet.
            </Typography>
          )}
          {recentExecutions.map((record) => (
            <CommsExecutionCard key={record.task_id || `${record.lane_key}-${record.window_key}`} record={record} />
          ))}
        </Stack>
      </Paper>
    </Box>
  )
}

function CommsExecutionCard({ record }: { record: CommsStrategyExecutionRecord }) {
  return (
    <Paper variant="outlined" sx={{ p: 1.5 }}>
      <Stack
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        alignItems={{ xs: 'flex-start', sm: 'center' }}
        justifyContent="space-between"
      >
        <Box>
          <Typography variant="subtitle2">
            {record.display_name || record.description || record.lane_key || 'Execution'}
          </Typography>
          <Typography variant="body2" color="text.secondary">
            {record.message_class || 'message'} · {record.audience || 'audience'} · {record.dispatch_mode || 'dispatch'}
          </Typography>
        </Box>
        <Stack direction="row" spacing={1}>
          <GameChip label={record.status || 'unknown'} size="small" color={record.status === 'failed' ? 'error' : record.status === 'deferred' ? 'warning' : 'primary'} />
          {record.is_due !== undefined && (
            <GameChip label={record.is_due ? 'Due' : 'Not due'} size="small" variant="outlined" />
          )}
        </Stack>
      </Stack>
      <Divider sx={{ my: 1 }} />
      <Typography variant="caption" color="text.secondary" component="div">
        Channels: {(record.allowed_channels || record.channels || []).join(', ') || 'none'}
      </Typography>
      {record.blocked_channels && record.blocked_channels.length > 0 && (
        <Typography variant="caption" color="warning.main" component="div">
          Blocked in degraded mode: {record.blocked_channels.join(', ')}
        </Typography>
      )}
      {(record.deferred_reason || record.due_reason || record.workflow_slug) && (
        <Typography variant="caption" color="text.secondary" component="div">
          {record.deferred_reason || record.due_reason || record.workflow_slug}
        </Typography>
      )}
    </Paper>
  )
}
