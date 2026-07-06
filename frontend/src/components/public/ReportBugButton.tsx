import React, { useEffect, useState } from 'react'
import { Box, Button, CircularProgress, IconButton } from '@mui/material'
import { GameTooltip } from '../game'
import BugReportIcon from '@mui/icons-material/BugReport'

import { getPublicBugIntakeAgent, type PublicBugIntakeAgentResponse } from '../../api'
import { ReportIssueDrawer } from './ReportIssueDrawer'

/**
 * Public "Report issue" entry point.
 *
 * Opens the form-first ReportIssueDrawer (always persists a BugReport without LLM).
 * Optional Admin chat is offered after successful submit when intake is available.
 */
export function ReportBugButton({ placement = 'footer' }: { placement?: 'footer' | 'header' | 'banner' } = {}) {
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [intake, setIntake] = useState<PublicBugIntakeAgentResponse | null>(null)

  useEffect(() => {
    let cancelled = false
    getPublicBugIntakeAgent()
      .then((res) => {
        if (!cancelled) setIntake(res)
      })
      .catch(() => {
        if (!cancelled) setIntake({ enabled: true })
      })
    return () => {
      cancelled = true
    }
  }, [])

  // Hide only when backend explicitly disables bug intake entirely
  if (intake && intake.enabled === false) return null

  const handleClick = () => setDrawerOpen(true)

  const drawer = (
    <ReportIssueDrawer open={drawerOpen} onClose={() => setDrawerOpen(false)} />
  )

  if (placement === 'banner') {
    return (
      <>
        <Button
          size="small"
          variant="outlined"
          startIcon={<BugReportIcon sx={{ fontSize: 14 }} />}
          onClick={handleClick}
          sx={{
            textTransform: 'none',
            fontWeight: 500,
            fontSize: '0.72rem',
            lineHeight: 1,
            borderRadius: 999,
            py: 0.25,
            px: { xs: 0.6, sm: 1.25 },
            minWidth: { xs: 0, sm: 'auto' },
            minHeight: 26,
            color: 'var(--game-text-primary, #fff)',
            borderColor: 'color-mix(in srgb, var(--game-primary) 55%, transparent)',
            bgcolor: 'color-mix(in srgb, var(--game-primary) 16%, transparent)',
            '& .MuiButton-startIcon': { mr: { xs: 0, sm: 0.5 }, ml: 0 },
            '&:hover': {
              bgcolor: 'color-mix(in srgb, var(--game-primary) 28%, transparent)',
              borderColor: 'var(--game-primary)',
            },
          }}
          aria-label="Report an issue"
        >
          <Box component="span" sx={{ display: { xs: 'none', sm: 'inline' } }}>
            Report issue
          </Box>
        </Button>
        {drawer}
      </>
    )
  }

  if (placement === 'header') {
    return (
      <>
        <GameTooltip title="Report an issue" placement="left">
          <span>
            <IconButton
              size="small"
              onClick={handleClick}
              aria-label="Report an issue"
              sx={{
                width: 34,
                height: 34,
                borderRadius: '50%',
                color: 'var(--game-surface-dark)',
                bgcolor: 'color-mix(in srgb, var(--game-primary) 82%, var(--game-surface-dark))',
                boxShadow:
                  '0 2px 10px color-mix(in srgb, var(--game-primary) 40%, transparent), 0 0 0 1px color-mix(in srgb, var(--game-primary) 55%, transparent)',
                backdropFilter: 'blur(6px)',
                '&:hover': {
                  bgcolor: 'var(--game-primary)',
                },
              }}
            >
              <BugReportIcon sx={{ fontSize: 18 }} />
            </IconButton>
          </span>
        </GameTooltip>
        {drawer}
      </>
    )
  }

  return (
    <>
      <Button
        size="small"
        variant="text"
        startIcon={<BugReportIcon fontSize="small" />}
        onClick={handleClick}
        sx={{ textTransform: 'none', color: 'text.secondary' }}
      >
        Report issue
      </Button>
      {drawer}
    </>
  )
}

export default ReportBugButton
