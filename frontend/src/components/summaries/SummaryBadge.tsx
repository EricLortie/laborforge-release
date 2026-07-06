import React from 'react'
import SummarizeIcon from '@mui/icons-material/Summarize'
import { GameChip, GameTooltip } from '../game'

interface SummaryBadgeProps {
  onClick?: () => void;
  showIcon?: boolean;
  size?: 'small' | 'medium';
}

/**
 * Simple badge to indicate a summary is available.
 * Shows a small chip with summary icon.
 */
const SummaryBadge: React.FC<SummaryBadgeProps> = ({ 
  onClick, 
  showIcon = true,
  size = 'small'
}) => {
  return (
    <GameTooltip title="Summary available - click to view">
      <GameChip
        icon={showIcon ? <SummarizeIcon /> : undefined}
        label="Summary"
        size={size}
        onClick={onClick}
        sx={{
          cursor: onClick ? 'pointer' : 'default',
          '&:hover': {
            backgroundColor: onClick ? 'primary.light' : undefined
          }
        }}
      />
    </GameTooltip>
  );
};

export default SummaryBadge;

