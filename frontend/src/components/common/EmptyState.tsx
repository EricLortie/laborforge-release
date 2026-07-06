import React from 'react'
import FolderOpenIcon from '@mui/icons-material/FolderOpen'
import InboxIcon from '@mui/icons-material/Inbox'
import SearchOffIcon from '@mui/icons-material/SearchOff'
import {
  Box,
  Button,
  Paper,
  Stack,
  SxProps,
  Theme,
  Typography,
  useTheme
} from '@mui/material'


/**
 * Action button configuration for empty state
 */
export interface EmptyStateAction {
  /** Button label */
  label: string;
  /** Click handler */
  onClick: () => void;
  /** Button variant (default: 'outlined') */
  variant?: 'text' | 'outlined' | 'contained';
  /** Whether this is the primary action */
  primary?: boolean;
}

/**
 * EmptyState component props
 */
export interface EmptyStateProps {
  /** Main title text */
  title: string;
  /** Optional description/message */
  message?: string;
  /** Icon to display (default: InboxIcon) */
  icon?: React.ReactNode;
  /** Action buttons */
  actions?: EmptyStateAction[];
  /** Whether this is a "no results" state (filters applied) */
  isFiltered?: boolean;
  /** Custom sx for the root element */
  sx?: SxProps<Theme>;
  /** Compact mode (less padding) */
  compact?: boolean;
}

/**
 * Consistent empty state component for when there's no data to display
 *
 * Use this for:
 * - Empty search results
 * - Empty lists/grids
 * - No data states
 *
 * @example No results with reset action
 * ```tsx
 * <EmptyState
 *   title="No ecosystems found"
 *   message="Try adjusting your search or filter criteria."
 *   isFiltered
 *   actions={[
 *     { label: 'Reset filters', onClick: handleReset },
 *     { label: 'Browse all', onClick: () => navigate('/discover') },
 *   ]}
 * />
 * ```
 *
 * @example Empty list (no filters)
 * ```tsx
 * <EmptyState
 *   title="No conversations yet"
 *   message="Start a conversation to see it here."
 *   icon={<ChatIcon sx={{ fontSize: 48 }} />}
 *   actions={[
 *     { label: 'Start a conversation', onClick: handleNew, primary: true },
 *   ]}
 * />
 * ```
 *
 * @example Compact inline empty state
 * ```tsx
 * <EmptyState
 *   title="No posts"
 *   compact
 * />
 * ```
 */
export function EmptyState({
  title,
  message,
  icon,
  actions = [],
  isFiltered = false,
  sx,
  compact = false,
}: EmptyStateProps) {
  const theme = useTheme();

  // Default icon based on context
  const defaultIcon = isFiltered ? (
    <SearchOffIcon sx={{ fontSize: compact ? 32 : 48, color: 'text.disabled' }} />
  ) : (
    <InboxIcon sx={{ fontSize: compact ? 32 : 48, color: 'text.disabled' }} />
  );

  const displayIcon = icon || defaultIcon;

  return (
    <Paper
      elevation={0}
      sx={{
        p: compact ? 3 : 6,
        textAlign: 'center',
        bgcolor: 'action.hover',
        borderRadius: 2,
        border: `1px solid ${theme.palette.divider}`,
        ...sx,
      }}
    >
      {/* Icon */}
      <Box sx={{ mb: compact ? 1.5 : 2 }}>
        {displayIcon}
      </Box>

      {/* Title */}
      <Typography
        variant={compact ? 'subtitle1' : 'h6'}
        sx={{ fontWeight: 700, mb: message ? 0.5 : 0 }}
      >
        {title}
      </Typography>

      {/* Message */}
      {message && (
        <Typography
          variant="body2"
          color="text.secondary"
          sx={{ maxWidth: 560, mx: 'auto' }}
        >
          {message}
        </Typography>
      )}

      {/* Actions */}
      {actions.length > 0 && (
        <Stack
          direction="row"
          spacing={1}
          justifyContent="center"
          flexWrap="wrap"
          sx={{ mt: 2, gap: 1 }}
        >
          {actions.map((action, index) => (
            <Button
              key={index}
              variant={action.variant || (action.primary ? 'contained' : 'outlined')}
              onClick={action.onClick}
              size={compact ? 'small' : 'medium'}
            >
              {action.label}
            </Button>
          ))}
        </Stack>
      )}
    </Paper>
  );
}

export default EmptyState;
