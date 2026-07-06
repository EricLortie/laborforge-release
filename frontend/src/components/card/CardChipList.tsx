import React from 'react'
import { Box, Typography } from '@mui/material'
import { GameChip } from '../game'

/**
 * CardChipList component props
 */
export interface CardChipListProps {
  /** List label */
  label?: string;
  /** Array of chip labels */
  items: string[];
  /** Maximum number of chips to show (default: 3) */
  maxVisible?: number;
  /** Chip size (default: 'small') */
  size?: 'small' | 'medium';
  /** Chip color (default: 'primary') */
  color?: 'default' | 'primary' | 'secondary' | 'error' | 'info' | 'success' | 'warning';
  /** Chip variant (default: 'outlined') */
  variant?: 'filled' | 'outlined';
  /** Show count in label (e.g., "Tools (24)") */
  showCount?: boolean;
  /** Click handler for individual chips */
  onChipClick?: (item: string, index: number) => void;
}

/**
 * Reusable card chip list component
 * 
 * Displays a list of chips with overflow handling (+N more).
 * Commonly used for tools, tags, categories, etc.
 * 
 * @example
 * ```tsx
 * <CardChipList
 *   label="Tools"
 *   items={['tavily_search_tool', 'browser_tool', 'wikipedia_tool']}
 *   maxVisible={3}
 *   showCount
 * />
 * ```
 */
export function CardChipList({
  label,
  items,
  maxVisible = 3,
  size = 'small',
  color = 'primary',
  variant = 'outlined',
  showCount = false,
  onChipClick
}: CardChipListProps) {
  const visibleItems = items.slice(0, maxVisible);
  const remainingCount = items.length - maxVisible;
  const hasOverflow = remainingCount > 0;

  return (
    <Box>
      {label && (
        <Typography 
          variant="caption" 
          color="text.secondary" 
          display="block" 
          gutterBottom
          sx={{ mb: 0.75 }}
        >
          {showCount && items.length > 0 ? `${label} (${items.length})` : label}
        </Typography>
      )}
      <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
        {visibleItems.map((item, index) => {
          const isClickable = !!onChipClick;
          // Use neutral styling for informational (non-clickable) chips to avoid confusion with buttons
          const chipSx = isClickable 
            ? { 
                fontSize: '0.7rem',
                cursor: 'pointer'
              }
            : {
                fontSize: '0.7rem',
                cursor: 'default',
                color: 'text.secondary',
                borderColor: 'divider',
                backgroundColor: 'transparent',
                '&:hover': {
                  backgroundColor: 'transparent'
                }
              };

          return (
            <GameChip
              key={index}
              label={item}
              size={size}
              color={isClickable ? color : 'default'}
              variant={variant}
              onClick={isClickable ? () => onChipClick!(item, index) : undefined}
              sx={chipSx}
            />
          );
        })}
        {hasOverflow && (
          <GameChip
            label={`+${remainingCount} more`}
            size={size}
            color="default"
            variant="outlined"
            sx={{ 
              fontSize: '0.7rem',
              color: 'text.secondary',
              borderColor: 'divider',
              backgroundColor: 'transparent',
              '&:hover': {
                backgroundColor: 'transparent'
              }
            }}
          />
        )}
      </Box>
    </Box>
  );
}

export default CardChipList;

