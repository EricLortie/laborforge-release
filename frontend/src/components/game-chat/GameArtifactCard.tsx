import React, { useMemo } from 'react'
import WorkflowIcon from '@mui/icons-material/AccountTree'
import AnalyticsIcon from '@mui/icons-material/Analytics'
import ContentIcon from '@mui/icons-material/Article'
import BookmarkIcon from '@mui/icons-material/Bookmark'
import EcosystemIcon from '@mui/icons-material/Business'
import ConversationIcon from '@mui/icons-material/Chat'
import CopyIcon from '@mui/icons-material/ContentCopy'
import DocumentIcon from '@mui/icons-material/Description'
import ReferenceIcon from '@mui/icons-material/FormatQuote'
import SocialIcon from '@mui/icons-material/Forum'
import ApprovalIcon from '@mui/icons-material/HowToVote'
import MemoryIcon from '@mui/icons-material/Memory'
import DefinitionIcon from '@mui/icons-material/MenuBook'
import StatusBriefIcon from '@mui/icons-material/MonitorHeart'
import NavigateIcon from '@mui/icons-material/NavigateNext'
import OpenIcon from '@mui/icons-material/OpenInNew'
import ExecuteIcon from '@mui/icons-material/PlayArrow'
import KeywordIcon from '@mui/icons-material/Search'
import AgentIcon from '@mui/icons-material/SmartToy'
import SummaryIcon from '@mui/icons-material/Summarize'
import TaskIcon from '@mui/icons-material/Task'
import TopicIcon from '@mui/icons-material/Topic'
import ActionIcon from '@mui/icons-material/TouchApp'
import TrendingDownIcon from '@mui/icons-material/TrendingDown'
import TrendingFlatIcon from '@mui/icons-material/TrendingFlat'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import {
  Avatar,
  Box,
  Chip,
  IconButton,
  LinearProgress,
  Typography,
  alpha,
  styled
} from '@mui/material'
import { motion } from 'framer-motion'
import type { ArtifactAction, ContextualArtifact, ContextualDisplayType, StatusBriefArtifact } from '../../types/artifacts'
import type { CuratorArtifact, CuratorDisplayType } from '../../types/mcp'
import { StatusBriefArtifactContent } from '../artifacts/StatusBriefArtifact'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameChip, GameTooltip } from '../game'
/**
 * GameArtifactCard Component
 *
 * Game-themed card for displaying Curator contextual artifacts.
 * Supports multiple display types with specialized renderers for each.
 */

// =============================================================================
// TYPES
// =============================================================================

export interface GameArtifactCardProps {
  /** The artifact to render */
  artifact: ContextualArtifact | CuratorArtifact
  /** Display variant */
  variant?: 'default' | 'compact' | 'inline' | 'expanded'
  /** Called when an action is triggered */
  onAction?: (action: ArtifactAction, artifact: ContextualArtifact | CuratorArtifact) => void
  /** Called when the card is clicked */
  onClick?: (artifact: ContextualArtifact | CuratorArtifact) => void
  /** Ecosystem slug for navigation */
  ecosystemSlug?: string
  /** Whether to show actions */
  showActions?: boolean
  /** Whether to show relevance score */
  showRelevance?: boolean
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const CardContainer = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $variant: string; $color: string; $clickable: boolean }>(
  ({ $variant, $color, $clickable }) => ({
    position: 'relative',
    borderRadius: $variant === 'inline' ? '6px' : '10px',
    overflow: 'hidden',
    background: 'var(--game-surface-medium, rgba(15, 30, 50, 0.9))',
    border: `1px solid ${alpha($color, 0.3)}`,
    cursor: $clickable ? 'pointer' : 'default',
    transition: 'all 0.2s ease',

    // Left accent bar
    '&::before': {
      content: '""',
      position: 'absolute',
      left: 0,
      top: 0,
      bottom: 0,
      width: '3px',
      background: `linear-gradient(180deg, ${$color} 0%, ${alpha($color, 0.3)} 100%)`,
    },

    '&:hover': $clickable
      ? {
          borderColor: $color,
          boxShadow: `0 0 15px ${alpha($color, 0.2)}`,
          transform: 'translateY(-1px)',
        }
      : {},

    // Variant-specific styles
    ...($variant === 'compact' && {
      padding: '8px 12px 8px 14px',
    }),
    ...($variant === 'inline' && {
      display: 'inline-flex',
      alignItems: 'center',
      padding: '4px 10px 4px 12px',
      gap: '6px',
    }),
    ...($variant === 'default' && {
      padding: '12px 14px 12px 16px',
    }),
    ...($variant === 'expanded' && {
      padding: '16px 18px 16px 20px',
    }),
  })
)

const Header = styled(Box)({
  display: 'flex',
  alignItems: 'flex-start',
  gap: '10px',
  marginBottom: '8px',
})

const IconWrapper = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $color: string }>(({ $color }) => ({
  width: '28px',
  height: '28px',
  borderRadius: '6px',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  flexShrink: 0,
  background: alpha($color, 0.15),
  color: $color,
  border: `1px solid ${alpha($color, 0.3)}`,
}))

const TitleSection = styled(Box)({
  flex: 1,
  minWidth: 0,
})

const Title = styled(Typography)({
  fontWeight: 600,
  fontSize: '0.85rem',
  fontFamily: 'var(--game-font-heading)',
  color: 'var(--game-text-primary, #ffffff)',
  lineHeight: 1.3,
  overflow: 'hidden',
  textOverflow: 'ellipsis',
  display: '-webkit-box',
  WebkitLineClamp: 2,
  WebkitBoxOrient: 'vertical',
})

const TypeLabel = styled(Typography)({
  fontSize: '0.65rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-muted, #64748b)',
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
  marginTop: '2px',
})

const Content = styled(Typography)({
  fontSize: '0.8rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-secondary, #94a3b8)',
  lineHeight: 1.5,
  overflow: 'hidden',
  textOverflow: 'ellipsis',
  display: '-webkit-box',
  WebkitLineClamp: 3,
  WebkitBoxOrient: 'vertical',
})

const RelevanceBadge = styled(Chip, { shouldForwardProp: shouldForwardTransientProp })<{ $score: number }>(({ $score }) => ({
  height: '18px',
  fontSize: '0.6rem',
  fontWeight: 600,
  background:
    $score >= 0.8
      ? 'rgba(0, 200, 83, 0.2)'
      : $score >= 0.6
      ? 'rgba(255, 193, 7, 0.2)'
      : 'rgba(100, 116, 139, 0.2)',
  color:
    $score >= 0.8
      ? 'var(--game-success, #00c853)'
      : $score >= 0.6
      ? 'var(--game-warning, #ffc107)'
      : 'var(--game-text-muted, #64748b)',
  border: 'none',
  '& .MuiChip-label': {
    padding: '0 6px',
  },
}))

const ActionsRow = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '6px',
  marginTop: '10px',
  paddingTop: '10px',
  borderTop: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
})

const ActionButton = styled(IconButton, { shouldForwardProp: shouldForwardTransientProp })<{ $primary?: boolean; $color?: string }>(
  ({ $primary, $color = '#00f0ff' }) => ({
    padding: '4px',
    borderRadius: '6px',
    color: $primary ? 'var(--game-surface-dark, #0a1929)' : 'var(--game-text-muted, #64748b)',
    background: $primary ? $color : 'transparent',
    border: $primary ? 'none' : `1px solid ${alpha($color, 0.3)}`,
    transition: 'all 0.2s ease',
    '&:hover': {
      color: $primary ? 'var(--game-surface-dark, #0a1929)' : $color,
      background: $primary ? alpha($color, 0.8) : alpha($color, 0.1),
      borderColor: $color,
    },
  })
)

const MetricValue = styled(Typography)({
  fontSize: '1.4rem',
  fontWeight: 700,
  fontFamily: 'var(--game-font-display, var(--game-font-heading))',
  color: 'var(--game-text-primary, #ffffff)',
  lineHeight: 1,
})

const MetricLabel = styled(Typography)({
  fontSize: '0.7rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-muted, #64748b)',
  marginTop: '2px',
})

const TrendChip = styled(Chip, { shouldForwardProp: shouldForwardTransientProp })<{ $trend: 'up' | 'down' | 'flat' }>(({ $trend }) => ({
  height: '20px',
  fontSize: '0.65rem',
  fontWeight: 600,
  background:
    $trend === 'up'
      ? 'rgba(0, 200, 83, 0.15)'
      : $trend === 'down'
      ? 'rgba(255, 82, 82, 0.15)'
      : 'rgba(100, 116, 139, 0.15)',
  color:
    $trend === 'up'
      ? 'var(--game-success, #00c853)'
      : $trend === 'down'
      ? 'var(--game-error, #ff5252)'
      : 'var(--game-text-muted, #64748b)',
  border: 'none',
  '& .MuiChip-label': {
    padding: '0 6px',
  },
  '& .MuiChip-icon': {
    marginLeft: '4px',
    marginRight: '-2px',
  },
}))

const StatusChip = styled(Chip, { shouldForwardProp: shouldForwardTransientProp })<{ $status: string }>(({ $status }) => {
  const colors: Record<string, { bg: string; text: string }> = {
    pending: { bg: 'color-mix(in srgb, var(--game-warning) 16%, transparent)', text: 'var(--game-warning)' },
    in_progress: { bg: 'color-mix(in srgb, var(--game-info) 16%, transparent)', text: 'var(--game-info)' },
    completed: { bg: 'color-mix(in srgb, var(--game-success) 16%, transparent)', text: 'var(--game-success)' },
    failed: { bg: 'color-mix(in srgb, var(--game-error) 16%, transparent)', text: 'var(--game-error)' },
    cancelled: { bg: 'color-mix(in srgb, var(--game-text-muted) 16%, transparent)', text: 'var(--game-text-muted)' },
  }
  const { bg, text } = colors[$status] || colors.pending
  return {
    height: '20px',
    fontSize: '0.65rem',
    fontWeight: 600,
    background: bg,
    color: text,
    border: 'none',
    textTransform: 'capitalize',
    '& .MuiChip-label': {
      padding: '0 8px',
    },
  }
})

const ProgressBar = styled(LinearProgress, { shouldForwardProp: shouldForwardTransientProp })<{ $color: string }>(({ $color }) => ({
  height: 4,
  borderRadius: 2,
  backgroundColor: 'rgba(0, 0, 0, 0.2)',
  marginTop: '8px',
  '& .MuiLinearProgress-bar': {
    backgroundColor: $color,
    borderRadius: 2,
  },
}))

const AgentAvatar = styled(Avatar)({
  width: 32,
  height: 32,
  border: '2px solid var(--game-border-medium, rgba(0, 240, 255, 0.3))',
  boxShadow: '0 0 8px rgba(0, 240, 255, 0.2)',
})

const CapabilityChip = styled(Chip)({
  height: '18px',
  fontSize: '0.6rem',
  background: 'color-mix(in srgb, var(--game-semantic-category) 14%, transparent)',
  border: '1px solid color-mix(in srgb, var(--game-semantic-category) 28%, transparent)',
  color: 'var(--game-text-secondary, #94a3b8)',
  '& .MuiChip-label': {
    padding: '0 6px',
  },
})

// =============================================================================
// ICON & COLOR MAPPING
// =============================================================================

const getArtifactConfig = (
  displayType: ContextualDisplayType | CuratorDisplayType
): { icon: React.ReactNode; color: string } => {
  const config: Record<string, { icon: React.ReactNode; color: string }> = {
    definition: { icon: <DefinitionIcon fontSize="small" />, color: 'var(--game-info)' },
    glossary_definition: { icon: <DefinitionIcon fontSize="small" />, color: 'var(--game-info)' },
    content_link: { icon: <ContentIcon fontSize="small" />, color: 'var(--game-success)' },
    reference: { icon: <ReferenceIcon fontSize="small" />, color: 'var(--game-semantic-role)' },
    keyword_match: { icon: <KeywordIcon fontSize="small" />, color: 'var(--game-warning)' },
    related_topic: { icon: <TopicIcon fontSize="small" />, color: 'var(--game-secondary)' },
    agent: { icon: <AgentIcon fontSize="small" />, color: 'var(--game-semantic-role)' },
    ecosystem: { icon: <EcosystemIcon fontSize="small" />, color: 'var(--game-semantic-category)' },
    conversation: { icon: <ConversationIcon fontSize="small" />, color: 'var(--game-primary)' },
    document_ref: { icon: <DocumentIcon fontSize="small" />, color: 'var(--game-text-secondary)' },
    summary: { icon: <SummaryIcon fontSize="small" />, color: 'var(--game-text-muted)' },
    memory: { icon: <MemoryIcon fontSize="small" />, color: 'var(--game-semantic-status)' },
    task: { icon: <TaskIcon fontSize="small" />, color: 'var(--game-error)' },
    workflow: { icon: <WorkflowIcon fontSize="small" />, color: 'var(--game-semantic-category)' },
    social_post: { icon: <SocialIcon fontSize="small" />, color: 'var(--game-secondary)' },
    analytics: { icon: <AnalyticsIcon fontSize="small" />, color: 'var(--game-success)' },
    quick_action: { icon: <ActionIcon fontSize="small" />, color: 'var(--game-warning)' },
    status_brief: { icon: <StatusBriefIcon fontSize="small" />, color: 'var(--game-primary)' },
    approval_request: { icon: <ApprovalIcon fontSize="small" />, color: 'var(--game-warning)' },
  }
  return config[displayType] || { icon: <ContentIcon fontSize="small" />, color: 'var(--game-text-muted)' }
}

// =============================================================================
// SPECIALIZED RENDERERS
// =============================================================================

interface SpecializedRendererProps {
  artifact: ContextualArtifact | CuratorArtifact
  variant: string
  color: string
}

const DefinitionRenderer: React.FC<SpecializedRendererProps> = ({ artifact, variant }) => {
  const data = artifact.data as { term?: string; definition?: string; source?: string }

  if (variant === 'inline') {
    return (
      <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
        <strong>{data.term}:</strong> {data.definition?.slice(0, 60)}...
      </Typography>
    )
  }

  return (
    <>
      <Title>{data.term || artifact.title}</Title>
      <Content>{data.definition || ('content' in artifact ? artifact.content : artifact.description)}</Content>
      {data.source && (
        <Typography
          variant="caption"
          sx={{ color: 'var(--game-text-muted)', mt: 1, display: 'block', fontStyle: 'italic' }}
        >
          Source: {data.source}
        </Typography>
      )}
    </>
  )
}

const AgentRenderer: React.FC<SpecializedRendererProps> = ({ artifact, variant }) => {
  const data = artifact.data as {
    agent_name?: string
    persona?: string
    avatar_url?: string
    capabilities?: string[]
    is_platform_agent?: boolean
  }

  if (variant === 'inline') {
    return (
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
        <AgentAvatar src={data.avatar_url} sx={{ width: 20, height: 20 }}>
          {data.agent_name?.charAt(0)}
        </AgentAvatar>
        <Typography variant="body2" sx={{ color: 'var(--game-text-primary)' }}>
          {data.agent_name}
        </Typography>
      </Box>
    )
  }

  return (
    <Box sx={{ display: 'flex', gap: 2 }}>
      <AgentAvatar src={data.avatar_url}>{data.agent_name?.charAt(0)}</AgentAvatar>
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <Title>{data.agent_name}</Title>
          {data.is_platform_agent && (
            <GameChip
              label="Platform"
              size="small"
              sx={{
                height: '16px',
                fontSize: '0.55rem',
                background: 'rgba(156, 39, 176, 0.2)',
                color: '#9c27b0',
              }}
            />
          )}
        </Box>
        {data.persona && <Content sx={{ mt: 0.5 }}>{data.persona}</Content>}
        {data.capabilities && data.capabilities.length > 0 && (
          <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, mt: 1 }}>
            {data.capabilities.slice(0, 4).map((cap, i) => (
              <CapabilityChip key={i} label={cap} size="small" />
            ))}
            {data.capabilities.length > 4 && (
              <CapabilityChip label={`+${data.capabilities.length - 4}`} size="small" />
            )}
          </Box>
        )}
      </Box>
    </Box>
  )
}

const TaskRenderer: React.FC<SpecializedRendererProps> = ({ artifact, variant, color }) => {
  const data = artifact.data as {
    title?: string
    description?: string
    status?: string
    priority?: string
    progress?: number
  }

  if (variant === 'inline') {
    return (
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
        <StatusChip $status={data.status || 'pending'} label={data.status} size="small" />
        <Typography variant="body2" sx={{ color: 'var(--game-text-primary)' }}>
          {data.title}
        </Typography>
      </Box>
    )
  }

  return (
    <>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
        <StatusChip $status={data.status || 'pending'} label={data.status?.replace('_', ' ')} size="small" />
        {data.priority && (
          <GameChip
            label={data.priority}
            size="small"
            sx={{
              height: '20px',
              fontSize: '0.65rem',
              background: 'rgba(100, 116, 139, 0.15)',
              color: 'var(--game-text-muted)',
            }}
          />
        )}
      </Box>
      <Title>{data.title || artifact.title}</Title>
      {data.description && <Content sx={{ mt: 0.5 }}>{data.description}</Content>}
      {data.progress !== undefined && data.progress > 0 && (
        <ProgressBar variant="determinate" value={data.progress} $color={color} />
      )}
    </>
  )
}

const AnalyticsRenderer: React.FC<SpecializedRendererProps> = ({ artifact }) => {
  const data = artifact.data as {
    metric_name?: string
    current_value?: string | number
    change_percent?: number
    trend?: 'up' | 'down' | 'flat'
    timeframe?: string
  }

  const TrendIcon =
    data.trend === 'up' ? TrendingUpIcon : data.trend === 'down' ? TrendingDownIcon : TrendingFlatIcon

  return (
    <>
      <MetricLabel>{data.metric_name}</MetricLabel>
      <Box sx={{ display: 'flex', alignItems: 'baseline', gap: 1, mt: 0.5 }}>
        <MetricValue>{data.current_value}</MetricValue>
        {data.change_percent !== undefined && (
          <TrendChip
            $trend={data.trend || 'flat'}
            icon={<TrendIcon sx={{ fontSize: '0.8rem' }} />}
            label={`${data.change_percent > 0 ? '+' : ''}${data.change_percent}%`}
            size="small"
          />
        )}
      </Box>
      {data.timeframe && (
        <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', display: 'block', mt: 0.5 }}>
          {data.timeframe}
        </Typography>
      )}
    </>
  )
}

const QuickActionRenderer: React.FC<SpecializedRendererProps & { onExecute?: () => void }> = ({
  artifact,
  onExecute,
}) => {
  const data = artifact.data as {
    action_label?: string
    action_description?: string
    action_type?: string
    confirmation_required?: boolean
  }

  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
      <Box sx={{ flex: 1 }}>
        <Title>{data.action_label || artifact.title}</Title>
        {data.action_description && <Content sx={{ mt: 0.5 }}>{data.action_description}</Content>}
      </Box>
      <ActionButton
        $primary
        $color={data.confirmation_required ? '#ffc107' : '#00f0ff'}
        onClick={(e) => {
          e.stopPropagation()
          onExecute?.()
        }}
      >
        {data.action_type === 'navigate' ? (
          <NavigateIcon fontSize="small" />
        ) : (
          <ExecuteIcon fontSize="small" />
        )}
      </ActionButton>
    </Box>
  )
}

const DefaultRenderer: React.FC<SpecializedRendererProps> = ({ artifact }) => {
  const title = artifact.title
  const content = 'content' in artifact ? artifact.content : artifact.description

  return (
    <>
      <Title>{title}</Title>
      {content && <Content sx={{ mt: 0.5 }}>{content}</Content>}
    </>
  )
}

// =============================================================================
// MAIN COMPONENT
// =============================================================================

export function GameArtifactCard({
  artifact,
  variant = 'default',
  onAction,
  onClick,
  ecosystemSlug,
  showActions = true,
  showRelevance = true,
}: GameArtifactCardProps) {
  const displayType = artifact.display_type as ContextualDisplayType | CuratorDisplayType
  const { icon, color } = getArtifactConfig(displayType)
  const relevanceScore = 'relevance_score' in artifact ? artifact.relevance_score : undefined
  const actions = 'actions' in artifact ? (artifact.actions as ArtifactAction[]) : undefined

  // Handle action click
  const handleAction = (action: ArtifactAction) => {
    if (onAction) {
      onAction(action, artifact)
    } else if (action.url && action.type === 'open_tab') {
      window.open(action.url, '_blank', 'noopener,noreferrer')
    } else if (action.type === 'copy' && 'content' in artifact && artifact.content) {
      navigator.clipboard.writeText(artifact.content)
    }
  }

  // Render specialized content
  const renderContent = () => {
    const props: SpecializedRendererProps = { artifact, variant, color }

    switch (displayType) {
      case 'definition':
      case 'glossary_definition':
        return <DefinitionRenderer {...props} />
      case 'agent':
        return <AgentRenderer {...props} />
      case 'task':
      case 'workflow':
        return <TaskRenderer {...props} />
      case 'analytics':
        return <AnalyticsRenderer {...props} />
      case 'quick_action':
        return (
          <QuickActionRenderer
            {...props}
            onExecute={() => onAction?.({ type: 'navigate', label: 'Execute' }, artifact)}
          />
        )
      case 'status_brief':
        return (
          <StatusBriefArtifactContent
            artifact={artifact as StatusBriefArtifact}
            variant={variant === 'compact' ? 'compact' : variant === 'inline' ? 'inline' : 'card'}
          />
        )
      default:
        return <DefaultRenderer {...props} />
    }
  }

  // Inline variant
  if (variant === 'inline') {
    return (
      <CardContainer
        $variant={variant}
        $color={color}
        $clickable={!!onClick}
        onClick={() => onClick?.(artifact)}
        whileHover={onClick ? { scale: 1.02 } : undefined}
        whileTap={onClick ? { scale: 0.98 } : undefined}
      >
        <Box sx={{ color, display: 'flex', fontSize: '0.9rem' }}>{icon}</Box>
        {renderContent()}
      </CardContainer>
    )
  }

  return (
    <CardContainer
      $variant={variant}
      $color={color}
      $clickable={!!onClick}
      onClick={() => onClick?.(artifact)}
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.2 }}
      whileHover={onClick ? { scale: 1.01 } : undefined}
    >
      {/* Header with icon, type label, and relevance */}
      {variant !== 'compact' && (
        <Header>
          <IconWrapper $color={color}>{icon}</IconWrapper>
          <TitleSection>
            <TypeLabel>{displayType.replace(/_/g, ' ')}</TypeLabel>
          </TitleSection>
          {showRelevance && relevanceScore !== undefined && (
            <RelevanceBadge
              $score={relevanceScore}
              label={`${Math.round(relevanceScore * 100)}%`}
              size="small"
            />
          )}
        </Header>
      )}

      {/* Content */}
      {variant === 'compact' ? (
        <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1 }}>
          <IconWrapper $color={color} sx={{ width: 24, height: 24 }}>
            {icon}
          </IconWrapper>
          <Box sx={{ flex: 1, minWidth: 0 }}>{renderContent()}</Box>
          {showRelevance && relevanceScore !== undefined && relevanceScore >= 0.8 && (
            <RelevanceBadge $score={relevanceScore} label="High" size="small" />
          )}
        </Box>
      ) : (
        renderContent()
      )}

      {/* Actions */}
      {/* `variant === 'inline'` returns early above (~line 645), so by here
          variant is narrowed to default/compact/expanded — only filter compact. */}
      {showActions && actions && actions.length > 0 && variant !== 'compact' && (
        <ActionsRow onClick={(e) => e.stopPropagation()}>
          {actions.map((action, i) => (
            <GameTooltip key={i} title={action.label}>
              {action.primary ? (
                <ActionButton $primary $color={color} onClick={() => handleAction(action)}>
                  {action.type === 'open_tab' ? (
                    <OpenIcon sx={{ fontSize: '0.9rem' }} />
                  ) : action.type === 'copy' ? (
                    <CopyIcon sx={{ fontSize: '0.9rem' }} />
                  ) : (
                    <BookmarkIcon sx={{ fontSize: '0.9rem' }} />
                  )}
                </ActionButton>
              ) : (
                <ActionButton $color={color} onClick={() => handleAction(action)}>
                  {action.type === 'open_tab' ? (
                    <OpenIcon sx={{ fontSize: '0.9rem' }} />
                  ) : action.type === 'copy' ? (
                    <CopyIcon sx={{ fontSize: '0.9rem' }} />
                  ) : (
                    <BookmarkIcon sx={{ fontSize: '0.9rem' }} />
                  )}
                </ActionButton>
              )}
            </GameTooltip>
          ))}
        </ActionsRow>
      )}
    </CardContainer>
  )
}

export default GameArtifactCard
