import React from 'react'
import AccessTimeIcon from '@mui/icons-material/AccessTime'
import AssignmentIcon from '@mui/icons-material/Assignment'
import {
  Box,
  LinearProgress,
  Typography
} from '@mui/material'
import type { TaskArtifact as TaskArtifactType } from '../../types/artifacts'
import { ArtifactCard } from './ArtifactCard'
import { GameChip } from '../game'
/**
 * TaskArtifact - Displays a task reference in the contextual artifacts panel
 */

interface TaskArtifactProps {
  artifact: TaskArtifactType
  onExpandToPanel?: () => void
  onExpandToModal?: () => void
  ecosystemSlug?: string
}

const STATUS_COLORS = {
  pending: { bg: 'var(--game-surface-light)', color: 'var(--game-text-muted)' },
  in_progress: { bg: 'var(--game-info-glow)', color: 'var(--game-info)' },
  completed: { bg: 'var(--game-success-glow)', color: 'var(--game-success)' },
  failed: { bg: 'var(--game-danger-glow)', color: 'var(--game-danger)' },
  cancelled: { bg: 'var(--game-surface-light)', color: 'var(--game-text-muted)' },
}

const PRIORITY_COLORS = {
  low: 'var(--game-text-muted)',
  medium: 'var(--game-info)',
  high: 'var(--game-warning)',
  critical: 'var(--game-danger)',
}

export const TaskArtifact: React.FC<TaskArtifactProps> = ({
  artifact,
  onExpandToPanel,
  onExpandToModal,
  ecosystemSlug,
}) => {
  const { data } = artifact
  
  const taskUrl = ecosystemSlug
    ? `/ecosystem/${ecosystemSlug}/tasks/${data.task_id}`
    : `/tasks/${data.task_id}`
  
  const statusColor = STATUS_COLORS[data.status] || STATUS_COLORS.pending
  const priorityColor = PRIORITY_COLORS[data.priority] || PRIORITY_COLORS.medium
  
  return (
    <ArtifactCard
      artifactType="task"
      title={data.title}
      subtitle={data.agent_name ? `Assigned to ${data.agent_name}` : 'Task'}
      icon={<AssignmentIcon fontSize="small" />}
      openUrl={taskUrl}
      onExpandToPanel={onExpandToPanel}
      onExpandToModal={onExpandToModal}
      accessLevel={artifact.access_level}
      relevanceScore={artifact.relevance_score}
      footer={
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <Box sx={{ display: 'flex', gap: 0.5 }}>
            <GameChip
              label={data.status.replace('_', ' ')}
              size="small"
              sx={{
                height: 18,
                fontSize: '0.6rem',
                textTransform: 'capitalize',
                bgcolor: statusColor.bg,
                color: statusColor.color,
              }}
            />
            <GameChip
              label={data.priority}
              size="small"
              sx={{
                height: 18,
                fontSize: '0.6rem',
                textTransform: 'capitalize',
                bgcolor: 'var(--game-surface-light)',
                color: priorityColor,
              }}
            />
          </Box>
          {data.due_date && (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
              <AccessTimeIcon sx={{ fontSize: 12, color: 'text.secondary' }} />
              <Typography variant="caption" color="text.secondary">
                {new Date(data.due_date).toLocaleDateString()}
              </Typography>
            </Box>
          )}
        </Box>
      }
    >
      {/* Description */}
      {data.description && (
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-secondary)',
            fontSize: '0.8rem',
            lineHeight: 1.5,
            display: '-webkit-box',
            WebkitLineClamp: 2,
            WebkitBoxOrient: 'vertical',
            overflow: 'hidden',
            mb: 1.5,
          }}
        >
          {data.description}
        </Typography>
      )}

      {/* Progress bar */}
      {data.progress !== undefined && data.status === 'in_progress' && (
        <Box sx={{ mt: 1 }}>
          <Box sx={{ display: 'flex', justifyContent: 'space-between', mb: 0.5 }}>
            <Typography variant="caption" color="text.secondary">
              Progress
            </Typography>
            <Typography variant="caption" color="text.secondary">
              {data.progress}%
            </Typography>
          </Box>
          <LinearProgress
            variant="determinate"
            value={data.progress}
            sx={{
              height: 4,
              borderRadius: 2,
              bgcolor: 'var(--game-primary-glow)',
              '& .MuiLinearProgress-bar': { bgcolor: 'var(--game-primary)' },
            }}
          />
        </Box>
      )}
    </ArtifactCard>
  )
}

export default TaskArtifact
