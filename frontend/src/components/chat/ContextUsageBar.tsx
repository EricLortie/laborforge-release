import React from 'react'
import InfoOutlined from '@mui/icons-material/InfoOutlined'
import {
  Box,
  LinearProgress,
  Typography
} from '@mui/material'

import { GameChip, GameTooltip } from '../game'
interface ContextUsageBarProps {
  currentTokens?: number;
  contextLimit?: number;
  usagePercentage?: number;
  isLoading?: boolean;
}

export const ContextUsageBar: React.FC<ContextUsageBarProps> = ({
  currentTokens = 0,
  contextLimit = 0,
  usagePercentage = 0,
  isLoading = false
}) => {
  const formatTokens = (tokens: number) => {
    if (tokens >= 1000000) {
      return `${(tokens / 1000000).toFixed(1)}M`;
    } else if (tokens >= 1000) {
      return `${(tokens / 1000).toFixed(1)}K`;
    }
    return tokens.toString();
  };

  const getColor = (percentage: number) => {
    if (percentage >= 90) return 'error';
    if (percentage >= 70) return 'warning';
    return 'primary';
  };

  const getStatusText = (percentage: number) => {
    if (percentage >= 90) return 'Near Limit';
    if (percentage >= 70) return 'High Usage';
    return 'Normal';
  };

  if (isLoading) {
    return (
      <GameTooltip title="Loading context usage..." arrow>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 120 }}>
          <Box sx={{ position: 'relative', width: '100%' }}>
            <LinearProgress
              variant="indeterminate"
              color="primary"
              sx={{
                height: 8,
                borderRadius: 4,
                backgroundColor: 'rgba(0,0,0,0.1)',
                '& .MuiLinearProgress-bar': {
                  borderRadius: 4,
                }
              }}
            />
            <Typography
              variant="caption"
              sx={{
                position: 'absolute',
                top: -20,
                left: 0,
                right: 0,
                textAlign: 'center',
                fontSize: '0.7rem',
                color: 'text.secondary',
                fontWeight: 500,
                animation: 'pulse 1.5s ease-in-out infinite',
                '@keyframes pulse': {
                  '0%': { opacity: 0.6 },
                  '50%': { opacity: 1 },
                  '100%': { opacity: 0.6 }
                }
              }}
            >
              Loading...
            </Typography>
          </Box>
          <InfoOutlined sx={{ fontSize: 16, color: 'text.secondary' }} />
        </Box>
      </GameTooltip>
    );
  }

  if (!currentTokens && !contextLimit) {
    return (
      <GameTooltip title="No token count available" arrow>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 120 }}>
          <Typography
            variant="caption"
            sx={{
              fontSize: '0.7rem',
              color: 'text.disabled',
              fontWeight: 500
            }}
          >
            No token count available
          </Typography>
          <InfoOutlined sx={{ fontSize: 16, color: 'text.disabled' }} />
        </Box>
      </GameTooltip>
    );
  }

  return (
    <GameTooltip 
      title={
        <Box>
          <Typography variant="body2">
            <strong>Context Usage:</strong> {formatTokens(currentTokens)} / {formatTokens(contextLimit)} tokens
          </Typography>
          <Typography variant="body2">
            <strong>Usage:</strong> {usagePercentage.toFixed(1)}%
          </Typography>
          <Typography variant="body2" sx={{ mt: 1 }}>
            {usagePercentage >= 90 
              ? "⚠️ Approaching context limit. Consider starting a new conversation."
              : usagePercentage >= 70
              ? "⚠️ High context usage. Monitor for potential limits."
              : "✅ Normal context usage."
            }
          </Typography>
        </Box>
      }
      arrow
    >
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 120 }}>
        <Box sx={{ position: 'relative', width: '100%' }}>
          <LinearProgress
            variant="determinate"
            value={usagePercentage}
            color={getColor(usagePercentage)}
            sx={{
              height: 8,
              borderRadius: 4,
              backgroundColor: 'rgba(0,0,0,0.1)',
              '& .MuiLinearProgress-bar': {
                borderRadius: 4,
              }
            }}
          />
          <Typography
            variant="caption"
            sx={{
              position: 'absolute',
              top: -20,
              left: 0,
              right: 0,
              textAlign: 'center',
              fontSize: '0.7rem',
              color: 'text.secondary',
              fontWeight: 500
            }}
          >
            {formatTokens(currentTokens)}/{formatTokens(contextLimit)}
          </Typography>
        </Box>
        <InfoOutlined sx={{ fontSize: 16, color: 'text.secondary' }} />
      </Box>
    </GameTooltip>
  );
};

