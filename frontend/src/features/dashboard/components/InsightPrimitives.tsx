import React from 'react'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import {
  Alert,
  AlertTitle,
  Avatar,
  Box,
  LinearProgress,
  List,
  ListItem,
  ListItemAvatar,
  ListItemText,
  Stack,
  Typography
} from '@mui/material'
import { GameCard, motion, staggerContainerVariants, staggerItemVariants } from '../../../components/game'


export interface MetricDefinition {
  id: string
  label: string
  primary: string
  secondary?: string
  progressValue?: number
  icon?: React.ReactNode
}

export interface MetricsBandProps {
  metrics: MetricDefinition[]
  columns?: 2 | 3 | 4 | 5 | 6
}

export const MetricsBand: React.FC<MetricsBandProps> = ({ metrics, columns = 6 }) => {
  if (metrics.length === 0) return null

  const mdCols = columns >= 4 ? 4 : columns

  return (
    <Box
      component={motion.div}
      variants={staggerContainerVariants}
      initial="hidden"
      animate="visible"
      sx={{
        display: 'grid',
        gap: 1.5,
        mb: 3,
        width: '100%',
        minWidth: 0,
        gridTemplateColumns: {
          xs: '1fr',
          sm: 'repeat(2, 1fr)',
          md: `repeat(${mdCols}, 1fr)`,
          lg: `repeat(${columns}, 1fr)`,
        },
        justifyItems: { xs: 'center', sm: 'stretch' },
      }}
      data-game-component="metrics-band"
      data-agent-section="metrics"
    >
      {metrics.map((metric) => (
        <GameCard
          key={metric.id}
          component={motion.div}
          variants={staggerItemVariants}
          variant="default"
          size="sm"
          glowIntensity="subtle"
          animateOnMount={false}
          disableAnimations
          agentId={`metric-${metric.id}`}
          agentName={metric.label}
          agentContext={{ value: metric.primary }}
          sx={{
            height: '100%',
            width: '100%',
            minWidth: 0,
            maxWidth: { xs: 420, sm: 'none' },
            justifySelf: { xs: 'center', sm: 'stretch' },
          }}
        >
          <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 0.75 }}>
            <Avatar
              variant="rounded"
              sx={{
                width: 30,
                height: 30,
                bgcolor: 'var(--game-primary)',
                color: 'var(--game-surface-dark)',
                boxShadow: '0 0 10px var(--game-primary-glow)',
              }}
            >
              {metric.icon ?? <TrendingUpIcon fontSize="small" />}
            </Avatar>
            <Typography
              variant="subtitle2"
              sx={{
                color: 'var(--game-text-secondary)',
                fontFamily: 'var(--game-font-heading)',
                letterSpacing: '0.05em',
                textTransform: 'uppercase',
                fontSize: '0.7rem',
              }}
            >
              {metric.label}
            </Typography>
          </Stack>

          <Typography
            variant="h5"
            sx={{
              fontWeight: 700,
              lineHeight: 1.1,
              fontFamily: 'var(--game-font-display)',
              color: 'var(--game-text-primary)',
            }}
          >
            {metric.primary}
          </Typography>

          {metric.secondary && (
            <Typography
              variant="caption"
              sx={{
                lineHeight: 1.2,
                color: 'var(--game-text-muted)',
                mt: 0.5,
              }}
            >
              {metric.secondary}
            </Typography>
          )}

          {metric.progressValue !== undefined && (
            <LinearProgress
              variant="determinate"
              value={metric.progressValue}
              sx={{
                mt: 0.75,
                height: 4,
                borderRadius: 2,
                bgcolor: 'var(--game-surface-light)',
                '& .MuiLinearProgress-bar': {
                  bgcolor: 'var(--game-primary)',
                  boxShadow: '0 0 8px var(--game-primary-glow)',
                },
              }}
            />
          )}
        </GameCard>
      ))}
    </Box>
  )
}

export const EmptyState: React.FC<{ title: string; description: string }> = ({ title, description }) => (
  <GameCard
    variant="outlined"
    size="md"
    glowIntensity="none"
    sx={{
      bgcolor: 'rgba(0, 150, 200, 0.1)',
      borderColor: 'var(--game-primary)',
    }}
    data-game-component="empty-state"
  >
    <Typography
      variant="subtitle1"
      sx={{
        fontFamily: 'var(--game-font-heading)',
        color: 'var(--game-primary)',
        mb: 1,
      }}
    >
      {title}
    </Typography>
    <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
      {description}
    </Typography>
  </GameCard>
)

export interface LeaderboardItem {
  primary: string
  secondary?: string
  metric: string
  icon?: React.ReactNode
}

export interface LeaderboardListProps {
  title?: string
  items: LeaderboardItem[]
  maxHeight?: number
  agentId?: string
  emptyMessage?: string
}

export const LeaderboardList: React.FC<LeaderboardListProps> = ({
  title,
  items,
  maxHeight = 400,
  agentId,
  emptyMessage,
}) => {
  const displayTitle = title || 'Leaderboard'
  const computedAgentId = agentId || `leaderboard-${displayTitle.toLowerCase().replace(/\s+/g, '-')}`

  return (
    <GameCard
      variant="default"
      size="md"
      glowIntensity="subtle"
      agentId={computedAgentId}
      agentName={displayTitle}
      header={title ? (
        <Typography
          variant="h6"
          sx={{
            fontFamily: 'var(--game-font-heading)',
            letterSpacing: '0.05em',
            textTransform: 'uppercase',
            color: 'var(--game-text-primary)',
          }}
        >
          {title}
        </Typography>
      ) : undefined}
    >
      {items.length === 0 ? (
        <EmptyState title="No data" description={emptyMessage || "No records available for this section."} />
      ) : (
      <List
        dense
        sx={{
          maxHeight,
          overflowY: 'auto',
          '& .MuiListItem-root': {
            borderBottom: '1px solid var(--game-border-subtle)',
            '&:last-child': {
              borderBottom: 'none',
            },
            '&:hover': {
              bgcolor: 'var(--game-surface-light)',
            },
          },
        }}
        data-agent-section="leaderboard-items"
      >
        {items.map((item, index) => (
          <ListItem
            key={`${item.primary}-${index}`}
            disableGutters
            secondaryAction={
              <Typography
                variant="body2"
                sx={{
                  fontWeight: 700,
                  fontFamily: 'var(--game-font-display)',
                  color: 'var(--game-primary)',
                }}
              >
                {item.metric}
              </Typography>
            }
            data-agent-id={`leaderboard-item-${index}`}
            data-agent-rank={index + 1}
          >
            {item.icon && <ListItemAvatar>{item.icon}</ListItemAvatar>}
            <ListItemText
              primary={
                <Typography
                  variant="body2"
                  sx={{
                    fontWeight: 600,
                    color: 'var(--game-text-primary)',
                  }}
                >
                  <Box
                    component="span"
                    sx={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      width: 20,
                      height: 20,
                      borderRadius: '50%',
                      bgcolor: index < 3 ? 'var(--game-primary)' : 'var(--game-surface-light)',
                      color: index < 3 ? 'var(--game-surface-dark)' : 'var(--game-text-secondary)',
                      fontSize: '0.7rem',
                      fontWeight: 700,
                      mr: 1,
                    }}
                  >
                    {index + 1}
                  </Box>
                  {item.primary}
                </Typography>
              }
              secondary={
                item.secondary && (
                  <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                    {item.secondary}
                  </Typography>
                )
              }
            />
          </ListItem>
        ))}
      </List>
    )}
  </GameCard>
  )
}

export default MetricsBand
