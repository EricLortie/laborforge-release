import React, { useEffect, useState } from 'react'
import AccountTreeIcon from '@mui/icons-material/AccountTree'
import AssignmentIcon from '@mui/icons-material/Assignment'
import BuildIcon from '@mui/icons-material/Build'
import ChatIcon from '@mui/icons-material/Chat'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import CloseIcon from '@mui/icons-material/Close'
import CodeIcon from '@mui/icons-material/Code'
import DescriptionIcon from '@mui/icons-material/Description'
import ErrorOutlineIcon from '@mui/icons-material/ErrorOutline'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import FaceIcon from '@mui/icons-material/Face'
import HourglassEmptyIcon from '@mui/icons-material/HourglassEmpty'
import LinkIcon from '@mui/icons-material/Link'
import MemoryIcon from '@mui/icons-material/Memory'
import NotificationsIcon from '@mui/icons-material/Notifications'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import PersonIcon from '@mui/icons-material/Person'
import PlayCircleFilledIcon from '@mui/icons-material/PlayCircleFilled'
import PsychologyIcon from '@mui/icons-material/Psychology'
import ScheduleIcon from '@mui/icons-material/Schedule'
import SettingsIcon from '@mui/icons-material/Settings'
import StorageIcon from '@mui/icons-material/Storage'
import SummarizeIcon from '@mui/icons-material/Summarize'
import {
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  Grid,
  IconButton,
  Link,
  List,
  ListItem,
  ListItemIcon,
  ListItemText,
  Paper,
  Stack,
  Typography,
  alpha,
  useTheme
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import type { ResourceReferenceCollection } from '../../types/resourceReferences'
import { buildResourceUrl, buildUrlFromReference } from '../../utils/resourceUrls'
import MarkdownRenderer from '../chat/MarkdownRenderer'
import { useEcosystem } from '../EcosystemProvider'
import { GameAccordion, GameChip, GameDialog } from '../game'
/**
 * Timeline Event Details Modal
 * 
 * Displays comprehensive details for a timeline event in a modal dialog.
 * Shows related objects with clickable links, metadata, snapshots, and more.
 */

// Category colors
const CATEGORY_COLORS: Record<string, string> = {
  conversation: '#2196f3',
  task: '#9c27b0',
  tool: '#ff9800',
  memory: '#4caf50',
  action: '#f44336',
  workflow: '#00bcd4',
  state: '#607d8b',
  system: '#795548',
};

// Status icons
const STATUS_ICONS: Record<string, React.ReactNode> = {
  pending: <HourglassEmptyIcon fontSize="small" />,
  running: <PlayCircleFilledIcon fontSize="small" />,
  completed: <CheckCircleIcon fontSize="small" />,
  failed: <ErrorOutlineIcon fontSize="small" />,
};

// Status colors
const STATUS_COLORS: Record<string, string> = {
  pending: '#9e9e9e',
  running: '#2196f3',
  completed: '#4caf50',
  failed: '#f44336',
};

interface TimelineEventDetails {
  event_id: string;
  ecosystem_id: number;
  agent_id?: number;
  category: string;
  event_type: string;
  parent_event_id?: string;
  root_event_id?: string;
  depth: number;
  source_type?: string;
  source_id?: number;
  title: string;
  summary?: string;
  metadata?: Record<string, any>;
  agent_snapshot?: Record<string, any>;
  timestamp: string;
  duration_ms?: number;
  status: string;
  trace_id?: string;
  span_id?: string;
  created_at: string;
}

interface TimelineEventDetailsModalProps {
  open: boolean;
  onClose: () => void;
  eventId: string | null;
  eventData?: TimelineEventDetails;
}

export default function TimelineEventDetailsModal({
  open,
  onClose,
  eventId,
  eventData: initialEventData,
}: TimelineEventDetailsModalProps) {
  const [eventData, setEventData] = useState<TimelineEventDetails | null>(initialEventData || null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();
  const { slug: ecosystemSlug } = useEcosystem();
  const theme = useTheme();

  // Fetch event details if not provided
  useEffect(() => {
    if (open && eventId && !initialEventData) {
      fetchEventDetails();
    } else if (initialEventData) {
      setEventData(initialEventData);
    }
  }, [open, eventId, initialEventData]);

  const fetchEventDetails = async () => {
    if (!eventId) return;

    setLoading(true);
    setError(null);

    try {
      const response = await api.get(`/api/timeline/event/${eventId}`);
      setEventData(response.data);
    } catch (err: any) {
      setError(err.message || 'Failed to load event details');
    } finally {
      setLoading(false);
    }
  };

  const handleClose = () => {
    setEventData(null);
    setError(null);
    onClose();
  };

  // Extract related object links from resource references
  const getRelatedLinks = () => {
    if (!eventData) return [];

    const links: Array<{ label: string; path: string; icon: React.ReactNode }> = [];
    
    // Use standardized resource_refs if available (new format)
    const resourceRefs = eventData.resource_refs || eventData.metadata?.resource_refs || {};
    
    // Agent link
    if (resourceRefs.agent) {
      links.push({
        label: resourceRefs.agent.displayName || resourceRefs.agent.display_name || `Agent #${resourceRefs.agent.id}`,
        path: buildUrlFromReference(resourceRefs.agent, ecosystemSlug),
        icon: <PersonIcon fontSize="small" />,
      });
    } else if (eventData.agent_id) {
      // Fallback for legacy format
      const metadata = eventData.metadata || {};
      const agentName = metadata.agent_name || `Agent #${eventData.agent_id}`;
      const agentSlug = metadata.agent_slug || eventData.agent_id.toString();
      links.push({
        label: agentName,
        path: buildResourceUrl('agent', agentSlug || eventData.agent_id, ecosystemSlug, { useSlug: !!agentSlug }),
        icon: <PersonIcon fontSize="small" />,
      });
    }

    // Conversation link
    if (resourceRefs.conversation) {
      links.push({
        label: resourceRefs.conversation.displayName || resourceRefs.conversation.display_name || `Conversation #${resourceRefs.conversation.id}`,
        path: buildUrlFromReference(resourceRefs.conversation, ecosystemSlug),
        icon: <ChatIcon fontSize="small" />,
      });
    } else if (eventData.metadata?.conversation_id) {
      // Fallback for legacy format
      const metadata = eventData.metadata || {};
      const conversationTitle = metadata.conversation_title || `Conversation #${metadata.conversation_id}`;
      links.push({
        label: conversationTitle,
        path: buildResourceUrl('conversation', metadata.conversation_id, ecosystemSlug),
        icon: <ChatIcon fontSize="small" />,
      });
    }

    // Task link
    if (resourceRefs.task) {
      links.push({
        label: resourceRefs.task.displayName || resourceRefs.task.display_name || `Task #${resourceRefs.task.id}`,
        path: buildUrlFromReference(resourceRefs.task, ecosystemSlug),
        icon: <AssignmentIcon fontSize="small" />,
      });
    } else {
      // Fallback for legacy format
      //
      // CRITICAL:
      // The Tasks route (`/ecosystem/:slug/tasks/:taskId`) uses the scheduler `task_id` (string),
      // not the numeric DB primary key (`Task.id`). Timeline events often store `source_id=task.id`
      // for referential integrity, so do NOT build URLs from `source_id`.
      const metadata = eventData.metadata || {};
      const taskId =
        metadata.task_id ||
        metadata.scheduled_task_id ||
        metadata.taskId ||
        null;

      if (taskId) {
        const taskLabel = metadata.task_description_preview || metadata.task_description || `Task ${String(taskId)}`;
        links.push({
          label: taskLabel,
          path: buildResourceUrl('task', taskId, ecosystemSlug),
          icon: <AssignmentIcon fontSize="small" />,
        });
      }
    }

    // Content/Document link
    if (resourceRefs.content) {
      links.push({
        label: resourceRefs.content.displayName || resourceRefs.content.display_name || `Content #${resourceRefs.content.id}`,
        path: buildUrlFromReference(resourceRefs.content, ecosystemSlug),
        icon: <DescriptionIcon fontSize="small" />,
      });
    } else if (resourceRefs.document) {
      links.push({
        label: resourceRefs.document.displayName || resourceRefs.document.display_name || `Document #${resourceRefs.document.id}`,
        path: buildUrlFromReference(resourceRefs.document, ecosystemSlug),
        icon: <DescriptionIcon fontSize="small" />,
      });
    } else if (eventData.metadata?.content_id || eventData.metadata?.document_id || (eventData.source_type === 'content' && eventData.source_id)) {
      // Fallback for legacy format
      const metadata = eventData.metadata || {};
      const contentId = metadata.content_id || metadata.document_id || eventData.source_id;
      const contentTitle = metadata.content_title || metadata.content_filename || `Content #${contentId}`;
      links.push({
        label: contentTitle,
        path: buildResourceUrl('content', contentId, ecosystemSlug),
        icon: <DescriptionIcon fontSize="small" />,
      });
    }

    // Memory link
    if (resourceRefs.memory) {
      links.push({
        label: resourceRefs.memory.displayName || resourceRefs.memory.display_name || `Memory #${resourceRefs.memory.id}`,
        path: buildUrlFromReference(resourceRefs.memory, ecosystemSlug),
        icon: <MemoryIcon fontSize="small" />,
      });
    } else if (eventData.metadata?.memory_id) {
      // Fallback for legacy format
      const metadata = eventData.metadata || {};
      const memoryLabel = metadata.memory_content_preview || `Memory #${metadata.memory_id}`;
      links.push({
        label: memoryLabel,
        path: buildResourceUrl('memory', metadata.memory_id, ecosystemSlug),
        icon: <MemoryIcon fontSize="small" />,
      });
    }

    // Summary link
    if (resourceRefs.summary) {
      links.push({
        label: resourceRefs.summary.displayName || resourceRefs.summary.display_name || `Summary #${resourceRefs.summary.id}`,
        path: buildUrlFromReference(resourceRefs.summary, ecosystemSlug),
        icon: <SummarizeIcon fontSize="small" />,
      });
    }

    // Notification link
    if (resourceRefs.notification) {
      links.push({
        label: resourceRefs.notification.displayName || resourceRefs.notification.display_name || `Notification #${resourceRefs.notification.id}`,
        path: buildUrlFromReference(resourceRefs.notification, ecosystemSlug),
        icon: <NotificationsIcon fontSize="small" />,
      });
    }

    // Avatar link
    if (resourceRefs.avatar) {
      links.push({
        label: resourceRefs.avatar.displayName || resourceRefs.avatar.display_name || `Avatar #${resourceRefs.avatar.id}`,
        path: buildUrlFromReference(resourceRefs.avatar, ecosystemSlug),
        icon: <FaceIcon fontSize="small" />,
      });
    }

    // Vector collection link
    if (resourceRefs.collection) {
      links.push({
        label: resourceRefs.collection.displayName || resourceRefs.collection.display_name || `Collection #${resourceRefs.collection.id}`,
        path: buildUrlFromReference(resourceRefs.collection, ecosystemSlug),
        icon: <StorageIcon fontSize="small" />,
      });
    }

    return links;
  };

  const formatTimestamp = (timestamp: string): string => {
    const date = new Date(timestamp);
    return date.toLocaleString([], {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    });
  };

  const formatDuration = (ms?: number): string => {
    if (!ms) return 'N/A';
    if (ms < 1000) return `${ms}ms`;
    if (ms < 60000) return `${(ms / 1000).toFixed(1)}s`;
    return `${(ms / 60000).toFixed(1)}m`;
  };

  const color = eventData ? CATEGORY_COLORS[eventData.category] || '#757575' : '#757575';
  const statusColor = eventData ? STATUS_COLORS[eventData.status] || '#9e9e9e' : '#9e9e9e';
  const relatedLinks = getRelatedLinks();

  return (
    <GameDialog compat
      open={open}
      onClose={handleClose}
      maxWidth="md"
      fullWidth
      PaperProps={{
        sx: {
          maxHeight: '90vh',
        },
      }}
    >
      <DialogTitle
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          borderBottom: `3px solid ${color}`,
          pb: 1,
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flex: 1 }}>
          {eventData && STATUS_ICONS[eventData.status]}
          <Typography variant="h6" component="div" sx={{ flex: 1 }}>
            {eventData?.display_name || eventData?.title || 'Event Details'}
          </Typography>
          <GameChip
            label={eventData?.event_type.replace(/_/g, ' ') || ''}
            size="small"
            sx={{
              bgcolor: alpha(color, 0.15),
              color: color,
              fontWeight: 500,
            }}
          />
          <GameChip
            label={eventData?.status || ''}
            size="small"
            sx={{
              bgcolor: alpha(statusColor, 0.15),
              color: statusColor,
            }}
          />
        </Box>
        <IconButton onClick={handleClose} size="small">
          <CloseIcon />
        </IconButton>
      </DialogTitle>

      <DialogContent dividers sx={{ p: 0 }}>
        {loading && (
          <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}>
            <CircularProgress />
          </Box>
        )}

        {error && (
          <Alert severity="error" sx={{ m: 2 }}>
            {error}
          </Alert>
        )}

        {eventData && !loading && (
          <Box>
            {/* Summary Section */}
            {eventData.summary && (
              <Paper 
                elevation={0} 
                sx={{
                  p: 2,
                  bgcolor: 'var(--game-surface-dark)',
                  borderRadius: 'var(--game-radius-sm)',
                }}
              >
                <Typography variant="subtitle2" gutterBottom sx={{ fontWeight: 600 }}>
                  Summary
                </Typography>
                <MarkdownRenderer content={eventData.summary} />
              </Paper>
            )}

            <Divider />

            {/* Key Information */}
            <Box sx={{ p: 2 }}>
              <Grid container spacing={2}>
                <Grid item xs={12} sm={6}>
                  <Typography variant="caption" color="text.secondary">
                    Timestamp
                  </Typography>
                  <Typography variant="body2" sx={{ display: 'flex', alignItems: 'center', gap: 0.5, mt: 0.5 }}>
                    <ScheduleIcon fontSize="small" />
                    {formatTimestamp(eventData.timestamp)}
                  </Typography>
                </Grid>
                {eventData.duration_ms && (
                  <Grid item xs={12} sm={6}>
                    <Typography variant="caption" color="text.secondary">
                      Duration
                    </Typography>
                    <Typography variant="body2" sx={{ mt: 0.5 }}>
                      {formatDuration(eventData.duration_ms)}
                    </Typography>
                  </Grid>
                )}
                {eventData.depth > 0 && (
                  <Grid item xs={12} sm={6}>
                    <Typography variant="caption" color="text.secondary">
                      Depth
                    </Typography>
                    <Typography variant="body2" sx={{ mt: 0.5 }}>
                      Level {eventData.depth} (branch event)
                    </Typography>
                  </Grid>
                )}
                
                {/* Action Points Section */}
                {(eventData.metadata?.action_point_cost !== undefined || 
                  eventData.metadata?.exempt !== undefined) && (
                  <Grid item xs={12}>
                    <Paper
                      elevation={0}
                      sx={{
                        p: 1.5,
                        bgcolor: eventData.metadata?.exempt 
                          ? alpha('#9e9e9e', 0.1)
                          : alpha(color, 0.08),
                        borderRadius: 1,
                        border: `1px solid ${eventData.metadata?.exempt 
                          ? alpha('#9e9e9e', 0.3)
                          : alpha(color, 0.2)}`,
                      }}
                    >
                      <Typography 
                        variant="caption" 
                        color="text.secondary" 
                        sx={{ display: 'block', mb: 0.5 }}
                      >
                        Action Points
                      </Typography>
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                        {eventData.metadata?.exempt ? (
                          <>
                            <GameChip
                              label="Exempt"
                              size="small"
                              sx={{
                                bgcolor: alpha('#9e9e9e', 0.2),
                                color: '#757575',
                                fontWeight: 600,
                                textDecoration: 'line-through',
                              }}
                            />
                            <Typography variant="body2" color="text.secondary">
                              {eventData.metadata?.exempt_reason || 'User-initiated action'}
                            </Typography>
                          </>
                        ) : (
                          <>
                            <GameChip
                              label={`-${eventData.metadata?.action_point_cost || 0} AP`}
                              size="small"
                              sx={{
                                bgcolor: alpha(color, 0.2),
                                color: color,
                                fontWeight: 600,
                              }}
                            />
                            <Typography variant="body2" color="text.secondary">
                              {(eventData.metadata?.action_point_cost || 0) > 0 
                                ? `Charged ${eventData.metadata?.action_point_cost} action point${
                                    eventData.metadata?.action_point_cost !== 1 ? 's' : ''
                                  }`
                                : 'No action points charged'}
                            </Typography>
                          </>
                        )}
                      </Box>
                      {eventData.metadata?.remaining_quota !== undefined && (
                        <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5, display: 'block' }}>
                          Agent's remaining quota: {eventData.metadata.remaining_quota} points
                        </Typography>
                      )}
                    </Paper>
                  </Grid>
                )}
              </Grid>
            </Box>

            <Divider />

            {/* Related Links */}
            {relatedLinks.length > 0 && (
              <>
                <Box sx={{ p: 2 }}>
                  <Typography variant="subtitle2" gutterBottom sx={{ fontWeight: 600, mb: 1 }}>
                    Related Objects
                  </Typography>
                  <Stack spacing={2}>
                    {relatedLinks.map((link, idx) => (
                      <Link
                        key={idx}
                        component="button"
                        variant="body2"
                        onClick={() => {
                          handleClose();
                          navigate(link.path);
                        }}
                        sx={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: 1,
                          textAlign: 'left',
                          cursor: 'pointer',
                          color: 'var(--game-primary)',
                          fontWeight: 600,
                          '&:hover': {
                            textDecoration: 'underline',
                            color: 'var(--game-secondary)',
                          },
                        }}
                      >
                        {link.icon}
                        {link.label}
                        <OpenInNewIcon fontSize="small" sx={{ ml: 'auto' }} />
                      </Link>
                    ))}
                  </Stack>
                </Box>
                <Divider />
              </>
            )}

            {/* Metadata */}
            {eventData.metadata && Object.keys(eventData.metadata).length > 0 && (
              <GameAccordion compat defaultExpanded={false}>
                <AccordionSummary expandIcon={<ExpandMoreIcon />}>
                  <Typography variant="subtitle2" sx={{ fontWeight: 600 }}>
                    Metadata
                  </Typography>
                </AccordionSummary>
                <AccordionDetails>
                  <Box
                    component="pre"
                    sx={{
                      bgcolor: 'var(--game-surface-dark)',
                      color: 'var(--game-text-primary)',
                      p: 2,
                      borderRadius: 'var(--game-radius-sm)',
                      overflow: 'auto',
                      maxHeight: 300,
                      fontSize: '0.75rem',
                      fontFamily: 'var(--game-font-body), monospace',
                      border: (theme) => `1px solid ${theme.palette.divider}`,
                    }}
                  >
                    {JSON.stringify(eventData.metadata, null, 2)}
                  </Box>
                </AccordionDetails>
              </GameAccordion>
            )}

            {/* Agent Snapshot */}
            {eventData.agent_snapshot && (
              <GameAccordion compat defaultExpanded={false}>
                <AccordionSummary expandIcon={<ExpandMoreIcon />}>
                  <Typography variant="subtitle2" sx={{ fontWeight: 600 }}>
                    Agent State Snapshot
                  </Typography>
                </AccordionSummary>
                <AccordionDetails>
                  <Box sx={{ p: 1 }}>
                    {eventData.agent_snapshot.status && (
                      <Box sx={{ mb: 2 }}>
                        <Typography variant="caption" color="text.secondary">
                          Status
                        </Typography>
                        <GameChip
                          label={eventData.agent_snapshot.status}
                          size="small"
                          sx={{ ml: 1 }}
                        />
                      </Box>
                    )}
                    {eventData.agent_snapshot.tools && (
                      <Box sx={{ mb: 2 }}>
                        <Typography variant="caption" color="text.secondary" display="block" gutterBottom>
                          Available Tools ({eventData.agent_snapshot.tools?.length || 0})
                        </Typography>
                        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                          {eventData.agent_snapshot.tools?.slice(0, 10).map((tool: string, idx: number) => (
                            <GameChip key={idx} label={tool} size="small" variant="outlined" />
                          ))}
                          {(eventData.agent_snapshot.tools?.length || 0) > 10 && (
                            <GameChip
                              label={`+${(eventData.agent_snapshot.tools?.length || 0) - 10} more`}
                              size="small"
                              variant="outlined"
                            />
                          )}
                        </Box>
                      </Box>
                    )}
                    {eventData.agent_snapshot.capabilities && (
                      <Box sx={{ mb: 2 }}>
                        <Typography variant="caption" color="text.secondary" display="block" gutterBottom>
                          Capabilities
                        </Typography>
                        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                          {Object.keys(eventData.agent_snapshot.capabilities || {}).map((cap) => (
                            <GameChip key={cap} label={cap} size="small" color="primary" variant="outlined" />
                          ))}
                        </Box>
                      </Box>
                    )}
                    <Box
                      component="pre"
                      sx={{
                        bgcolor: 'var(--game-surface-dark)',
                        color: 'var(--game-text-primary)',
                        p: 2,
                        borderRadius: 'var(--game-radius-sm)',
                        overflow: 'auto',
                        maxHeight: 300,
                        fontSize: '0.75rem',
                        fontFamily: 'var(--game-font-body), monospace',
                        border: '1px solid var(--game-border-subtle)',
                      }}
                    >
                      {JSON.stringify(eventData.agent_snapshot, null, 2)}
                    </Box>
                  </Box>
                </AccordionDetails>
              </GameAccordion>
            )}

            {/* Tracing Information */}
            {(eventData.trace_id || eventData.span_id) && (
              <GameAccordion compat defaultExpanded={false}>
                <AccordionSummary expandIcon={<ExpandMoreIcon />}>
                  <Typography variant="subtitle2" sx={{ fontWeight: 600 }}>
                    Tracing
                  </Typography>
                </AccordionSummary>
                <AccordionDetails>
                  <Grid container spacing={2}>
                    {eventData.trace_id && (
                      <Grid item xs={12} sm={6}>
                        <Typography variant="caption" color="text.secondary">
                          Trace ID
                        </Typography>
                        <Typography variant="body2" sx={{ fontFamily: 'monospace', mt: 0.5 }}>
                          {eventData.trace_id}
                        </Typography>
                      </Grid>
                    )}
                    {eventData.span_id && (
                      <Grid item xs={12} sm={6}>
                        <Typography variant="caption" color="text.secondary">
                          Span ID
                        </Typography>
                        <Typography variant="body2" sx={{ fontFamily: 'monospace', mt: 0.5 }}>
                          {eventData.span_id}
                        </Typography>
                      </Grid>
                    )}
                  </Grid>
                </AccordionDetails>
              </GameAccordion>
            )}
          </Box>
        )}
      </DialogContent>

      <DialogActions sx={{ px: 2, py: 1 }}>
        <Button onClick={handleClose}>Close</Button>
        {eventData?.trace_id && (
          <Button
            variant="outlined"
            onClick={() => {
              handleClose();
              navigate(`/ecosystem/${ecosystemSlug}/logs?trace=${eventData.trace_id}`);
            }}
            startIcon={<LinkIcon />}
          >
            View Logs
          </Button>
        )}
      </DialogActions>
    </GameDialog>
  );
}

