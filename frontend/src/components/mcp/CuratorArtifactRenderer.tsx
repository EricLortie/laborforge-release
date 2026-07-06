import React, { useCallback } from 'react'
import WorkflowIcon from '@mui/icons-material/AccountTree'
import AnalyticsIcon from '@mui/icons-material/Analytics'
import ContentIcon from '@mui/icons-material/Article'
import BookmarkIcon from '@mui/icons-material/Bookmark'
import EcosystemIcon from '@mui/icons-material/Business'
import ConversationIcon from '@mui/icons-material/Chat'
import CopyIcon from '@mui/icons-material/ContentCopy'
import DocumentIcon from '@mui/icons-material/Description'
import FormIcon from '@mui/icons-material/DynamicForm'
import ReferenceIcon from '@mui/icons-material/FormatQuote'
import SocialIcon from '@mui/icons-material/Forum'
import MemoryIcon from '@mui/icons-material/Memory'
import DefinitionIcon from '@mui/icons-material/MenuBook'
import StatusBriefIcon from '@mui/icons-material/MonitorHeart'
import OpenIcon from '@mui/icons-material/OpenInNew'
import KeywordIcon from '@mui/icons-material/Search'
import AgentIcon from '@mui/icons-material/SmartToy'
import SummaryIcon from '@mui/icons-material/Summarize'
import TaskIcon from '@mui/icons-material/Task'
import TopicIcon from '@mui/icons-material/Topic'
import ActionIcon from '@mui/icons-material/TouchApp'
import TrendingDownIcon from '@mui/icons-material/TrendingDown'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import {
  Avatar,
  Box,
  Button,
  Card,
  CardActions,
  CardContent,
  IconButton,
  Link,
  Stack,
  Typography,
  alpha,
  useTheme
} from '@mui/material'
import type { AgentArtifact, AnalyticsArtifact, ArtifactAction, ContentLinkArtifact, ContextualArtifact, ContextualDisplayType, CustomFieldFormArtifact, DefinitionArtifact, EcosystemArtifact, QuickActionArtifact, StatusBriefArtifact, TaskArtifact } from '../../types/artifacts'
import type { CuratorArtifact, CuratorDisplayType } from '../../types/mcp'
import { StatusBriefArtifactContent } from '../artifacts/StatusBriefArtifact'
import { GameChip, GameTooltip } from '../game'
/**
 * CuratorArtifactRenderer - Render Curator-generated contextual artifacts
 *
 * The Curator agent surfaces contextual artifacts during conversations.
 * This component renders them with appropriate styling and interactions.
 */

// =============================================================================
// Types
// =============================================================================

export interface CuratorArtifactRendererProps {
  /** The artifact to render */
  artifact: ContextualArtifact | CuratorArtifact
  /** Display variant */
  variant?: 'card' | 'compact' | 'inline'
  /** Whether the artifact is expanded */
  expanded?: boolean
  /** Action handler */
  onAction?: (action: ArtifactAction, artifact: ContextualArtifact | CuratorArtifact) => void
  /** Click handler */
  onClick?: (artifact: ContextualArtifact | CuratorArtifact) => void
}

// =============================================================================
// Icon Mapping
// =============================================================================

const getArtifactIcon = (displayType: ContextualDisplayType | CuratorDisplayType) => {
  const iconMap: Record<string, React.ReactNode> = {
    definition: <DefinitionIcon />,
    glossary_definition: <DefinitionIcon />,
    content_link: <ContentIcon />,
    reference: <ReferenceIcon />,
    keyword_match: <KeywordIcon />,
    related_topic: <TopicIcon />,
    agent: <AgentIcon />,
    ecosystem: <EcosystemIcon />,
    conversation: <ConversationIcon />,
    document_ref: <DocumentIcon />,
    summary: <SummaryIcon />,
    memory: <MemoryIcon />,
    task: <TaskIcon />,
    workflow: <WorkflowIcon />,
    social_post: <SocialIcon />,
    analytics: <AnalyticsIcon />,
    quick_action: <ActionIcon />,
    custom_field_form: <FormIcon />,
    status_brief: <StatusBriefIcon />,
  }
  return iconMap[displayType] || <ContentIcon />
}

const getArtifactColor = (displayType: ContextualDisplayType | CuratorDisplayType) => {
  const colorMap: Record<string, string> = {
    definition: '#2196f3',
    glossary_definition: '#2196f3',
    content_link: '#4caf50',
    reference: '#9c27b0',
    keyword_match: '#ff9800',
    related_topic: '#00bcd4',
    agent: '#e91e63',
    ecosystem: '#3f51b5',
    conversation: '#009688',
    document_ref: '#795548',
    summary: '#607d8b',
    memory: '#673ab7',
    task: '#f44336',
    workflow: '#ff5722',
    social_post: '#03a9f4',
    analytics: '#8bc34a',
    quick_action: '#ffc107',
    custom_field_form: '#7c4dff',
    status_brief: '#00bcd4',
  }
  return colorMap[displayType] || '#9e9e9e'
}

// =============================================================================
// Specialized Renderers
// =============================================================================

interface DefinitionRendererProps {
  artifact: DefinitionArtifact
  variant: 'card' | 'compact' | 'inline'
}

const DefinitionRenderer: React.FC<DefinitionRendererProps> = ({
  artifact,
  variant,
}) => {
  const { data } = artifact

  if (variant === 'inline') {
    return (
      <Typography variant="body2">
        <strong>{data.term}:</strong> {data.definition}
      </Typography>
    )
  }

  return (
    <>
      <Typography variant="subtitle2" fontWeight="bold" gutterBottom>
        {data.term}
      </Typography>
      <Typography variant="body2" color="text.secondary">
        {data.definition}
      </Typography>
      {data.source && (
        <Typography variant="caption" color="text.disabled" sx={{ mt: 1 }}>
          Source: {data.source}
        </Typography>
      )}
    </>
  )
}

interface AgentRendererProps {
  artifact: AgentArtifact
  variant: 'card' | 'compact' | 'inline'
}

const AgentRenderer: React.FC<AgentRendererProps> = ({ artifact, variant }) => {
  const { data } = artifact

  if (variant === 'inline') {
    return (
      <Stack direction="row" spacing={1} alignItems="center">
        <Avatar
          src={data.avatar_url}
          sx={{ width: 20, height: 20 }}
        >
          {data.agent_name.charAt(0)}
        </Avatar>
        <Typography variant="body2">{data.agent_name}</Typography>
        {data.is_platform_agent && (
          <GameChip label="Platform" size="small" variant="outlined" />
        )}
      </Stack>
    )
  }

  return (
    <Stack direction="row" spacing={2} alignItems="flex-start">
      <Avatar src={data.avatar_url} sx={{ width: 40, height: 40 }}>
        {data.agent_name.charAt(0)}
      </Avatar>
      <Box>
        <Typography variant="subtitle2" fontWeight="bold">
          {data.agent_name}
        </Typography>
        {data.persona && (
          <Typography variant="body2" color="text.secondary" noWrap>
            {data.persona}
          </Typography>
        )}
        {data.capabilities && data.capabilities.length > 0 && (
          <Stack direction="row" spacing={0.5} sx={{ mt: 0.5 }} flexWrap="wrap">
            {data.capabilities.slice(0, 3).map((cap) => (
              <GameChip key={cap} label={cap} size="small" variant="outlined" />
            ))}
          </Stack>
        )}
      </Box>
    </Stack>
  )
}

interface TaskRendererProps {
  artifact: TaskArtifact
  variant: 'card' | 'compact' | 'inline'
}

const TaskRenderer: React.FC<TaskRendererProps> = ({ artifact, variant }) => {
  const { data } = artifact
  const theme = useTheme()

  const statusColors: Record<string, string> = {
    pending: theme.palette.warning.main,
    in_progress: theme.palette.info.main,
    completed: theme.palette.success.main,
    failed: theme.palette.error.main,
    cancelled: theme.palette.grey[500],
  }

  if (variant === 'inline') {
    return (
      <Stack direction="row" spacing={1} alignItems="center">
        <Box
          sx={{
            width: 8,
            height: 8,
            borderRadius: '50%',
            bgcolor: statusColors[data.status],
          }}
        />
        <Typography variant="body2">{data.title}</Typography>
      </Stack>
    )
  }

  return (
    <>
      <Stack direction="row" spacing={1} alignItems="center" mb={1}>
        <GameChip
          label={data.status.replace('_', ' ')}
          size="small"
          sx={{
            bgcolor: alpha(statusColors[data.status], 0.1),
            color: statusColors[data.status],
          }}
        />
        <GameChip
          label={data.priority}
          size="small"
          variant="outlined"
        />
      </Stack>
      <Typography variant="subtitle2" fontWeight="bold">
        {data.title}
      </Typography>
      {data.description && (
        <Typography variant="body2" color="text.secondary">
          {data.description}
        </Typography>
      )}
      {data.progress !== undefined && data.progress > 0 && (
        <Box sx={{ mt: 1 }}>
          <Box
            sx={{
              height: 4,
              borderRadius: 2,
              bgcolor: 'action.hover',
              overflow: 'hidden',
            }}
          >
            <Box
              sx={{
                width: `${data.progress}%`,
                height: '100%',
                bgcolor: statusColors[data.status],
              }}
            />
          </Box>
        </Box>
      )}
    </>
  )
}

interface AnalyticsRendererProps {
  artifact: AnalyticsArtifact
  variant: 'card' | 'compact' | 'inline'
}

const AnalyticsRenderer: React.FC<AnalyticsRendererProps> = ({
  artifact,
  variant,
}) => {
  const { data } = artifact
  const theme = useTheme()

  const trendColor =
    data.trend === 'up'
      ? theme.palette.success.main
      : data.trend === 'down'
      ? theme.palette.error.main
      : theme.palette.grey[500]

  const TrendIcon =
    data.trend === 'up' ? TrendingUpIcon : TrendingDownIcon

  if (variant === 'inline') {
    return (
      <Stack direction="row" spacing={1} alignItems="center">
        <Typography variant="body2">{data.metric_name}:</Typography>
        <Typography variant="body2" fontWeight="bold">
          {data.current_value}
        </Typography>
        {data.change_percent !== undefined && (
          <GameChip
            icon={<TrendIcon sx={{ fontSize: 14 }} />}
            label={`${data.change_percent > 0 ? '+' : ''}${data.change_percent}%`}
            size="small"
            sx={{ color: trendColor, bgcolor: alpha(trendColor, 0.1) }}
          />
        )}
      </Stack>
    )
  }

  return (
    <>
      <Typography variant="caption" color="text.secondary">
        {data.metric_name}
      </Typography>
      <Stack direction="row" spacing={1} alignItems="baseline">
        <Typography variant="h5" fontWeight="bold">
          {data.current_value}
        </Typography>
        {data.change_percent !== undefined && (
          <GameChip
            icon={<TrendIcon sx={{ fontSize: 14 }} />}
            label={`${data.change_percent > 0 ? '+' : ''}${data.change_percent}%`}
            size="small"
            sx={{ color: trendColor, bgcolor: alpha(trendColor, 0.1) }}
          />
        )}
      </Stack>
      {data.timeframe && (
        <Typography variant="caption" color="text.disabled">
          {data.timeframe}
        </Typography>
      )}
    </>
  )
}

interface QuickActionRendererProps {
  artifact: QuickActionArtifact
  onExecute?: () => void
}

const QuickActionRenderer: React.FC<QuickActionRendererProps> = ({
  artifact,
  onExecute,
}) => {
  const { data } = artifact

  return (
    <Stack direction="row" spacing={2} alignItems="center">
      <Box>
        <Typography variant="subtitle2" fontWeight="bold">
          {data.action_label}
        </Typography>
        <Typography variant="body2" color="text.secondary">
          {data.action_description}
        </Typography>
      </Box>
      <Button
        variant="contained"
        size="small"
        onClick={onExecute}
        color={data.confirmation_required ? 'warning' : 'primary'}
      >
        {data.action_type === 'navigate' ? 'Go' : 'Execute'}
      </Button>
    </Stack>
  )
}

interface CustomFieldFormRendererProps {
  artifact: CustomFieldFormArtifact
  variant: 'card' | 'compact' | 'inline'
  onOpenForm?: () => void
}

interface StatusBriefRendererProps {
  artifact: StatusBriefArtifact
  variant: 'card' | 'compact' | 'inline'
}

const StatusBriefRenderer: React.FC<StatusBriefRendererProps> = ({
  artifact,
  variant,
}) => <StatusBriefArtifactContent artifact={artifact} variant={variant} />

const CustomFieldFormRenderer: React.FC<CustomFieldFormRendererProps> = ({
  artifact,
  variant,
  onOpenForm,
}) => {
  const { data } = artifact
  const theme = useTheme()
  const fieldCount = data.fields?.length || 0

  if (variant === 'inline') {
    return (
      <Stack direction="row" spacing={1} alignItems="center">
        <Typography variant="body2">
          {data.title || `${data.entity_type} fields`}
        </Typography>
        <GameChip label={`${fieldCount} fields`} size="small" variant="outlined" />
      </Stack>
    )
  }

  return (
    <>
      <Typography variant="subtitle2" fontWeight="bold" gutterBottom>
        {data.title || `Fill in ${data.entity_type} details`}
      </Typography>
      {data.context_message && (
        <Typography
          variant="body2"
          color="text.secondary"
          sx={{
            bgcolor: alpha(theme.palette.primary.main, 0.08),
            p: 1,
            borderRadius: 1,
            mb: 1,
          }}
        >
          {data.context_message}
        </Typography>
      )}
      <Stack direction="row" spacing={1} flexWrap="wrap" sx={{ mb: 1 }}>
        {data.fields?.slice(0, 4).map((field) => (
          <GameChip
            key={field.name}
            label={field.label}
            size="small"
            variant="outlined"
            color={field.required ? 'primary' : 'default'}
          />
        ))}
        {fieldCount > 4 && (
          <GameChip label={`+${fieldCount - 4} more`} size="small" />
        )}
      </Stack>
      <Button
        variant="contained"
        size="small"
        onClick={onOpenForm}
        startIcon={<FormIcon />}
      >
        Open Form
      </Button>
    </>
  )
}

// =============================================================================
// Default Content Renderer
// =============================================================================

interface DefaultRendererProps {
  artifact: ContextualArtifact | CuratorArtifact
  variant: 'card' | 'compact' | 'inline'
}

const DefaultRenderer: React.FC<DefaultRendererProps> = ({
  artifact,
  variant,
}) => {
  const title = artifact.title
  const content = 'content' in artifact ? artifact.content : artifact.description
  const data = artifact.data as Record<string, unknown>

  if (variant === 'inline') {
    return (
      <Typography variant="body2" noWrap>
        <strong>{title}:</strong> {content || JSON.stringify(data).slice(0, 100)}
      </Typography>
    )
  }

  return (
    <>
      <Typography variant="subtitle2" fontWeight="bold" gutterBottom>
        {title}
      </Typography>
      {content && (
        <Typography variant="body2" color="text.secondary">
          {content}
        </Typography>
      )}
    </>
  )
}

// =============================================================================
// Action Buttons
// =============================================================================

interface ActionButtonsProps {
  actions?: ArtifactAction[]
  artifact: ContextualArtifact | CuratorArtifact
  onAction?: (action: ArtifactAction, artifact: ContextualArtifact | CuratorArtifact) => void
}

const ActionButtons: React.FC<ActionButtonsProps> = ({
  actions,
  artifact,
  onAction,
}) => {
  if (!actions || actions.length === 0) return null

  const handleAction = (action: ArtifactAction) => {
    if (onAction) {
      onAction(action, artifact)
    } else if (action.url && action.type === 'open_tab') {
      window.open(action.url, '_blank', 'noopener,noreferrer')
    }
  }

  return (
    <Stack direction="row" spacing={0.5}>
      {actions.map((action, index) => {
        if (action.primary) {
          return (
            <Button
              key={index}
              size="small"
              variant="contained"
              onClick={() => handleAction(action)}
              startIcon={
                action.type === 'open_tab' ? (
                  <OpenIcon fontSize="small" />
                ) : action.type === 'copy' ? (
                  <CopyIcon fontSize="small" />
                ) : action.type === 'bookmark' ? (
                  <BookmarkIcon fontSize="small" />
                ) : null
              }
            >
              {action.label}
            </Button>
          )
        }

        return (
          <GameTooltip key={index} title={action.label}>
            <IconButton size="small" onClick={() => handleAction(action)}>
              {action.type === 'open_tab' ? (
                <OpenIcon fontSize="small" />
              ) : action.type === 'copy' ? (
                <CopyIcon fontSize="small" />
              ) : action.type === 'bookmark' ? (
                <BookmarkIcon fontSize="small" />
              ) : (
                <OpenIcon fontSize="small" />
              )}
            </IconButton>
          </GameTooltip>
        )
      })}
    </Stack>
  )
}

// =============================================================================
// Main Component
// =============================================================================

export const CuratorArtifactRenderer: React.FC<CuratorArtifactRendererProps> = ({
  artifact,
  variant = 'card',
  expanded = false,
  onAction,
  onClick,
}) => {
  const displayType = artifact.display_type as ContextualDisplayType | CuratorDisplayType
  const color = getArtifactColor(displayType)
  const icon = getArtifactIcon(displayType)
  const relevanceScore = 'relevance_score' in artifact ? artifact.relevance_score : undefined

  // Get actions
  const actions = 'actions' in artifact ? artifact.actions : undefined

  // Render content based on display type
  const renderContent = () => {
    switch (displayType) {
      case 'definition':
      case 'glossary_definition':
        return (
          <DefinitionRenderer
            artifact={artifact as DefinitionArtifact}
            variant={variant}
          />
        )
      case 'agent':
        return (
          <AgentRenderer
            artifact={artifact as AgentArtifact}
            variant={variant}
          />
        )
      case 'task':
        return (
          <TaskRenderer
            artifact={artifact as TaskArtifact}
            variant={variant}
          />
        )
      case 'analytics':
        return (
          <AnalyticsRenderer
            artifact={artifact as AnalyticsArtifact}
            variant={variant}
          />
        )
      case 'quick_action':
        return (
          <QuickActionRenderer
            artifact={artifact as QuickActionArtifact}
            onExecute={() =>
              onAction?.({ type: 'navigate', label: 'Execute' }, artifact)
            }
          />
        )
      case 'status_brief':
        return (
          <StatusBriefRenderer
            artifact={artifact as StatusBriefArtifact}
            variant={variant}
          />
        )
      case 'custom_field_form':
        return (
          <CustomFieldFormRenderer
            artifact={artifact as CustomFieldFormArtifact}
            variant={variant}
            onOpenForm={() => {
              // Dispatch event to open the form modal
              const formData = (artifact as CustomFieldFormArtifact).data
              const event = new CustomEvent('agent-open-custom-field-form', {
                detail: {
                  entity_type: formData.entity_type,
                  entity_id: formData.entity_id,
                  title: formData.title,
                  context_message: formData.context_message,
                  fields: formData.fields,
                  current_values: formData.current_values,
                  suggested_values: formData.suggested_values,
                }
              })
              window.dispatchEvent(event)
              onAction?.({ type: 'open_modal', label: 'Open Form' }, artifact)
            }}
          />
        )
      default:
        return <DefaultRenderer artifact={artifact} variant={variant} />
    }
  }

  // Inline variant
  if (variant === 'inline') {
    return (
      <Stack
        direction="row"
        spacing={1}
        alignItems="center"
        sx={{
          py: 0.5,
          px: 1,
          borderRadius: 1,
          bgcolor: alpha(color, 0.08),
          cursor: onClick ? 'pointer' : 'default',
          '&:hover': onClick ? { bgcolor: alpha(color, 0.12) } : {},
        }}
        onClick={() => onClick?.(artifact)}
      >
        <Box sx={{ color, display: 'flex' }}>{icon}</Box>
        {renderContent()}
        {relevanceScore !== undefined && relevanceScore >= 0.8 && (
          <GameChip label="High relevance" size="small" color="success" />
        )}
      </Stack>
    )
  }

  // Compact variant
  if (variant === 'compact') {
    return (
      <Box
        sx={{
          p: 1.5,
          borderRadius: 1,
          border: 1,
          borderColor: alpha(color, 0.3),
          bgcolor: alpha(color, 0.04),
          cursor: onClick ? 'pointer' : 'default',
          '&:hover': onClick ? { bgcolor: alpha(color, 0.08) } : {},
        }}
        onClick={() => onClick?.(artifact)}
      >
        <Stack direction="row" spacing={1} alignItems="flex-start">
          <Box sx={{ color, pt: 0.5 }}>{icon}</Box>
          <Box sx={{ flex: 1 }}>{renderContent()}</Box>
        </Stack>
      </Box>
    )
  }

  // Card variant (default)
  return (
    <Card
      sx={{
        borderLeft: 3,
        borderColor: color,
        cursor: onClick ? 'pointer' : 'default',
        '&:hover': onClick ? { boxShadow: 3 } : {},
      }}
      onClick={() => onClick?.(artifact)}
    >
      <CardContent>
        <Stack direction="row" spacing={1} alignItems="center" mb={1}>
          <Box sx={{ color }}>{icon}</Box>
          <Typography variant="caption" color="text.secondary" sx={{ flex: 1 }}>
            {displayType.replace(/_/g, ' ')}
          </Typography>
          {relevanceScore !== undefined && (
            <GameChip
              label={`${Math.round(relevanceScore * 100)}%`}
              size="small"
              sx={{
                bgcolor: alpha(color, 0.1),
                color,
              }}
            />
          )}
        </Stack>
        {renderContent()}
      </CardContent>

      {actions && actions.length > 0 && (
        <CardActions sx={{ pt: 0 }}>
          <ActionButtons
            actions={actions as ArtifactAction[]}
            artifact={artifact}
            onAction={onAction}
          />
        </CardActions>
      )}
    </Card>
  )
}

// =============================================================================
// Artifact List Component
// =============================================================================

export interface CuratorArtifactListProps {
  artifacts: (ContextualArtifact | CuratorArtifact)[]
  variant?: 'card' | 'compact' | 'inline'
  maxItems?: number
  onAction?: (action: ArtifactAction, artifact: ContextualArtifact | CuratorArtifact) => void
  onClick?: (artifact: ContextualArtifact | CuratorArtifact) => void
}

export const CuratorArtifactList: React.FC<CuratorArtifactListProps> = ({
  artifacts,
  variant = 'compact',
  maxItems = 5,
  onAction,
  onClick,
}) => {
  const visibleArtifacts = artifacts.slice(0, maxItems)
  const hiddenCount = artifacts.length - maxItems

  return (
    <Stack spacing={1}>
      {visibleArtifacts.map((artifact) => (
        <CuratorArtifactRenderer
          key={artifact.artifact_id}
          artifact={artifact}
          variant={variant}
          onAction={onAction}
          onClick={onClick}
        />
      ))}
      {hiddenCount > 0 && (
        <Typography variant="caption" color="text.secondary" align="center">
          +{hiddenCount} more artifacts
        </Typography>
      )}
    </Stack>
  )
}

export default CuratorArtifactRenderer
