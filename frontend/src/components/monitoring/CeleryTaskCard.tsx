import React, { useState } from 'react'
import RevokedIcon from '@mui/icons-material/Block'
import EcosystemIcon from '@mui/icons-material/Business'
import SuccessIcon from '@mui/icons-material/CheckCircle'
import WorkerIcon from '@mui/icons-material/Computer'
import ErrorIcon from '@mui/icons-material/Error'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import PendingIcon from '@mui/icons-material/HourglassEmpty'
import DocumentIcon from '@mui/icons-material/InsertDriveFile'
import AgentIcon from '@mui/icons-material/Person'
import StartedIcon from '@mui/icons-material/PlayArrow'
import RetryIcon from '@mui/icons-material/Refresh'
import ScheduleIcon from '@mui/icons-material/Schedule'
import TimerIcon from '@mui/icons-material/Timer'
import {
  Box,
  Card,
  CardContent,
  Collapse,
  Grid,
  IconButton,
  LinearProgress,
  Link as MuiLink,
  Typography,
  alpha,
  useTheme
} from '@mui/material'
import { GameChip, GameTooltip } from '../game'
/**
 * Celery Task Card Component
 * 
 * Displays a Celery task with status, duration, and expandable details.
 * Supports both light and dark themes.
 */

interface CeleryTask {
  uuid: string;
  name: string;
  state: string;
  received?: number;
  started?: number;
  succeeded?: number;
  failed?: number;
  retries?: number;
  runtime?: number;
  worker?: string;
  routing_key?: string;
  ecosystem_id?: number;
  content_id?: number;
  task_id?: string;
  result?: any;
  exception?: string;
  traceback?: string;
  args?: any[];
  kwargs?: any;
  // NEW: Enriched fields from backend
  ecosystem_name?: string;
  ecosystem_slug?: string;
  document_filename?: string;
  document_type?: string;
  document_size?: number;
  document_url?: string;
  agent_name?: string;
  agent_slug?: string;
  task_description?: string;
  task_action_type?: string;
  estimated_progress?: number;
  estimated_remaining?: number;
  // Additional enriched fields
  task_type?: string;
  task_category?: string;
  scheduled_task_id?: string;
  target_agent_id?: number;
  target_agent_name?: string;
  conversation_type?: string;
}

interface CeleryTaskCardProps {
  task: CeleryTask;
  isSuperuser: boolean;
}

export default function CeleryTaskCard({ task, isSuperuser }: CeleryTaskCardProps) {
  const [expanded, setExpanded] = useState(false);

  const getStateColor = (state: string): 'success' | 'error' | 'warning' | 'info' | 'default' => {
    switch (state) {
      case 'SUCCESS': return 'success';
      case 'FAILURE': return 'error';
      case 'PENDING': return 'warning';
      case 'STARTED': return 'info';
      case 'REVOKED': return 'default';
      case 'RETRY': return 'warning';
      default: return 'default';
    }
  };

  const getStateIcon = (state: string) => {
    switch (state) {
      case 'SUCCESS': return <SuccessIcon fontSize="small" />;
      case 'FAILURE': return <ErrorIcon fontSize="small" />;
      case 'PENDING': return <PendingIcon fontSize="small" />;
      case 'STARTED': return <StartedIcon fontSize="small" />;
      case 'REVOKED': return <RevokedIcon fontSize="small" />;
      case 'RETRY': return <RetryIcon fontSize="small" />;
      default: return <PendingIcon fontSize="small" />;
    }
  };

  // Theme-aware code block background (now CSS-var driven; preset switches automatically)
  const codeBlockBg = 'var(--game-surface-dark)';
  const errorBlockBg = 'var(--game-danger-glow)';

  const getTaskDisplayName = (): string => {
    const celeryTaskName = task.name || '';
    const parts = celeryTaskName.split('.');
    const baseName = parts[parts.length - 1];
    
    // For execute_scheduled_task, use the enriched task info
    if (baseName === 'execute_scheduled_task') {
      // Build from enriched task type/category
      if (task.task_type) {
        const typeLabels: Record<string, string> = {
          'agent_check_in': 'Agent Check-In',
          'agent': 'Agent Task',
          'system': 'System Task',
          'analytics_collection': 'Analytics Collection',
          'dashboard_snapshot_generation': 'Dashboard Snapshot',
          'rag': 'RAG Processing',
          'memory_consolidation': 'Memory Consolidation',
        };
        
        let label = typeLabels[task.task_type] || task.task_type.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase());
        
        // Add target agent if available
        if (task.target_agent_name || task.agent_name) {
          label += `: ${task.target_agent_name || task.agent_name}`;
        }
        
        return label;
      }
      
      // Fallback to task description
      if (task.task_description) {
        return task.task_description.length > 50 
          ? task.task_description.substring(0, 47) + '...'
          : task.task_description;
      }
      
      return 'Scheduled Task';
    }
    
    // Known Celery task mappings
    if (baseName.includes('process_document_for_rag')) return 'RAG: Document Processing';
    if (baseName.includes('summarize_document')) return 'Summary: Document';
    if (baseName.includes('summarize_conversation')) return 'Summary: Conversation';
    if (baseName.includes('send_email')) return 'Email: Send';
    if (baseName.includes('poll_inbound_emails')) return 'Email: Poll Inbound';
    if (baseName.includes('extract_memories')) return 'Memory: Extraction';
    if (baseName.includes('consolidate_memories')) return 'Memory: Consolidation';
    if (baseName.includes('generate_dashboard_snapshot')) return 'Dashboard: Snapshot';
    if (baseName.includes('check_and_execute_due_tasks')) return 'Task Scheduler: Check Due';
    if (baseName.includes('sync_agent_checkin_tasks')) return 'Agent: Sync Check-Ins';
    if (baseName.includes('aggregate_timeline_events')) return 'Timeline: Aggregate Events';
    if (baseName.includes('decay_agent_memories')) return 'Memory: Decay Old';
    if (baseName.includes('prune_decayed_memories')) return 'Memory: Prune';
    
    return baseName.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase());
  };

  const formatDuration = (ms?: number): string => {
    if (!ms) return 'N/A';
    if (ms < 1000) return `${ms.toFixed(0)}ms`;
    if (ms < 60000) return `${(ms / 1000).toFixed(1)}s`;
    return `${(ms / 60000).toFixed(1)}m`;
  };

  const formatTimestamp = (timestamp?: number): string => {
    if (!timestamp) return 'N/A';
    const date = new Date(timestamp * 1000);
    const now = new Date();
    const diff = now.getTime() - date.getTime();
    
    if (diff < 60000) return `${Math.floor(diff / 1000)}s ago`;
    if (diff < 3600000) return `${Math.floor(diff / 60000)}m ago`;
    if (diff < 86400000) return `${Math.floor(diff / 3600000)}h ago`;
    return date.toLocaleString();
  };

  const getQueueName = (routing_key?: string): string => {
    if (!routing_key) return 'Unknown';
    if (routing_key.includes('high_priority')) return 'High Priority';
    if (routing_key.includes('low_priority')) return 'Low Priority';
    return 'Default';
  };

  return (
    <Card
      sx={{
        mb: 1.5,
        borderLeft: 4,
        borderColor: `${getStateColor(task.state)}.main`,
        bgcolor: 'var(--game-surface-medium)',
        backgroundImage: 'none',
        '&:hover': {
          boxShadow: '0 4px 20px rgba(0, 0, 0, 0.5)',
          bgcolor: 'var(--game-surface-light)',
        },
        transition: 'all 0.2s ease-in-out'
      }}
    >
      <CardContent sx={{ py: 2, px: 2.5, '&:last-child': { pb: 2 } }}>
        {/* Header Row: State + Name + Duration */}
        <Box display="flex" alignItems="flex-start" justifyContent="space-between" gap={2}>
          <Box flex={1} minWidth={0}>
            {/* Primary Row: Status Chip + Task Name */}
            <Box display="flex" alignItems="center" gap={1.5} mb={1} flexWrap="wrap">
              <GameChip
                icon={getStateIcon(task.state)}
                label={task.state}
                color={getStateColor(task.state)}
                size="small"
                sx={{ fontWeight: 600, minWidth: 90 }}
              />
              <Typography variant="subtitle1" fontWeight="bold" sx={{ flex: 1, minWidth: 0 }}>
                {getTaskDisplayName()}
              </Typography>
              {task.retries && task.retries > 0 && (
                <GameChip label={`Retry ${task.retries}`} size="small" color="warning" />
              )}
            </Box>
            
            {/* Task Description */}
            {task.task_description && (
              <Typography 
                variant="body2" 
                color="text.secondary" 
                sx={{ 
                  mb: 1.5, 
                  pl: 0.5,
                  borderLeft: 2,
                  borderColor: 'divider',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                  maxWidth: '100%'
                }}
              >
                {task.task_description}
              </Typography>
            )}
            
            {/* Document/Entity Info */}
            {task.document_filename && (
              <Box display="flex" alignItems="center" gap={1} mb={1.5} sx={{ 
                p: 1, 
                borderRadius: 1, 
                bgcolor: codeBlockBg 
              }}>
                <DocumentIcon fontSize="small" color="primary" />
                <Box flex={1} minWidth={0}>
                  <MuiLink
                    href={task.document_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    variant="body2"
                    sx={{ 
                      textDecoration: 'none', 
                      '&:hover': { textDecoration: 'underline' },
                      display: 'block',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap'
                    }}
                  >
                    {task.document_filename}
                  </MuiLink>
                  {task.document_type && (
                    <Typography variant="caption" color="text.secondary">
                      {task.document_type.toUpperCase()}
                      {task.document_size && ` • ${(task.document_size / 1024).toFixed(1)} KB`}
                    </Typography>
                  )}
                </Box>
              </Box>
            )}
            
            {/* Progress Bar for STARTED tasks */}
            {task.state === 'STARTED' && task.estimated_progress !== undefined && (
              <Box sx={{ mb: 1.5 }}>
                <Box display="flex" justifyContent="space-between" alignItems="center" mb={0.5}>
                  <Typography variant="caption" color="text.secondary">
                    Progress: {task.estimated_progress}%
                  </Typography>
                  {task.estimated_remaining !== undefined && task.estimated_remaining > 0 && (
                    <Typography variant="caption" color="text.secondary">
                      ~{task.estimated_remaining}s remaining
                    </Typography>
                  )}
                </Box>
                <LinearProgress 
                  variant="determinate" 
                  value={task.estimated_progress} 
                  sx={{ height: 6, borderRadius: 3 }}
                />
              </Box>
            )}
            
            {/* Info Chips Row */}
            <Box display="flex" flexWrap="wrap" gap={0.75}>
              {/* Timing Info */}
              {task.started && (
                <GameTooltip title="Started">
                  <GameChip 
                    icon={<ScheduleIcon sx={{ fontSize: '0.9rem' }} />}
                    label={formatTimestamp(task.started)}
                    size="small" 
                    variant="outlined"
                    sx={{ height: 24, '& .MuiChip-label': { fontSize: '0.75rem' } }}
                  />
                </GameTooltip>
              )}
              
              {task.runtime && (
                <GameTooltip title="Duration">
                  <GameChip 
                    icon={<TimerIcon sx={{ fontSize: '0.9rem' }} />}
                    label={formatDuration(task.runtime * 1000)}
                    size="small" 
                    variant="outlined"
                    color={task.runtime > 120 ? 'warning' : 'default'}
                    sx={{ height: 24, '& .MuiChip-label': { fontSize: '0.75rem' } }}
                  />
                </GameTooltip>
              )}
              
              {/* Ecosystem */}
              {task.ecosystem_name && (
                <GameTooltip title="Ecosystem">
                  <GameChip 
                    icon={<EcosystemIcon sx={{ fontSize: '0.9rem' }} />}
                    label={task.ecosystem_name} 
                    size="small" 
                    variant="outlined"
                    color="primary"
                    sx={{ height: 24, '& .MuiChip-label': { fontSize: '0.75rem' } }}
                  />
                </GameTooltip>
              )}
              
              {/* Agent */}
              {(task.agent_name || task.target_agent_name) && (
                <GameTooltip title="Agent">
                  <GameChip 
                    icon={<AgentIcon sx={{ fontSize: '0.9rem' }} />}
                    label={task.agent_name || task.target_agent_name} 
                    size="small" 
                    variant="outlined"
                    color="secondary"
                    sx={{ height: 24, '& .MuiChip-label': { fontSize: '0.75rem' } }}
                  />
                </GameTooltip>
              )}
              
              {/* Worker */}
              {task.worker && (
                <GameTooltip title="Worker">
                  <GameChip 
                    icon={<WorkerIcon sx={{ fontSize: '0.9rem' }} />}
                    label={task.worker.split('@')[0]} 
                    size="small" 
                    variant="outlined"
                    sx={{ height: 24, '& .MuiChip-label': { fontSize: '0.75rem' } }}
                  />
                </GameTooltip>
              )}
              
              {/* Queue Priority */}
              {task.routing_key && (
                <GameTooltip title="Queue Priority">
                  <GameChip 
                    label={getQueueName(task.routing_key)} 
                    size="small" 
                    variant={getQueueName(task.routing_key) === 'High Priority' ? 'filled' : 'outlined'}
                    color={getQueueName(task.routing_key) === 'High Priority' ? 'error' : 'default'}
                    sx={{ height: 24, '& .MuiChip-label': { fontSize: '0.75rem' } }}
                  />
                </GameTooltip>
              )}
              
              {/* Task Type/Category */}
              {task.task_type && (
                <GameChip 
                  label={task.task_type.replace(/_/g, ' ')} 
                  size="small" 
                  variant="outlined"
                  color="info"
                  sx={{ height: 24, '& .MuiChip-label': { fontSize: '0.75rem', textTransform: 'capitalize' } }}
                />
              )}
              
              {task.conversation_type && (
                <GameChip 
                  label={task.conversation_type.replace(/-/g, ' ')} 
                  size="small" 
                  variant="outlined"
                  color="info"
                  sx={{ height: 24, '& .MuiChip-label': { fontSize: '0.75rem', textTransform: 'capitalize' } }}
                />
              )}
            </Box>
          </Box>
          
          <IconButton
            size="small"
            onClick={() => setExpanded(!expanded)}
            sx={{
              transform: expanded ? 'rotate(180deg)' : 'rotate(0deg)',
              transition: 'transform 0.2s',
              mt: 0.5
            }}
          >
            <ExpandMoreIcon />
          </IconButton>
        </Box>

        <Collapse in={expanded} timeout="auto" unmountOnExit>
          <Box mt={2} pt={2} borderTop={1} borderColor="divider">
            {/* Metadata Grid */}
            <Grid container spacing={2} sx={{ mb: 2 }}>
              <Grid item xs={12} sm={6}>
                <Typography variant="caption" color="text.secondary" display="block">
                  Celery Task ID
                </Typography>
                <Typography 
                  variant="body2" 
                  sx={{ 
                    fontFamily: 'monospace', 
                    fontSize: '0.8rem',
                    wordBreak: 'break-all'
                  }}
                >
                  {task.uuid}
                </Typography>
              </Grid>
              
              {task.scheduled_task_id && (
                <Grid item xs={12} sm={6}>
                  <Typography variant="caption" color="text.secondary" display="block">
                    Scheduled Task ID
                  </Typography>
                  <Typography 
                    variant="body2" 
                    sx={{ 
                      fontFamily: 'monospace', 
                      fontSize: '0.8rem',
                      wordBreak: 'break-all'
                    }}
                  >
                    {task.scheduled_task_id}
                  </Typography>
                </Grid>
              )}
              
              {task.worker && (
                <Grid item xs={12} sm={6}>
                  <Typography variant="caption" color="text.secondary" display="block">
                    Worker
                  </Typography>
                  <Typography variant="body2">
                    {task.worker}
                  </Typography>
                </Grid>
              )}
              
              {task.task_type && (
                <Grid item xs={6} sm={3}>
                  <Typography variant="caption" color="text.secondary" display="block">
                    Type
                  </Typography>
                  <Typography variant="body2" sx={{ textTransform: 'capitalize' }}>
                    {task.task_type.replace(/_/g, ' ')}
                  </Typography>
                </Grid>
              )}
              
              {task.task_category && (
                <Grid item xs={6} sm={3}>
                  <Typography variant="caption" color="text.secondary" display="block">
                    Category
                  </Typography>
                  <Typography variant="body2" sx={{ textTransform: 'capitalize' }}>
                    {task.task_category.replace(/_/g, ' ')}
                  </Typography>
                </Grid>
              )}
              
              {task.task_action_type && (
                <Grid item xs={6} sm={3}>
                  <Typography variant="caption" color="text.secondary" display="block">
                    Action
                  </Typography>
                  <Typography variant="body2" sx={{ textTransform: 'capitalize' }}>
                    {task.task_action_type.replace(/_/g, ' ')}
                  </Typography>
                </Grid>
              )}
              
              {task.received && (
                <Grid item xs={6} sm={3}>
                  <Typography variant="caption" color="text.secondary" display="block">
                    Received
                  </Typography>
                  <Typography variant="body2">
                    {new Date(task.received * 1000).toLocaleTimeString()}
                  </Typography>
                </Grid>
              )}
              
              {task.succeeded && (
                <Grid item xs={6} sm={3}>
                  <Typography variant="caption" color="text.secondary" display="block">
                    Succeeded
                  </Typography>
                  <Typography variant="body2" color="success.main">
                    {new Date(task.succeeded * 1000).toLocaleTimeString()}
                  </Typography>
                </Grid>
              )}
              
              {task.failed && (
                <Grid item xs={6} sm={3}>
                  <Typography variant="caption" color="text.secondary" display="block">
                    Failed
                  </Typography>
                  <Typography variant="body2" color="error.main">
                    {new Date(task.failed * 1000).toLocaleTimeString()}
                  </Typography>
                </Grid>
              )}
            </Grid>
            
            {/* Result Section */}
            {task.result && (
              <Box mb={2}>
                <Typography variant="subtitle2" fontWeight="bold" gutterBottom sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <SuccessIcon fontSize="small" color="success" />
                  Result
                </Typography>
                <Box 
                  component="pre" 
                  sx={{ 
                    p: 1.5, 
                    bgcolor: codeBlockBg, 
                    borderRadius: 1, 
                    fontSize: '0.75rem',
                    overflow: 'auto',
                    maxHeight: 200,
                    border: 1,
                    borderColor: 'divider',
                    fontFamily: 'monospace',
                    whiteSpace: 'pre-wrap',
                    wordBreak: 'break-word'
                  }}
                >
                  {typeof task.result === 'string' 
                    ? task.result 
                    : JSON.stringify(task.result, null, 2)}
                </Box>
              </Box>
            )}
            
            {/* Error Section */}
            {task.exception && (
              <Box mb={2}>
                <Typography variant="subtitle2" fontWeight="bold" color="error" gutterBottom sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <ErrorIcon fontSize="small" />
                  Error
                </Typography>
                <Box 
                  component="pre" 
                  sx={{ 
                    p: 1.5, 
                    bgcolor: errorBlockBg, 
                    borderRadius: 1, 
                    fontSize: '0.75rem',
                    overflow: 'auto',
                    maxHeight: 200,
                    border: 1,
                    borderColor: 'error.main',
                    fontFamily: 'monospace',
                    whiteSpace: 'pre-wrap',
                    wordBreak: 'break-word',
                    color: 'var(--game-danger)'
                  }}
                >
                  {task.exception}
                </Box>
              </Box>
            )}
            
            {/* Traceback (Superuser only) */}
            {isSuperuser && task.traceback && (
              <Box mb={2}>
                <Typography variant="subtitle2" fontWeight="bold" color="error" gutterBottom>
                  Traceback
                </Typography>
                <Box 
                  component="pre" 
                  sx={{ 
                    p: 1.5, 
                    bgcolor: codeBlockBg, 
                    borderRadius: 1, 
                    fontSize: '0.65rem',
                    overflow: 'auto',
                    maxHeight: 300,
                    border: 1,
                    borderColor: 'divider',
                    fontFamily: 'monospace',
                    whiteSpace: 'pre-wrap',
                    wordBreak: 'break-word'
                  }}
                >
                  {task.traceback}
                </Box>
              </Box>
            )}
            
            {/* Arguments (Superuser only) */}
            {isSuperuser && (task.kwargs || task.args) && (
              <Box>
                <Typography variant="subtitle2" fontWeight="bold" gutterBottom>
                  Arguments
                </Typography>
                <Box 
                  component="pre" 
                  sx={{ 
                    p: 1.5, 
                    bgcolor: codeBlockBg, 
                    borderRadius: 1, 
                    fontSize: '0.75rem',
                    overflow: 'auto',
                    maxHeight: 200,
                    border: 1,
                    borderColor: 'divider',
                    fontFamily: 'monospace',
                    whiteSpace: 'pre-wrap',
                    wordBreak: 'break-word'
                  }}
                >
                  {task.args && task.args.length > 0 && (
                    <>args: {JSON.stringify(task.args, null, 2)}{'\n'}</>
                  )}
                  {task.kwargs && Object.keys(task.kwargs).length > 0 && (
                    <>kwargs: {JSON.stringify(task.kwargs, null, 2)}</>
                  )}
                </Box>
              </Box>
            )}
          </Box>
        </Collapse>
      </CardContent>
    </Card>
  );
}

