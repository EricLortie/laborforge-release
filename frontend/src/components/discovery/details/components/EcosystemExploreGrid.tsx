import React from 'react'
import ContentIcon from '@mui/icons-material/Article'
import RoomsIcon from '@mui/icons-material/Forum'
import AgentsIcon from '@mui/icons-material/SmartToy'
import ActivityIcon from '@mui/icons-material/Timeline'
import { Box, Grid, Typography } from '@mui/material'
import { GameCard } from '../../../game'
import { ecosystemDetailSectionTitleSx } from '../detailSectionStyles'


interface EcosystemExploreGridProps {
  onNavigateToTab: (tab: string) => void
}

interface ExploreItemProps {
  icon: React.ReactNode
  label: string
  onClick: () => void
}

function ExploreItem({ icon, label, onClick }: ExploreItemProps) {
  return (
    <Box
      onClick={onClick}
      sx={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        gap: 0.75,
        p: 1.5,
        borderRadius: 1,
        bgcolor: 'var(--game-surface-light)',
        border: '1px solid var(--game-border-subtle)',
        cursor: 'pointer',
        transition: 'all 0.2s ease',
        '&:hover': {
          bgcolor: 'color-mix(in srgb, var(--game-primary) 8%, transparent)',
          borderColor: 'var(--game-primary-dim)',
          transform: 'translateY(-2px)',
        },
      }}
    >
      <Box sx={{ color: 'var(--game-primary)' }}>{icon}</Box>
      <Typography
        variant="caption"
        sx={{
          color: 'var(--game-text-secondary)',
          fontWeight: 600,
          fontSize: '0.7rem',
          textAlign: 'center',
        }}
      >
        {label}
      </Typography>
    </Box>
  )
}

/**
 * Compact explore grid for quick navigation to ecosystem tabs.
 */
export function EcosystemExploreGrid({
  onNavigateToTab,
}: EcosystemExploreGridProps) {
  return (
    <GameCard variant="default" size="md" sx={{ p: 2, height: '100%' }}>
      <Typography component="h2" sx={ecosystemDetailSectionTitleSx}>
        Explore
      </Typography>

      {/* Quick nav grid - 2x2 on mobile, 4 across otherwise */}
      <Grid container spacing={1}>
        <Grid item xs={6} sm={3}>
          <ExploreItem
            icon={<AgentsIcon sx={{ fontSize: 24 }} />}
            label="Agents"
            onClick={() => onNavigateToTab('agents')}
          />
        </Grid>
        <Grid item xs={6} sm={3}>
          <ExploreItem
            icon={<ContentIcon sx={{ fontSize: 24 }} />}
            label="Content"
            onClick={() => onNavigateToTab('content')}
          />
        </Grid>
        <Grid item xs={6} sm={3}>
          <ExploreItem
            icon={<RoomsIcon sx={{ fontSize: 24 }} />}
            label="Rooms"
            onClick={() => onNavigateToTab('rooms')}
          />
        </Grid>
        <Grid item xs={6} sm={3}>
          <ExploreItem
            icon={<ActivityIcon sx={{ fontSize: 24 }} />}
            label="Activity"
            onClick={() => onNavigateToTab('activity')}
          />
        </Grid>
      </Grid>
    </GameCard>
  )
}
