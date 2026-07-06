import React from 'react'
import RefreshIcon from '@mui/icons-material/Refresh'
import SentimentNeutralIcon from '@mui/icons-material/SentimentNeutral'
import SentimentVeryDissatisfiedIcon from '@mui/icons-material/SentimentVeryDissatisfied'
import SentimentVerySatisfiedIcon from '@mui/icons-material/SentimentVerySatisfied'
import ThumbDownIcon from '@mui/icons-material/ThumbDown'
import ThumbUpIcon from '@mui/icons-material/ThumbUp'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Box,
  Card,
  CardContent,
  Divider,
  IconButton,
  Typography
} from '@mui/material'
import type { SummaryRead } from '../../types'
import { GameChip, GameTooltip } from '../game'

interface SummaryCardProps {
  summary: SummaryRead;
  onFeedback?: (summaryId: number, feedback: 'helpful' | 'unhelpful') => void;
  onRefresh?: (summaryId: number) => void;
  compact?: boolean;
}

/**
 * Display a comprehensive summary card with all metadata.
 * Shows title, full summary, key points, sentiment, status, and feedback options.
 */
const SummaryCard: React.FC<SummaryCardProps> = ({ 
  summary, 
  onFeedback,
  onRefresh,
  compact = false
}) => {
  const getSentimentIcon = (sentiment: string) => {
    switch (sentiment.toLowerCase()) {
      case 'positive':
        return <SentimentVerySatisfiedIcon color="success" />;
      case 'negative':
        return <SentimentVeryDissatisfiedIcon color="error" />;
      case 'escalation_needed':
        return <WarningIcon color="error" />;
      default:
        return <SentimentNeutralIcon />;
    }
  };

  const getSentimentColor = (sentiment: string) => {
    switch (sentiment.toLowerCase()) {
      case 'positive':
        return 'success';
      case 'negative':
        return 'error';
      case 'escalation_needed':
        return 'error';
      default:
        return 'default';
    }
  };

  const getStatusColor = (status: string) => {
    switch (status.toLowerCase()) {
      case 'completed':
        return 'success';
      case 'ongoing':
        return 'info';
      case 'failed':
      case 'escalated':
        return 'error';
      case 'requires_action':
        return 'warning';
      default:
        return 'default';
    }
  };

  // Check if summary is stale (expires_at in the past)
  const isStale = summary.expires_at ? new Date(summary.expires_at) < new Date() : false;

  return (
    <Card sx={{ mb: 2, border: isStale ? '2px solid orange' : '1px solid', borderColor: 'divider' }}>
      <CardContent>
        {/* Header with Title and Status Chips */}
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', mb: 2 }}>
          <Typography variant="h6" component="div" sx={{ flex: 1, mr: 2 }}>
            {summary.title}
          </Typography>
          <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
            <GameTooltip title={`Sentiment: ${summary.sentiment}`}>
              <GameChip
                icon={getSentimentIcon(summary.sentiment)}
                label={summary.sentiment}
                color={getSentimentColor(summary.sentiment) as any}
                size="small"
              />
            </GameTooltip>
            <GameChip
              label={summary.status.replace('_', ' ')}
              color={getStatusColor(summary.status) as any}
              size="small"
            />
            {isStale && (
              <GameChip label="Stale" color="warning" size="small" />
            )}
          </Box>
        </Box>

        {/* Full Summary Text */}
        {!compact && (
          <>
            <Typography variant="body1" paragraph sx={{ whiteSpace: 'pre-wrap' }}>
              {summary.summary}
            </Typography>

            <Divider sx={{ my: 2 }} />
          </>
        )}

        {/* Key Points */}
        <Box sx={{ mb: 2 }}>
          <Typography variant="subtitle2" gutterBottom>
            Key Points:
          </Typography>
          <ul style={{ margin: '8px 0', paddingLeft: '24px' }}>
            {summary.key_points.map((point, index) => (
              <li key={index}>
                <Typography variant="body2">{point}</Typography>
              </li>
            ))}
          </ul>
        </Box>

        {/* Category and Tags */}
        {(summary.category || (summary.tags && summary.tags.length > 0)) && (
          <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mb: 2 }}>
            {summary.category && (
              <GameChip label={summary.category.replace('_', ' ')} variant="outlined" size="small" />
            )}
            {summary.tags && summary.tags.map((tag, index) => (
              <GameChip key={index} label={tag} variant="outlined" size="small" />
            ))}
          </Box>
        )}

        {/* Metadata Row */}
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mt: 2 }}>
          <Box sx={{ display: 'flex', gap: 2, alignItems: 'center' }}>
            <Typography variant="caption" color="textSecondary">
              Confidence: {Math.round(summary.confidence * 100)}%
            </Typography>
            <Typography variant="caption" color="textSecondary">
              v{summary.version}
            </Typography>
            <Typography variant="caption" color="textSecondary">
              {summary.view_count} views
            </Typography>
            {summary.updated_at && (
              <Typography variant="caption" color="textSecondary">
                Updated: {new Date(summary.updated_at).toLocaleDateString()}
              </Typography>
            )}
          </Box>

          {/* Action Buttons */}
          <Box sx={{ display: 'flex', gap: 1 }}>
            {onFeedback && (
              <>
                <GameTooltip title="Mark as helpful">
                  <IconButton
                    size="small"
                    onClick={() => onFeedback(summary.id, 'helpful')}
                  >
                    <ThumbUpIcon fontSize="small" />
                  </IconButton>
                </GameTooltip>
                <GameTooltip title="Mark as not helpful">
                  <IconButton
                    size="small"
                    onClick={() => onFeedback(summary.id, 'unhelpful')}
                  >
                    <ThumbDownIcon fontSize="small" />
                  </IconButton>
                </GameTooltip>
              </>
            )}
            {onRefresh && isStale && (
              <GameTooltip title="Refresh summary">
                <IconButton
                  size="small"
                  color="warning"
                  onClick={() => onRefresh(summary.id)}
                >
                  <RefreshIcon fontSize="small" />
                </IconButton>
              </GameTooltip>
            )}
          </Box>
        </Box>

        {/* Feedback Count */}
        {(summary.helpful_count > 0 || summary.unhelpful_count > 0) && (
          <Box sx={{ mt: 1, display: 'flex', gap: 2 }}>
            <Typography variant="caption" color="success.main">
              {summary.helpful_count} helpful
            </Typography>
            <Typography variant="caption" color="error.main">
              {summary.unhelpful_count} not helpful
            </Typography>
          </Box>
        )}
      </CardContent>
    </Card>
  );
};

export default SummaryCard;

