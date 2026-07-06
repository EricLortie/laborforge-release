import React from 'react'
import ArrowIcon from '@mui/icons-material/ArrowForward'
import ContentIcon from '@mui/icons-material/Article'
import ExploreIcon from '@mui/icons-material/Explore'
import RoomsIcon from '@mui/icons-material/Forum'
import AgentsIcon from '@mui/icons-material/Groups'
import ActivityIcon from '@mui/icons-material/Timeline'
import { Box, Grid, Typography } from '@mui/material'
import { GameButton, GameCard } from '../../../game'
import { ecosystemDetailSectionInlineTitleSx } from '../detailSectionStyles'


interface EcosystemHighlightsProps {
  ecosystemSlug: string
  visitorHighlights?: string[]
  onNavigateToTab: (tab: string) => void
}

interface ExploreCardProps {
  icon: React.ReactNode
  title: string
  description: string
  onClick: () => void
}

function ExploreCard({ icon, title, description, onClick }: ExploreCardProps) {
  return (
    <Box
      onClick={onClick}
      sx={{
        display: 'flex',
        alignItems: 'flex-start',
        gap: 1.5,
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
      <Box
        sx={{
          width: 36,
          height: 36,
          borderRadius: 1,
          bgcolor: 'color-mix(in srgb, var(--game-primary) %, transparent)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          flexShrink: 0,
          color: 'var(--game-primary)',
        }}
      >
        {icon}
      </Box>
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-primary)',
            fontWeight: 700,
            fontFamily: 'var(--game-font-heading)',
            mb: 0.25,
          }}
        >
          {title}
        </Typography>
        <Typography
          variant="caption"
          sx={{
            color: 'var(--game-text-muted)',
            display: '-webkit-box',
            WebkitLineClamp: 2,
            WebkitBoxOrient: 'vertical',
            overflow: 'hidden',
          }}
        >
          {description}
        </Typography>
      </Box>
      <ArrowIcon
        sx={{
          fontSize: 18,
          color: 'var(--game-text-muted)',
          flexShrink: 0,
          mt: 0.5,
        }}
      />
    </Box>
  )
}

/**
 * Highlights section showing visitor highlights and explore shortcuts.
 * Provides quick navigation aids for new visitors.
 */
export function EcosystemHighlights({
  ecosystemSlug,
  visitorHighlights,
  onNavigateToTab,
}: EcosystemHighlightsProps) {
  const hasVisitorHighlights = visitorHighlights && visitorHighlights.length > 0

  return (
    <GameCard variant="default" size="md" sx={{ p: { xs: 1.5, sm: 2.5 } }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 2 }}>
        <Typography component="h2" sx={ecosystemDetailSectionInlineTitleSx}>
          <ExploreIcon sx={{ fontSize: 18, color: 'var(--game-primary)', opacity: 0.85 }} />
          Explore
        </Typography>
        <GameButton
          variant="ghost"
          size="sm"
          onClick={() => onNavigateToTab('activity')}
          agentId="view-activity"
          endIcon={<ArrowIcon sx={{ fontSize: 16 }} />}
        >
          View activity
        </GameButton>
      </Box>

      {/* Visitor highlights from AI summary */}
      {hasVisitorHighlights && (
        <Box sx={{ mb: 2.5 }}>
          <Typography
            variant="caption"
            sx={{
              color: 'var(--game-text-muted)',
              fontWeight: 600,
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
              display: 'block',
              mb: 1,
            }}
          >
            Highlights for Visitors
          </Typography>
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
            {visitorHighlights!.slice(0, 3).map((highlight, idx) => (
              <Box
                key={idx}
                sx={{
                  display: 'flex',
                  alignItems: 'flex-start',
                  gap: 1,
                  p: 1,
                  borderRadius: 1,
                  bgcolor: 'rgba(255, 255, 255, 0.02)',
                  borderLeft: '3px solid var(--game-primary-dim)',
                }}
              >
                <Typography
                  variant="body2"
                  sx={{
                    color: 'var(--game-text-secondary)',
                    fontFamily: 'var(--game-font-body)',
                    fontSize: '0.85rem',
                    lineHeight: 1.5,
                  }}
                >
                  {highlight}
                </Typography>
              </Box>
            ))}
          </Box>
        </Box>
      )}

      {/* Quick explore cards */}
      <Grid container spacing={1.5}>
        <Grid item xs={12} sm={6} md={3}>
          <ExploreCard
            icon={<AgentsIcon sx={{ fontSize: 20 }} />}
            title="Meet the Agents"
            description="Chat with AI agents specialized for this ecosystem"
            onClick={() => onNavigateToTab('agents')}
          />
        </Grid>
        <Grid item xs={12} sm={6} md={3}>
          <ExploreCard
            icon={<ContentIcon sx={{ fontSize: 20 }} />}
            title="Browse Content"
            description="Explore documents, guides, and resources"
            onClick={() => onNavigateToTab('content')}
          />
        </Grid>
        <Grid item xs={12} sm={6} md={3}>
          <ExploreCard
            icon={<RoomsIcon sx={{ fontSize: 20 }} />}
            title="Join Rooms"
            description="Participate in group conversations"
            onClick={() => onNavigateToTab('rooms')}
          />
        </Grid>
        <Grid item xs={12} sm={6} md={3}>
          <ExploreCard
            icon={<ActivityIcon sx={{ fontSize: 20 }} />}
            title="Recent Activity"
            description="See what's happening in this ecosystem"
            onClick={() => onNavigateToTab('activity')}
          />
        </Grid>
      </Grid>
    </GameCard>
  )
}
