import React, { useState } from 'react'
import AccountTreeIcon from '@mui/icons-material/AccountTree'
import AssignmentIcon from '@mui/icons-material/Assignment'
import BuildIcon from '@mui/icons-material/Build'
import CameraAltIcon from '@mui/icons-material/CameraAlt'
import ChatBubbleOutlineIcon from '@mui/icons-material/ChatBubbleOutline'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import ErrorOutlineIcon from '@mui/icons-material/ErrorOutline'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import ForumIcon from '@mui/icons-material/Forum'
import HourglassEmptyIcon from '@mui/icons-material/HourglassEmpty'
import InfoOutlinedIcon from '@mui/icons-material/InfoOutlined'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import PersonIcon from '@mui/icons-material/Person'
import PlayCircleFilledIcon from '@mui/icons-material/PlayCircleFilled'
import PsychologyIcon from '@mui/icons-material/Psychology'
import SettingsIcon from '@mui/icons-material/Settings'
import VisibilityIcon from '@mui/icons-material/Visibility'
import {
  Box,
  ButtonBase,
  Collapse,
  Fade,
  IconButton,
  Typography,
  alpha
} from '@mui/material'
import { Handle, NodeProps, Position } from 'reactflow'
import { StandardizedTimelineEvent } from '../../types/timeline'
import { GameChip, GameTooltip } from '../game'
/**
 * Timeline Event Node Component
 * 
 * Custom ReactFlow node for displaying timeline events.
 * Features category-specific styling, status indicators,
 * and expandable details.
 */

// Category colors based on design system
// NOTE: Red (#f44336) is RESERVED for errors/failures - do not use for categories
const CATEGORY_COLORS: Record<string, string> = {
  conversation: '#2196f3', // Blue
  task: '#9c27b0',         // Purple
  tool: '#ff9800',         // Orange
  memory: '#4caf50',       // Green
  action: '#3f51b5',       // Indigo (NOT red - red is for errors)
  workflow: '#00bcd4',     // Cyan
  state: '#607d8b',        // Blue Grey
  system: '#795548',       // Brown
  model: '#546e7a',        // Blue Grey (models/catalog/snapshots)
  social: '#00897b',       // Teal (social posts - NOT pink, too close to red)
  document: '#607d8b',     // Blue Grey
  content: '#795548',      // Brown
  summary: '#9c27b0',      // Purple
  notification: '#ff5722', // Deep Orange
  avatar: '#e91e63',       // Pink
  vector: '#26c6da',       // Cyan (lighter than workflow)
  file: '#9e9e9e',         // Grey
};

// Status colors - CONSISTENT with workflow-builder paradigm
const STATUS_COLORS_SYSTEM: Record<string, string> = {
  pending: '#9e9e9e',    // Grey
  queued: '#9e9e9e',     // Grey (alias)
  running: '#2196f3',    // Blue
  completed: '#4caf50',  // Green
  success: '#4caf50',    // Green (alias)
  failed: '#f44336',     // RED - errors are always red
  error: '#f44336',      // RED (alias)
  skipped: '#ff9800',    // Orange/Warning
  warning: '#ff9800',    // Orange (alias)
  cancelled: '#757575',  // Dark grey
};

// Action point costs by event type
// These should match the resource management configuration
const ACTION_POINT_COSTS: Record<string, number> = {
  // Messages
  message_sent: 1,
  message_received: 1,
  
  // Tool calls
  tool_called: 2,
  tool_invoked: 2,
  tool_completed: 0,
  tool_failed: 0,
  
  // MCP calls
  mcp_call: 3,
  
  // Tasks
  task_created: 5,
  task_started: 0,
  task_completed: 0,
  task_failed: 0,
  
  // Social
  social_post_created: 3,
  social_comment_added: 2,
  social_reaction: 1,
  
  // Memory
  memory_saved: 1,
  memory_recalled: 0,
  memory_merged: 1,
  
  // Workflow
  workflow_started: 1,
  node_executed: 1,
  workflow_completed: 0,

  // Model catalog/snapshot events (informational)
  model_seen: 0,
  model_snapshot_refreshed: 0,
  model_pricing_refreshed: 0,
  
  // Expensive tools (override base cost)
  generate_image: 15,
  generate_video: 25,
  send_email: 10,
  execute_code: 20,
  
  // Default
  default: 1,
};

/**
 * Get action point cost for an event
 */
const getEventCost = (eventType: string, metadata?: Record<string, any>): number => {
  // Check for specific tool name in metadata
  if (metadata?.tool_name) {
    const toolCost = ACTION_POINT_COSTS[metadata.tool_name];
    if (toolCost !== undefined) return toolCost;
  }
  
  // Check event type
  const eventCost = ACTION_POINT_COSTS[eventType];
  if (eventCost !== undefined) return eventCost;
  
  // Default cost
  return ACTION_POINT_COSTS.default;
};

/**
 * Calculate scale factor based on action point cost
 * Min cost (1) = 1.0 scale, Max cost (25) = 1.5 scale
 */
const getCostScaleFactor = (cost: number): number => {
  const minCost = 1;
  const maxCost = 25;
  const minScale = 1.0;
  const maxScale = 1.5;
  
  const normalizedCost = Math.min(Math.max(cost, minCost), maxCost);
  const scaleFactor = minScale + ((normalizedCost - minCost) / (maxCost - minCost)) * (maxScale - minScale);
  return scaleFactor;
};

// Category icons
const CATEGORY_ICONS: Record<string, React.ReactNode> = {
  conversation: <ChatBubbleOutlineIcon fontSize="small" />,
  task: <AssignmentIcon fontSize="small" />,
  tool: <BuildIcon fontSize="small" />,
  memory: <PsychologyIcon fontSize="small" />,
  action: <ErrorOutlineIcon fontSize="small" />,
  workflow: <AccountTreeIcon fontSize="small" />,
  state: <SettingsIcon fontSize="small" />,
  system: <SettingsIcon fontSize="small" />,
  model: <VisibilityIcon fontSize="small" />,
  social: <ForumIcon fontSize="small" />,
};

// Status icons - include all statuses
const STATUS_ICONS: Record<string, React.ReactNode> = {
  pending: <HourglassEmptyIcon fontSize="inherit" />,
  queued: <HourglassEmptyIcon fontSize="inherit" />,
  running: <PlayCircleFilledIcon fontSize="inherit" />,
  completed: <CheckCircleIcon fontSize="inherit" />,
  success: <CheckCircleIcon fontSize="inherit" />,
  failed: <ErrorOutlineIcon fontSize="inherit" />,
  error: <ErrorOutlineIcon fontSize="inherit" />,
  skipped: <HourglassEmptyIcon fontSize="inherit" />,
  warning: <ErrorOutlineIcon fontSize="inherit" />,
  cancelled: <HourglassEmptyIcon fontSize="inherit" />,
};

export interface TimelineNodeData {
  // Standardized fields (always present)
  event_id: string;
  displayName: string;  // Always present (aliased)
  category: string;
  event_type: string;
  summary?: string;
  timestamp?: string;
  duration_ms?: number;
  status: string;
  agent_id?: number;
  depth: number;
  
  // Resource references and URLs (standardized)
  resource_refs?: Record<string, any>;
  urls?: Record<string, string>;

  // Graph connectivity (used to hide edge connection dots when not needed)
  hasIncoming?: boolean;
  hasOutgoing?: boolean;

  // Chain styling (conversation/task sequences)
  chain?: {
    kind: 'conversation' | 'task';
    role: 'start' | 'middle' | 'end' | 'solo';
    color: string;
  };
  
  // Action point cost (for size scaling)
  action_point_cost?: number;
  
  // Legacy fields (for backward compatibility during migration)
  title?: string;  // Deprecated: use displayName
  metadata?: Record<string, any>;
  agent_snapshot?: Record<string, any>;
  has_children?: boolean;
  onExpand?: (eventId: string) => void;
  size?: 'small' | 'large' | 'full';  // Card size variant
}

/**
 * Format duration in human-readable form
 */
const formatDuration = (ms?: number): string => {
  if (!ms) return '';
  if (ms < 1000) return `${ms}ms`;
  if (ms < 60000) return `${(ms / 1000).toFixed(1)}s`;
  return `${(ms / 60000).toFixed(1)}m`;
};

/**
 * Format timestamp for display
 */
const formatTimestamp = (timestamp?: string): string => {
  if (!timestamp) return '';
  const date = new Date(timestamp);
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
};

/**
 * Timeline Event Node Component
 */
export const TimelineNode: React.FC<NodeProps<TimelineNodeData>> = ({
  data,
  selected,
}) => {
  const [expanded, setExpanded] = useState(false);
  const [isHovered, setIsHovered] = useState(false);
  
  // Calculate action point cost for this event
  const eventCost = data.action_point_cost ?? getEventCost(data.event_type, data.metadata);
  const costScaleFactor = getCostScaleFactor(eventCost);
  
  // Determine card size: small for children (depth > 0), large for roots, full when expanded
  const cardSize = expanded ? 'full' : (data.size || (data.depth === 0 ? 'large' : 'small'));
  const isSmall = cardSize === 'small';
  const isLarge = cardSize === 'large';
  const isFull = cardSize === 'full';
  
  // Determine if this is an error/failed status
  const isError = ['failed', 'error'].includes(data.status?.toLowerCase?.() || '');
  const isWarning = ['skipped', 'warning', 'cancelled'].includes(data.status?.toLowerCase?.() || '');
  const isRunning = data.status?.toLowerCase?.() === 'running';
  
  // For errors, override category color with error red
  const categoryColor = CATEGORY_COLORS[data.category] || '#757575';
  const color = isError ? STATUS_COLORS_SYSTEM.failed : categoryColor;
  const icon = CATEGORY_ICONS[data.category] || <InfoOutlinedIcon fontSize="small" />;
  const statusColor = STATUS_COLORS_SYSTEM[data.status?.toLowerCase?.()] || '#9e9e9e';
  const statusIcon = STATUS_ICONS[data.status?.toLowerCase?.()] || <HourglassEmptyIcon fontSize="inherit" />;
  
  const hasSnapshot = !!data.agent_snapshot;
  const hasMetadata = data.metadata && Object.keys(data.metadata).length > 0;
  const canExpand = hasSnapshot || hasMetadata || data.summary || isSmall; // Small cards can always expand

  // Connectivity + chain styling
  const hasIncoming = !!data.hasIncoming;
  const hasOutgoing = !!data.hasOutgoing;
  const isStandalone = !hasIncoming && !hasOutgoing;
  const chainAccent = data.chain;
  
  // Size-based styling with cost scaling applied
  const baseWidthConfig = {
    small: { minWidth: 180, maxWidth: 220 },
    large: { minWidth: 280, maxWidth: 360 },
    full: { minWidth: 400, maxWidth: 500 },
  };
  
  // Apply cost scaling to width (high-cost events are wider)
  const widthConfig = {
    small: { 
      minWidth: Math.round(baseWidthConfig.small.minWidth * costScaleFactor), 
      maxWidth: Math.round(baseWidthConfig.small.maxWidth * costScaleFactor) 
    },
    large: { 
      minWidth: Math.round(baseWidthConfig.large.minWidth * costScaleFactor), 
      maxWidth: Math.round(baseWidthConfig.large.maxWidth * costScaleFactor) 
    },
    full: { 
      minWidth: Math.round(baseWidthConfig.full.minWidth * costScaleFactor), 
      maxWidth: Math.round(baseWidthConfig.full.maxWidth * costScaleFactor) 
    },
  };
  
  const paddingConfig = {
    small: { px: 1, py: 0.75 },
    large: { px: 1.5, py: 1 },
    full: { px: 2, py: 1.5 },
  };

  const width = widthConfig[cardSize];
  const padding = paddingConfig[cardSize];
  
  // Calculate visual emphasis based on cost AND status
  // Errors always get high emphasis regardless of cost
  const costEmphasis = isError ? 'error' : isWarning ? 'warning' : eventCost >= 15 ? 'high' : eventCost >= 5 ? 'medium' : 'normal';
  const borderWidth = isError ? 3 : isWarning ? 2 : costEmphasis === 'high' ? 3 : costEmphasis === 'medium' ? 2 : 0;
  
  // Quick action URLs from resource refs
  const agentUrl = data.urls?.agent || data.resource_refs?.agent?.urlPath;
  const conversationUrl = data.urls?.conversation || data.resource_refs?.conversation?.urlPath;
  const hasQuickActions = agentUrl || conversationUrl;
  
  return (
    <Box
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
      sx={(theme) => {
        const baseShadow = selected 
          ? `0 0 0 2px ${color}, 0 4px 12px rgba(0,0,0,0.15)` 
          : isError
          ? `0 4px 16px ${alpha(STATUS_COLORS_SYSTEM.failed, 0.35)}, 0 2px 8px rgba(0,0,0,0.1)`  // Red glow for errors
          : isWarning
          ? `0 4px 12px ${alpha(STATUS_COLORS_SYSTEM.warning, 0.25)}, 0 2px 6px rgba(0,0,0,0.08)`  // Orange glow for warnings
          : costEmphasis === 'high'
          ? `0 4px 16px ${alpha(color, 0.3)}, 0 2px 8px rgba(0,0,0,0.1)`
          : isSmall
          ? '0 1px 4px rgba(0,0,0,0.08)'
          : '0 2px 8px rgba(0,0,0,0.1)';

        const chainShadows: string[] = [];
        if (chainAccent) {
          const c = chainAccent.color;
          if (chainAccent.role === 'start') {
            chainShadows.push(`inset 6px 0 0 ${alpha(c, 0.9)}`);
          } else if (chainAccent.role === 'end') {
            chainShadows.push(`inset -6px 0 0 ${alpha(c, 0.9)}`);
          } else if (chainAccent.role === 'middle') {
            chainShadows.push(`inset 2px 0 0 ${alpha(c, 0.6)}`);
            chainShadows.push(`inset -2px 0 0 ${alpha(c, 0.6)}`);
          } else if (chainAccent.role === 'solo') {
            chainShadows.push(`inset 0 0 0 2px ${alpha(c, 0.7)}`);
          }
        } else if (isStandalone) {
          chainShadows.push(`inset 0 0 0 1px ${alpha(theme.palette.divider, 0.5)}`);
        }

        const finalShadow = chainShadows.length ? `${baseShadow}, ${chainShadows.join(', ')}` : baseShadow;

        const hoverShadowBase = isError 
          ? `0 6px 20px ${alpha(STATUS_COLORS_SYSTEM.failed, 0.4)}`
          : `0 4px 16px rgba(0,0,0,0.15)`;
        const hoverShadow = chainShadows.length ? `${hoverShadowBase}, ${chainShadows.join(', ')}` : hoverShadowBase;

        return {
          position: 'relative',
          ...width,
          // Increase click area for small nodes (add invisible padding)
          ...(isSmall && {
            '&::before': {
              content: '""',
              position: 'absolute',
              top: -8,
              left: -8,
              right: -8,
              bottom: -8,
              zIndex: -1,
            },
          }),
          bgcolor: isError 
            ? alpha(STATUS_COLORS_SYSTEM.failed, 0.05)  // Light red background for errors
            : isWarning 
            ? alpha(STATUS_COLORS_SYSTEM.warning, 0.03) // Very light orange for warnings
            : 'background.paper',
          borderRadius: isSmall ? 1.5 : 2,
          overflow: 'visible', // Changed to visible for hover toolbar
          transition: 'all 0.2s ease-in-out',
          border: isError
            ? `${borderWidth}px solid ${STATUS_COLORS_SYSTEM.failed}`  // Solid red border for errors
            : isWarning
            ? `${borderWidth}px solid ${alpha(STATUS_COLORS_SYSTEM.warning, 0.7)}`  // Orange border for warnings
            : borderWidth > 0 
            ? `${borderWidth}px solid ${alpha(color, costEmphasis === 'high' ? 0.6 : 0.4)}` 
            : 'none',
          boxShadow: finalShadow,
          opacity: isSmall && !isHovered ? 0.85 : 1,
          transform: isSmall 
            ? `scale(${isHovered ? 0.95 * costScaleFactor : 0.75 * costScaleFactor})`
            : `scale(${costScaleFactor > 1.2 ? 1 + (costScaleFactor - 1) * 0.3 : 1})`,
          transformOrigin: 'center',
          fontSize: isSmall ? '0.875rem' : '1rem',
          cursor: 'pointer',
          '&:hover': {
            transform: isSmall 
              ? `scale(${0.95 * costScaleFactor})` 
              : `translateY(-1px) scale(${costScaleFactor > 1.2 ? 1 + (costScaleFactor - 1) * 0.3 : 1})`,
            boxShadow: hoverShadow,
            opacity: 1,
            zIndex: 10,
          },
        };
      }}
      onClick={() => {
        if (isSmall && !expanded) {
          setExpanded(true);
        }
      }}
    >
      {/* Quick Actions Toolbar - appears on hover */}
      <Fade in={isHovered && hasQuickActions && !isSmall}>
        <Box
          sx={{
            position: 'absolute',
            top: -32,
            left: '50%',
            transform: 'translateX(-50%)',
            display: 'flex',
            gap: 0.5,
            bgcolor: 'background.paper',
            borderRadius: 1,
            boxShadow: 2,
            p: 0.5,
            zIndex: 20,
          }}
          onClick={(e) => e.stopPropagation()} // Prevent triggering node click
        >
          {agentUrl && (
            <GameTooltip title="View Agent">
              <IconButton
                size="small"
                onClick={() => window.open(agentUrl, '_blank')}
                sx={{ p: 0.5 }}
              >
                <PersonIcon sx={{ fontSize: 16 }} />
              </IconButton>
            </GameTooltip>
          )}
          {conversationUrl && (
            <GameTooltip title="View Conversation">
              <IconButton
                size="small"
                onClick={() => window.open(conversationUrl, '_blank')}
                sx={{ p: 0.5 }}
              >
                <ChatBubbleOutlineIcon sx={{ fontSize: 16 }} />
              </IconButton>
            </GameTooltip>
          )}
          <GameTooltip title="View Details">
            <IconButton
              size="small"
              sx={{ p: 0.5 }}
            >
              <VisibilityIcon sx={{ fontSize: 16 }} />
            </IconButton>
          </GameTooltip>
        </Box>
      </Fade>
      {/* Input handle (hide if this event has no incoming edges) */}
      {hasIncoming && (
        <Handle
          type="target"
          position={Position.Top}
          style={{
            background: color,
            width: 10,
            height: 10,
            border: '2px solid white',
            opacity: 0.8,
          }}
        />
      )}

      {/* Category stripe - height varies with cost, color overridden for errors */}
      <Box
        sx={{
          height: isError ? 6 : 4 + (costScaleFactor - 1) * 8,  // Thicker for errors, 4-8px for others
          bgcolor: isError ? STATUS_COLORS_SYSTEM.failed : isWarning ? STATUS_COLORS_SYSTEM.warning : color,
          width: '100%',
          transition: 'height 0.2s ease',
        }}
      />

      {/* Header */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: isSmall ? 0.75 : 1,
          ...padding,
          borderBottom: '1px solid',
          borderColor: 'divider',
        }}
      >
        {/* Category icon */}
        <Box
          sx={{
            p: isSmall ? 0.5 : 0.75,
            borderRadius: 1,
            bgcolor: alpha(color, 0.15),
            color: color,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            fontSize: isSmall ? '0.875rem' : '1rem',
            '& svg': {
              fontSize: isSmall ? '1rem' : '1.25rem',
            },
          }}
        >
          {icon}
        </Box>

        {/* Title and event type */}
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography
            variant={isSmall ? "caption" : "subtitle2"}
            sx={{
              fontWeight: isSmall ? 500 : 600,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
              fontSize: isSmall ? '0.7rem' : undefined,
            }}
          >
            {data.displayName || data.title || 'Event'}
          </Typography>
          {!isSmall && (
            <Typography
              variant="caption"
              color="text.secondary"
              sx={{ fontSize: '0.7rem' }}
            >
              {data.event_type.replace(/_/g, ' ')}
            </Typography>
          )}
        </Box>

        {/* Action Point Cost Badge */}
        {/* Shows for all events, with emphasis on high-cost events */}
        {!isSmall && (
          <GameTooltip 
            title={
              data.metadata?.exempt 
                ? `Exempt: ${data.metadata?.exempt_reason || 'user-initiated'}`
                : eventCost > 0
                  ? `Charged: ${eventCost} action point${eventCost !== 1 ? 's' : ''}`
                  : 'No cost'
            }
          >
            <GameChip
              label={data.metadata?.exempt ? 'Exempt' : `-${eventCost} AP`}
              size="small"
              sx={{
                height: 20,
                minWidth: 28,
                fontSize: '0.65rem',
                fontWeight: 600,
                bgcolor: data.metadata?.exempt 
                  ? alpha('#9e9e9e', 0.15)  // Grey for exempt
                  : eventCost >= 5 
                    ? alpha(color, 0.2)  // Emphasized for high cost
                    : alpha(color, 0.1),
                color: data.metadata?.exempt 
                  ? '#757575'  // Grey text for exempt
                  : color,
                border: data.metadata?.exempt
                  ? `1px dashed ${alpha('#9e9e9e', 0.5)}`
                  : eventCost >= 5
                    ? `1px solid ${alpha(color, 0.4)}`
                    : `1px solid ${alpha(color, 0.2)}`,
                textDecoration: data.metadata?.exempt ? 'line-through' : 'none',
                opacity: data.metadata?.exempt ? 0.7 : 1,
                // Hide badge for 0-cost events unless exempt
                display: eventCost === 0 && !data.metadata?.exempt ? 'none' : 'flex',
              }}
            />
          </GameTooltip>
        )}
        
        {/* Status indicator */}
        <GameTooltip title={data.status}>
          <Box
            sx={{
              color: statusColor,
              fontSize: isSmall ? '1rem' : '1.2rem',
              display: 'flex',
              alignItems: 'center',
            }}
          >
            {statusIcon}
          </Box>
        </GameTooltip>
      </Box>

      {/* Body */}
      <Box sx={{ px: padding.px, py: padding.py }}>
        {/* Timestamp and duration row */}
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            mb: isSmall ? 0.25 : 0.5,
          }}
        >
          <Typography 
            variant="caption" 
            color="text.secondary"
            sx={{ fontSize: isSmall ? '0.65rem' : undefined }}
          >
            {formatTimestamp(data.timestamp)}
          </Typography>
          {data.duration_ms && !isSmall && (
            <GameChip
              label={formatDuration(data.duration_ms)}
              size="small"
              sx={{
                height: 18,
                fontSize: '0.65rem',
                bgcolor: alpha(color, 0.1),
                color: color,
              }}
            />
          )}
        </Box>
        
        {/* Context chips row - show key metadata */}
        {!isSmall && (
          <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap', mb: 0.5 }}>
            {/* Agent info from resource refs */}
            {data.resource_refs?.agent && (
              <GameChip
                icon={<PersonIcon sx={{ fontSize: '0.75rem !important' }} />}
                label={data.resource_refs.agent.displayName || data.resource_refs.agent.display_name || `Agent #${data.resource_refs.agent.id}`}
                size="small"
                variant="outlined"
                sx={{ height: 18, fontSize: '0.6rem', '& .MuiChip-icon': { ml: 0.5 } }}
              />
            )}
            {/* Conversation info */}
            {data.resource_refs?.conversation && (
              <GameChip
                icon={<ChatBubbleOutlineIcon sx={{ fontSize: '0.75rem !important' }} />}
                label={`Conv #${data.resource_refs.conversation.id}`}
                size="small"
                variant="outlined"
                sx={{ height: 18, fontSize: '0.6rem', '& .MuiChip-icon': { ml: 0.5 } }}
              />
            )}
            {/* Task info */}
            {data.resource_refs?.task && (
              <GameChip
                icon={<AssignmentIcon sx={{ fontSize: '0.75rem !important' }} />}
                label={data.resource_refs.task.displayName || `Task #${data.resource_refs.task.id}`}
                size="small"
                variant="outlined"
                sx={{ height: 18, fontSize: '0.6rem', '& .MuiChip-icon': { ml: 0.5 } }}
              />
            )}
            {/* Tool name for tool events */}
            {data.category === 'tool' && data.metadata?.tool_name && (
              <GameChip
                icon={<BuildIcon sx={{ fontSize: '0.75rem !important' }} />}
                label={data.metadata.tool_name}
                size="small"
                color="warning"
                variant="outlined"
                sx={{ height: 18, fontSize: '0.6rem', '& .MuiChip-icon': { ml: 0.5 } }}
              />
            )}
            {/* Model used for conversation events */}
            {data.metadata?.model_used && (
              <GameChip
                label={data.metadata.model_used.split('/').pop()}
                size="small"
                variant="outlined"
                sx={{ height: 18, fontSize: '0.6rem', opacity: 0.7 }}
              />
            )}
            {/* Tokens used */}
            {data.metadata?.tokens_used && data.metadata.tokens_used > 0 && (
              <GameChip
                label={`${data.metadata.tokens_used} tok`}
                size="small"
                variant="outlined"
                sx={{ height: 18, fontSize: '0.6rem', opacity: 0.7 }}
              />
            )}
          </Box>
        )}

        {/* Summary preview (collapsed) - show more in large/full */}
        {data.summary && (!expanded || isSmall) && (
          <Typography
            variant={isSmall ? "caption" : "body2"}
            color="text.secondary"
            sx={{
              fontSize: isSmall ? '0.65rem' : '0.75rem',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              display: '-webkit-box',
              WebkitLineClamp: isSmall ? 1 : 3, // Show more lines on large cards
              WebkitBoxOrient: 'vertical',
            }}
          >
            {data.summary}
          </Typography>
        )}

        {/* Expanded content */}
        <Collapse in={expanded}>
          <Box sx={{ mt: 1 }}>
            {/* Full summary */}
            {data.summary && (
              <Typography
                variant="body2"
                color="text.secondary"
                sx={{ fontSize: '0.75rem', mb: 1 }}
              >
                {data.summary}
              </Typography>
            )}

            {/* Metadata preview */}
            {hasMetadata && (
              <Box
                sx={{
                  p: 1,
                  bgcolor: 'var(--game-surface-dark)',
                  color: 'var(--game-text-primary)',
                  borderRadius: 'var(--game-radius-sm)',
                  fontSize: '0.7rem',
                  fontFamily: 'var(--game-font-body), monospace',
                  maxHeight: 100,
                  overflow: 'auto',
                  border: '1px solid var(--game-border-subtle)',
                }}
              >
                <pre style={{ margin: 0 }}>
                  {JSON.stringify(data.metadata, null, 2).slice(0, 300)}
                  {JSON.stringify(data.metadata, null, 2).length > 300 && '...'}
                </pre>
              </Box>
            )}

            {/* Snapshot indicator */}
            {hasSnapshot && (
              <Box sx={{ mt: 1, display: 'flex', alignItems: 'center', gap: 0.5 }}>
                <CameraAltIcon sx={{ fontSize: 14, color: 'text.secondary' }} />
                <Typography variant="caption" color="text.secondary">
                  State snapshot captured
                </Typography>
              </Box>
            )}
          </Box>
        </Collapse>
      </Box>

      {/* Footer with expand button */}
      {canExpand && (
        <Box
          sx={{
            display: 'flex',
            justifyContent: 'center',
            borderTop: '1px solid',
            borderColor: 'divider',
            py: isSmall ? 0.15 : 0.25,
            cursor: isSmall ? 'pointer' : 'default',
          }}
          onClick={(e) => {
            if (!isSmall) {
              e.stopPropagation();
              setExpanded(!expanded);
            }
          }}
        >
          <IconButton
            size="small"
            onClick={(e) => {
              e.stopPropagation();
              setExpanded(!expanded);
            }}
            sx={{ p: isSmall ? 0.15 : 0.25 }}
          >
            {expanded ? (
              <ExpandLessIcon fontSize="small" />
            ) : (
              <ExpandMoreIcon fontSize="small" />
            )}
          </IconButton>
        </Box>
      )}

      {/* Output handle (hide if this event has no outgoing edges) */}
      {hasOutgoing && (
        <Handle
          type="source"
          position={Position.Bottom}
          style={{
            background: color,
            width: 10,
            height: 10,
            border: '2px solid white',
            opacity: 0.8,
          }}
        />
      )}

      {/* Depth indicator (for branch visualization) */}
      {data.depth > 0 && (
        <Box
          sx={{
            position: 'absolute',
            left: -8,
            top: '50%',
            transform: 'translateY(-50%)',
            width: 3,
            height: '60%',
            bgcolor: alpha(color, 0.3),
            borderRadius: 1,
          }}
        />
      )}
    </Box>
  );
};

export default TimelineNode;

