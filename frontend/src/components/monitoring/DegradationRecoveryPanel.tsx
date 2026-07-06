import React from 'react'
import {
  Alert,
  AlertTitle,
  Box,
  Button,
  Card,
  CardContent,
  Checkbox,
  FormControlLabel,
  LinearProgress,
  Stack,
  TextField,
  Typography,
} from '@mui/material'
import HealingIcon from '@mui/icons-material/Healing'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import type { CapabilityHintsSummary } from '../../api'
import { api } from '../../api'
import useNotices from '../../hooks/useNotices'

interface RecoverItem {
  scope: string
  entity_id: number | null
  ok: boolean
  detail?: string | null
}

interface ManualRecoverResponse {
  results: RecoverItem[]
  message: string
}

/** True when capability hints report active degradation or any workspace still has a non-healthy DegradationState row. */
function hasRecordedDegradationForRecovery(summary: CapabilityHintsSummary | null | undefined): boolean {
  const d = summary?.degradation
  if (!d) return false
  if (d.active) return true
  const ecosystems = d.degraded_ecosystems ?? []
  return ecosystems.some((row) => {
    const s = row?.status
    return s === 'degraded' || s === 'disabled' || s === 'maintenance'
  })
}

/**
 * Superuser: clear stale DegradationState after the underlying bug is fixed.
 * Rolling workflow-failure metrics can keep the platform degraded until they age out;
 * this applies the canonical recovery path without waiting.
 */
const DegradationRecoveryPanel: React.FC = () => {
  const [reason, setReason] = React.useState('')
  const [recoverAllEcosystems, setRecoverAllEcosystems] = React.useState(true)
  const [recoverPlatform, setRecoverPlatform] = React.useState(true)
  const queryClient = useQueryClient()
  const { capabilitySummary, isLoading: capabilityLoading } = useNotices({
    refetchInterval: 30_000,
  })

  const canRecover = hasRecordedDegradationForRecovery(capabilitySummary)

  const mutation = useMutation({
    mutationFn: async () => {
      const res = await api.post<ManualRecoverResponse>('/api/degradation/manual-recover', {
        reason: reason.trim() || 'Manual recovery from Monitoring UI',
        recover_all_degraded_ecosystems: recoverAllEcosystems,
        recover_platform: recoverPlatform,
      })
      return res.data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['llm-health'] })
      queryClient.invalidateQueries({ queryKey: ['public-status'] })
      queryClient.invalidateQueries({ queryKey: ['public-platform-stats'] })
      queryClient.invalidateQueries({ queryKey: ['public-stats'] })
      queryClient.invalidateQueries({ queryKey: ['capability-hints'] })
    },
  })

  const formDisabled = capabilityLoading || !canRecover
  const submitDisabled =
    formDisabled || mutation.isPending || reason.trim().length < 3

  return (
    <Card sx={{ height: '100%', borderLeft: 4, borderColor: 'info.main' }}>
      <CardContent>
        <Stack spacing={2}>
          <Box display="flex" alignItems="center" gap={1}>
            <HealingIcon color="info" />
            <Typography variant="h6" fontWeight={600}>
              Degradation recovery
            </Typography>
          </Box>

          <Alert severity="info">
            <AlertTitle>After a real fix</AlertTitle>
            Use this when metrics are stale (e.g. workflows failed before a bugfix) and the platform
            stays degraded even though the system is healthy. This clears recorded degradation state;
            it does not delete workflow history.
          </Alert>

          {!capabilityLoading && !canRecover && (
            <Alert severity="success">
              <AlertTitle>No recorded degradation</AlertTitle>
              Manual recovery is available only when the integrity system has marked the platform or a
              workspace as degraded, disabled, or maintenance.
            </Alert>
          )}

          <TextField
            label="Reason (audit)"
            fullWidth
            multiline
            minRows={2}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="e.g. Document summarization summary_id parsing fixed in release X"
            required
            disabled={formDisabled}
          />

          <FormControlLabel
            control={
              <Checkbox
                checked={recoverAllEcosystems}
                onChange={(_, v) => setRecoverAllEcosystems(v)}
                disabled={formDisabled}
              />
            }
            label="Recover all ecosystems currently marked degraded/disabled"
          />

          <FormControlLabel
            control={
              <Checkbox
                checked={recoverPlatform}
                onChange={(_, v) => setRecoverPlatform(v)}
                disabled={formDisabled}
              />
            }
            label="Recover platform scope (admin-ecosystem stopper / platform degraded)"
          />

          <Button
            variant="contained"
            color="info"
            disabled={submitDisabled}
            onClick={() => mutation.mutate()}
            startIcon={<HealingIcon />}
          >
            Apply manual recovery
          </Button>

          {mutation.isPending && <LinearProgress />}

          {mutation.isError && (
            <Alert severity="error">
              {(mutation.error as Error)?.message || 'Request failed'}
            </Alert>
          )}

          {mutation.isSuccess && mutation.data && (
            <Alert severity="success">
              <Typography variant="body2">{mutation.data.message}</Typography>
              <Box component="ul" sx={{ mt: 1, mb: 0, pl: 2 }}>
                {mutation.data.results.map((r, i) => (
                  <li key={i}>
                    <Typography variant="body2" component="span">
                      {r.scope}
                      {r.entity_id != null ? ` #${r.entity_id}` : ''}:{' '}
                      {r.ok ? 'ok' : 'skipped / failed'}
                      {r.detail ? ` — ${r.detail}` : ''}
                    </Typography>
                  </li>
                ))}
              </Box>
            </Alert>
          )}
        </Stack>
      </CardContent>
    </Card>
  )
}

export default DegradationRecoveryPanel
