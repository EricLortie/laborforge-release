import React from 'react'
import { Box, Divider, Paper, Typography } from '@mui/material'
import DownloadIcon from '@mui/icons-material/Download'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  getLocalImageModels,
  installLocalImageModel,
  type LocalImageModelEntry,
} from '../../api'
import { GameAlert, GameButton, GameChip } from '../game'
import { LoadingIndicator } from '../loading/LoadingIndicator'

const LOCAL_PROVIDER = 'openai_compatible'
const MAX_INSTALLABLE = 12

interface LocalImageModelManagerProps {
  /** Currently-selected "provider:model" value in the editing dialog. */
  currentValue: string
  /** Called with the new "provider:model" value when a model is chosen. */
  onSelect: (value: string) => void
  /** The GET/install endpoints are superuser-gated; the panel hides otherwise. */
  isSuperuser?: boolean
}

/**
 * Browse + select local image-generation models (installed) and pull new ones
 * (installable), following the provider-config paradigm. Backed by the
 * superuser, out-of-band GET/POST /api/model-catalog/image-models* surface.
 *
 * Gated to match that surface: renders nothing unless the user is a superuser
 * AND image_generation is actually served by a local engine for this ecosystem
 * (`applicable`). A reachable-but-empty engine still renders so models can be
 * installed; an unreachable engine shows a soft info notice. Never an alarm.
 */
export default function LocalImageModelManager({
  currentValue,
  onSelect,
  isSuperuser = false,
}: LocalImageModelManagerProps) {
  const queryClient = useQueryClient()
  const [installing, setInstalling] = React.useState<string | null>(null)
  const [error, setError] = React.useState<string | null>(null)

  const { data, isLoading } = useQuery({
    queryKey: ['local-image-models'],
    queryFn: () => getLocalImageModels().then((r) => r.data),
    enabled: isSuperuser,
    // Poll while an install is in flight so the model moves into "installed".
    refetchInterval: installing ? 8000 : false,
  })

  const installMutation = useMutation({
    mutationFn: (name: string) => installLocalImageModel(name).then((r) => r.data),
    onSuccess: (res) => {
      if (!res.accepted) {
        setInstalling(null)
        setError(res.reason || 'The engine did not accept the install.')
      }
    },
    onError: () => {
      setInstalling(null)
      setError('Install request failed.')
    },
  })

  // Stop polling once the in-flight install shows up as installed.
  React.useEffect(() => {
    if (installing && data?.installed?.some((m) => m.id === installing)) {
      setInstalling(null)
      queryClient.invalidateQueries({ queryKey: ['local-image-models'] })
    }
  }, [data, installing, queryClient])

  if (!isSuperuser) return null
  if (isLoading) {
    return <LoadingIndicator variant="inline" message="Checking local image models..." size={16} />
  }
  // Gated: not served by a local engine for this ecosystem → nothing to manage.
  if (!data || !data.applicable) return null

  if (!data.engine_reachable) {
    return (
      <GameAlert severity="info" variant="outlined">
        A local image engine is configured but not reachable. Start it, then reopen this dialog to manage models.
      </GameAlert>
    )
  }

  const handleInstall = (name: string) => {
    setError(null)
    setInstalling(name)
    installMutation.mutate(name)
  }

  const isCurrent = (id: string) =>
    currentValue === `${LOCAL_PROVIDER}:${id}` || currentValue === id

  const renderRow = (m: LocalImageModelEntry, action: React.ReactNode) => (
    <Paper
      key={m.id}
      variant="outlined"
      sx={{ p: 1.25, display: 'flex', alignItems: 'center', gap: 1 }}
    >
      <Box sx={{ flexGrow: 1, minWidth: 0 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
          <Typography variant="body2" sx={{ fontWeight: 'medium' }} noWrap>
            {m.id}
          </Typography>
          {m.size_class && m.size_class !== 'unknown' && (
            <GameChip
              label={m.size_class}
              size="small"
              color="info"
              variant="outlined"
              sx={{ height: 20, fontSize: '0.7rem' }}
            />
          )}
          {isCurrent(m.id) && (
            <GameChip label="In use" size="small" color="success" sx={{ height: 20, fontSize: '0.7rem' }} />
          )}
        </Box>
        {m.description && (
          <Typography variant="caption" color="text.secondary" noWrap sx={{ display: 'block' }}>
            {m.description}
          </Typography>
        )}
      </Box>
      {action}
    </Paper>
  )

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.5 }}>
      <Divider />
      <Typography variant="subtitle2" color="text.secondary">
        Local image models
      </Typography>

      {error && (
        <GameAlert severity="error" variant="outlined" dismissible onClose={() => setError(null)}>
          {error}
        </GameAlert>
      )}

      {/* Installed → Use */}
      {data.installed.length === 0 ? (
        <Typography variant="caption" color="text.secondary">
          No local image models installed yet.
        </Typography>
      ) : (
        data.installed.map((m) =>
          renderRow(
            m,
            isCurrent(m.id) ? null : (
              <GameButton size="sm" variant="primary" onClick={() => onSelect(`${LOCAL_PROVIDER}:${m.id}`)}>
                Use
              </GameButton>
            ),
          ),
        )
      )}

      {/* Installable → Install (pull weights) */}
      {data.installable.length > 0 && (
        <>
          <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5 }}>
            Available to install
          </Typography>
          {data.installable.slice(0, MAX_INSTALLABLE).map((m) =>
            renderRow(
              m,
              <GameButton
                size="sm"
                variant="secondary"
                startIcon={<DownloadIcon fontSize="small" />}
                loading={installing === m.id}
                disabled={!!installing}
                onClick={() => handleInstall(m.id)}
              >
                {installing === m.id ? 'Installing…' : 'Install'}
              </GameButton>,
            ),
          )}
          {data.installable.length > MAX_INSTALLABLE && (
            <Typography variant="caption" color="text.secondary">
              +{data.installable.length - MAX_INSTALLABLE} more available via the CLI (`lf image models list`).
            </Typography>
          )}
          {installing && (
            <GameAlert severity="info" variant="outlined">
              Installing “{installing}” — the first pull downloads weights and can take several minutes. This list refreshes automatically.
            </GameAlert>
          )}
        </>
      )}
    </Box>
  )
}
