import React, { useEffect, useMemo, useRef, useState } from 'react'
import ClearIcon from '@mui/icons-material/Clear'
import PauseIcon from '@mui/icons-material/Pause'
import PlayIcon from '@mui/icons-material/PlayArrow'
import EventNoteIcon from '@mui/icons-material/EventNote'
import TimelineIcon from '@mui/icons-material/Timeline'
import {
  Alert,
  Badge,
  Box,
  Button,
  Card,
  CardContent,
  FormControl,
  FormControlLabel,
  Grid,
  IconButton,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Switch,
  Tab,
  Tabs,
  Typography
} from '@mui/material'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { AuthenticatedSectionCard } from '../components/authenticated'
import { DiscoveryPageHeader } from '../components/common'
import { useEcosystem } from '../components/EcosystemProvider'
import CeleryTaskCard from '../components/monitoring/CeleryTaskCard'
import LLMHealthPanel from '../components/monitoring/LLMHealthPanel'
import DegradationRecoveryPanel from '../components/monitoring/DegradationRecoveryPanel'
import McpMonitoringPanel from '../components/monitoring/McpMonitoringPanel'
import {
  PlatformHealthSkeleton as SystemHealthSkeleton,
  ResourceSkeleton,
  ThroughputSkeleton
} from '../components/monitoring/MetricsPanelSkeleton'
import ModelCatalogPanel from '../components/monitoring/ModelCatalogPanel'
import MonitoringEventCard from '../components/monitoring/MonitoringEventCard'
import QuotaStatusWidget from '../components/monitoring/QuotaStatusWidget'
import ResourcePanel from '../components/monitoring/ResourcePanel'
import { PlatformHealthPanel as SystemHealthPanel } from '../components/monitoring/SystemHealthPanel'
import ThroughputPanel from '../components/monitoring/ThroughputPanel'
import { TracingPanel } from '../components/monitoring/TracingPanel'
import { PublicAccessMonitoringPanel } from '../components/monitoring/public-access/PublicAccessMonitoringPanel'
import WorkflowsMonitoringPanel from '../components/monitoring/WorkflowsMonitoringPanel'
import { GameChip, GameTooltip } from '../components/game'
/**
 * Real-Time Monitoring Dashboard
 * 
 * Features:
 * - Live event stream with filtering
 * - Scope selector (platform/ecosystem/agent)
 * - Event type filters
 * - Auto-scroll with pause
 * - Event details
 * - Cost tracking widget
 * - Active tasks widget
 */

interface MonitoringEvent {
  event_type: string;
  ecosystem_id: number;
  agent_id: number | null;
  timestamp: string;
  data: any;
}

type PeriodicTaskHealthRow = {
  task_name: string
  schedule_keys: string[]
  last_status: 'success' | 'failure' | null
  last_task_id: string | null
  last_runtime_ms: number | null
  last_success_at: string | null
  last_failure_at: string | null
  last_exception_type: string | null
  last_error: string | null
}

type PeriodicTaskHealthResponse = {
  success: boolean
  table_available: boolean
  beat_task_count: number
  tasks: PeriodicTaskHealthRow[]
}

function toErrorMessage(err: any): string {
  return (
    err?.response?.data?.detail ||
    err?.message ||
    'Request failed'
  );
}

function formatLastUpdated(ts: number | null, nowMs: number): string {
  if (!ts) return 'Never';
  const diffMs = nowMs - ts;
  const sec = Math.floor(diffMs / 1000);
  if (sec < 60) return `${sec}s ago`;
  const min = Math.floor(sec / 60);
  if (min < 60) return `${min}m ago`;
  const hr = Math.floor(min / 60);
  return `${hr}h ago`;
}

function usePolledRequest<T>(
  fetcher: () => Promise<T>,
  deps: any[],
  options: { enabled: boolean; intervalMs: number }
) {
  const { enabled, intervalMs } = options;
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<number | null>(null);

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;

    const run = async (isFirst: boolean) => {
      if (isFirst) setIsLoading(true);
      setError(null);
      try {
        const result = await fetcher();
        if (cancelled) return;
        setData(result);
        setLastUpdatedAt(Date.now());
      } catch (err) {
        if (cancelled) return;
        setError(toErrorMessage(err));
      } finally {
        if (cancelled) return;
        if (isFirst) setIsLoading(false);
      }
    };

    run(true);
    const id = setInterval(() => run(false), intervalMs);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { data, error, isLoading, lastUpdatedAt };
}

export default function MonitoringPage() {
  const { id: ecosystemId, slug: ecosystemSlug, name: ecosystemName, primary_agent_id: primaryAgentId } = useEcosystem();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  // Force relative-time labels ("Xs ago") to tick even when the polled data hasn't refreshed yet.
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);
  
  const [isSuperuser, setIsSuperuser] = useState<boolean>(false);
  // Scope controls apply only to the live event stream (WebSocket). Top metrics are always ecosystem-scoped.
  const [scope, setScope] = useState<'ecosystem' | 'agent' | 'platform'>('ecosystem');
  const [scopeInitialized, setScopeInitialized] = useState(false);
  const [selectedAgentId, setSelectedAgentId] = useState<number | null>(null);
  const [eventTypes, setEventTypes] = useState<string[]>([]);
  const [events, setEvents] = useState<MonitoringEvent[]>([]);
  const [isPaused, setIsPaused] = useState(false);
  const [autoScroll, setAutoScroll] = useState(true);
  const [connectionStatus, setConnectionStatus] = useState<'connecting' | 'connected' | 'disconnected'>('disconnected');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [agents, setAgents] = useState<Array<{id: number, name: string, slug?: string}>>([]);
  
  // Tab state
  const [currentTab, setCurrentTab] = useState<'events' | 'tasks' | 'workers' | 'models' | 'costs' | 'mcp' | 'workflows' | 'tracing' | 'public-access'>('events');

  // Deep-linking support: /monitoring?tab=models|costs|mcp|workflows|tracing|events|tasks|workers
  useEffect(() => {
    const tab = (searchParams.get('tab') || '').toLowerCase();
    const allowed = new Set(['events', 'tasks', 'workers', 'models', 'costs', 'mcp', 'workflows', 'tracing', 'public-access']);
    if (allowed.has(tab) && tab !== currentTab) {
      setCurrentTab(tab as any);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);
  
  // Celery monitoring state
  const [taskFilter, setTaskFilter] = useState<'active' | 'recent'>('active');
  
  // Task filtering state
  const [filterEcosystem, setFilterEcosystem] = useState<number | ''>('');
  const [filterTaskType, setFilterTaskType] = useState<string>('');
  const [filterWorker, setFilterWorker] = useState<string>('');
  const [filterState, setFilterState] = useState<string>('');
  const [ecosystems, setEcosystems] = useState<Array<{id: number, name: string}>>([]);
  const [availableWorkers, setAvailableWorkers] = useState<string[]>([]);
  
  const [throughputHistory, setThroughputHistory] = useState<number[]>([]);
  
  const metricsQuery = usePolledRequest<any>(
    async () => {
      const res = await api.get('/api/celery/metrics', {
        params: {
          time_window: 3600,
          ecosystem_id: ecosystemId,
        },
      });
      return res.data;
    },
    [scopeInitialized, ecosystemId],
    { enabled: scopeInitialized, intervalMs: 10_000 }
  );

  const eventCountsQuery = usePolledRequest<any>(
    async () => {
      const res = await api.get('/api/celery/event-counts', {
        params: {
          time_window: 3600,
          ecosystem_id: ecosystemId,
        },
      });
      return res.data;
    },
    [scopeInitialized, ecosystemId],
    { enabled: scopeInitialized, intervalMs: 10_000 }
  );

  const celeryWorkersQuery = usePolledRequest<any>(
    async () => {
      const res = await api.get('/api/celery/workers');
      return res.data;
    },
    [scopeInitialized],
    { enabled: scopeInitialized, intervalMs: 10_000 }
  );

  const periodicHealthQuery = usePolledRequest<PeriodicTaskHealthResponse>(
    async () => {
      const res = await api.get('/api/celery/periodic-health');
      return res.data;
    },
    [scopeInitialized],
    { enabled: scopeInitialized, intervalMs: 30_000 }
  );

  const queueInfoQuery = usePolledRequest<any>(
    async () => {
      const res = await api.get('/api/celery/queues');
      return res.data;
    },
    [scopeInitialized, currentTab],
    { enabled: scopeInitialized && currentTab === 'workers', intervalMs: 10_000 }
  );

  const workerActivityQuery = usePolledRequest<any>(
    async () => {
      const res = await api.get('/api/celery/workers/activity');
      return res.data;
    },
    [scopeInitialized, isSuperuser, currentTab],
    { enabled: scopeInitialized && isSuperuser && currentTab === 'workers', intervalMs: 10_000 }
  );

  const celeryTasksQuery = usePolledRequest<any>(
    async () => {
      const endpoint = taskFilter === 'active' ? '/api/celery/tasks/active' : '/api/celery/tasks/recent';
      const params = new URLSearchParams();
      if (isSuperuser && filterEcosystem) params.append('ecosystem_id', filterEcosystem.toString());
      if (filterTaskType) params.append('task_type', filterTaskType);
      if (filterWorker) params.append('worker', filterWorker);
      if (taskFilter === 'recent' && filterState) params.append('state', filterState);
      const url = params.toString() ? `${endpoint}?${params.toString()}` : endpoint;
      const res = await api.get(url);
      return res.data;
    },
    [scopeInitialized, currentTab, taskFilter, filterEcosystem, filterTaskType, filterWorker, filterState, isSuperuser],
    { enabled: scopeInitialized && currentTab === 'tasks', intervalMs: 10_000 }
  );

  const metricsData = metricsQuery.data;
  const eventCounts = eventCountsQuery.data;
  const celeryWorkers = celeryWorkersQuery.data;
  const periodicHealth = periodicHealthQuery.data;
  const queueInfo = queueInfoQuery.data;
  const workerActivity = workerActivityQuery.data;
  const celeryTasks = celeryTasksQuery.data?.tasks || [];
  const celeryLoading =
    celeryWorkersQuery.isLoading ||
    (currentTab === 'tasks' && celeryTasksQuery.isLoading) ||
    (currentTab === 'workers' && (queueInfoQuery.isLoading || (isSuperuser && workerActivityQuery.isLoading)));

  const agentsById = useMemo(() => {
    const map: Record<number, { name: string; slug?: string }> = {};
    for (const a of agents) {
      if (typeof a?.id === 'number') {
        map[a.id] = { name: a.name, slug: (a as any).slug };
      }
    }
    return map;
  }, [agents]);
  
  const wsRef = useRef<WebSocket | null>(null);
  const eventListRef = useRef<HTMLDivElement>(null);
  const isPausedRef = useRef(isPaused); // Use ref to avoid WebSocket reconnect on pause
  
  // Update ref when isPaused changes
  useEffect(() => {
    isPausedRef.current = isPaused;
  }, [isPaused]);
  
  // Check if user is superuser (before WebSocket connects)
  useEffect(() => {
    const checkSuperuser = async () => {
      try {
        const response = await api.get('/api/auth/me');
        const userData = response.data;
        setIsSuperuser(userData.is_superuser || false);
      } catch (error) {
        console.error('Failed to check superuser status:', error);
      } finally {
        // Mark scope as initialized (allows WebSocket to connect)
        setScopeInitialized(true);
      }
    };
    
    checkSuperuser();
  }, []);
  
  // Load agents for filter dropdown and event enrichment
  useEffect(() => {
    const loadAgents = async () => {
      try {
        // Use api client for proper authentication
        const response = await api.get('/api/agents');
        const data = response.data;
        setAgents(data);
          
        // Set default to primary agent if available (from ecosystem context)
        if (data.length > 0 && !selectedAgentId) {
          if (primaryAgentId) {
            setSelectedAgentId(primaryAgentId);
          } else {
            // Fallback to first agent
            setSelectedAgentId(data[0].id);
          }
        }
      } catch (error) {
        console.error('Failed to load agents:', error);
      }
    };
    
    // Always load once; used for agent-scope selection and for mapping agent_id -> name in event stream.
    loadAgents();
  }, [ecosystemId, primaryAgentId]);
  
  // Load ecosystems for filter dropdown
  useEffect(() => {
    const loadEcosystems = async () => {
      try {
        const response = await api.get('/api/admin/ecosystems');
        setEcosystems(response.data || []);
      } catch (error) {
        // Non-superusers may not have access; keep UI usable without this list.
        setEcosystems([]);
        if (isSuperuser) {
          console.error('Failed to load ecosystems:', error);
        }
      }
    };
    
    if (currentTab === 'tasks') {
      if (isSuperuser) {
        loadEcosystems();
      } else {
        setEcosystems([]);
      }
    }
  }, [currentTab, isSuperuser]);
  
  // Extract available workers from Celery workers data
  useEffect(() => {
    // Only superusers get worker identity details; non-superusers only get aggregates.
    if (celeryWorkers?.is_superuser && celeryWorkers?.workers) {
      const workerNames = Object.keys(celeryWorkers.workers);
      setAvailableWorkers(workerNames);
      return;
    }
    setAvailableWorkers([]);
  }, [celeryWorkers]);
  
  // WebSocket connection (wait for scope initialization to prevent double-connect)
  useEffect(() => {
    // Don't connect until superuser check completes and scope is set
    if (!scopeInitialized) {
      return;
    }
    
    const params = new URLSearchParams();
    params.append('scope', scope);
    if (scope === 'ecosystem' || scope === 'agent') {
      params.append('ecosystem_id', ecosystemId.toString());
    }
    if (scope === 'agent' && selectedAgentId) {
      params.append('agent_id', selectedAgentId.toString());
    }
    if (eventTypes.length > 0) {
      params.append('event_types', eventTypes.join(','));
    }
    
    // Browser UI uses HttpOnly cookies for auth. WebSockets on the same origin
    // will include cookies automatically during the handshake.
    
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/api/ws/monitoring?${params}`;
    
    setConnectionStatus('connecting');
    const ws = new WebSocket(wsUrl);
      
      ws.onopen = () => {
        console.log('Monitoring WebSocket connected');
        setConnectionStatus('connected');
        setErrorMessage(null);
      };
      
      ws.onmessage = (event) => {
        const data = JSON.parse(event.data);
        
        // Filter out connection/control messages
        if (data.event_type === 'connected') {
          console.log('Monitoring connection established:', data);
          return;
        }
        
        // Filter out error messages (these are control messages, not events)
        if (data.error || data.code) {
          console.warn('WebSocket control message:', data);
          if (data.error) {
            setErrorMessage(String(data.error));
          }
          return;
        }
        
        // Validate event structure before adding to stream
        if (!data.event_type || !data.timestamp) {
          console.warn('Malformed event (missing event_type or timestamp):', data);
          return;
        }
        
        // Debug: log received event structure
        console.log('Received monitoring event:', data);
        
        if (!isPausedRef.current) {
          setEvents(prev => [...prev, data].slice(-100)); // Keep last 100
        }
      };
      
      ws.onerror = (error) => {
        console.error('WebSocket error:', error);
        setConnectionStatus('disconnected');
        setErrorMessage('WebSocket connection error');
      };
      
      ws.onclose = () => {
        console.log('WebSocket closed');
        setConnectionStatus('disconnected');
      };
      
    wsRef.current = ws;
    
    return () => {
      if (wsRef.current) {
        wsRef.current.close();
      }
    };
  }, [scopeInitialized, scope, ecosystemId, selectedAgentId, eventTypes]); // Wait for scope init, removed isPaused - use ref instead
  
  // Auto-scroll to bottom
  useEffect(() => {
    if (autoScroll && eventListRef.current) {
      eventListRef.current.scrollTop = eventListRef.current.scrollHeight;
    }
  }, [events, autoScroll]);
  
  const clearEvents = () => {
    setEvents([]);
  };
  
  // Get event counts from polled data (not WebSocket events)
  const allEventsCount = eventCounts?.all_events || 0;
  const taskEventsCount = eventCounts?.tasks || 0;
  const agentEventsCount = eventCounts?.agents || 0;
  const workflowEventsCount = eventCounts?.workflows || 0;
  const taskErrorEventsCount = eventCounts?.task_errors || 0;
  const logErrorEventsCount = eventCounts?.log_errors || 0;  // ERROR + CRITICAL only
  const logWarningEventsCount = eventCounts?.log_warnings || 0;  // WARNING only
  const socialEventsCount = eventCounts?.social || 0;  // Social posts

  const celeryTopErrors = useMemo(() => {
    const items: Array<{ label: string; error: string }> = []
    if (metricsQuery.error) items.push({ label: 'Metrics', error: metricsQuery.error })
    if (eventCountsQuery.error) items.push({ label: 'Counts', error: eventCountsQuery.error })
    if (celeryWorkersQuery.error) items.push({ label: 'Workers', error: celeryWorkersQuery.error })
    return items
  }, [metricsQuery.error, eventCountsQuery.error, celeryWorkersQuery.error])

  const periodicTaskFailures = useMemo(() => {
    const tasks = periodicHealth?.tasks || []
    return tasks.filter((t) => t.last_status === 'failure')
  }, [periodicHealth?.tasks])

  // Update throughput history when metrics refresh.
  useEffect(() => {
    if (!metricsData) return;
    const throughput = metricsData.throughput_per_minute || 0;
    setThroughputHistory((prev) => {
      const updated = [...prev, throughput];
      return updated.slice(-12);
    });
  }, [metricsQuery.lastUpdatedAt]); // eslint-disable-line react-hooks/exhaustive-deps
  
  return (
    <Box sx={{ p: 3 }}>
      <DiscoveryPageHeader
        title="Real-Time Monitoring"
        description="Observe live events, background work, workers, models, costs, MCP activity, workflows, and tracing."
        actions={
          <Box sx={{ display: 'flex', gap: 1 }}>
            <Button
              variant="outlined"
              startIcon={<EventNoteIcon />}
              onClick={() => navigate(`/ecosystem/${ecosystemSlug}/activity`)}
            >
              View Activity
            </Button>
            <Button
              variant="outlined"
              startIcon={<TimelineIcon />}
              onClick={() => navigate(`/ecosystem/${ecosystemSlug}/timeline`)}
            >
              View Timeline
            </Button>
          </Box>
        }
      />
      
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1, flexWrap: 'wrap', mb: 1 }}>
        <Typography variant="caption" color="text.secondary">
          Metrics: {formatLastUpdated(metricsQuery.lastUpdatedAt, nowMs)} • Counts: {formatLastUpdated(eventCountsQuery.lastUpdatedAt, nowMs)} • Workers: {formatLastUpdated(celeryWorkersQuery.lastUpdatedAt, nowMs)}
        </Typography>
        {(metricsQuery.error || eventCountsQuery.error || celeryWorkersQuery.error) && (
          <GameChip size="small" color="warning" label="Some data may be stale" />
        )}
      </Box>
      {celeryTopErrors.length > 0 && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          Celery monitoring refresh failed ({celeryTopErrors.map((e) => e.label).join(', ')}): {celeryTopErrors[0].error}
        </Alert>
      )}

      {periodicHealth && periodicHealth.table_available === false && (
        <Alert severity="info" sx={{ mb: 2 }}>
          Periodic task health table is not available yet. Run database migrations to enable last-run/last-error visibility for beat tasks.
        </Alert>
      )}

      {periodicTaskFailures.length > 0 && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          Periodic tasks failing ({periodicTaskFailures.length}):{' '}
          {periodicTaskFailures.slice(0, 2).map((t) => t.task_name.split('.').slice(-2).join('.')).join(', ')}
          {periodicTaskFailures.length > 2 ? ` +${periodicTaskFailures.length - 2} more` : ''}.
          {' '}
          Latest: {periodicTaskFailures[0].task_name} — {periodicTaskFailures[0].last_error || 'Unknown error'}
        </Alert>
      )}

      {/* Metrics Visualization Panels */}
      <Grid container spacing={2} sx={{ mb: 3 }}>
        <Grid item xs={12} sm={6} md={3}>
          {metricsData ? (
            <SystemHealthPanel
              totalTasks={metricsData.total_tasks || 0}
              successCount={metricsData.success_count || 0}
              failureCount={metricsData.failure_count || 0}
              warningCount={
                eventCounts?.log_warnings || 0
              }
              activeTasks={
                metricsData.state_breakdown?.STARTED || 0
              }
            />
          ) : (
            <SystemHealthSkeleton />
          )}
        </Grid>
        <Grid item xs={12} sm={6} md={3}>
          {metricsData ? (
            <ThroughputPanel
              currentThroughput={metricsData.throughput_per_minute || 0}
              avgDuration={metricsData.avg_duration_seconds || 0}
              throughputHistory={throughputHistory}
            />
          ) : (
            <ThroughputSkeleton />
          )}
        </Grid>
        <Grid item xs={12} sm={6} md={3}>
          {metricsData ? (
            <ResourcePanel
              activeWorkers={
                // For ecosystem admins, /api/celery/workers returns aggregate counts.
                celeryWorkers?.is_superuser
                  ? (celeryWorkers?.workers ? Object.keys(celeryWorkers.workers).length : 0)
                  : (celeryWorkers?.workers?.active_count || 0)
              }
              totalWorkers={
                celeryWorkers?.count || 0
              }
              queueDepths={metricsData.queue_depths || {
                high_priority: 0,
                default: 0,
                low_priority: 0
              }}
              activeTasks={metricsData.state_breakdown?.STARTED || 0}
              workerConcurrency={
                celeryWorkers?.is_superuser
                  ? (() => {
                      const workersObj = celeryWorkers?.workers || {};
                      const workers = Object.values(workersObj) as any[];
                      if (!workers.length) return 1;
                      const totalPool = workers.reduce((sum, w) => sum + (Number(w?.concurrency) || 0), 0);
                      const avg = totalPool > 0 ? totalPool / workers.length : 1;
                      return Math.max(1, Math.round(avg));
                    })()
                  : (() => {
                      const totalPool = Number(celeryWorkers?.workers?.total_pool_size) || 0;
                      const total = Number(celeryWorkers?.workers?.total_count) || 0;
                      if (totalPool > 0 && total > 0) return Math.max(1, Math.round(totalPool / total));
                      return 1;
                    })()
              }
            />
          ) : (
            <ResourceSkeleton />
          )}
        </Grid>
        <Grid item xs={12} sm={6} md={3}>
          <QuotaStatusWidget
            ecosystemId={ecosystemId}
            agentId={scope === 'agent' ? selectedAgentId || undefined : undefined}
            onQuotaWarning={(agentId, usagePercent) => {
              console.log(`Quota warning: Agent ${agentId} at ${usagePercent}% usage`);
            }}
          />
        </Grid>
      </Grid>

      {/* LLM Provider Health + superuser degradation recovery */}
      <Grid container spacing={2} sx={{ mb: 3 }}>
        <Grid item xs={12} md={isSuperuser ? 6 : 12}>
          <LLMHealthPanel pollInterval={30000} />
        </Grid>
        {isSuperuser ? (
          <Grid item xs={12} md={6}>
            <DegradationRecoveryPanel />
          </Grid>
        ) : null}
      </Grid>

      {/* Tab Navigation */}
      <AuthenticatedSectionCard
        title="Monitoring Views"
        description="Switch between events, tasks, workers, models, costs, MCP, workflows, and tracing."
        sx={{ mb: 2 }}
      >
        <Tabs 
          value={currentTab} 
          onChange={(_, newValue) => {
            setCurrentTab(newValue);
            const next = new URLSearchParams(searchParams);
            next.set('tab', String(newValue));
            setSearchParams(next, { replace: true });
          }}
          indicatorColor="primary"
          textColor="primary"
        >
          <Tab 
            label={
              <Badge badgeContent={events.length} color="primary" max={999}>
                <Box sx={{ px: 1 }}>Active Events</Box>
              </Badge>
            } 
            value="events" 
          />
          <Tab 
            label={
              <Badge badgeContent={celeryTasks.length} color="primary" max={999}>
                <Box sx={{ px: 1 }}>Background Tasks</Box>
              </Badge>
            } 
            value="tasks" 
          />
          <Tab 
            label={
              <Badge 
                badgeContent={
                  celeryWorkers?.workers 
                    ? Object.keys(celeryWorkers.workers).length 
                    : 0
                } 
                color="primary" 
                max={99}
              >
                <Box sx={{ px: 1 }}>Job Workers</Box>
              </Badge>
            } 
            value="workers" 
          />
          <Tab
            label={<Box sx={{ px: 1 }}>Models</Box>}
            value="models"
          />
          <Tab
            label={<Box sx={{ px: 1 }}>Costs</Box>}
            value="costs"
          />
          <Tab
            label={<Box sx={{ px: 1 }}>MCP</Box>}
            value="mcp"
          />
          <Tab
            label={<Box sx={{ px: 1 }}>Workflows</Box>}
            value="workflows"
          />
          <Tab
            label={<Box sx={{ px: 1 }}>Tracing</Box>}
            value="tracing"
          />
          <Tab
            label={<Box sx={{ px: 1 }}>Public Access</Box>}
            value="public-access"
          />
        </Tabs>
      </AuthenticatedSectionCard>
      
      {/* Connection Status */}
      {connectionStatus === 'connecting' && (
        <Alert severity="info" sx={{ mb: 2 }}>
          Connecting to monitoring stream...
        </Alert>
      )}
      {connectionStatus === 'disconnected' && (
        <Alert severity="error" sx={{ mb: 2 }}>
          {errorMessage || 'Disconnected from monitoring stream'}
        </Alert>
      )}
      
      {/* Event Stream Controls - Only show for Active Events tab */}
      {currentTab === 'events' && (
      <AuthenticatedSectionCard
        title="Event Stream Controls"
        description="Tune scope, pause/resume behavior, and quick event filters for the live feed."
        sx={{ mb: 3 }}
      >
        <Box sx={{ 
          display: 'flex', 
          flexDirection: { xs: 'column', md: 'row' },
          gap: 3,
          alignItems: { xs: 'stretch', md: 'flex-start' }
        }}>
          {/* LEFT COLUMN: Controls */}
          <Box sx={{ 
            display: 'flex', 
            flexDirection: 'column', 
            gap: 2,
            minWidth: { xs: '100%', md: 280 }
          }}>
            <FormControl fullWidth size="small">
              <InputLabel>Event stream scope</InputLabel>
              <Select
                value={scope}
                onChange={(e) => setScope(e.target.value as any)}
                label="Event stream scope"
              >
                <MenuItem value="ecosystem">This ecosystem (events)</MenuItem>
                <MenuItem value="agent">Specific agent (events)</MenuItem>
                {isSuperuser && (
                  <MenuItem value="platform">Entire platform (events, superuser)</MenuItem>
                )}
              </Select>
            </FormControl>
            <Typography variant="caption" color="text.secondary">
              Scope affects only the live event stream. Metrics and cards above remain ecosystem-scoped.
            </Typography>
            
            {scope === 'agent' && (
              <FormControl fullWidth size="small">
                <InputLabel>Agent</InputLabel>
                <Select
                  value={selectedAgentId || ''}
                  onChange={(e) => setSelectedAgentId(Number(e.target.value) || null)}
                  label="Agent"
                >
                  <MenuItem value="">Select agent...</MenuItem>
                  {agents.map(agent => (
                    <MenuItem key={agent.id} value={agent.id}>
                      {agent.name}
                    </MenuItem>
                  ))}
                </Select>
              </FormControl>
            )}
            
            <FormControlLabel
              control={
                <Switch
                  checked={!isPaused}
                  onChange={() => setIsPaused(!isPaused)}
                  color="primary"
                />
              }
              label={isPaused ? 'Paused' : 'Live Updates'}
            />
            
            <FormControlLabel
              control={
                <Switch
                  checked={autoScroll}
                  onChange={() => setAutoScroll(!autoScroll)}
                  color="primary"
                />
              }
              label="Auto-scroll"
            />
          </Box>
          
          {/* RIGHT COLUMN: Status + Filter Buttons */}
          <Box sx={{ flex: 1 }}>
            {/* Status Indicators Row */}
            <Box sx={{ display: 'flex', gap: 3, mb: 3, flexWrap: 'wrap', justifyContent: { xs: 'center', md: 'flex-start' } }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <Typography variant="body2" color="text.secondary">Events:</Typography>
                <Typography variant="h6" color="primary" sx={{ fontWeight: 'bold' }}>{events.length}</Typography>
                <Typography variant="caption" color="text.secondary">/ 100</Typography>
              </Box>
              
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <Typography variant="body2" color="text.secondary">Connection:</Typography>
                <Typography 
                  variant="h6" 
                  color={connectionStatus === 'connected' ? 'success.main' : 'error.main'}
                  sx={{ fontWeight: 'bold' }}
                >
                  {connectionStatus === 'connected' ? '● Connected' : '○ Disconnected'}
                </Typography>
              </Box>
              
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <Typography variant="body2" color="text.secondary">Stream:</Typography>
                <Typography 
                  variant="h6" 
                  color={isPaused ? 'warning.main' : 'success.main'}
                  sx={{ fontWeight: 'bold', display: 'flex', alignItems: 'center', gap: 0.5 }}
                >
                  {isPaused ? (
                    <><PauseIcon fontSize="small" /> Paused</>
                  ) : (
                    <><PlayIcon fontSize="small" /> Live</>
                  )}
                </Typography>
              </Box>
            </Box>
            
            {/* Filter Buttons Row */}
            <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap', justifyContent: { xs: 'center', md: 'flex-start' } }}>
              <Typography variant="caption" color="text.secondary" sx={{ width: '100%' }}>
                Counts reflect the last hour of backend activity. The live stream may include additional event types.
              </Typography>
              <Button
                variant={eventTypes.length === 0 ? 'contained' : 'outlined'}
                onClick={() => setEventTypes([])}
                sx={{ 
                  minWidth: 120,
                  height: 80,
                  display: 'flex',
                  flexDirection: 'column',
                  justifyContent: 'center',
                  gap: 1,
                  textTransform: 'none'
                }}
              >
                <Typography variant="body1" sx={{ fontWeight: 'bold' }}>
                  All Events
                </Typography>
                <Typography variant="h5" sx={{ fontWeight: 'bold' }}>
                  {allEventsCount}
                </Typography>
              </Button>
              
              <Button
                variant={
                  eventTypes.length > 0 && 
                  eventTypes.every(t => ['task_started', 'task_completed', 'task_failed'].includes(t)) &&
                  eventTypes.length === 3
                    ? 'contained' 
                    : 'outlined'
                }
                onClick={() => setEventTypes(['task_started', 'task_completed', 'task_failed'])}
                sx={{ 
                  minWidth: 120,
                  height: 80,
                  display: 'flex',
                  flexDirection: 'column',
                  justifyContent: 'center',
                  gap: 1,
                  textTransform: 'none'
                }}
              >
                <Typography variant="body1" sx={{ fontWeight: 'bold' }}>
                  Tasks
                </Typography>
                <Typography variant="h5" sx={{ fontWeight: 'bold' }}>
                  {taskEventsCount}
                </Typography>
              </Button>
              
              <Button
                variant={
                  eventTypes.length > 0 && 
                  eventTypes.every(t => ['agent_invoked', 'agent_thinking', 'agent_tool_call', 'agent_response', 'agent_error'].includes(t)) &&
                  eventTypes.length === 5
                    ? 'contained' 
                    : 'outlined'
                }
                onClick={() => setEventTypes(['agent_invoked', 'agent_thinking', 'agent_tool_call', 'agent_response', 'agent_error'])}
                sx={{ 
                  minWidth: 120,
                  height: 80,
                  display: 'flex',
                  flexDirection: 'column',
                  justifyContent: 'center',
                  gap: 1,
                  textTransform: 'none'
                }}
              >
                <Typography variant="body1" sx={{ fontWeight: 'bold' }}>
                  Agents
                </Typography>
                <Typography variant="h5" sx={{ fontWeight: 'bold' }}>
                  {agentEventsCount}
                </Typography>
              </Button>
              
              <Button
                variant={
                  eventTypes.length > 0 && 
                  eventTypes.every(t => ['workflow_started', 'workflow_node_started', 'workflow_node_completed', 'workflow_node_failed', 'workflow_completed', 'workflow_failed'].includes(t)) &&
                  eventTypes.length === 6
                    ? 'contained' 
                    : 'outlined'
                }
                onClick={() => setEventTypes(['workflow_started', 'workflow_node_started', 'workflow_node_completed', 'workflow_node_failed', 'workflow_completed', 'workflow_failed'])}
                sx={{ 
                  minWidth: 120,
                  height: 80,
                  display: 'flex',
                  flexDirection: 'column',
                  justifyContent: 'center',
                  gap: 1,
                  textTransform: 'none'
                }}
              >
                <Typography variant="body1" sx={{ fontWeight: 'bold' }}>
                  Workflows
                </Typography>
                <Typography variant="h5" sx={{ fontWeight: 'bold' }}>
                  {workflowEventsCount}
                </Typography>
              </Button>
              
              {/* Costs button removed - no reliable real-time data source */}
              
              <Button
                variant={
                  eventTypes.length > 0 && 
                  eventTypes.every(t => ['task_failed', 'agent_error', 'workflow_failed', 'workflow_node_failed'].includes(t)) &&
                  eventTypes.length === 4
                    ? 'contained' 
                    : 'outlined'
                }
                color="error"
                onClick={() => {
                  const errorTypes = ['task_failed', 'agent_error', 'workflow_failed', 'workflow_node_failed'];
                  setEventTypes(errorTypes);
                }}
                sx={{ 
                  minWidth: 120,
                  height: 80,
                  display: 'flex',
                  flexDirection: 'column',
                  justifyContent: 'center',
                  gap: 1,
                  textTransform: 'none'
                }}
              >
                <Typography variant="body1" sx={{ fontWeight: 'bold' }}>
                  Task Errors
                </Typography>
                <Typography variant="h5" sx={{ fontWeight: 'bold' }}>
                  {taskErrorEventsCount}
                </Typography>
              </Button>
              
              <GameTooltip title="ERROR and CRITICAL level logs (matches Logging Dashboard)">
                <Button
                  variant={
                    eventTypes.length > 0 && 
                    eventTypes.every(t => ['log_error', 'log_critical'].includes(t)) &&
                    eventTypes.length === 2
                      ? 'contained' 
                      : 'outlined'
                  }
                  color="error"
                  onClick={() => {
                    const logErrorTypes = ['log_error', 'log_critical'];
                    setEventTypes(logErrorTypes);
                  }}
                  sx={{ 
                    minWidth: 120,
                    height: 80,
                    display: 'flex',
                    flexDirection: 'column',
                    justifyContent: 'center',
                    gap: 1,
                    textTransform: 'none'
                  }}
                >
                  <Typography variant="body1" sx={{ fontWeight: 'bold' }}>
                    Log Errors
                  </Typography>
                  <Typography variant="h5" sx={{ fontWeight: 'bold' }}>
                    {logErrorEventsCount}
                  </Typography>
                </Button>
              </GameTooltip>
              
              <GameTooltip title="WARNING level logs">
                <Button
                  variant={
                    eventTypes.length === 1 && eventTypes[0] === 'log_warning'
                      ? 'contained' 
                      : 'outlined'
                  }
                  color="warning"
                  onClick={() => {
                    setEventTypes(['log_warning']);
                  }}
                  sx={{ 
                    minWidth: 120,
                    height: 80,
                    display: 'flex',
                    flexDirection: 'column',
                    justifyContent: 'center',
                    gap: 1,
                    textTransform: 'none'
                  }}
                >
                  <Typography variant="body1" sx={{ fontWeight: 'bold' }}>
                    Warnings
                  </Typography>
                  <Typography variant="h5" sx={{ fontWeight: 'bold' }}>
                    {logWarningEventsCount}
                  </Typography>
                </Button>
              </GameTooltip>
              
              <GameTooltip title="Quota warnings and exceeded events">
                <Button
                  variant={
                    eventTypes.length > 0 && 
                    eventTypes.every(t => ['quota_warning', 'quota_exceeded'].includes(t)) &&
                    eventTypes.length === 2
                      ? 'contained' 
                      : 'outlined'
                  }
                  color="info"
                  onClick={() => {
                    setEventTypes(['quota_warning', 'quota_exceeded']);
                  }}
                  sx={{ 
                    minWidth: 120,
                    height: 80,
                    display: 'flex',
                    flexDirection: 'column',
                    justifyContent: 'center',
                    gap: 1,
                    textTransform: 'none'
                  }}
                >
                  <Typography variant="body1" sx={{ fontWeight: 'bold' }}>
                    Quota
                  </Typography>
                  <Typography variant="h5" sx={{ fontWeight: 'bold' }}>
                    {events.filter(e => ['quota_warning', 'quota_exceeded'].includes(e.event_type)).length}
                  </Typography>
                </Button>
              </GameTooltip>
              
              <GameTooltip title="Social posts, comments, and reactions">
                <Button
                  variant={
                    eventTypes.length > 0 && 
                    eventTypes.every(t => ['social_post_created', 'social_comment_added', 'social_reaction'].includes(t)) &&
                    eventTypes.length === 3
                      ? 'contained' 
                      : 'outlined'
                  }
                  color="info"
                  onClick={() => {
                    setEventTypes(['social_post_created', 'social_comment_added', 'social_reaction']);
                  }}
                  sx={{ 
                    minWidth: 120,
                    height: 80,
                    display: 'flex',
                    flexDirection: 'column',
                    justifyContent: 'center',
                    gap: 1,
                    textTransform: 'none'
                  }}
                >
                  <Typography variant="body1" sx={{ fontWeight: 'bold' }}>
                    Social
                  </Typography>
                  <Typography variant="h5" sx={{ fontWeight: 'bold' }}>
                    {socialEventsCount}
                  </Typography>
                </Button>
              </GameTooltip>
            </Box>
          </Box>
        </Box>
      </AuthenticatedSectionCard>
      )}
      
      {/* Event Stream Tab */}
      {currentTab === 'events' && (
        <AuthenticatedSectionCard
          title="Event Stream"
          description="Live event feed for the selected monitoring scope."
        >
          <Box sx={{ display: 'flex', justifyContent: 'space-between', mb: 2 }}>
            <Typography variant="h6">
              Event Stream
              <Badge badgeContent={events.length} color="primary" sx={{ ml: 2 }} />
            </Typography>
            <GameTooltip title="Clear events">
              <IconButton size="small" onClick={clearEvents}>
                <ClearIcon />
              </IconButton>
            </GameTooltip>
          </Box>
        
        <Box
          ref={eventListRef}
          sx={{
            p: 2,
            bgcolor: 'var(--game-surface-dark)',
            borderRadius: 'var(--game-radius-sm)'
          }}
        >
          {events.map((event, index) => (
            <MonitoringEventCard
              key={index}
              event={event}
              ecosystemSlug={ecosystemSlug}
              currentEcosystemId={ecosystemId}
              currentEcosystemName={ecosystemName}
              agentsById={agentsById}
            />
          ))}
          
          {events.length === 0 && (
            <Box sx={{ textAlign: 'center', py: 8 }}>
              <Typography variant="h6" color="text.secondary" gutterBottom>
                {connectionStatus === 'connected' 
                  ? 'Waiting for events...' 
                  : 'Connect to start receiving events'}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                {connectionStatus === 'connected' 
                  ? 'Events will appear here in real-time as they occur.' 
                  : 'Check your connection settings above.'}
              </Typography>
            </Box>
          )}
        </Box>
      </AuthenticatedSectionCard>
      )}
      
      {/* Tasks Tab */}
      {currentTab === 'tasks' && (
        <AuthenticatedSectionCard
          title="Celery Tasks"
          description="Inspect active and recent background tasks with ecosystem, type, worker, and state filters."
        >
          <Box sx={{ display: 'flex', justifyContent: 'space-between', mb: 2 }}>
            <Typography variant="h6">
              Celery Tasks
              <Badge badgeContent={celeryTasks.length} color="primary" sx={{ ml: 2 }} />
            </Typography>
            <Box sx={{ display: 'flex', gap: 1 }}>
              <Button
                variant={taskFilter === 'active' ? 'contained' : 'outlined'}
                onClick={() => setTaskFilter('active')}
                size="small"
              >
                Active
              </Button>
              <Button
                variant={taskFilter === 'recent' ? 'contained' : 'outlined'}
                onClick={() => setTaskFilter('recent')}
                size="small"
              >
                Recent (100)
              </Button>
            </Box>
          </Box>
          
          {/* Filter Controls */}
          <Box sx={{ display: 'flex', gap: 2, mb: 2, flexWrap: 'wrap' }}>
            {isSuperuser ? (
              <FormControl size="small" sx={{ minWidth: 150 }}>
                <InputLabel>Ecosystem</InputLabel>
                <Select
                  value={filterEcosystem}
                  label="Ecosystem"
                  onChange={(e) => setFilterEcosystem(e.target.value as number | '')}
                >
                  <MenuItem value="">All</MenuItem>
                  {ecosystems.map((eco) => (
                    <MenuItem key={eco.id} value={eco.id}>{eco.name}</MenuItem>
                  ))}
                </Select>
              </FormControl>
            ) : (
              <GameChip label={ecosystemName} size="small" variant="outlined" />
            )}
            
            <FormControl size="small" sx={{ minWidth: 150 }}>
              <InputLabel>Task Type</InputLabel>
              <Select
                value={filterTaskType}
                label="Task Type"
                onChange={(e) => setFilterTaskType(e.target.value)}
              >
                <MenuItem value="">All</MenuItem>
                <MenuItem value="rag">RAG Processing</MenuItem>
                <MenuItem value="summary">Summaries</MenuItem>
                <MenuItem value="memory">Memory Tasks</MenuItem>
                <MenuItem value="dashboard">Dashboard</MenuItem>
                <MenuItem value="email">Email</MenuItem>
              </Select>
            </FormControl>
            
            {availableWorkers.length > 0 && (
              <FormControl size="small" sx={{ minWidth: 150 }}>
                <InputLabel>Worker</InputLabel>
                <Select
                  value={filterWorker}
                  label="Worker"
                  onChange={(e) => setFilterWorker(e.target.value)}
                >
                  <MenuItem value="">All</MenuItem>
                  {availableWorkers.map((worker) => (
                    <MenuItem key={worker} value={worker}>{worker.split('@')[0]}</MenuItem>
                  ))}
                </Select>
              </FormControl>
            )}
            
            {taskFilter === 'recent' && (
              <FormControl size="small" sx={{ minWidth: 120 }}>
                <InputLabel>State</InputLabel>
                <Select
                  value={filterState}
                  label="State"
                  onChange={(e) => setFilterState(e.target.value)}
                >
                  <MenuItem value="">All</MenuItem>
                  <MenuItem value="SUCCESS">Success</MenuItem>
                  <MenuItem value="FAILURE">Failure</MenuItem>
                  <MenuItem value="REVOKED">Revoked</MenuItem>
                  <MenuItem value="RETRY">Retry</MenuItem>
                </Select>
              </FormControl>
            )}
            
            {/* Clear Filters Button */}
            {(filterEcosystem || filterTaskType || filterWorker || filterState) && (
              <Button
                variant="outlined"
                size="small"
                onClick={() => {
                  setFilterEcosystem('');
                  setFilterTaskType('');
                  setFilterWorker('');
                  setFilterState('');
                }}
              >
                Clear Filters
              </Button>
            )}
          </Box>
          
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 1 }}>
            Last updated: {formatLastUpdated(celeryTasksQuery.lastUpdatedAt, nowMs)}
          </Typography>
          {celeryTasksQuery.error && (
            <Alert severity="warning" sx={{ mb: 2 }}>
              Task list refresh failed: {celeryTasksQuery.error}
            </Alert>
          )}

          {celeryTasksQuery.isLoading ? (
            <Box sx={{ textAlign: 'center', py: 4 }}>
              <Typography>Loading tasks...</Typography>
            </Box>
          ) : celeryTasks.length === 0 ? (
            <Box sx={{ textAlign: 'center', py: 4 }}>
              <Typography color="text.secondary">
                No {taskFilter} tasks found
              </Typography>
            </Box>
          ) : (
            <Box sx={{ maxHeight: 600, overflow: 'auto' }}>
              {celeryTasks.map((task) => (
                <CeleryTaskCard
                  key={task.uuid}
                  task={task}
                  isSuperuser={isSuperuser}
                />
              ))}
            </Box>
          )}
        </AuthenticatedSectionCard>
      )}
      
      {/* Workers Tab */}
      {currentTab === 'workers' && (
        <AuthenticatedSectionCard
          title="Celery Workers"
          description="Inspect queue depths, worker health, and live worker activity for the selected ecosystem or platform scope."
        >
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 1 }}>
            Last updated: workers {formatLastUpdated(celeryWorkersQuery.lastUpdatedAt, nowMs)} • queues {formatLastUpdated(queueInfoQuery.lastUpdatedAt, nowMs)}
          </Typography>
          {!isSuperuser && (
            <Alert severity="info" sx={{ mb: 2 }}>
              Detailed worker activity is available to superusers only. This view shows aggregated worker and queue health.
            </Alert>
          )}
          {queueInfoQuery.error && (
            <Alert severity="warning" sx={{ mb: 2 }}>
              Queue info refresh failed: {queueInfoQuery.error}
            </Alert>
          )}
          {workerActivityQuery.error && (
            <Alert severity="warning" sx={{ mb: 2 }}>
              Worker activity refresh failed: {workerActivityQuery.error}
            </Alert>
          )}

          {/* Queue Depths */}
          {queueInfo && (
            <Paper sx={{ p: 2, mb: 2 }}>
              <Typography variant="h6" gutterBottom>
                Queue Depths
              </Typography>
              <Grid container spacing={2}>
                <Grid item xs={12} md={4}>
                  <Card>
                    <CardContent>
                      <Box display="flex" justifyContent="space-between" alignItems="center">
                        <Typography variant="caption" color="text.secondary">
                          High Priority
                        </Typography>
                        <GameChip label={queueInfo.high_priority?.count || 0} color="error" size="small" />
                      </Box>
                      {queueInfo.high_priority?.workers && queueInfo.high_priority.workers.length > 0 && (
                        <Box sx={{ mt: 1 }}>
                          {queueInfo.high_priority.workers.map((w: any, idx: number) => (
                            <Typography key={idx} variant="caption" display="block">
                              {w.worker.split('@')[0]}: {w.queued} tasks
                            </Typography>
                          ))}
                        </Box>
                      )}
                    </CardContent>
                  </Card>
                </Grid>
                <Grid item xs={12} md={4}>
                  <Card>
                    <CardContent>
                      <Box display="flex" justifyContent="space-between" alignItems="center">
                        <Typography variant="caption" color="text.secondary">
                          Default Priority
                        </Typography>
                        <GameChip label={queueInfo.default?.count || 0} color="primary" size="small" />
                      </Box>
                      {queueInfo.default?.workers && queueInfo.default.workers.length > 0 && (
                        <Box sx={{ mt: 1 }}>
                          {queueInfo.default.workers.map((w: any, idx: number) => (
                            <Typography key={idx} variant="caption" display="block">
                              {w.worker.split('@')[0]}: {w.queued} tasks
                            </Typography>
                          ))}
                        </Box>
                      )}
                    </CardContent>
                  </Card>
                </Grid>
                <Grid item xs={12} md={4}>
                  <Card>
                    <CardContent>
                      <Box display="flex" justifyContent="space-between" alignItems="center">
                        <Typography variant="caption" color="text.secondary">
                          Low Priority
                        </Typography>
                        <GameChip label={queueInfo.low_priority?.count || 0} color="default" size="small" />
                      </Box>
                      {queueInfo.low_priority?.workers && queueInfo.low_priority.workers.length > 0 && (
                        <Box sx={{ mt: 1 }}>
                          {queueInfo.low_priority.workers.map((w: any, idx: number) => (
                            <Typography key={idx} variant="caption" display="block">
                              {w.worker.split('@')[0]}: {w.queued} tasks
                            </Typography>
                          ))}
                        </Box>
                      )}
                    </CardContent>
                  </Card>
                </Grid>
              </Grid>
            </Paper>
          )}
          
          {/* Worker Details */}
          <Paper sx={{ p: 2 }}>
            <Typography variant="h6" gutterBottom>
              Celery Workers
            </Typography>
            
            {celeryLoading ? (
              <Box sx={{ textAlign: 'center', py: 4 }}>
                <Typography>Loading workers...</Typography>
              </Box>
            ) : !celeryWorkers ? (
              <Box sx={{ textAlign: 'center', py: 4 }}>
                <Typography color="text.secondary">
                  No worker data available
                </Typography>
              </Box>
            ) : isSuperuser && workerActivity ? (
              <Box>
                {Object.entries(workerActivity.workers || {}).map(([workerName, activity]: [string, any], workerIdx) => {
                  const basicInfo = celeryWorkers.workers?.[workerName];
                  return (
                    <Card key={workerName} sx={{ mb: 2 }}>
                      <CardContent>
                        {/* Worker Identity Header */}
                        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', mb: 2 }}>
                          <Box>
                            <Typography variant="h6" sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                              <GameChip 
                                label={`Worker ${workerIdx + 1}`} 
                                size="small" 
                                color="primary" 
                                sx={{ fontWeight: 'bold' }}
                              />
                              {activity.worker_short_name || workerName.split('@')[0]}
                            </Typography>
                            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.5 }}>
                              Host: <strong>{activity.worker_host || 'unknown'}</strong>
                              {activity.pid && <> • PID: <strong>{activity.pid}</strong></>}
                              {activity.pool_type && activity.pool_type !== 'unknown' && <> • Pool: {activity.pool_type}</>}
                            </Typography>
                          </Box>
                          <Box display="flex" gap={1} flexWrap="wrap" justifyContent="flex-end">
                            <GameChip
                              label={basicInfo?.status ? 'Active' : 'Offline'}
                              color={basicInfo?.status ? 'success' : 'error'}
                              size="small"
                            />
                            <GameChip
                              label={`${activity.current_tasks_count}/${activity.concurrency} busy`}
                              color={activity.current_tasks_count > 0 ? 'warning' : 'default'}
                              size="small"
                            />
                          </Box>
                        </Box>
                        
                        {/* Worker Stats */}
                        <Grid container spacing={2} sx={{ mb: 2 }}>
                          <Grid item xs={3}>
                            <Typography variant="caption" color="text.secondary">Queued</Typography>
                            <Typography variant="body2" fontWeight="bold">{activity.queued_tasks_count || 0}</Typography>
                          </Grid>
                          <Grid item xs={3}>
                            <Typography variant="caption" color="text.secondary">Completed</Typography>
                            <Typography variant="body2" fontWeight="bold" color="success.main">{activity.total_completed || 0}</Typography>
                          </Grid>
                          <Grid item xs={3}>
                            <Typography variant="caption" color="text.secondary">Failed</Typography>
                            <Typography variant="body2" fontWeight="bold" color="error.main">{activity.total_failed || 0}</Typography>
                          </Grid>
                          <Grid item xs={3}>
                            <Typography variant="caption" color="text.secondary">Success Rate</Typography>
                            <Typography variant="body2" fontWeight="bold">
                              {activity.total_completed + activity.total_failed > 0 
                                ? Math.round((activity.total_completed / (activity.total_completed + activity.total_failed)) * 100) 
                                : 0}%
                            </Typography>
                          </Grid>
                        </Grid>
                        
                        {/* Current Tasks */}
                        {activity.current_tasks && activity.current_tasks.length > 0 && (
                          <Box sx={{
                            mt: 2,
                            p: 2,
                            bgcolor: 'var(--game-surface-dark)',
                            borderRadius: 'var(--game-radius-sm)'
                          }}>
                            <Typography variant="caption" fontWeight="bold" gutterBottom display="block">
                              Current Tasks:
                            </Typography>
                            {activity.current_tasks.map((task: any, idx: number) => (
                              <Card 
                                key={idx} 
                                variant="outlined" 
                                sx={{ 
                                  mt: 1.5, 
                                  borderLeft: 4, 
                                  borderColor: 'primary.main',
                                  bgcolor: 'transparent'
                                }}
                              >
                                <CardContent sx={{ py: 1.5, px: 2, '&:last-child': { pb: 1.5 } }}>
                                  {/* Header: Description + Duration */}
                                  <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', mb: 1 }}>
                                    <Typography variant="body1" fontWeight="medium" sx={{ flex: 1 }}>
                                      {task.task_description || task.celery_task_short || 'Processing...'}
                                    </Typography>
                                    {task.running_seconds !== null && task.running_seconds !== undefined && (
                                      <GameChip 
                                        label={
                                          task.running_seconds < 60 
                                            ? `${task.running_seconds}s` 
                                            : `${Math.floor(task.running_seconds / 60)}m ${Math.round(task.running_seconds % 60)}s`
                                        }
                                        size="small"
                                        color={task.running_seconds > 120 ? 'warning' : 'default'}
                                        sx={{ ml: 1, minWidth: 50 }}
                                      />
                                    )}
                                  </Box>
                                  
                                  {/* Task ID (how to trace it) */}
                                  {task.scheduled_task_id && (
                                    <Typography 
                                      variant="caption" 
                                      sx={{ 
                                        display: 'block', 
                                        mb: 1, 
                                        fontFamily: 'monospace',
                                        opacity: 0.7 
                                      }}
                                    >
                                      Task ID: {task.scheduled_task_id.slice(0, 8)}...
                                    </Typography>
                                  )}
                                  
                                  {/* Tags Row: Function, Type, Category, Priority, Trigger */}
                                  <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap', mb: 1 }}>
                                    {task.function_name && (
                                      <GameChip 
                                        label={task.function_name} 
                                        size="small" 
                                        variant="outlined"
                                        sx={{ fontSize: '0.7rem', height: 20 }}
                                      />
                                    )}
                                    {task.task_type && (
                                      <GameChip 
                                        label={task.task_type} 
                                        size="small" 
                                        color="info"
                                        variant="outlined"
                                        sx={{ fontSize: '0.7rem', height: 20 }}
                                      />
                                    )}
                                    {task.task_category && (
                                      <GameChip 
                                        label={task.task_category} 
                                        size="small" 
                                        color="secondary"
                                        variant="outlined"
                                        sx={{ fontSize: '0.7rem', height: 20 }}
                                      />
                                    )}
                                    {task.priority && task.priority !== 'normal' && (
                                      <GameChip 
                                        label={`Priority: ${task.priority}`} 
                                        size="small" 
                                        color={task.priority === 'high' || task.priority === 'critical' ? 'error' : 'default'}
                                        variant="outlined"
                                        sx={{ fontSize: '0.7rem', height: 20 }}
                                      />
                                    )}
                                    {task.trigger_type && (
                                      <GameChip 
                                        label={`Trigger: ${task.trigger_type}`} 
                                        size="small" 
                                        color="warning"
                                        variant="outlined"
                                        sx={{ fontSize: '0.7rem', height: 20 }}
                                      />
                                    )}
                                  </Box>
                                  
                                  {/* Context Grid */}
                                  <Grid container spacing={1} sx={{ mb: 0.5 }}>
                                    {task.ecosystem_name && (
                                      <Grid item xs={6}>
                                        <Typography variant="caption" color="text.secondary">
                                          Ecosystem
                                        </Typography>
                                        <Typography variant="body2">
                                          {task.ecosystem_name}
                                        </Typography>
                                      </Grid>
                                    )}
                                    {task.agent_name && (
                                      <Grid item xs={6}>
                                        <Typography variant="caption" color="text.secondary">
                                          Target Agent
                                        </Typography>
                                        <Typography variant="body2">
                                          {task.agent_name}
                                        </Typography>
                                      </Grid>
                                    )}
                                    {task.document_filename && (
                                      <Grid item xs={12}>
                                        <Typography variant="caption" color="text.secondary">
                                          Document
                                        </Typography>
                                        <Typography variant="body2" noWrap title={task.document_filename}>
                                          {task.document_filename}
                                          {task.document_type && (
                                            <Typography component="span" variant="caption" color="text.secondary" sx={{ ml: 1 }}>
                                              ({task.document_type})
                                            </Typography>
                                          )}
                                        </Typography>
                                      </Grid>
                                    )}
                                    {task.chunk_count !== undefined && task.chunk_count > 0 && (
                                      <Grid item xs={6}>
                                        <Typography variant="caption" color="text.secondary">
                                          Chunks
                                        </Typography>
                                        <Typography variant="body2">
                                          {task.chunk_count} chunks
                                        </Typography>
                                      </Grid>
                                    )}
                                    {task.collection_name && (
                                      <Grid item xs={6}>
                                        <Typography variant="caption" color="text.secondary">
                                          Collection
                                        </Typography>
                                        <Typography variant="body2" noWrap title={task.collection_name} sx={{ fontFamily: 'monospace', fontSize: '0.75rem' }}>
                                          {task.collection_name.length > 20 ? `${task.collection_name.slice(0, 17)}...` : task.collection_name}
                                        </Typography>
                                      </Grid>
                                    )}
                                    {task.content_id && (
                                      <Grid item xs={6}>
                                        <Typography variant="caption" color="text.secondary">
                                          Content ID
                                        </Typography>
                                        <Typography variant="body2" sx={{ fontFamily: 'monospace' }}>
                                          #{task.content_id}
                                        </Typography>
                                      </Grid>
                                    )}
                                    {task.trigger_source && (
                                      <Grid item xs={6}>
                                        <Typography variant="caption" color="text.secondary">
                                          Source
                                        </Typography>
                                        <Typography variant="body2">
                                          {task.trigger_source}
                                        </Typography>
                                      </Grid>
                                    )}
                                    {task.scheduled_for && (
                                      <Grid item xs={6}>
                                        <Typography variant="caption" color="text.secondary">
                                          Scheduled For
                                        </Typography>
                                        <Typography variant="body2">
                                          {new Date(task.scheduled_for).toLocaleTimeString()}
                                        </Typography>
                                      </Grid>
                                    )}
                                  </Grid>
                                  
                                  {/* Task ID (collapsed) */}
                                  <Typography 
                                    variant="caption" 
                                    color="text.disabled" 
                                    sx={{ 
                                      fontFamily: 'monospace', 
                                      fontSize: '0.65rem',
                                      display: 'block',
                                      mt: 0.5
                                    }}
                                    title={task.id}
                                  >
                                    {task.id?.substring(0, 8)}...
                                  </Typography>
                                </CardContent>
                              </Card>
                            ))}
                          </Box>
                        )}
                      </CardContent>
                    </Card>
                  );
                })}
              </Box>
            ) : isSuperuser ? (
              <Box>
                {Object.entries(celeryWorkers.workers || {}).map(([workerName, workerData]: [string, any]) => (
                  <Card key={workerName} sx={{ mb: 2 }}>
                    <CardContent>
                      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <Typography variant="h6">{workerName.split('@')[0]}</Typography>
                        <GameChip
                          label={workerData.status ? 'Active' : 'Offline'}
                          color={workerData.status ? 'success' : 'error'}
                        />
                      </Box>
                      
                      <Grid container spacing={2} sx={{ mt: 1 }}>
                        <Grid item xs={6}>
                          <Typography variant="caption" color="text.secondary">
                            Concurrency
                          </Typography>
                          <Typography variant="body1">
                            {workerData.concurrency || 'N/A'}
                          </Typography>
                        </Grid>
                        <Grid item xs={6}>
                          <Typography variant="caption" color="text.secondary">
                            Queues
                          </Typography>
                          <Typography variant="body1">
                            {workerData.queues?.join(', ') || 'N/A'}
                          </Typography>
                        </Grid>
                      </Grid>
                    </CardContent>
                  </Card>
                ))}
              </Box>
            ) : (
              <Box>
                <Grid container spacing={2}>
                  <Grid item xs={4}>
                    <Card>
                      <CardContent>
                        <Typography variant="caption" color="text.secondary">
                          Active Workers
                        </Typography>
                        <Typography variant="h4">
                          {celeryWorkers.workers?.active_count || 0}
                        </Typography>
                      </CardContent>
                    </Card>
                  </Grid>
                  <Grid item xs={4}>
                    <Card>
                      <CardContent>
                        <Typography variant="caption" color="text.secondary">
                          Total Workers
                        </Typography>
                        <Typography variant="h4">
                          {celeryWorkers.workers?.total_count || 0}
                        </Typography>
                      </CardContent>
                    </Card>
                  </Grid>
                  <Grid item xs={4}>
                    <Card>
                      <CardContent>
                        <Typography variant="caption" color="text.secondary">
                          Total Capacity
                        </Typography>
                        <Typography variant="h4">
                          {celeryWorkers.workers?.total_pool_size || 0}
                        </Typography>
                      </CardContent>
                    </Card>
                  </Grid>
                </Grid>
              </Box>
            )}
          </Paper>
        </AuthenticatedSectionCard>
      )}

      {/* Models Tab */}
      {currentTab === 'models' && (
        <ModelCatalogPanel
          scope={scope}
          ecosystemId={ecosystemId}
          isSuperuser={isSuperuser}
        />
      )}

      {/* Costs Tab - the full dashboard lives on the dedicated Cost Analytics page */}
      {currentTab === 'costs' && (
        <AuthenticatedSectionCard
          title="Cost Analytics"
          description="LLM usage costs, token analytics, and spending trends for this ecosystem."
        >
          <Paper sx={{ p: 3 }}>
            <Typography variant="body1" sx={{ mb: 2 }}>
              Cost analytics has moved to its own page, with cost breakdowns by
              agent, model, and modality, spending trends, workflow costs, and
              token analytics.
            </Typography>
            <Button
              variant="contained"
              onClick={() => navigate(`/ecosystem/${ecosystemSlug}/costs`)}
            >
              Open Cost Analytics
            </Button>
          </Paper>
        </AuthenticatedSectionCard>
      )}

      {currentTab === 'mcp' && <McpMonitoringPanel ecosystemId={ecosystemId} />}

      {currentTab === 'workflows' && <WorkflowsMonitoringPanel ecosystemId={ecosystemId} />}

      {currentTab === 'tracing' && (
        <TracingPanel
          ecosystemId={ecosystemId}
          agentId={scope === 'agent' ? selectedAgentId : undefined}
          height={600}
        />
      )}

      {currentTab === 'public-access' && (
        <PublicAccessMonitoringPanel
          isSuperuser={isSuperuser}
          ecosystemId={ecosystemId}
          ecosystemSlug={ecosystemSlug}
        />
      )}
    </Box>
  );
}

