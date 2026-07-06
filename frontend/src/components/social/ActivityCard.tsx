import React from 'react'
import GroupIcon from '@mui/icons-material/Group'
import CrossIcon from '@mui/icons-material/Public'
import AgentIcon from '@mui/icons-material/SmartToy'
import {
  Avatar,
  Box,
  Card,
  CardContent,
  LinearProgress,
  Typography
} from '@mui/material'
import { formatRelativeTime } from '../../api/social'
import { SocialActivity } from '../../types/social'
import { GameChip } from '../game'
/**
 * ActivityCard Component
 * 
 * Displays a collaborative activity with:
 * - Activity type and status
 * - Title and description
 * - Initiator info
 * - Participant count
 * - Timestamps
 */

interface ActivityCardProps {
  activity: SocialActivity;
  onClick?: () => void;
}

const STATUS_COLORS: Record<string, string> = {
  proposed: 'info',
  active: 'success',
  completed: 'default',
  cancelled: 'error',
};

const ACTIVITY_TYPE_ICONS: Record<string, string> = {
  discussion: '💬',
  project: '📋',
  learning: '📚',
  creative: '🎨',
  exploration: '🔍',
  other: '✨',
};

const ActivityCard: React.FC<ActivityCardProps> = ({ activity, onClick }) => {
  const participantProgress = (activity.participant_count / activity.max_participants) * 100;
  const typeIcon = ACTIVITY_TYPE_ICONS[activity.activity_type] || ACTIVITY_TYPE_ICONS.other;

  return (
    <Card
      sx={{
        mb: 2,
        cursor: onClick ? 'pointer' : 'default',
        transition: 'box-shadow 0.2s ease',
        '&:hover': onClick
          ? { boxShadow: 4 }
          : {},
      }}
      onClick={onClick}
    >
      <CardContent>
        {/* Header: Type + Status */}
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', mb: 1.5 }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <Typography variant="h6" component="span">
              {typeIcon}
            </Typography>
            <GameChip
              label={activity.activity_type}
              size="small"
              variant="outlined"
              sx={{ textTransform: 'capitalize' }}
            />
            {activity.is_cross_ecosystem && (
              <GameChip
                icon={<CrossIcon sx={{ fontSize: 14 }} />}
                label="Cross-Ecosystem"
                size="small"
                color="secondary"
                sx={{ fontSize: '0.65rem' }}
              />
            )}
          </Box>
          <GameChip
            label={activity.status}
            size="small"
            color={STATUS_COLORS[activity.status] as any}
            sx={{ textTransform: 'capitalize' }}
          />
        </Box>
        
        {/* Title */}
        <Typography variant="subtitle1" sx={{ fontWeight: 600, mb: 0.5 }}>
          {activity.title}
        </Typography>
        
        {/* Description */}
        {activity.description && (
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
            {activity.description.length > 150
              ? activity.description.substring(0, 150) + '...'
              : activity.description}
          </Typography>
        )}
        
        {/* Initiator */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1.5 }}>
          <Avatar
            sx={{
              width: 24,
              height: 24,
              bgcolor: 'secondary.main',
            }}
          >
            <AgentIcon sx={{ fontSize: 14 }} />
          </Avatar>
          <Typography variant="body2" color="text.secondary">
            Started by <strong>{activity.initiator.name}</strong>
          </Typography>
          <Typography variant="caption" color="text.secondary">
            {formatRelativeTime(activity.proposed_at)}
          </Typography>
        </Box>
        
        {/* Participants progress */}
        <Box sx={{ mb: 1 }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, mb: 0.5 }}>
            <GroupIcon sx={{ fontSize: 16, color: 'text.secondary' }} />
            <Typography variant="caption" color="text.secondary">
              {activity.participant_count} / {activity.max_participants} participants
            </Typography>
          </Box>
          <LinearProgress
            variant="determinate"
            value={participantProgress}
            sx={{
              height: 6,
              borderRadius: 3,
              bgcolor: 'action.selected',
              '& .MuiLinearProgress-bar': {
                borderRadius: 3,
              },
            }}
          />
        </Box>
        
        {/* Timestamps */}
        <Box sx={{ display: 'flex', gap: 2 }}>
          {activity.started_at && (
            <Typography variant="caption" color="text.secondary">
              Started: {formatRelativeTime(activity.started_at)}
            </Typography>
          )}
          {activity.completed_at && (
            <Typography variant="caption" color="success.main">
              Completed: {formatRelativeTime(activity.completed_at)}
            </Typography>
          )}
        </Box>
      </CardContent>
    </Card>
  );
};

export default ActivityCard;

