import React from 'react'
import OrchestratorIcon from '@mui/icons-material/AccountTree'
import ArrowForwardIcon from '@mui/icons-material/ArrowForward'
import ReasoningIcon from '@mui/icons-material/Psychology'
import {
  Avatar,
  Box,
  Card,
  CardContent,
  LinearProgress,
  Typography
} from '@mui/material'
import { GameChip } from '../game'
import {
  CardDescription,
  CardHeader,
  CardMetricRow,
  CardSection,
  CardTextField
} from '../card'

export interface OrchestratorDecision {
  nextSpeaker?: {
    id: number
    name: string
    role?: string
    icon?: string
  }
  reasoning?: string
  confidence?: number
  phase?: string
  turnCount?: number
  maxTurns?: number
  status?: 'routing' | 'complete' | 'escalate'
  metadata?: Record<string, any>
}

export interface OrchestratorDecisionCardProps {
  decision: OrchestratorDecision
  timestamp?: string
  conversationType?: string
}

const OrchestratorDecisionCard: React.FC<OrchestratorDecisionCardProps> = ({
  decision,
  timestamp,
  conversationType
}) => {
  const {
    nextSpeaker,
    reasoning,
    confidence,
    phase,
    turnCount,
    maxTurns,
    status = 'routing',
    metadata
  } = decision

  // Determine status color
  const getStatusColor = () => {
    switch (status) {
      case 'complete':
        return 'success'
      case 'escalate':
        return 'warning'
      case 'routing':
      default:
        return 'primary'
    }
  }

  // Format confidence as percentage
  const confidencePercent = confidence ? Math.round(confidence * 100) : null

  return (
    <Card
      sx={{
        bgcolor: 'var(--game-primary-glow)',
        border: '2px solid var(--game-primary)',
        borderStyle: 'dashed',
        mb: 2,
        position: 'relative',
        overflow: 'visible'
      }}
      elevation={2}
    >
      {/* Orchestrator Badge */}
      <Box
        sx={{
          position: 'absolute',
          top: -12,
          left: 16,
          zIndex: 1
        }}
      >
        <GameChip
          icon={<OrchestratorIcon />}
          label="Orchestrator"
          color="primary"
          size="small"
          sx={{ fontWeight: 'bold' }}
        />
      </Box>

      <CardContent sx={{ pt: 3 }}>
        {/* Header with status and timestamp */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2 }}>
          <Typography variant="subtitle1" fontWeight="bold" color="primary.dark">
            {status === 'complete' && 'Conversation Complete'}
            {status === 'escalate' && 'Escalating to Human'}
            {status === 'routing' && 'Routing Decision'}
          </Typography>

          {phase && (
            <GameChip
              label={phase}
              size="small"
              variant="outlined"
              color={getStatusColor()}
            />
          )}

          {timestamp && (
            <Typography variant="caption" color="text.secondary" sx={{ ml: 'auto' }}>
              {new Date(timestamp).toLocaleTimeString()}
            </Typography>
          )}
        </Box>

        {/* Next Speaker */}
        {nextSpeaker && status === 'routing' && (
          <CardSection>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, mb: 1 }}>
              <Typography variant="body2" color="text.secondary">
                Next Speaker:
              </Typography>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <Avatar
                  sx={{
                    width: 32,
                    height: 32,
                    bgcolor: 'primary.main',
                    fontSize: '1rem'
                  }}
                >
                  {nextSpeaker.icon || nextSpeaker.name[0]}
                </Avatar>
                <Box>
                  <Typography variant="subtitle2" fontWeight="bold">
                    {nextSpeaker.name}
                  </Typography>
                  {nextSpeaker.role && (
                    <Typography variant="caption" color="text.secondary">
                      {nextSpeaker.role}
                    </Typography>
                  )}
                </Box>
              </Box>
            </Box>
          </CardSection>
        )}

        {/* Reasoning */}
        {reasoning && (
          <CardSection>
            <Box sx={{ display: 'flex', gap: 1, mb: 0.5 }}>
              <ReasoningIcon fontSize="small" color="action" />
              <Typography variant="body2" fontWeight="medium" color="text.secondary">
                Reasoning:
              </Typography>
            </Box>
            <CardDescription>
              {reasoning}
            </CardDescription>
          </CardSection>
        )}

        {/* Metrics Row */}
        <Box sx={{ mt: 2 }}>
          <CardMetricRow
            metrics={[
              ...(confidencePercent !== null
                ? [{ label: 'Confidence', value: `${confidencePercent}%` }]
                : []),
              ...(turnCount !== undefined && maxTurns !== undefined
                ? [{ label: 'Turn', value: `${turnCount}/${maxTurns}` }]
                : []),
              ...(conversationType
                ? [{ label: 'Mode', value: conversationType }]
                : [])
            ]}
          />
        </Box>

        {/* Confidence Progress Bar */}
        {confidence !== undefined && (
          <Box sx={{ mt: 2 }}>
            <Box sx={{ display: 'flex', justifyContent: 'space-between', mb: 0.5 }}>
              <Typography variant="caption" color="text.secondary">
                Routing Confidence
              </Typography>
              <Typography variant="caption" color="text.secondary">
                {confidencePercent}%
              </Typography>
            </Box>
            <LinearProgress
              variant="determinate"
              value={confidencePercent || 0}
              sx={{
                height: 6,
                borderRadius: 3,
                bgcolor: 'action.hover',
                '& .MuiLinearProgress-bar': {
                  bgcolor: confidence >= 0.8 ? 'success.main' : confidence >= 0.6 ? 'warning.main' : 'error.main'
                }
              }}
            />
          </Box>
        )}

        {/* Additional Metadata (if any) */}
        {metadata && Object.keys(metadata).length > 0 && (
          <Box sx={{ mt: 2, p: 1, bgcolor: 'action.hover', borderRadius: 1 }}>
            <Typography variant="caption" color="text.secondary" fontWeight="bold">
              Additional Context:
            </Typography>
            <Box component="pre" sx={{ fontSize: '0.7rem', fontFamily: 'monospace', m: 0, mt: 0.5 }}>
              {JSON.stringify(metadata, null, 2)}
            </Box>
          </Box>
        )}
      </CardContent>
    </Card>
  )
}

export default OrchestratorDecisionCard

