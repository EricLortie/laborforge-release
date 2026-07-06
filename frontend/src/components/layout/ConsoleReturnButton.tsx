import React from 'react'
import DesktopWindowsIcon from '@mui/icons-material/DesktopWindows'
import { Box, Button, IconButton, Tooltip, Typography } from '@mui/material'
import { useConsoleBridge } from '../../hooks/useConsoleBridge'
import { useSidebarContext } from './CollapsibleSidebar'

/**
 * ConsoleReturnButton — "← Back to Console", shown in the sidebar ONLY when the
 * site is running inside a verified LaborForge Console (never on prod or in a
 * plain browser). Clicking it asks the Console to step back out of the site into
 * its own control UI. See docs/plans/CONSOLE_SITE_CONTROL_CHANNEL.md.
 *
 * Adapts to the collapsed rail (icon-only) vs expanded sidebar (labelled), like
 * the other footer controls.
 */
export const ConsoleReturnButton: React.FC = () => {
  const { inConsole, returnToConsole } = useConsoleBridge()
  const { collapsed } = useSidebarContext()

  if (!inConsole) return null

  const handleClick = (e: React.MouseEvent) => {
    e.stopPropagation() // don't trigger sidebar auto-expand
    returnToConsole()
  }

  if (collapsed) {
    return (
      <Tooltip title="Back to Console" placement="right">
        <IconButton
          onClick={handleClick}
          aria-label="Back to Console"
          sx={{
            width: '100%',
            borderRadius: 0,
            color: 'var(--game-text-secondary)',
            p: 1,
            '&:hover': {
              bgcolor: 'var(--game-surface-light)',
              color: 'var(--game-primary)',
            },
          }}
        >
          <DesktopWindowsIcon sx={{ fontSize: 20 }} />
        </IconButton>
      </Tooltip>
    )
  }

  return (
    <Button
      variant="outlined"
      fullWidth
      onClick={handleClick}
      sx={{
        borderColor: 'var(--game-border-medium)',
        color: 'var(--game-text-primary)',
        textTransform: 'none',
        height: 44,
        justifyContent: 'flex-start',
        px: 2,
        mb: 1,
        '&:hover': {
          color: 'var(--game-primary)',
          borderColor: 'var(--game-primary)',
          bgcolor: 'var(--game-surface-light)',
        },
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
        <DesktopWindowsIcon sx={{ fontSize: 24 }} />
        <Typography variant="body2" fontWeight={500}>
          Back to Console
        </Typography>
      </Box>
    </Button>
  )
}
