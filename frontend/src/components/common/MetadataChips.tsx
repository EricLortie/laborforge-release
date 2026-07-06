import React from 'react'
import { Box } from '@mui/material'
import { GameChip } from '../game'
import { formatSimilarityScore, getSimilarityColor, getStatusColor } from '../../utils/fileUtils'

interface MetadataChipsProps {
  metadata: Record<string, any>;
  maxChips?: number;
  size?: 'small' | 'medium';
  variant?: 'filled' | 'outlined';
  sx?: any;
}

/**
 * Reusable component for displaying metadata as chips
 * Automatically handles truncation and overflow indication
 */
export const MetadataChips: React.FC<MetadataChipsProps> = ({ 
  metadata, 
  maxChips = 3, 
  size = 'small',
  variant = 'outlined',
  sx = {}
}) => {
  if (!metadata || Object.keys(metadata).length === 0) {
    return null;
  }

  const entries = Object.entries(metadata);
  const displayEntries = entries.slice(0, maxChips);
  const hasOverflow = entries.length > maxChips;

  return (
    <Box display="flex" gap={0.5} flexWrap="wrap" mt={0.5} {...sx}>
      {displayEntries.map(([key, value]) => (
        <GameChip 
          key={key}
          label={`${key}: ${value}`}
          size={size}
          variant={variant}
          sx={{ 
            height: size === 'small' ? 20 : 24, 
            fontSize: size === 'small' ? '0.7rem' : '0.75rem' 
          }}
        />
      ))}
      {hasOverflow && (
        <GameChip 
          label={`+${entries.length - maxChips}`}
          size={size}
          variant={variant}
          sx={{ 
            height: size === 'small' ? 20 : 24, 
            fontSize: size === 'small' ? '0.7rem' : '0.75rem' 
          }}
        />
      )}
    </Box>
  );
};

/**
 * Specialized component for displaying status chips
 */
export const StatusChips: React.FC<{
  status: string;
  size?: 'small' | 'medium';
  variant?: 'filled' | 'outlined';
}> = ({ status, size = 'small', variant = 'outlined' }) => {
  // Using imported getStatusColor utility

  return (
    <GameChip 
      label={status}
      color={getStatusColor(status)}
      size={size}
      variant={variant}
    />
  );
};

/**
 * Specialized component for displaying similarity score chips
 */
export const SimilarityChip: React.FC<{
  score: number;
  size?: 'small' | 'medium';
  variant?: 'filled' | 'outlined';
}> = ({ score, size = 'small', variant = 'outlined' }) => {
  // Using imported getSimilarityColor utility

    // Using imported formatSimilarityScore utility

  return (
    <GameChip 
              label={formatSimilarityScore(score)}
      color={getSimilarityColor(score)}
      size={size}
      variant={variant}
    />
  );
}; 