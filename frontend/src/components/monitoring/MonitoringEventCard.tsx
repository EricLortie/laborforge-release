import React, { useMemo, useState } from 'react'
import WorkflowIcon from '@mui/icons-material/AccountTree'
import TaskIcon from '@mui/icons-material/Assignment'
import CostIcon from '@mui/icons-material/AttachMoney'
import ToolIcon from '@mui/icons-material/Build'
import EcosystemIcon from '@mui/icons-material/Business'
import ConversationIcon from '@mui/icons-material/Chat'
import SuccessIcon from '@mui/icons-material/CheckCircle'
import CodeIcon from '@mui/icons-material/Code'
import ErrorIcon from '@mui/icons-material/Error'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import InfoIcon from '@mui/icons-material/Info'
import PersonIcon from '@mui/icons-material/Person'
import AgentIcon from '@mui/icons-material/SmartToy'
import PerformanceIcon from '@mui/icons-material/Speed'
import {
  Box,
  Card,
  CardContent,
  Collapse,
  IconButton,
  Link as MuiLink,
  Stack,
  Typography,
  alpha,
  useTheme
} from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { buildResourceUrl } from '../../utils/resourceUrls'
import { GameChip, GameTooltip } from '../game'

interface MonitoringEventCardProps {
  event: {
    event_type: string;
    ecosystem_id?: number;
    agent_id?: number | null;
    timestamp: string;
    data: Record<string, any>;
  };
  ecosystemSlug?: string;
  currentEcosystemId?: number;
  currentEcosystemName?: string;
  agentsById?: Record<number, { name: string; slug?: string }>;
}

const MonitoringEventCard: React.FC<MonitoringEventCardProps> = ({
  event,
  ecosystemSlug,
  currentEcosystemId,
  currentEcosystemName,
  agentsById,
}) => {
  const theme = useTheme();
  const [expanded, setExpanded] = useState(false);

  const resolvedEcosystemName = useMemo(() => {
    if (!event.ecosystem_id) return null;
    if (currentEcosystemId && event.ecosystem_id === currentEcosystemId) {
      return currentEcosystemName || null;
    }
    return null;
  }, [event.ecosystem_id, currentEcosystemId, currentEcosystemName]);

  const resolvedAgent = useMemo(() => {
    if (!event.agent_id) return null;
    const entry = agentsById?.[event.agent_id] || null;
    return entry;
  }, [event.agent_id, agentsById]);

  const resolvedTaskDescription = useMemo(() => {
    const data = event.data || {};
    return (
      data.task_description ||
      data.task_name ||
      data.description ||
      null
    );
  }, [event.data]);

  // Get event metadata
  const metadata = getEventMetadata(event.event_type);

  const effectiveEcosystemSlug =
    event.ecosystem_id && currentEcosystemId && event.ecosystem_id !== currentEcosystemId
      ? undefined
      : ecosystemSlug;

  // Extract key data points - separate into links and content
  const { linkChips, metadataChips, contentCards } = extractDataPoints(
    event,
    effectiveEcosystemSlug,
    resolvedAgent?.slug || null,
    resolvedAgent?.name || null,
    resolvedEcosystemName,
    resolvedTaskDescription
  );

  // Get event color based on type/status
  const eventColor = getEventColor(event.event_type, event.data);

  // Auto-expand errors and warnings
  const hasError = event.event_type.includes('error') || event.event_type.includes('failed') || event.data?.error;
  const [autoExpanded, setAutoExpanded] = useState(hasError);

  return (
    <Card
      sx={{
        mb: 2,
        borderLeft: 4,
        borderLeftColor: eventColor,
        transition: 'all 0.2s',
        '&:hover': {
          boxShadow: 4,
          transform: 'translateY(-2px)'
        }
      }}
    >
      <CardContent sx={{ py: 2, px: 2.5, '&:last-child': { pb: 2 } }}>
        {/* Header Row */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, mb: 1.5 }}>
          {/* Event Icon */}
          <Box
            sx={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              width: 40,
              height: 40,
              borderRadius: 1,
              bgcolor: alpha(eventColor, 0.1),
              color: eventColor
            }}
          >
            {metadata.icon}
          </Box>

          {/* Event Type & Time */}
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography variant="subtitle1" sx={{ fontWeight: 600, color: eventColor, fontSize: '1rem' }}>
              {metadata.label}
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ fontSize: '0.875rem' }}>
              {formatTimestamp(event.timestamp)}
            </Typography>
          </Box>

          {/* Expand Button */}
          <GameTooltip title={expanded ? "Hide JSON" : "Show JSON"}>
            <IconButton
              size="medium"
              onClick={() => setExpanded(!expanded)}
              sx={{
                transform: expanded ? 'rotate(180deg)' : 'rotate(0deg)',
                transition: 'transform 0.3s'
              }}
            >
              <ExpandMoreIcon />
            </IconButton>
          </GameTooltip>
        </Box>

        {/* Related Object Links - Single Row */}
        {(linkChips.length > 0 || metadataChips.length > 0) && (
          <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, mt: 1.5, mb: contentCards.length > 0 ? 1.5 : 0 }}>
            {linkChips.map((chip, index) => {
              const chipElement = (
                <GameChip
                  key={`link-${index}`}
                  label={chip.label}
                  size="small"
                  icon={chip.icon}
                  component={chip.linkTo ? RouterLink : 'div'}
                  to={chip.linkTo}
                  target={chip.linkTo ? "_blank" : undefined}
                  rel={chip.linkTo ? "noopener noreferrer" : undefined}
                  clickable={!!chip.linkTo}
                  color={chip.color || 'default'}
                  sx={{ 
                    height: 32,
                    fontSize: '0.875rem',
                    fontWeight: 500,
                    maxWidth: 250,
                    '& .MuiChip-icon': { fontSize: 16 },
                    '& .MuiChip-label': {
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap'
                    }
                  }}
                />
              );
              
              // Wrap in tooltip if full text is available
              return chip.tooltip && chip.tooltip !== chip.label ? (
                <GameTooltip key={`link-${index}`} title={chip.tooltip} arrow>
                  {chipElement}
                </GameTooltip>
              ) : chipElement;
            })}
            {metadataChips.map((chip, index) => {
              const chipElement = (
                <GameChip
                  key={`meta-${index}`}
                  label={chip.label}
                  size="small"
                  icon={chip.icon}
                  color={chip.color || 'default'}
                  sx={{ 
                    height: 32,
                    fontSize: '0.875rem',
                    fontWeight: 500,
                    maxWidth: 200,
                    '& .MuiChip-icon': { fontSize: 16 },
                    '& .MuiChip-label': {
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap'
                    }
                  }}
                />
              );
              
              // Wrap in tooltip if available
              return chip.tooltip ? (
                <GameTooltip key={`meta-${index}`} title={chip.tooltip} arrow>
                  {chipElement}
                </GameTooltip>
              ) : chipElement;
            })}
          </Box>
        )}

        {/* Verbose Content Cards - Stacked Below */}
        {contentCards.length > 0 && (
          <Stack spacing={1.5} sx={{ mt: 1.5 }}>
            {contentCards.map((card, index) => (
              <ContentCard key={index} card={card} />
            ))}
          </Stack>
        )}

        {/* Expanded JSON View */}
        <Collapse in={expanded || autoExpanded} timeout="auto" unmountOnExit>
          <Box
            sx={{
              mt: 2,
              p: 2,
              bgcolor: alpha(theme.palette.common.black, 0.05),
              borderRadius: 1,
              border: 1,
              borderColor: 'divider',
              maxHeight: 600,
              overflow: 'auto'
            }}
          >
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1.5 }}>
              <CodeIcon sx={{ fontSize: 18, color: 'text.secondary' }} />
              <Typography variant="body2" color="text.secondary" fontWeight={600}>
                Event Data (JSON)
              </Typography>
            </Box>
            <pre
              style={{
                margin: 0,
                fontSize: '0.85rem',
                fontFamily: 'monospace',
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word',
                color: theme.palette.text.primary,
                lineHeight: 1.6
              }}
            >
              {JSON.stringify({ ...event, timestamp: formatTimestamp(event.timestamp) }, null, 2)}
            </pre>
          </Box>
        </Collapse>
      </CardContent>
    </Card>
  );
};

// Content Card Component for verbose data
interface ContentCardProps {
  card: {
    label: string;
    value: any;
    type: 'text' | 'error' | 'multiline';
    icon?: React.ReactNode;
  };
}

const ContentCard: React.FC<ContentCardProps> = ({ card }) => {
  const theme = useTheme();
  const isError = card.type === 'error';

  return (
    <Box
      sx={{
        display: 'flex',
        flexDirection: 'column',
        gap: 1,
        px: 2,
        py: 1.5,
        bgcolor: isError ? alpha(theme.palette.error.main, 0.05) : alpha(theme.palette.primary.main, 0.05),
        borderRadius: 1,
        border: 1,
        borderColor: isError ? alpha(theme.palette.error.main, 0.2) : alpha(theme.palette.primary.main, 0.1)
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
        {card.icon && (
          <Box sx={{ display: 'flex', color: 'text.secondary', fontSize: 18 }}>
            {card.icon}
          </Box>
        )}
        <Typography variant="body2" color="text.secondary" sx={{ fontWeight: 600 }}>
          {card.label}
        </Typography>
      </Box>
      <Typography
        variant="body2"
        color={isError ? 'error.main' : 'text.primary'}
        sx={{
          whiteSpace: 'pre-wrap',
          wordBreak: 'break-word',
          fontFamily: card.type === 'multiline' && String(card.value).includes('|') ? 'monospace' : 'inherit',
          fontSize: card.type === 'multiline' && String(card.value).includes('|') ? '0.85rem' : '0.9rem',
          lineHeight: 1.6
        }}
      >
        {String(card.value)}
      </Typography>
    </Box>
  );
};

// Helper Functions

function getEventMetadata(eventType: string) {
  const metadata: Record<string, { label: string; icon: React.ReactNode; category: string }> = {
    // Agent events
    agent_invoked: { label: 'Agent Invoked', icon: <AgentIcon />, category: 'agent' },
    agent_thinking: { label: 'Agent Thinking', icon: <AgentIcon />, category: 'agent' },
    agent_tool_call: { label: 'Tool Called', icon: <ToolIcon />, category: 'agent' },
    agent_response: { label: 'Agent Response', icon: <AgentIcon />, category: 'agent' },
    agent_error: { label: 'Agent Error', icon: <ErrorIcon />, category: 'agent' },

    // Tool events
    tool_started: { label: 'Tool Started', icon: <ToolIcon />, category: 'tool' },
    tool_completed: { label: 'Tool Completed', icon: <SuccessIcon />, category: 'tool' },
    tool_failed: { label: 'Tool Failed', icon: <ErrorIcon />, category: 'tool' },

    // Workflow events
    workflow_started: { label: 'Workflow Started', icon: <WorkflowIcon />, category: 'workflow' },
    workflow_node_started: { label: 'Node Started', icon: <WorkflowIcon />, category: 'workflow' },
    workflow_node_completed: { label: 'Node Completed', icon: <SuccessIcon />, category: 'workflow' },
    workflow_node_failed: { label: 'Node Failed', icon: <ErrorIcon />, category: 'workflow' },
    workflow_completed: { label: 'Workflow Completed', icon: <SuccessIcon />, category: 'workflow' },
    workflow_failed: { label: 'Workflow Failed', icon: <ErrorIcon />, category: 'workflow' },

    // Task events
    task_created: { label: 'Task Created', icon: <TaskIcon />, category: 'task' },
    task_started: { label: 'Task Started', icon: <TaskIcon />, category: 'task' },
    task_completed: { label: 'Task Completed', icon: <SuccessIcon />, category: 'task' },
    task_failed: { label: 'Task Failed', icon: <ErrorIcon />, category: 'task' },

    // Cost events
    cost_accrued: { label: 'Cost Accrued', icon: <CostIcon />, category: 'cost' },
    quota_warning: { label: 'Quota Warning', icon: <CostIcon />, category: 'quota' },
    quota_exceeded: { label: 'Quota Exceeded', icon: <ErrorIcon />, category: 'quota' },

    // System events
    conversation_turn: { label: 'Conversation Turn', icon: <ConversationIcon />, category: 'system' },
    memory_saved: { label: 'Memory Saved', icon: <InfoIcon />, category: 'system' },
    document_processed: { label: 'Document Processed', icon: <InfoIcon />, category: 'system' },
    
    // Logging events
    log_error: { label: 'Log Error', icon: <ErrorIcon />, category: 'logging' },
    log_critical: { label: 'Critical Error', icon: <ErrorIcon />, category: 'logging' },
    log_warning: { label: 'Log Warning', icon: <ErrorIcon />, category: 'logging' }
  };

  return metadata[eventType] || { label: eventType, icon: <InfoIcon />, category: 'system' };
}

function extractDataPoints(event: any, ecosystemSlug?: string, agentSlug?: string | null, agentName?: string | null, ecosystemName?: string | null, taskDescription?: string | null) {
  const linkChips: any[] = [];
  const metadataChips: any[] = [];
  const contentCards: any[] = [];
  const data = event.data || {};

  // === LINK CHIPS: Links to related objects ===
  
  // Ecosystem
  if (event.ecosystem_id && ecosystemSlug) {
    const ecosystemLabel = ecosystemName || `Ecosystem #${event.ecosystem_id}`;
    linkChips.push({
      label: truncateLabel(ecosystemLabel, 25),
      icon: <EcosystemIcon />,
      linkTo: `/ecosystem/${ecosystemSlug}`,
      tooltip: ecosystemLabel  // Full name on hover
    });
  }

  // Agent
  if (event.agent_id && ecosystemSlug) {
    const agentLabel = agentName || `Agent #${event.agent_id}`;
    linkChips.push({
      label: truncateLabel(agentLabel, 25),
      icon: <AgentIcon />,
      // Only link when we have a slug; agent routes are slug-based.
      linkTo: agentSlug ? buildResourceUrl('agent', agentSlug, ecosystemSlug, { useSlug: true }) : undefined,
      tooltip: agentLabel  // Full name on hover
    });
  }

  // Conversation
  if (data.conversation_id) {
    linkChips.push({
      label: `Conversation #${data.conversation_id}`,
      icon: <ConversationIcon />,
      linkTo: ecosystemSlug ? buildResourceUrl('conversation', data.conversation_id, ecosystemSlug) : undefined
    });
  }

  // Task (scheduler task_id)
  if (data.task_id) {
    const isFailed = event.event_type === 'task_failed' || data.status === 'failed';
    const taskIdDisplay = String(data.task_id).substring(0, 8);
    const fullTaskLabel = taskDescription 
      || data.task_type 
      || data.function_name 
      || `Task ${taskIdDisplay}`;
    
    const taskLinkTo = ecosystemSlug ? buildResourceUrl('task', data.task_id, ecosystemSlug) : undefined;
    
    linkChips.push({
      label: truncateLabel(fullTaskLabel, 35),
      icon: isFailed ? <ErrorIcon /> : <TaskIcon />,
      linkTo: taskLinkTo,
      color: isFailed ? 'error' : undefined,
      tooltip: fullTaskLabel  // Full description on hover
    });
  }
  
  // Celery Task (if different from LaborForge task)
  if (data.celery_task_id && data.celery_task_id !== data.task_id) {
    linkChips.push({
      label: `Celery Task`,
      icon: <PerformanceIcon />,
      linkTo: ecosystemSlug ? `/ecosystem/${ecosystemSlug}/monitoring?tab=tasks&celery_task_id=${data.celery_task_id}` : undefined,
      color: 'info',
      tooltip: `View in Celery Monitoring: ${data.celery_task_id.substring(0, 13)}...`
    });
  }

  // Workflow
  if (data.workflow_id) {
    const fullWorkflowLabel = data.workflow_name 
      ? `${data.workflow_name} (#${data.workflow_id})`
      : `Workflow #${data.workflow_id}`;
    linkChips.push({
      label: truncateLabel(fullWorkflowLabel, 30),
      icon: <WorkflowIcon />,
      linkTo: ecosystemSlug ? `/ecosystem/${ecosystemSlug}/workflows` : undefined,
      tooltip: fullWorkflowLabel
    });
  }

  // === METADATA CHIPS: Non-link contextual data ===
  
  // Status
  if (data.status) {
    const statusColor = data.status === 'completed' || data.status === 'success' ? 'success' :
                       data.status === 'failed' || data.status === 'error' ? 'error' :
                       data.status === 'running' ? 'info' : 'default';
    metadataChips.push({
      label: `Status: ${data.status}`,
      icon: statusColor === 'success' ? <SuccessIcon /> : 
            statusColor === 'error' ? <ErrorIcon /> : <InfoIcon />,
      color: statusColor
    });
  }

  // Node
  if (data.node_label || data.node_id) {
    metadataChips.push({
      label: `Node: ${data.node_label || data.node_id}`,
      icon: <InfoIcon />
    });
  }

  // Tool
  if (data.tool_name) {
    const toolLabel = `Tool: ${data.tool_name}`;
    metadataChips.push({
      label: truncateLabel(toolLabel, 30),
      icon: <ToolIcon />,
      tooltip: toolLabel
    });
  }

  // Duration
  if (data.duration_ms !== undefined) {
    metadataChips.push({
      label: `Duration: ${formatDuration(data.duration_ms)}`,
      icon: <PerformanceIcon />,
      color: 'info',
      tooltip: `Exact: ${data.duration_ms}ms`
    });
  }

  // Cost
  if (data.cost !== undefined) {
    const costDisplay = data.cost < 0.0001 ? '< $0.0001' : `$${data.cost.toFixed(4)}`;
    metadataChips.push({
      label: `Cost: ${costDisplay}`,
      icon: <CostIcon />,
      color: 'warning',
      tooltip: `Exact: $${data.cost.toFixed(6)}`
    });
  }

  // Tokens
  if (data.input_tokens || data.output_tokens || data.total_tokens) {
    const tokenParts = [];
    if (data.input_tokens) tokenParts.push(`${data.input_tokens}↓`);
    if (data.output_tokens) tokenParts.push(`${data.output_tokens}↑`);
    if (data.total_tokens && !data.input_tokens && !data.output_tokens) {
      tokenParts.push(`${data.total_tokens}`);
    }
    
    metadataChips.push({
      label: `Tokens: ${tokenParts.join(' / ')}`,
      icon: <InfoIcon />
    });
  }

  // Nodes executed
  if (data.nodes_executed !== undefined) {
    metadataChips.push({
      label: `Nodes: ${data.nodes_executed}`,
      icon: <WorkflowIcon />
    });
  }

  // Execution
  if (data.execution_id && !data.workflow_id) {
    metadataChips.push({
      label: `Execution #${data.execution_id}`,
      icon: <PerformanceIcon />
    });
  }

  // Trigger
  if (data.trigger_type) {
    metadataChips.push({
      label: `Trigger: ${data.trigger_type}`,
      icon: <InfoIcon />
    });
  }

  // === CONTENT CARDS: Verbose/long-form data ===
  
  // Message preview
  if (data.message_preview || data.user_input_preview) {
    const message = data.message_preview || data.user_input_preview;
    contentCards.push({
      label: 'Message',
      value: message,
      type: message.length > 100 ? 'multiline' : 'text',
      icon: <ConversationIcon sx={{ fontSize: 16 }} />
    });
  }

  // Response preview
  if (data.response_preview) {
    contentCards.push({
      label: 'Response',
      value: data.response_preview,
      type: data.response_preview.length > 100 ? 'multiline' : 'text',
      icon: <AgentIcon sx={{ fontSize: 16 }} />
    });
  }

  // === QUOTA EVENTS ===
  // Special handling for quota_warning and quota_exceeded events
  if (event.event_type === 'quota_warning' || event.event_type === 'quota_exceeded') {
    // Action points status
    if (data.action_points_remaining !== undefined) {
      metadataChips.push({
        label: `${data.action_points_remaining}/${data.action_points_max || '?'} pts`,
        icon: <CostIcon />,
        tooltip: `${data.action_points_remaining} of ${data.action_points_max || '?'} action points remaining`
      });
    }

    // Usage percent
    if (data.usage_percent !== undefined) {
      metadataChips.push({
        label: `${data.usage_percent}% used`,
        icon: <PerformanceIcon />,
        tooltip: `${data.usage_percent}% of quota used`
      });
    }

    // Action type that triggered this
    if (data.action_type) {
      metadataChips.push({
        label: `Action: ${data.action_type}`,
        icon: <InfoIcon />,
        tooltip: `Triggered by ${data.action_type}`
      });
    }

    // Agent name
    if (data.agent_name) {
      metadataChips.push({
        label: data.agent_name,
        icon: <AgentIcon />,
        tooltip: `Agent: ${data.agent_name}`
      });
    }

    // Regeneration info
    if (data.regeneration_rate) {
      metadataChips.push({
        label: `+${data.regeneration_rate}/hr`,
        icon: <InfoIcon />,
        tooltip: `Regenerates ${data.regeneration_rate} points per hour`
      });
    }

    // Time until available (for exceeded)
    if (data.minutes_until_available) {
      contentCards.push({
        label: 'Time Until Available',
        value: `~${data.minutes_until_available} minutes until points regenerate`,
        type: 'text',
        icon: <InfoIcon sx={{ fontSize: 16 }} />
      });
    }

    // Reason (for exceeded)
    if (data.reason) {
      contentCards.push({
        label: event.event_type === 'quota_exceeded' ? 'Blocked Reason' : 'Warning',
        value: data.reason,
        type: event.event_type === 'quota_exceeded' ? 'error' : 'text',
        icon: <ErrorIcon sx={{ fontSize: 16 }} />
      });
    }

    // Points deficit (for exceeded)
    if (data.action_points_deficit) {
      contentCards.push({
        label: 'Points Needed',
        value: `${data.action_points_deficit} more points needed (need ${data.action_points_needed}, have ${data.action_points_remaining})`,
        type: 'error',
        icon: <CostIcon sx={{ fontSize: 16 }} />
      });
    }

    // Estimated actions remaining
    if (data.estimated_actions_remaining !== undefined && event.event_type === 'quota_warning') {
      contentCards.push({
        label: 'Estimated Actions Remaining',
        value: `~${data.estimated_actions_remaining} actions before quota exhaustion`,
        type: 'text',
        icon: <InfoIcon sx={{ fontSize: 16 }} />
      });
    }
  }

  // === LOG ERROR EVENTS ===
  // Special handling for log_error, log_critical, log_warning events
  if (event.event_type === 'log_error' || event.event_type === 'log_critical' || event.event_type === 'log_warning') {
    // Error message
    if (data.message) {
      contentCards.push({
        label: 'Error Message',
        value: data.message,
        type: 'error',
        icon: <ErrorIcon sx={{ fontSize: 16 }} />
      });
    }
    
    // Logger info
    if (data.logger) {
      metadataChips.push({
        label: `Logger: ${data.logger}`,
        icon: <CodeIcon />,
        tooltip: data.logger
      });
    }
    
    // File location
    if (data.pathname || data.filename) {
      const location = data.pathname || data.filename;
      const locationWithLine = data.lineno ? `${location}:${data.lineno}` : location;
      metadataChips.push({
        label: truncateLabel(locationWithLine, 40),
        icon: <CodeIcon />,
        tooltip: locationWithLine
      });
    }
    
    // Function name
    if (data.funcName) {
      metadataChips.push({
        label: `${data.funcName}()`,
        icon: <CodeIcon />,
        tooltip: `Function: ${data.funcName}`
      });
    }
    
    // Exception info
    if (data.exc_info) {
      // Exception type and message
      if (data.exc_info.type || data.exc_info.message) {
        const excTitle = data.exc_info.type || 'Exception';
        const excMsg = data.exc_info.message || '';
        contentCards.push({
          label: excTitle,
          value: excMsg,
          type: 'error',
          icon: <ErrorIcon sx={{ fontSize: 16 }} />
        });
      }
      
      // Traceback
      if (data.exc_info.traceback) {
        contentCards.push({
          label: 'Stack Trace',
          value: data.exc_info.traceback,
          type: 'multiline',
          icon: <CodeIcon sx={{ fontSize: 16 }} />
        });
      }
    }
  }
  
  // Tool output
  if (data.tool_output) {
    const output = String(data.tool_output);
    contentCards.push({
      label: 'Tool Output',
      value: output,
      type: output.length > 100 ? 'multiline' : 'text',
      icon: <ToolIcon sx={{ fontSize: 16 }} />
    });
  }

  // Tool args
  if (data.tool_args && typeof data.tool_args === 'object') {
    const argsStr = JSON.stringify(data.tool_args, null, 2);
    contentCards.push({
      label: 'Tool Arguments',
      value: argsStr,
      type: 'multiline',
      icon: <ToolIcon sx={{ fontSize: 16 }} />
    });
  }

  // Error
  if (data.error) {
    contentCards.push({
      label: 'Error',
      value: data.error,
      type: 'error',
      icon: <ErrorIcon sx={{ fontSize: 16 }} />
    });
  }

  // Error type (if no error message)
  if (data.error_type && !data.error) {
    contentCards.push({
      label: 'Error Type',
      value: data.error_type,
      type: 'error',
      icon: <ErrorIcon sx={{ fontSize: 16 }} />
    });
  }

  return { linkChips, metadataChips, contentCards };
}

function getEventColor(eventType: string, data: any): string {
  // Error events
  if (eventType.includes('error') || eventType.includes('failed') || data?.error) {
    return '#f44336'; // error red
  }

  // Success/completed events
  if (eventType.includes('completed') || eventType.includes('success')) {
    return '#4caf50'; // success green
  }

  // Warning events
  if (eventType.includes('warning')) {
    return '#ff9800'; // warning orange
  }

  // Cost events
  if (eventType.includes('cost') || eventType.includes('quota')) {
    return '#ff9800'; // warning orange
  }

  // Workflow events
  if (eventType.includes('workflow')) {
    return '#9c27b0'; // purple
  }

  // Agent events
  if (eventType.includes('agent')) {
    return '#2196f3'; // blue
  }

  // Tool events
  if (eventType.includes('tool')) {
    return '#00bcd4'; // cyan
  }

  // Task events
  if (eventType.includes('task')) {
    return '#3f51b5'; // indigo
  }

  // Default
  return '#757575'; // grey
}

function formatTimestamp(timestamp: string): string {
  const date = new Date(timestamp);
  const now = new Date();
  const diff = now.getTime() - date.getTime();

  // Less than 1 minute
  if (diff < 60000) {
    return 'Just now';
  }

  // Less than 1 hour
  if (diff < 3600000) {
    const minutes = Math.floor(diff / 60000);
    return `${minutes}m ago`;
  }

  // Less than 24 hours
  if (diff < 86400000) {
    const hours = Math.floor(diff / 3600000);
    return `${hours}h ago`;
  }

  // Format as time
  return date.toLocaleTimeString('en-US', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit'
  });
}

function formatDuration(ms: number): string {
  if (ms < 1000) {
    return `${ms}ms`;
  }
  if (ms < 60000) {
    return `${(ms / 1000).toFixed(2)}s`;
  }
  const minutes = Math.floor(ms / 60000);
  const seconds = Math.floor((ms % 60000) / 1000);
  return `${minutes}m ${seconds}s`;
}

// Utility function for smart text truncation
function truncateLabel(text: string, maxLength: number): string {
  if (!text || text.length <= maxLength) return text;
  
  // Smart truncation at word boundary
  const truncated = text.substring(0, maxLength);
  const lastSpace = truncated.lastIndexOf(' ');
  
  // Break at word if we're >70% of the way through
  if (lastSpace > maxLength * 0.7) {
    return truncated.substring(0, lastSpace) + '...';
  }
  
  // Otherwise hard cut with ellipsis
  return truncated + '...';
}

export default MonitoringEventCard;
