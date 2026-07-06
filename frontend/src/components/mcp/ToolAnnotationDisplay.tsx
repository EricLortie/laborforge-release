import React from 'react'
import CachedIcon from '@mui/icons-material/Cached'
import DeleteIcon from '@mui/icons-material/Delete'
import HourglassIcon from '@mui/icons-material/HourglassEmpty'
import LockIcon from '@mui/icons-material/Lock'
import LoopIcon from '@mui/icons-material/Loop'
import RateReviewIcon from '@mui/icons-material/RateReview'
import ScheduleIcon from '@mui/icons-material/Schedule'
import SpeedIcon from '@mui/icons-material/Speed'
import TimerIcon from '@mui/icons-material/Timer'
import VisibilityIcon from '@mui/icons-material/Visibility'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Box,
  IconButton,
  Stack,
  Typography,
  alpha
} from '@mui/material'
import { getDurationColor, getDurationLabel } from '../../types/mcp'
import type { DurationEstimate, MCPToolDefinition, ToolAnnotations } from '../../types/mcp'
import { GameChip, GameTooltip } from '../game'
/**
 * ToolAnnotationDisplay - MCP 2025-11-25 Tool Annotations Component
 *
 * Displays tool behavior hints, icons, and metadata from MCP tool definitions.
 * Used to inform users about tool characteristics before execution.
 */

// =============================================================================
// Types
// =============================================================================

export interface ToolAnnotationDisplayProps {
  /** The tool definition with annotations */
  tool: MCPToolDefinition
  /** Display variant */
  variant?: 'compact' | 'full' | 'inline'
  /** Show confirmation dialog hint */
  showConfirmationHint?: boolean
  /** Custom className */
  className?: string
}

export interface AnnotationChipProps {
  label: string
  tooltip: string
  icon: React.ReactNode
  color?: 'default' | 'primary' | 'secondary' | 'error' | 'warning' | 'success'
  variant?: 'compact' | 'full' | 'inline'
}

// =============================================================================
// Annotation Chip Component
// =============================================================================

const AnnotationChip: React.FC<AnnotationChipProps> = ({
  label,
  tooltip,
  icon,
  color = 'default',
  variant = 'full',
}) => {
  if (variant === 'compact') {
    return (
      <GameTooltip title={tooltip} arrow>
        <IconButton size="small" sx={{ p: 0.5 }}>
          {icon}
        </IconButton>
      </GameTooltip>
    )
  }

  return (
    <GameTooltip title={tooltip} arrow>
      <GameChip
        icon={<Box sx={{ display: 'flex', ml: 0.5 }}>{icon}</Box>}
        label={label}
        size="small"
        color={color}
        variant="outlined"
        sx={{ height: 24 }}
      />
    </GameTooltip>
  )
}

// =============================================================================
// Duration Badge Component
// =============================================================================

interface DurationBadgeProps {
  estimate: DurationEstimate
  variant?: 'compact' | 'full' | 'inline'
}

const DurationBadge: React.FC<DurationBadgeProps> = ({
  estimate,
  variant = 'full',
}) => {
  const color = getDurationColor(estimate)
  const label = getDurationLabel(estimate)

  const getIcon = () => {
    switch (estimate) {
      case 'instant':
        return <SpeedIcon sx={{ fontSize: 16, color }} />
      case 'fast':
        return <TimerIcon sx={{ fontSize: 16, color }} />
      case 'moderate':
        return <ScheduleIcon sx={{ fontSize: 16, color }} />
      case 'slow':
        return <HourglassIcon sx={{ fontSize: 16, color }} />
      case 'long':
        return <HourglassIcon sx={{ fontSize: 16, color }} />
      default:
        return <TimerIcon sx={{ fontSize: 16 }} />
    }
  }

  if (variant === 'compact') {
    return (
      <GameTooltip title={`Estimated duration: ${label}`} arrow>
        <Box sx={{ display: 'flex', alignItems: 'center' }}>{getIcon()}</Box>
      </GameTooltip>
    )
  }

  return (
    <GameChip
      icon={getIcon()}
      label={label}
      size="small"
      variant="outlined"
      sx={{
        height: 24,
        borderColor: alpha(color, 0.5),
        color,
      }}
    />
  )
}

// =============================================================================
// Tool Icons Display
// =============================================================================

interface ToolIconsDisplayProps {
  icons: string[]
  size?: 'small' | 'medium'
}

const ToolIconsDisplay: React.FC<ToolIconsDisplayProps> = ({
  icons,
  size = 'small',
}) => {
  // Handle MDI icons (mdi:icon-name format)
  const renderIcon = (iconUri: string, index: number) => {
    if (iconUri.startsWith('mdi:')) {
      const iconName = iconUri.slice(4)
      // For MDI icons, we'd need @mdi/react or similar
      // For now, show a placeholder
      return (
        <GameTooltip key={index} title={iconName}>
          <Box
            sx={{
              width: size === 'small' ? 20 : 24,
              height: size === 'small' ? 20 : 24,
              borderRadius: 0.5,
              bgcolor: 'action.selected',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontSize: 10,
            }}
          >
            {iconName.charAt(0).toUpperCase()}
          </Box>
        </GameTooltip>
      )
    }

    // URL-based icons
    if (iconUri.startsWith('http')) {
      return (
        <Box
          key={index}
          component="img"
          src={iconUri}
          alt="Tool icon"
          sx={{
            width: size === 'small' ? 20 : 24,
            height: size === 'small' ? 20 : 24,
            borderRadius: 0.5,
          }}
        />
      )
    }

    return null
  }

  if (icons.length === 0) return null

  return (
    <Stack direction="row" spacing={0.5}>
      {icons.slice(0, 3).map(renderIcon)}
      {icons.length > 3 && (
        <Typography variant="caption" color="text.secondary">
          +{icons.length - 3}
        </Typography>
      )}
    </Stack>
  )
}

// =============================================================================
// Main Component
// =============================================================================

export const ToolAnnotationDisplay: React.FC<ToolAnnotationDisplayProps> = ({
  tool,
  variant = 'full',
  showConfirmationHint = true,
  className,
}) => {
  const annotations = tool.annotations || {}
  const icons = tool.icons || []

  // Collect annotation chips
  const chips: React.ReactNode[] = []

  // Duration estimate
  if (annotations.estimatedDuration) {
    chips.push(
      <DurationBadge
        key="duration"
        estimate={annotations.estimatedDuration}
        variant={variant}
      />
    )
  }

  // Confirmation required
  if (annotations.confirmationRequired && showConfirmationHint) {
    chips.push(
      <AnnotationChip
        key="confirmation"
        label="Requires Confirmation"
        tooltip="This tool will ask for confirmation before executing"
        icon={<RateReviewIcon sx={{ fontSize: 16 }} />}
        color="warning"
        variant={variant}
      />
    )
  }

  // Destructive
  if (annotations.destructive) {
    chips.push(
      <AnnotationChip
        key="destructive"
        label="Destructive"
        tooltip="This tool may delete or modify data permanently"
        icon={<DeleteIcon sx={{ fontSize: 16 }} />}
        color="error"
        variant={variant}
      />
    )
  }

  // Read-only
  if (annotations.readOnly) {
    chips.push(
      <AnnotationChip
        key="readonly"
        label="Read Only"
        tooltip="This tool only reads data and makes no changes"
        icon={<VisibilityIcon sx={{ fontSize: 16 }} />}
        color="success"
        variant={variant}
      />
    )
  }

  // Idempotent
  if (annotations.idempotent) {
    chips.push(
      <AnnotationChip
        key="idempotent"
        label="Idempotent"
        tooltip="Running this tool multiple times has the same effect as running it once"
        icon={<LoopIcon sx={{ fontSize: 16 }} />}
        variant={variant}
      />
    )
  }

  // Cacheable
  if (annotations.cacheable) {
    chips.push(
      <AnnotationChip
        key="cacheable"
        label="Cacheable"
        tooltip="Results may be cached for performance"
        icon={<CachedIcon sx={{ fontSize: 16 }} />}
        variant={variant}
      />
    )
  }

  // Rate limit
  if (annotations.rateLimit) {
    chips.push(
      <AnnotationChip
        key="ratelimit"
        label={`${annotations.rateLimit.maxRequests}/${annotations.rateLimit.windowSeconds}s`}
        tooltip={`Rate limited to ${annotations.rateLimit.maxRequests} requests per ${annotations.rateLimit.windowSeconds} seconds`}
        icon={<LockIcon sx={{ fontSize: 16 }} />}
        color="warning"
        variant={variant}
      />
    )
  }

  // Concurrency limit
  if (annotations.concurrencyLimit) {
    chips.push(
      <AnnotationChip
        key="concurrency"
        label={`Max ${annotations.concurrencyLimit}`}
        tooltip={`Limited to ${annotations.concurrencyLimit} concurrent executions`}
        icon={<WarningIcon sx={{ fontSize: 16 }} />}
        variant={variant}
      />
    )
  }

  // Progress tracking
  if (annotations.progress) {
    chips.push(
      <AnnotationChip
        key="progress"
        label="Progress"
        tooltip="This tool reports progress during execution"
        icon={<TimerIcon sx={{ fontSize: 16 }} />}
        color="primary"
        variant={variant}
      />
    )
  }

  if (chips.length === 0 && icons.length === 0) {
    return null
  }

  // Inline variant - just chips in a row
  if (variant === 'inline') {
    return (
      <Stack
        direction="row"
        spacing={0.5}
        alignItems="center"
        flexWrap="wrap"
        className={className}
      >
        {icons.length > 0 && <ToolIconsDisplay icons={icons} size="small" />}
        {chips}
      </Stack>
    )
  }

  // Compact variant - icons only with tooltips
  if (variant === 'compact') {
    return (
      <Stack
        direction="row"
        spacing={0.5}
        alignItems="center"
        className={className}
      >
        {icons.length > 0 && <ToolIconsDisplay icons={icons} size="small" />}
        {chips}
      </Stack>
    )
  }

  // Full variant - with title and description
  return (
    <Box className={className}>
      <Stack direction="row" spacing={1} alignItems="center" mb={1}>
        {icons.length > 0 && <ToolIconsDisplay icons={icons} size="medium" />}
        <Typography variant="subtitle2" fontWeight="medium">
          {tool.title || tool.name}
        </Typography>
      </Stack>

      {tool.description && (
        <Typography variant="body2" color="text.secondary" mb={1}>
          {tool.description}
        </Typography>
      )}

      <Stack direction="row" spacing={0.5} flexWrap="wrap" gap={0.5}>
        {chips}
      </Stack>
    </Box>
  )
}

// =============================================================================
// Confirmation Dialog Helper
// =============================================================================

export interface ToolConfirmationProps {
  tool: MCPToolDefinition
  args: Record<string, unknown>
  onConfirm: () => void
  onCancel: () => void
}

export const shouldShowConfirmation = (tool: MCPToolDefinition): boolean => {
  const annotations = tool.annotations || {}
  return Boolean(annotations.confirmationRequired || annotations.destructive)
}

export const getConfirmationMessage = (tool: MCPToolDefinition): string => {
  const annotations = tool.annotations || {}

  if (annotations.destructive) {
    return `This action is destructive and may permanently modify or delete data. Are you sure you want to run "${tool.title || tool.name}"?`
  }

  if (annotations.confirmationRequired) {
    return `Please confirm that you want to run "${tool.title || tool.name}".`
  }

  return `Run "${tool.title || tool.name}"?`
}

export default ToolAnnotationDisplay
