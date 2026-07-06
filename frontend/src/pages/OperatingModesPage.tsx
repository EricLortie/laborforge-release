import React, { useEffect, useState } from 'react'
import { Box, Typography, Stack, CircularProgress, Divider } from '@mui/material'
import { GameCard, GameChip, GameAlert } from '../components/game'
import { getOperatingModes, type OperatingModeRead } from '../api'

/**
 * Operating Modes — read-only management view (Capability A / A9).
 *
 * Lists the operating modes visible to the current ecosystem (its own + cascading
 * system modes) and shows what each one scopes an agent to: enforcement, posture,
 * and the allowed tool patterns. GameTheme-native (GameCard / GameChip / GameAlert
 * + --game-* variables); raw MUI retained only for layout (Box/Stack) and the
 * spinner, coloured via game variables. Read-only — authoring is via the package /
 * bulk-apply path.
 */
export default function OperatingModesPage() {
  const [modes, setModes] = useState<OperatingModeRead[]>([])
  const [loading, setLoading] = useState<boolean>(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    setLoading(true)
    getOperatingModes()
      .then((res) => {
        if (active) setModes(res.data?.operating_modes ?? [])
      })
      .catch(() => {
        if (active) setError('Failed to load operating modes.')
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  return (
    <Box sx={{ p: 3, maxWidth: 1100, mx: 'auto' }}>
      <Typography variant="h4" gutterBottom sx={{ color: 'var(--game-text-primary)' }}>
        Operating Modes
      </Typography>
      <Typography variant="body2" sx={{ mb: 3, color: 'var(--game-text-secondary)' }}>
        Purpose-built postures that scope an agent to a subset of tools and a focused
        instruction. A <strong>strict</strong> mode narrows the agent&apos;s tool surface;
        an <strong>advisory</strong> mode only guides. A mode applies to a turn via a job
        contract or the agent&apos;s <code>enter_mode</code> tool.
      </Typography>

      {loading && (
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
          <CircularProgress sx={{ color: 'var(--game-primary)' }} />
        </Box>
      )}
      {error && <GameAlert severity="error">{error}</GameAlert>}
      {!loading && !error && modes.length === 0 && (
        <GameAlert severity="info">No operating modes are defined yet.</GameAlert>
      )}

      <Stack spacing={2}>
        {modes.map((m) => {
          const allowed = m.tool_policy?.allowed_tools ?? []
          return (
            <GameCard key={`${m.owner_ecosystem_id ?? 'system'}:${m.slug}`} variant="outlined">
              <Stack
                direction="row"
                spacing={1}
                alignItems="center"
                sx={{ mb: 1, flexWrap: 'wrap', rowGap: 1 }}
              >
                <Typography variant="h6" sx={{ color: 'var(--game-text-primary)' }}>
                  {m.display_name}
                </Typography>
                <GameChip
                  size="sm"
                  variant="filled"
                  color={m.enforcement === 'advisory' ? 'warning' : 'danger'}
                  label={m.enforcement === 'advisory' ? 'advisory' : 'strict'}
                />
                {m.is_system && <GameChip size="sm" variant="outlined" label="system" />}
                {m.category && <GameChip size="sm" variant="outlined" label={m.category} />}
                <Box sx={{ flexGrow: 1 }} />
                <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                  {m.allowed_tool_count} tools
                </Typography>
              </Stack>

              {m.description && (
                <Typography variant="body2" sx={{ mb: 1.5, color: 'var(--game-text-secondary)' }}>
                  {m.description}
                </Typography>
              )}

              {m.prompt_addition && (
                <Box sx={{ mb: 1.5 }}>
                  <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                    Posture
                  </Typography>
                  <Typography
                    variant="body2"
                    sx={{ fontStyle: 'italic', color: 'var(--game-text-secondary)' }}
                  >
                    {m.prompt_addition}
                  </Typography>
                </Box>
              )}

              {allowed.length > 0 && (
                <>
                  <Divider sx={{ my: 1, borderColor: 'var(--game-border-subtle)' }} />
                  <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                    Allowed tool patterns
                  </Typography>
                  <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, mt: 0.5 }}>
                    {allowed.slice(0, 24).map((t) => (
                      <GameChip
                        key={t}
                        size="sm"
                        variant="soft"
                        label={t}
                        sx={{ fontFamily: 'monospace', fontSize: '0.7rem' }}
                      />
                    ))}
                    {allowed.length > 24 && (
                      <GameChip size="sm" variant="outlined" label={`+${allowed.length - 24} more`} />
                    )}
                  </Box>
                </>
              )}
            </GameCard>
          )
        })}
      </Stack>
    </Box>
  )
}
