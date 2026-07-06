import React, { useEffect, useState } from 'react'
import BackIcon from '@mui/icons-material/ArrowBack'
import SuccessIcon from '@mui/icons-material/CheckCircle'
import DeleteIcon from '@mui/icons-material/Delete'
import ErrorIcon from '@mui/icons-material/Error'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import InfoIcon from '@mui/icons-material/Info'
import PausedIcon from '@mui/icons-material/Pause'
import PlayIcon from '@mui/icons-material/PlayArrow'
import RefreshIcon from '@mui/icons-material/Refresh'
import PendingIcon from '@mui/icons-material/Schedule'
import {
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CircularProgress,
  Divider,
  Grid,
  IconButton,
  Paper,
  Typography
} from '@mui/material'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import { AuthenticatedSectionCard } from '../components/authenticated'
import { DiscoveryPageHeader } from '../components/common'
import { useEcosystem } from '../components/EcosystemProvider'
import { GameAccordion, GameChip, GameDataTable, GameTooltip } from '../components/game'

// Reusable label/value row for the property tables in this page.
// Replaces the previous `<Table><TableBody><TableRow><TableCell>...` pattern
// — those weren't actually data tables, just two-column key/value layouts
// where the cells inherited the legacy MUI palette and rendered black-on-dark.
function KvRow({ label, value }: { label: React.ReactNode; value: React.ReactNode }) {
  return (
    <>
      <Typography
        variant="body2"
        component="div"
        sx={{ fontWeight: 'bold', color: 'var(--game-text-primary)' }}
      >
        {label}
      </Typography>
      <Typography variant="body2" component="div" sx={{ color: 'var(--game-text-primary)' }}>
        {value}
      </Typography>
    </>
  )
}

function KvGrid({ children }: { children: React.ReactNode }) {
  return (
    <Box
      sx={{
        display: 'grid',
        gridTemplateColumns: '40% 1fr',
        rowGap: 1,
        columnGap: 2,
        alignItems: 'start',
      }}
    >
      {children}
    </Box>
  )
}

interface Task {
  task_id: string;
  task_type: string;
  name: string;  // Human-readable task name (auto-generated)
  description?: string;  // Original description from database
  category: string;
  action_type?: string;
  status: string;
  priority: string;
  ecosystem_id?: number;
  ecosystem_name?: string;  // Human-readable ecosystem name
  created_by_user_id?: number;
  created_by_agent_id?: number;
  created_by_agent_name?: string;  // Human-readable agent name
  assigned_to_user_id?: number;
  assigned_to_agent_id?: number;
  target_agent_name?: string;  // Human-readable agent name (for assigned_to)
  schedule?: string;
  next_run?: string;
  last_run?: string;
  run_count?: number;  // Computed from execution_history
  function_name?: string;
  function_params?: any;
  scheduled_for?: string;
  overdue_minutes?: number | null;
  backlog_kind?: string | null;
  diagnostic_excerpt?: string | null;
  result?: any;
  error?: string;
  confidence?: number;
  requires_approval?: boolean;
  approved?: boolean;
  is_paused?: boolean;
  created_at: string;
  updated_at?: string;
  input_data?: any;
  output_data?: any;
  last_execution_time_ms?: number;  // Duration of last execution
  retry_count?: number;
  max_retries?: number;
  execution_history?: any[];  // Full execution history
  workflow_id?: string;
  parent_task_id?: string;
  dependencies?: string;
}

export default function TaskDetailPage() {
  const { taskId } = useParams<{ taskId: string }>();
  const navigate = useNavigate();
  const { id: ecosystemId, slug: ecosystemSlug } = useEcosystem();
  
  const [task, setTask] = useState<Task | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionLoading, setActionLoading] = useState(false);

  useEffect(() => {
    loadTask();
  }, [taskId]);

  const loadTask = async () => {
    try {
      setLoading(true);
      setError(null);
      const response = await api.get(`/api/scheduler/tasks/${taskId}`);
      setTask(response.data);
    } catch (err: any) {
      console.error('Error loading task:', err);
      setError(err.response?.data?.detail || err.message || 'Failed to load task');
    } finally {
      setLoading(false);
    }
  };

  const handleRerun = async () => {
    if (!task) return;
    
    try {
      setActionLoading(true);
      setError(null);
      await api.post(`/api/scheduler/tasks/${task.task_id}/trigger`);
      await loadTask();
    } catch (err: any) {
      setError(err.response?.data?.detail || err.message || 'Failed to rerun task');
    } finally {
      setActionLoading(false);
    }
  };

  const handleDelete = async () => {
    if (!task) return;
    
    if (!confirm('Are you sure you want to delete this task? This action cannot be undone.')) {
      return;
    }
    
    try {
      setActionLoading(true);
      setError(null);
      await api.delete(`/api/scheduler/tasks/${task.task_id}`);
      navigate(`/ecosystem/${ecosystemSlug}/tasks`);
    } catch (err: any) {
      setError(err.response?.data?.detail || err.message || 'Failed to delete task');
      setActionLoading(false);
    }
  };

  const getStatusColor = (status: string) => {
    switch (status) {
      case 'completed': return 'success';
      case 'failed': return 'error';
      case 'running': return 'info';
      case 'pending': return 'warning';
      case 'paused': return 'default';
      default: return 'default';
    }
  };

  const getStatusIcon = (status: string) => {
    switch (status) {
      case 'completed': return <SuccessIcon />;
      case 'failed': return <ErrorIcon />;
      case 'running': return <PlayIcon />;
      case 'pending': return <PendingIcon />;
      case 'paused': return <PausedIcon />;
      default: return <InfoIcon />;
    }
  };

  const getPriorityColor = (priority: string) => {
    switch (priority) {
      case 'critical': return 'error';
      case 'high': return 'warning';
      case 'normal': return 'info';
      case 'low': return 'default';
      default: return 'default';
    }
  };

  const formatDate = (dateString?: string) => {
    if (!dateString) return 'N/A';
    try {
      return new Date(dateString).toLocaleString();
    } catch {
      return dateString;
    }
  };

  const formatJSON = (obj: any) => {
    try {
      return JSON.stringify(obj, null, 2);
    } catch {
      return String(obj);
    }
  };

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '400px' }}>
        <CircularProgress />
      </Box>
    );
  }

  if (!task) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error" sx={{ mb: 2 }}>
          Task not found
        </Alert>
        <Alert severity="info" sx={{ mb: 2 }}>
          The task with ID <code style={{ fontFamily: 'monospace', fontSize: '0.85rem' }}>{taskId}</code> could not be found. 
          This may occur if the task was deleted, never fully created, or if the link contains an incorrect ID.
        </Alert>
        <Button
          startIcon={<BackIcon />}
          onClick={() => navigate(-1)}
          sx={{ mr: 2 }}
        >
          Go Back
        </Button>
        <Button
          variant="outlined"
          onClick={() => navigate(`/ecosystem/${ecosystemSlug}/tasks`)}
        >
          View All Tasks
        </Button>
      </Box>
    );
  }

  return (
    <Box sx={{ p: 3 }}>
      <DiscoveryPageHeader
        title={task.name || 'Task Details'}
        description={task.task_id}
        breadcrumbs={[
          { label: 'Tasks', href: `/ecosystem/${ecosystemSlug}/tasks` },
          { label: 'Task Detail' },
        ]}
        actions={
          <Box sx={{ display: 'flex', gap: 1 }}>
            <Button
              variant="outlined"
              startIcon={<BackIcon />}
              onClick={() => navigate(`/ecosystem/${ecosystemSlug}/tasks`)}
            >
              Back
            </Button>
            <Button
              variant="outlined"
              startIcon={<RefreshIcon />}
              onClick={loadTask}
              disabled={actionLoading}
            >
              Refresh
            </Button>
            <Button
              variant="contained"
              startIcon={<PlayIcon />}
              onClick={handleRerun}
              disabled={actionLoading || task.status === 'running'}
            >
              Rerun
            </Button>
            <Button
              variant="outlined"
              color="error"
              startIcon={<DeleteIcon />}
              onClick={handleDelete}
              disabled={actionLoading}
            >
              Delete
            </Button>
          </Box>
        }
      />

      {error && (
        <Alert severity="error" sx={{ mb: 3 }} onClose={() => setError(null)}>
          {error}
        </Alert>
      )}

      {/* Status Overview */}
      <AuthenticatedSectionCard
        title="Status Overview"
        description="Current run state, priority, execution count, and latest runtime signal."
        sx={{ mb: 3 }}
      >
          <Grid container spacing={3}>
            <Grid item xs={12} md={3}>
              <Box sx={{ textAlign: 'center' }}>
                <Box sx={{ mb: 1 }}>
                  {getStatusIcon(task.status)}
                </Box>
                <GameChip
                  label={task.status.toUpperCase()}
                  color={getStatusColor(task.status) as any}
                  size="small"
                />
                <Typography variant="caption" display="block" sx={{ mt: 1 }} color="text.secondary">
                  Status
                </Typography>
              </Box>
            </Grid>
            <Grid item xs={12} md={3}>
              <Box sx={{ textAlign: 'center' }}>
                <GameChip
                  label={task.priority.toUpperCase()}
                  color={getPriorityColor(task.priority) as any}
                  variant="outlined"
                  size="small"
                />
                <Typography variant="caption" display="block" sx={{ mt: 1 }} color="text.secondary">
                  Priority
                </Typography>
              </Box>
            </Grid>
            <Grid item xs={12} md={3}>
              <Box sx={{ textAlign: 'center' }}>
                <Typography variant="h6">
                  {task.run_count !== undefined ? task.run_count : 0}
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  Executions
                </Typography>
                {task.run_count === 0 && task.status === 'completed' && (
                  <GameTooltip title="Task marked as completed but has no recorded executions. This may indicate the task was completed before execution history tracking was implemented, or execution history was cleared.">
                    <InfoIcon sx={{ fontSize: '1rem', color: 'warning.main', mt: 0.5 }} />
                  </GameTooltip>
                )}
              </Box>
            </Grid>
            <Grid item xs={12} md={3}>
              <Box sx={{ textAlign: 'center' }}>
                <Typography variant="h6">
                  {task.last_execution_time_ms ? `${task.last_execution_time_ms}ms` : 'N/A'}
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  Last Duration
                </Typography>
              </Box>
            </Grid>
          </Grid>
      </AuthenticatedSectionCard>

      {/* Task Information */}
      <Grid container spacing={3}>
        {/* Left Column */}
        <Grid item xs={12} md={6}>
          {/* Basic Information */}
          <Paper sx={{ p: 3, mb: 3 }}>
            <Typography variant="h6" gutterBottom>
              Basic Information
            </Typography>
            <Divider sx={{ mb: 2 }} />
            <KvGrid>
              <KvRow
                label="Task ID"
                value={
                  <Box component="span" sx={{ fontFamily: 'monospace', fontSize: '0.875rem' }}>
                    {task.task_id}
                  </Box>
                }
              />
              <KvRow
                label="Task Type"
                value={<GameChip label={task.task_type} size="small" variant="outlined" />}
              />
              <KvRow
                label="Category"
                value={<GameChip label={task.category} size="small" variant="outlined" />}
              />
              <KvRow label="Action Type" value={task.action_type || 'N/A'} />
              <KvRow
                label="Ecosystem"
                value={
                  task.ecosystem_name ||
                  (task.ecosystem_id ? `Ecosystem #${task.ecosystem_id}` : 'System-wide')
                }
              />
              {task.workflow_id && (
                <KvRow
                  label="Workflow ID"
                  value={
                    <Box component="span" sx={{ fontFamily: 'monospace', fontSize: '0.875rem' }}>
                      {task.workflow_id}
                    </Box>
                  }
                />
              )}
              {task.parent_task_id && (
                <KvRow
                  label="Parent Task"
                  value={
                    <Box component="span" sx={{ fontFamily: 'monospace', fontSize: '0.875rem' }}>
                      {task.parent_task_id}
                    </Box>
                  }
                />
              )}
            </KvGrid>
          </Paper>

          {/* Creator & Assignment */}
          <Paper sx={{ p: 3, mb: 3 }}>
            <Typography variant="h6" gutterBottom>
              Creator & Assignment
            </Typography>
            <Divider sx={{ mb: 2 }} />
            <KvGrid>
              <KvRow
                label="Created By"
                value={
                  task.created_by_user_id
                    ? `User ${task.created_by_user_id}`
                    : task.created_by_agent_name ||
                      (task.created_by_agent_id ? `Agent ${task.created_by_agent_id}` : 'System')
                }
              />
              <KvRow
                label="Assigned To"
                value={
                  task.assigned_to_user_id
                    ? `User ${task.assigned_to_user_id}`
                    : task.target_agent_name ||
                      (task.assigned_to_agent_id
                        ? `Agent ${task.assigned_to_agent_id}`
                        : 'Unassigned')
                }
              />
              <KvRow
                label="Requires Approval"
                value={
                  <GameChip
                    label={task.requires_approval ? 'Yes' : 'No'}
                    size="small"
                    color={task.requires_approval ? 'warning' : 'default'}
                  />
                }
              />
              {task.requires_approval && (
                <KvRow
                  label="Approved"
                  value={
                    <GameChip
                      label={task.approved ? 'Approved' : 'Pending'}
                      size="small"
                      color={task.approved ? 'success' : 'warning'}
                    />
                  }
                />
              )}
              <KvRow
                label="Paused"
                value={
                  <GameChip
                    label={task.is_paused ? 'Yes' : 'No'}
                    size="small"
                    color={task.is_paused ? 'warning' : 'default'}
                  />
                }
              />
            </KvGrid>
          </Paper>

          {/* Description - Show if we have meaningful description different from name */}
          {task.description && task.description !== task.name && (
            <Paper sx={{ p: 3, mb: 3 }}>
              <Typography variant="h6" gutterBottom>
                Description
              </Typography>
              <Divider sx={{ mb: 2 }} />
              <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>
                {task.description}
              </Typography>
            </Paper>
          )}

          {(task.backlog_kind || typeof task.overdue_minutes === 'number' || task.diagnostic_excerpt) && (
            <Paper sx={{ p: 3, mb: 3, borderColor: 'warning.main', borderWidth: 1, borderStyle: 'solid' }}>
              <Typography variant="h6" gutterBottom>
                Backlog Diagnostics
              </Typography>
              <Divider sx={{ mb: 2 }} />
              <Grid container spacing={2}>
                <Grid item xs={12} md={4}>
                  <Typography variant="caption" color="text.secondary">Backlog kind</Typography>
                  <Typography variant="body2" sx={{ fontFamily: 'monospace' }}>
                    {task.backlog_kind || 'N/A'}
                  </Typography>
                </Grid>
                <Grid item xs={12} md={4}>
                  <Typography variant="caption" color="text.secondary">Scheduled for</Typography>
                  <Typography variant="body2">{formatDate(task.scheduled_for || task.next_run)}</Typography>
                </Grid>
                <Grid item xs={12} md={4}>
                  <Typography variant="caption" color="text.secondary">Overdue</Typography>
                  <Typography variant="body2">
                    {typeof task.overdue_minutes === 'number' ? `${task.overdue_minutes} minutes` : 'No'}
                  </Typography>
                </Grid>
              </Grid>
              {task.diagnostic_excerpt && (
                <Typography variant="body2" sx={{ mt: 2, whiteSpace: 'pre-wrap' }}>
                  {task.diagnostic_excerpt}
                </Typography>
              )}
            </Paper>
          )}
          
          {/* Task Summary - Always show to provide context */}
          <Paper sx={{ p: 3, mb: 3 }}>
            <Typography variant="h6" gutterBottom>
              What This Task Does
            </Typography>
            <Divider sx={{ mb: 2 }} />
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
              {task.task_type === 'system' && 'This is a system-level scheduled task.'}
              {task.task_type === 'agent' && 'This task was created by an agent.'}
              {task.task_type === 'conversation_analysis' && 'Analyzes a conversation to extract insights, sentiment, and key points.'}
              {task.task_type === 'conversation_summarization' && 'Creates a summary of a conversation for quick reference.'}
              {task.task_type === 'agent_check_in' && 'Periodic self-reflection task where an agent reviews its recent activities.'}
              {task.task_type === 'memory_consolidation' && 'Consolidates and organizes agent memories for better recall.'}
              {task.task_type === 'workflow' && 'Executes a defined workflow sequence.'}
              {!['system', 'agent', 'conversation_analysis', 'conversation_summarization', 'agent_check_in', 'memory_consolidation', 'workflow'].includes(task.task_type) && `Task type: ${task.task_type}`}
            </Typography>
            {task.function_name && (
              <Typography variant="caption" color="text.secondary" sx={{ fontFamily: 'monospace' }}>
                Handler: {task.function_name}
              </Typography>
            )}
          </Paper>
        </Grid>

        {/* Right Column */}
        <Grid item xs={12} md={6}>
          {/* Schedule & Timing */}
          <Paper sx={{ p: 3, mb: 3 }}>
            <Typography variant="h6" gutterBottom>
              Schedule & Timing
            </Typography>
            <Divider sx={{ mb: 2 }} />
            <KvGrid>
              <KvRow
                label="Schedule Type"
                value={
                  <GameChip
                    label={task.schedule ? 'Recurring' : 'One-time'}
                    size="small"
                    variant="outlined"
                  />
                }
              />
              {task.schedule && (
                <KvRow
                  label="Schedule"
                  value={
                    <Box component="span" sx={{ fontFamily: 'monospace', fontSize: '0.875rem' }}>
                      {task.schedule}
                    </Box>
                  }
                />
              )}
              <KvRow label="Next Run" value={formatDate(task.next_run)} />
              <KvRow label="Last Run" value={formatDate(task.last_run)} />
              <KvRow label="Created At" value={formatDate(task.created_at)} />
              <KvRow label="Updated At" value={formatDate(task.updated_at)} />
            </KvGrid>
          </Paper>

          {/* Execution Details */}
          <Paper sx={{ p: 3, mb: 3 }}>
            <Typography variant="h6" gutterBottom>
              Execution Details
            </Typography>
            <Divider sx={{ mb: 2 }} />
            <KvGrid>
              {task.function_name && (
                <KvRow
                  label="Function"
                  value={
                    <Box component="span" sx={{ fontFamily: 'monospace', fontSize: '0.875rem' }}>
                      {task.function_name}
                    </Box>
                  }
                />
              )}
              <KvRow
                label="Retry Count"
                value={`${task.retry_count || 0} / ${task.max_retries || 3}`}
              />
              <KvRow
                label="Confidence"
                value={
                  task.confidence !== undefined && task.confidence !== null
                    ? `${(task.confidence * 100).toFixed(0)}%`
                    : 'N/A'
                }
              />
              {task.dependencies && (
                <KvRow
                  label="Dependencies"
                  value={
                    <Box component="span" sx={{ fontFamily: 'monospace', fontSize: '0.875rem' }}>
                      {task.dependencies}
                    </Box>
                  }
                />
              )}
            </KvGrid>
          </Paper>
        </Grid>
      </Grid>

      {/* Expandable Data Sections */}
      <Box sx={{ mt: 3 }}>
        {/* Input Data */}
        {(task.input_data || task.function_params) && (
          <GameAccordion compat>
            <AccordionSummary expandIcon={<ExpandMoreIcon />}>
              <Typography variant="h6">Input Data / Parameters</Typography>
            </AccordionSummary>
            <AccordionDetails>
              <Paper
                sx={{
                  p: 2,
                  bgcolor: 'grey.900',
                  color: 'grey.100',
                  fontFamily: 'monospace',
                  fontSize: '0.875rem',
                  overflow: 'auto',
                  maxHeight: '400px'
                }}
              >
                <pre style={{ margin: 0 }}>
                  {formatJSON({
                    function_params: task.function_params,
                    input_data: task.input_data,
                  })}
                </pre>
              </Paper>
            </AccordionDetails>
          </GameAccordion>
        )}

        {/* Result */}
        {task.result && (
          <GameAccordion compat>
            <AccordionSummary expandIcon={<ExpandMoreIcon />}>
              <Typography variant="h6">Result</Typography>
            </AccordionSummary>
            <AccordionDetails>
              <Paper
                sx={{
                  p: 2,
                  bgcolor: 'success.dark',
                  color: 'success.contrastText',
                  fontFamily: 'monospace',
                  fontSize: '0.875rem',
                  overflow: 'auto',
                  maxHeight: '400px'
                }}
              >
                <pre style={{ margin: 0 }}>
                  {formatJSON(task.result)}
                </pre>
              </Paper>
            </AccordionDetails>
          </GameAccordion>
        )}

        {/* Output Data */}
        {task.output_data && (
          <GameAccordion compat>
            <AccordionSummary expandIcon={<ExpandMoreIcon />}>
              <Typography variant="h6">Output Data</Typography>
            </AccordionSummary>
            <AccordionDetails>
              <Paper
                sx={{
                  p: 2,
                  bgcolor: 'grey.900',
                  color: 'grey.100',
                  fontFamily: 'monospace',
                  fontSize: '0.875rem',
                  overflow: 'auto',
                  maxHeight: '400px'
                }}
              >
                <pre style={{ margin: 0 }}>
                  {formatJSON(task.output_data)}
                </pre>
              </Paper>
            </AccordionDetails>
          </GameAccordion>
        )}

        {/* Error */}
        {task.error && (
          <GameAccordion compat defaultExpanded={task.status === 'failed'}>
            <AccordionSummary expandIcon={<ExpandMoreIcon />}>
              <Typography variant="h6" color="error">Error</Typography>
            </AccordionSummary>
            <AccordionDetails>
              <Alert severity="error" sx={{ fontFamily: 'monospace', fontSize: '0.875rem' }}>
                {task.error}
              </Alert>
            </AccordionDetails>
          </GameAccordion>
        )}

        {/* Execution History */}
        {task.execution_history && task.execution_history.length > 0 && (
          <GameAccordion compat>
            <AccordionSummary expandIcon={<ExpandMoreIcon />}>
              <Typography variant="h6">Execution History ({task.execution_history.length})</Typography>
            </AccordionSummary>
            <AccordionDetails>
              <GameDataTable
                size="sm"
                data={task.execution_history.map((execution: any, idx: number) => ({
                  ...execution,
                  __idx: idx,
                }))}
                getRowKey={(row: any) => row.__idx}
                columns={[
                  {
                    key: '__idx',
                    label: '#',
                    render: (_v, row: any) => row.__idx + 1,
                  },
                  {
                    key: 'started_at',
                    label: 'Started',
                    render: (_v, row: any) =>
                      row.started_at ? formatDate(row.started_at) : 'N/A',
                  },
                  {
                    key: 'duration_ms',
                    label: 'Duration',
                    render: (_v, row: any) => (
                      <Box component="span" sx={{ fontFamily: 'monospace', fontSize: '0.875rem' }}>
                        {row.duration_ms ? `${row.duration_ms}ms` : 'N/A'}
                      </Box>
                    ),
                  },
                  {
                    key: 'status',
                    label: 'Status',
                    render: (_v, row: any) => (
                      <GameChip
                        label={row.status || 'unknown'}
                        size="small"
                        color={getStatusColor(row.status || 'unknown') as any}
                      />
                    ),
                  },
                  {
                    key: 'details',
                    label: 'Details',
                    render: (_v, row: any) =>
                      row.error ? (
                        <Typography variant="caption" color="error">
                          {row.error.substring(0, 100)}
                          {row.error.length > 100 ? '...' : ''}
                        </Typography>
                      ) : row.result ? (
                        <Typography variant="caption" color="success.main">
                          Success
                        </Typography>
                      ) : (
                        <Typography variant="caption">No details</Typography>
                      ),
                  },
                ]}
              />
            </AccordionDetails>
          </GameAccordion>
        )}
      </Box>
    </Box>
  );
}

