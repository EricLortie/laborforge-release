import React from 'react'
import AnalyticsIcon from '@mui/icons-material/Analytics'
import ExecutiveIcon from '@mui/icons-material/BusinessCenter'
import TechnicalIcon from '@mui/icons-material/Code'
import SocialIcon from '@mui/icons-material/Groups'
import PlatformIcon from '@mui/icons-material/Hub'
import CreativeIcon from '@mui/icons-material/Palette'
import PersonIcon from '@mui/icons-material/Person'
import UserIcon from '@mui/icons-material/PersonOutline'
import StrategicIcon from '@mui/icons-material/Psychology'
import OperationsIcon from '@mui/icons-material/Settings'
import AgentIcon from '@mui/icons-material/SmartToy'
import ReactiveIcon from '@mui/icons-material/Speed'
import SupportIcon from '@mui/icons-material/SupportAgent'
import TacticalIcon from '@mui/icons-material/Sync'
import SystemIcon from '@mui/icons-material/Verified'
import {
  Avatar,
  AvatarGroup,
  Box,
  Typography
} from '@mui/material'
import type { OrgRoleAssignment, OrgRoleWithAssignments, ROLE_CATEGORY_INFO, RoleCategory, TEMPORAL_LAYER_INFO, TemporalLayer } from '../../types/orgStructure'
import { SafeAvatar } from '../common/SafeAvatar'
import { GameButton, GameCard, GameChip, GameTooltip, motion, staggerItemVariants } from '../game'
/**
 * OrgRoleCard Component
 *
 * A game-themed card displaying an organizational role with its assigned agents.
 * Designed for reuse across different contexts (public view, admin, agent profile).
 *
 * @module components/org-structure/OrgRoleCard
 */

// ============================================================================
// Types
// ============================================================================

export interface OrgRoleCardProps {
  /** The role to display */
  role: OrgRoleWithAssignments
  /** Display variant */
  variant?: 'default' | 'compact' | 'expanded'
  /** Whether to show the temporal layer badge */
  showTemporalLayer?: boolean
  /** Whether to show the category badge */
  showCategory?: boolean
  /** Whether to show inquiry types handled */
  showInquiryTypes?: boolean
  /** Maximum number of assignees to show (rest shown as +N) */
  maxAgentsShown?: number
  /** Callback when the card is clicked */
  onClick?: (role: OrgRoleWithAssignments) => void
  /** Callback when an agent is clicked */
  onAgentClick?: (agentSlug: string) => void
  /** Callback when a user is clicked */
  onUserClick?: (username: string) => void
  /** Whether the card is interactive (hoverable) */
  interactive?: boolean
  /** Custom className */
  className?: string
}

// ============================================================================
// Helper Components
// ============================================================================

const getCategoryIcon = (category?: RoleCategory | string) => {
  switch (category) {
    case 'executive':
      return ExecutiveIcon
    case 'support':
      return SupportIcon
    case 'creative':
      return CreativeIcon
    case 'technical':
      return TechnicalIcon
    case 'social':
      return SocialIcon
    case 'analytics':
      return AnalyticsIcon
    case 'operations':
      return OperationsIcon
    default:
      return PersonIcon
  }
}

const getTemporalLayerIcon = (layer: TemporalLayer) => {
  switch (layer) {
    case 'strategic':
      return StrategicIcon
    case 'tactical':
      return TacticalIcon
    case 'reactive':
      return ReactiveIcon
    default:
      return TacticalIcon
  }
}

const getTemporalLayerColor = (layer: TemporalLayer) => {
  switch (layer) {
    case 'strategic':
      return 'var(--game-warning)'
    case 'tactical':
      return 'var(--game-primary)'
    case 'reactive':
      return 'var(--game-success)'
    default:
      return 'var(--game-text-muted)'
  }
}

const getTemporalLayerLabel = (layer: TemporalLayer) => {
  switch (layer) {
    case 'strategic':
      return 'Strategic'
    case 'tactical':
      return 'Tactical'
    case 'reactive':
      return 'Reactive'
    default:
      return layer
  }
}

interface AssignmentDisplayProps {
  assignments: OrgRoleWithAssignments['assignments']
  maxShown: number
  onAgentClick?: (agentSlug: string) => void
  onUserClick?: (username: string) => void
  variant: 'default' | 'compact' | 'expanded'
}

function AssignmentDisplay({
  assignments,
  maxShown,
  onAgentClick,
  onUserClick,
  variant,
}: AssignmentDisplayProps) {
  if (assignments.length === 0) {
    return (
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          p: 1.5,
          borderRadius: 1,
          bgcolor: 'rgba(255, 100, 100, 0.1)',
          border: '1px dashed var(--game-error)',
        }}
      >
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-error)',
            fontStyle: 'italic',
            fontFamily: 'var(--game-font-body)',
          }}
        >
          Vacant - No one assigned
        </Typography>
      </Box>
    )
  }

  // Handle click for either agent or user
  const handleAssigneeClick = (assignment: OrgRoleAssignment, e: React.MouseEvent) => {
    e.stopPropagation()
    if (assignment.assignee_type === 'agent' && assignment.assignee_slug && onAgentClick) {
      onAgentClick(assignment.assignee_slug)
    } else if (assignment.assignee_type === 'user' && assignment.assignee_slug && onUserClick) {
      onUserClick(assignment.assignee_slug)
    }
  }

  const primaryAssignment = assignments.find(a => a.assignment_type === 'primary')
  const backupAssignments = assignments.filter(a => a !== primaryAssignment)
  const shownBackups = backupAssignments.slice(0, maxShown - 1)
  const hiddenCount = backupAssignments.length - shownBackups.length

  if (variant === 'compact') {
    // Compact: Just show avatars
    return (
      <AvatarGroup
        max={maxShown}
        sx={{
          '& .MuiAvatar-root': {
            width: 28,
            height: 28,
            fontSize: '0.75rem',
            border: '2px solid var(--game-surface-dark)',
          },
        }}
      >
        {assignments.map((a) => (
          <GameTooltip
            key={a.id}
            title={`${a.assignee_name} (${a.assignment_type})${a.assignee_type === 'user' ? ' - Human' : ''}`}
          >
            <Avatar
              src={a.assignee_avatar_url}
              alt={a.assignee_name}
              onClick={(e) => handleAssigneeClick(a, e)}
              sx={{
                cursor: (onAgentClick || onUserClick) ? 'pointer' : 'default',
                // User assignments get a subtle border to distinguish them
                ...(a.assignee_type === 'user' && {
                  border: '2px solid var(--game-success)',
                }),
              }}
            >
              {a.assignee_name?.charAt(0)}
            </Avatar>
          </GameTooltip>
        ))}
      </AvatarGroup>
    )
  }

  // Default/Expanded: Show primary prominently + backups
  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
      {/* Primary Assignee */}
      {primaryAssignment && (
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            gap: 1.5,
            p: 1,
            borderRadius: 1,
            bgcolor: primaryAssignment.assignee_type === 'user'
              ? 'rgba(100, 255, 150, 0.05)'
              : 'rgba(0, 240, 255, 0.05)',
            border: primaryAssignment.assignee_type === 'user'
              ? '1px solid var(--game-success-dim)'
              : '1px solid var(--game-primary-dim)',
            cursor: (onAgentClick || onUserClick) ? 'pointer' : 'default',
            transition: 'all 0.2s ease',
            '&:hover': (onAgentClick || onUserClick)
              ? {
                  bgcolor: primaryAssignment.assignee_type === 'user'
                    ? 'rgba(100, 255, 150, 0.1)'
                    : 'rgba(0, 240, 255, 0.1)',
                  borderColor: primaryAssignment.assignee_type === 'user'
                    ? 'var(--game-success)'
                    : 'var(--game-primary)',
                }
              : {},
          }}
          onClick={(e) => handleAssigneeClick(primaryAssignment, e)}
        >
          <Box sx={{ position: 'relative' }}>
            <SafeAvatar
              src={primaryAssignment.assignee_avatar_url}
              alt={primaryAssignment.assignee_name}
              variant_size="small"
              sx={{
                width: 36,
                height: 36,
                border: primaryAssignment.assignee_type === 'user'
                  ? '2px solid var(--game-success)'
                  : '2px solid var(--game-primary)',
                boxShadow: primaryAssignment.assignee_type === 'user'
                  ? '0 0 8px var(--game-success-glow)'
                  : '0 0 8px var(--game-primary-glow)',
              }}
            />
            {/* Type indicator badge */}
            <GameTooltip title={primaryAssignment.assignee_type === 'user' ? 'Human' : 'AI Agent'}>
              <Box
                sx={{
                  position: 'absolute',
                  bottom: -2,
                  right: -2,
                  width: 16,
                  height: 16,
                  borderRadius: '50%',
                  bgcolor: 'var(--game-surface-dark)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                {primaryAssignment.assignee_type === 'user' ? (
                  <UserIcon sx={{ fontSize: 10, color: 'var(--game-success)' }} />
                ) : (
                  <AgentIcon sx={{ fontSize: 10, color: 'var(--game-primary)' }} />
                )}
              </Box>
            </GameTooltip>
          </Box>
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography
              variant="body2"
              sx={{
                fontWeight: 700,
                color: 'var(--game-text-primary)',
                fontFamily: 'var(--game-font-body)',
              }}
              noWrap
            >
              {primaryAssignment.assignee_name}
            </Typography>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
              <Typography
                variant="caption"
                sx={{
                  color: primaryAssignment.assignee_type === 'user'
                    ? 'var(--game-success)'
                    : 'var(--game-primary)',
                  fontWeight: 600
                }}
              >
                Primary
              </Typography>
              {primaryAssignment.assignee_type === 'user' && (
                <GameChip
                  label="Human"
                  size="small"
                  sx={{
                    height: 16,
                    fontSize: '0.6rem',
                    bgcolor: 'rgba(100, 255, 150, 0.2)',
                    color: 'var(--game-success)',
                  }}
                />
              )}
            </Box>
          </Box>
        </Box>
      )}

      {/* Backup Assignees */}
      {shownBackups.length > 0 && (
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
          <Typography
            variant="caption"
            sx={{ color: 'var(--game-text-muted)', fontWeight: 600, mr: 0.5 }}
          >
            Backups:
          </Typography>
          {shownBackups.map((assignment) => (
            <GameChip
              key={assignment.id}
              size="small"
              avatar={
                <Avatar src={assignment.assignee_avatar_url} alt={assignment.assignee_name}>
                  {assignment.assignee_name?.charAt(0)}
                </Avatar>
              }
              label={
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                  {assignment.assignee_name}
                  {assignment.assignee_type === 'user' && (
                    <UserIcon sx={{ fontSize: 12, ml: 0.25 }} />
                  )}
                </Box>
              }
              onClick={(e) => handleAssigneeClick(assignment, e)}
              sx={{
                bgcolor: assignment.assignee_type === 'user'
                  ? 'rgba(100, 255, 150, 0.1)'
                  : 'var(--game-surface-light)',
                color: 'var(--game-text-secondary)',
                cursor: (onAgentClick || onUserClick) ? 'pointer' : 'default',
                '&:hover': (onAgentClick || onUserClick)
                  ? {
                      bgcolor: assignment.assignee_type === 'user'
                        ? 'rgba(100, 255, 150, 0.2)'
                        : 'rgba(0, 240, 255, 0.1)',
                    }
                  : {},
              }}
            />
          ))}
          {hiddenCount > 0 && (
            <GameChip
              size="small"
              label={`+${hiddenCount} more`}
              sx={{
                bgcolor: 'transparent',
                border: '1px dashed var(--game-border-medium)',
                color: 'var(--game-text-muted)',
              }}
            />
          )}
        </Box>
      )}
    </Box>
  )
}

// ============================================================================
// Main Component
// ============================================================================

export function OrgRoleCard({
  role,
  variant = 'default',
  showTemporalLayer = true,
  showCategory = true,
  showInquiryTypes = false,
  maxAgentsShown = 4,
  onClick,
  onAgentClick,
  onUserClick,
  interactive = true,
  className,
}: OrgRoleCardProps) {
  const [descExpanded, setDescExpanded] = React.useState(false)
  const CategoryIcon = getCategoryIcon(role.category)
  const TemporalIcon = getTemporalLayerIcon(role.temporal_layer)
  const temporalColor = getTemporalLayerColor(role.temporal_layer)

  const inquiryTypes = role.routing_config?.handles_inquiry_types || []
  const showSinglePlatformBadge = Boolean(role.is_system && role.scope === 'platform')

  const handleClick = () => {
    if (onClick) {
      onClick(role)
    }
  }

  const isCompact = variant === 'compact'
  const cardPadding = isCompact ? { xs: 1.5, sm: 2 } : { xs: 2, sm: 2.5 }

  return (
    <GameCard
      variant="default"
      size={isCompact ? 'sm' : 'md'}
      glowIntensity={role.is_system ? 'medium' : 'subtle'}
      component={motion.div}
      variants={staggerItemVariants}
      onClick={interactive && onClick ? handleClick : undefined}
      sx={{
        p: cardPadding,
        cursor: interactive && onClick ? 'pointer' : 'default',
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
      }}
      className={className}
      agentId={`org-role-${role.slug}`}
      data-role-slug={role.slug}
      data-temporal-layer={role.temporal_layer}
    >
      {/* Header: Role name + badges */}
      <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1.5, mb: 1.5 }}>
        {/* Category Icon */}
        <Box
          sx={{
            width: isCompact ? 36 : 44,
            height: isCompact ? 36 : 44,
            borderRadius: 1,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            bgcolor: 'rgba(0, 240, 255, 0.1)',
            border: '1px solid var(--game-primary-dim)',
            flexShrink: 0,
          }}
        >
          <CategoryIcon
            sx={{
              fontSize: isCompact ? 20 : 24,
              color: 'var(--game-primary)',
            }}
          />
        </Box>

        {/* Title + badges */}
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mb: 0.5 }}>
            <Typography
              variant={isCompact ? 'body1' : 'h6'}
              sx={{
                fontWeight: 700,
                fontFamily: 'var(--game-font-heading)',
                color: 'var(--game-text-primary)',
                lineHeight: 1.2,
              }}
              noWrap
            >
              {role.display_name}
            </Typography>
            {showSinglePlatformBadge ? (
              <GameTooltip title="Platform role (seeded)">
                <PlatformIcon sx={{ fontSize: 16, color: 'var(--game-warning)' }} />
              </GameTooltip>
            ) : (
              <>
                {role.is_system && (
                  <GameTooltip title="System Role">
                    <SystemIcon sx={{ fontSize: 16, color: 'var(--game-primary)' }} />
                  </GameTooltip>
                )}
                {role.scope === 'platform' && (
                  <GameTooltip title="Platform-wide Role">
                    <PlatformIcon sx={{ fontSize: 16, color: 'var(--game-warning)' }} />
                  </GameTooltip>
                )}
              </>
            )}
          </Box>

          {/* Temporal layer badge */}
          {showTemporalLayer && (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
              <TemporalIcon sx={{ fontSize: 14, color: temporalColor }} />
              <Typography
                variant="caption"
                sx={{
                  color: temporalColor,
                  fontWeight: 600,
                  textTransform: 'uppercase',
                  letterSpacing: '0.05em',
                }}
              >
                {getTemporalLayerLabel(role.temporal_layer)}
              </Typography>
            </Box>
          )}
        </Box>
      </Box>

      {/* Description (not in compact mode) */}
      {!isCompact && role.description && (
        <Box sx={{ mb: 1.5 }}>
          <Typography
            variant="body2"
            sx={{
              color: 'var(--game-text-secondary)',
              fontFamily: 'var(--game-font-body)',
              ...(descExpanded
                ? {
                    display: 'block',
                    overflow: 'visible',
                    whiteSpace: 'pre-wrap',
                  }
                : {
                    display: '-webkit-box',
                    WebkitLineClamp: 3,
                    WebkitBoxOrient: 'vertical',
                    overflow: 'hidden',
                  }),
            }}
          >
            {role.description}
          </Typography>
          {role.description.trim().length > 140 && (
            <GameButton
              variant="ghost"
              size="sm"
              onClick={(e) => {
                e.stopPropagation()
                setDescExpanded((v) => !v)
              }}
              sx={{ mt: 0.5, minWidth: 0, px: 0 }}
            >
              {descExpanded ? 'Show less' : 'Read more'}
            </GameButton>
          )}
        </Box>
      )}

      {/* Inquiry types handled (optional) */}
      {showInquiryTypes && inquiryTypes.length > 0 && (
        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, mb: 1.5 }}>
          {inquiryTypes.slice(0, 4).map((type) => (
            <GameChip
              key={type}
              size="small"
              label={type}
              sx={{
                height: 20,
                fontSize: '0.65rem',
                bgcolor: 'var(--game-surface-light)',
                color: 'var(--game-text-muted)',
              }}
            />
          ))}
          {inquiryTypes.length > 4 && (
            <GameChip
              size="small"
              label={`+${inquiryTypes.length - 4}`}
              sx={{
                height: 20,
                fontSize: '0.65rem',
                bgcolor: 'transparent',
                color: 'var(--game-text-muted)',
              }}
            />
          )}
        </Box>
      )}

      {/* Assignees (agents and users) */}
      <Box sx={{ mt: 'auto' }}>
        <AssignmentDisplay
          assignments={role.assignments || []}
          maxShown={maxAgentsShown}
          onAgentClick={onAgentClick}
          onUserClick={onUserClick}
          variant={variant}
        />
      </Box>
    </GameCard>
  )
}

export default OrgRoleCard
