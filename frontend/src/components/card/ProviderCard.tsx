import React from 'react'
import {
  Box,
  Card,
  CardActions,
  CardContent,
  CircularProgress,
  Divider,
  Typography
} from '@mui/material'
import { CardButtonLayout } from './CardButtonLayout'
import { CardHeader, CardHeaderBadge } from './CardHeader'
import { CardMetric, CardMetricRow } from './CardMetricRow'
import { GameChip } from '../game'
/**
 * ProviderCard - Reusable card component for all provider types
 * 
 * Supports: LLM providers, file storage, voice, video, email, MCP servers, etc.
 * Provides consistent styling with contextual sections based on provider data.
 */

/**
 * Info field - key/value pair displayed in the card
 */
export interface ProviderInfoField {
  label: string;
  value: string | number | null | undefined;
  /** If true, show as monospace (for IDs, endpoints, etc.) */
  monospace?: boolean;
}

/**
 * Provider capability/feature tag
 */
export interface ProviderCapability {
  label: string;
  color?: 'default' | 'primary' | 'secondary' | 'success' | 'warning' | 'error' | 'info';
}

/**
 * Action button configuration
 */
export interface ProviderAction {
  label: string;
  icon?: React.ReactNode;
  onClick: () => void;
  color?: 'primary' | 'secondary' | 'error' | 'warning' | 'info' | 'success' | 'inherit';
  variant?: 'contained' | 'outlined' | 'text';
  disabled?: boolean;
  loading?: boolean;
}

/**
 * Date/timestamp display
 */
export interface ProviderTimestamp {
  label: string;
  value: string | Date | null | undefined;
}

/**
 * ProviderCard props
 */
export interface ProviderCardProps {
  /** Provider name/title */
  name: string;
  /** Provider description (optional) */
  description?: string;
  /** Leading icon */
  icon?: React.ReactNode;
  /** Left badges (status indicators) */
  leftBadges?: CardHeaderBadge[];
  /** Right badges (config status) */
  rightBadges?: CardHeaderBadge[];
  /** Info fields to display */
  infoFields?: ProviderInfoField[];
  /** Capabilities/features as chips */
  capabilities?: ProviderCapability[];
  /** Custom label for capabilities section (default: "Capabilities") */
  capabilitiesLabel?: string;
  /** Timestamps (created, updated) */
  timestamps?: ProviderTimestamp[];
  /** Metrics row (confidence, memory, counts, etc.) */
  metrics?: CardMetric[];
  /** Action buttons */
  actions?: ProviderAction[];
  /** Whether card is in loading state */
  loading?: boolean;
  /** Additional content to render after standard sections */
  children?: React.ReactNode;
  /** Card elevation */
  elevation?: number;
  /** Whether to use outlined variant */
  outlined?: boolean;
  /** Whether card is selected (highlighted border) */
  selected?: boolean;
  /** Whether provider is unavailable (grayed out) */
  unavailable?: boolean;
  /** Custom border color override */
  borderColor?: string;
}

/**
 * Format a date for display
 */
const formatDate = (value: string | Date | null | undefined): string => {
  if (!value) return '-';
  const date = typeof value === 'string' ? new Date(value) : value;
  return date.toLocaleDateString();
};

/**
 * ProviderCard component
 */
export function ProviderCard({
  name,
  description,
  icon,
  leftBadges = [],
  rightBadges = [],
  infoFields = [],
  capabilities = [],
  capabilitiesLabel,
  timestamps = [],
  metrics = [],
  actions = [],
  loading = false,
  children,
  elevation = 0,
  outlined = true,
  selected = false,
  unavailable = false,
  borderColor
}: ProviderCardProps) {
  // Filter out empty/null info fields
  const visibleInfoFields = infoFields.filter(f => f.value !== null && f.value !== undefined && f.value !== '');
  
  // Determine border styling
  const getBorderStyle = () => {
    if (borderColor) {
      return { border: '2px solid', borderColor };
    }
    if (selected) {
      return { border: '2px solid', borderColor: 'primary.main' };
    }
    if (unavailable) {
      return { border: '1px solid', borderColor: 'divider', opacity: 0.6 };
    }
    return {};
  };
  
  return (
    <Card 
      variant={outlined ? 'outlined' : 'elevation'}
      elevation={elevation}
      sx={{ 
        height: '100%', 
        display: 'flex', 
        flexDirection: 'column',
        position: 'relative',
        ...getBorderStyle(),
        ...(unavailable && {
          '& *': {
            opacity: 0.6
          }
        })
      }}
    >
      {loading && (
        <Box
          sx={{
            position: 'absolute',
            top: 0,
            left: 0,
            right: 0,
            bottom: 0,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            bgcolor: 'rgba(0, 0, 0, 0.3)',
            zIndex: 1,
            borderRadius: 'inherit'
          }}
        >
          <CircularProgress />
        </Box>
      )}
      
      <CardContent sx={{ flexGrow: 1, pb: 1 }}>
        {/* Header with badges */}
        <CardHeader
          leadingIcon={icon}
          leftBadges={leftBadges}
          rightBadges={rightBadges}
        />

        {/* Provider name */}
        <Typography variant="h6" component="h3" gutterBottom sx={{ fontWeight: 600 }}>
          {name}
        </Typography>

        {/* Description (optional) */}
        {description && (
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            {description}
          </Typography>
        )}

        {/* Info fields section */}
        {visibleInfoFields.length > 0 && (
          <Box sx={{ mb: 2 }}>
            {visibleInfoFields.map((field, index) => (
              <Box key={index} sx={{ mb: 0.5 }}>
                <Typography variant="caption" color="text.secondary" display="block">
                  {field.label}
                </Typography>
                <Typography 
                  variant="body2" 
                  sx={{ 
                    fontFamily: field.monospace ? 'monospace' : 'inherit',
                    fontSize: field.monospace ? '0.8rem' : 'inherit',
                    wordBreak: 'break-all'
                  }}
                >
                  {String(field.value)}
                </Typography>
              </Box>
            ))}
          </Box>
        )}

        {/* Capabilities section */}
        {capabilities.length > 0 && (
          <Box sx={{ mb: 2 }}>
            <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 0.5 }}>
              {capabilitiesLabel || 'Capabilities'}
            </Typography>
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
              {capabilities.slice(0, 3).map((cap, index) => (
                <GameChip
                  key={index}
                  label={cap.label}
                  size="small"
                  variant="outlined"
                  sx={{ 
                    fontSize: '0.7rem',
                    color: 'text.secondary',
                    borderColor: 'divider',
                    backgroundColor: 'transparent',
                    '&:hover': {
                      backgroundColor: 'transparent',
                      cursor: 'default'
                    }
                  }}
                />
              ))}
              {capabilities.length > 3 && (
                <GameChip
                  label={`+${capabilities.length - 3} more`}
                  size="small"
                  variant="outlined"
                  sx={{ 
                    fontSize: '0.7rem',
                    color: 'text.secondary',
                    borderColor: 'divider',
                    backgroundColor: 'transparent',
                    '&:hover': {
                      backgroundColor: 'transparent',
                      cursor: 'default'
                    }
                  }}
                />
              )}
            </Box>
          </Box>
        )}

        {/* Metrics section */}
        {metrics.length > 0 && (
          <Box sx={{ mb: 2 }}>
            <CardMetricRow metrics={metrics} />
          </Box>
        )}

        {/* Timestamps section */}
        {timestamps.length > 0 && (
          <Box sx={{ display: 'flex', gap: 3, mt: 'auto' }}>
            {timestamps.map((ts, index) => (
              <Box key={index}>
                <Typography variant="caption" color="text.secondary" display="block">
                  {ts.label}
                </Typography>
                <Typography variant="body2">
                  {formatDate(ts.value)}
                </Typography>
              </Box>
            ))}
          </Box>
        )}

        {/* Custom children */}
        {children}
      </CardContent>

      {/* Actions */}
      {actions.length > 0 && (
        <CardActions sx={{ px: 2, pb: 2, pt: 0 }}>
          <CardButtonLayout
            buttons={actions.map(action => ({
              label: action.label,
              icon: action.icon,
              onClick: action.onClick,
              color: action.color || 'primary',
              variant: action.variant || 'outlined',
              disabled: action.disabled || action.loading,
              loading: action.loading
            }))}
          />
        </CardActions>
      )}
    </Card>
  );
}

export default ProviderCard;

