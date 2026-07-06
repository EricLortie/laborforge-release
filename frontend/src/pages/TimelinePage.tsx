import React from 'react'
import EventNoteIcon from '@mui/icons-material/EventNote'
import HistoryIcon from '@mui/icons-material/History'
import StreamIcon from '@mui/icons-material/Stream'
import { Box, Button, Typography } from '@mui/material'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { DiscoveryPageHeader } from '../components/common'
import { useEcosystem } from '../components/EcosystemProvider'
import { GameButton } from '../components/game'
import { TimelineCanvas } from '../components/timeline'
/**
 * Timeline Page
 *
 * Dedicated page for viewing agent action timelines.
 * Supports:
 * - Ecosystem-wide view with multi-agent filtering
 * - Real-time mode (via ?realtime=true)
 */

type ViewMode = 'historical' | 'realtime'

/** Accept ?realtime=true|1|yes or ?live=... for shared links */
function isLiveQueryParam(searchParams: URLSearchParams): boolean {
  const v = searchParams.get('realtime') ?? searchParams.get('live')
  if (v == null || v === '') return false
  const x = v.toLowerCase()
  return x === 'true' || x === '1' || x === 'yes'
}

export default function TimelinePage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const navigate = useNavigate()
  const { id: ecosystemId, name: ecosystemName, slug } = useEcosystem()

  const isRealtime = isLiveQueryParam(searchParams)

  const setMode = (mode: ViewMode) => {
    const params = new URLSearchParams(searchParams)
    if (mode === 'realtime') {
      params.set('realtime', 'true')
    } else {
      params.delete('realtime')
    }
    setSearchParams(params)
  }

  const handleCanvasModeChange = (isLive: boolean) => {
    if (!isLive && isRealtime) {
      const params = new URLSearchParams(searchParams)
      params.delete('realtime')
      setSearchParams(params)
    }
  }

  return (
    <Box sx={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
      <Box sx={{ px: 2, pt: 2, pb: 1 }}>
        <DiscoveryPageHeader
          size="sm"
          marginBottom={2}
          title="Timeline"
          description="Historical review or live stream of ecosystem activity."
          breadcrumbs={[
            { label: ecosystemName, href: `/ecosystem/${slug}` },
            { label: 'Timeline' },
          ]}
          actions={
            <Box
              sx={{
                display: 'flex',
                flexWrap: 'wrap',
                alignItems: 'center',
                gap: 1,
                justifyContent: 'flex-end',
              }}
            >
              <Box
                sx={{
                  display: 'inline-flex',
                  borderRadius: 1,
                  overflow: 'hidden',
                  border: '1px solid var(--game-primary, rgba(0,240,255,0.35))',
                }}
                role="group"
                aria-label="Timeline view mode"
              >
                <GameButton
                  type="button"
                  size="sm"
                  variant={!isRealtime ? 'primary' : 'ghost'}
                  disableAnimations
                  onClick={() => setMode('historical')}
                  startIcon={<HistoryIcon sx={{ fontSize: 18 }} />}
                  sx={{
                    borderRadius: 0,
                    minHeight: 36,
                    px: 1.5,
                  }}
                >
                  Historical
                </GameButton>
                <GameButton
                  type="button"
                  size="sm"
                  variant={isRealtime ? 'success' : 'ghost'}
                  disableAnimations
                  onClick={() => setMode('realtime')}
                  startIcon={<StreamIcon sx={{ fontSize: 18 }} />}
                  sx={{
                    borderRadius: 0,
                    minHeight: 36,
                    px: 1.5,
                    borderLeft: '1px solid var(--game-primary, rgba(0,240,255,0.25))',
                  }}
                >
                  Live
                </GameButton>
              </Box>
              <Button
                variant="outlined"
                size="small"
                startIcon={<EventNoteIcon />}
                onClick={() => navigate(`/ecosystem/${slug}/activity`)}
                sx={{ borderColor: 'var(--game-primary)', color: 'var(--game-text-primary)' }}
              >
                Activity List
              </Button>
              <Button
                variant="outlined"
                size="small"
                onClick={() => navigate(`/ecosystem/${slug}`)}
                sx={{ borderColor: 'var(--game-primary)', color: 'var(--game-text-primary)' }}
              >
                Back to Ecosystem
              </Button>
            </Box>
          }
        />
      </Box>

      <Box sx={{ flex: 1, minHeight: 0 }}>
        {!ecosystemId ? (
          <Box sx={{ p: 4, textAlign: 'center' }}>
            <Typography variant="body1" sx={{ color: 'var(--game-text-secondary)' }}>
              Select or load an ecosystem to view the timeline.
            </Typography>
          </Box>
        ) : (
          <TimelineCanvas
            ecosystemId={ecosystemId}
            realtime={isRealtime}
            onModeChange={handleCanvasModeChange}
          />
        )}
      </Box>
    </Box>
  )
}
