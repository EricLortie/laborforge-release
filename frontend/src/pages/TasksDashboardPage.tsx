import React, { useCallback, useEffect, useMemo, useState } from 'react'
import ResumeIcon from '@mui/icons-material/CheckCircle'
import CloseIcon from '@mui/icons-material/Close'
import CloudIcon from '@mui/icons-material/Cloud'
import CloudOffIcon from '@mui/icons-material/CloudOff'
import ErrorIcon from '@mui/icons-material/Error'
import FilterIcon from '@mui/icons-material/FilterList'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import PauseIcon from '@mui/icons-material/Pause'
import PieIcon from '@mui/icons-material/PieChart'
import RunIcon from '@mui/icons-material/PlayArrow'
import RefreshIcon from '@mui/icons-material/Refresh'
import TableIcon from '@mui/icons-material/TableChart'
import TimelineIcon from '@mui/icons-material/Timeline'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Divider,
  Drawer,
  Grid,
  IconButton,
  Paper,
  Stack,
  Tab,
  Tabs,
  TextField,
  Typography
} from '@mui/material'
import {
  ArcElement,
  BarElement,
  CategoryScale,
  Chart as ChartJS,
  Filler,
  Legend,
  LineElement,
  LinearScale,
  PointElement,
  Tooltip as ChartTooltip
} from 'chart.js'
import { Bar, Doughnut, Line } from 'react-chartjs-2'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { AuthenticatedSectionCard } from '../components/authenticated'
import { DiscoveryPageHeader } from '../components/common'
import { useEcosystem } from '../components/EcosystemProvider'
import { useSession } from '../components/SessionManager'
import { useTaskWebSocket } from '../hooks/useTaskWebSocket'
import { GameChip, GameTooltip } from '../components/game'

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, BarElement, ArcElement, ChartTooltip, Legend, Filler)

interface ScheduledTask {
  task_id: string
  task_type?: string
  name?: string
  category?: string
  priority?: string
  status?: string
  is_paused?: boolean
  ecosystem_id?: number
  last_run?: string
  next_run?: string
  retry_count?: number
  max_retries?: number
  last_error?: string
  error?: string
  created_at?: string
  updated_at?: string
}

interface TaskDetail extends ScheduledTask {
  description?: string
  schedule?: string
  cron_expression?: string
  timezone?: string
  function_name?: string
  function_params?: any
  result?: any
  execution_history?: any[]
  dependencies?: string
  dependencies_json?: string[]
}

type ViewMode = 'current' | 'all'

function normalizeStatus(t: ScheduledTask): string {
  if (t.is_paused) return 'paused'
  const s = (t.status || '').toLowerCase().trim()
  if (!s) return 'other'
  if (s === 'pending' || s === 'queued') return 'queued'
  if (s === 'running') return 'running'
  if (s === 'failed' || s === 'error') return 'failed'
  if (s === 'completed' || s === 'done' || s === 'success') return 'completed'
  return s
}

function safeLower(v: string | undefined | null): string {
  return (v || '').toLowerCase().trim()
}

function normalizeErrorFingerprint(raw: string): string {
  const s = (raw || '').toString().trim()
  if (!s) return 'unknown'

  // Use first non-empty line, then normalize common noisy tokens.
  const firstLine = s.split('\n').map(x => x.trim()).find(Boolean) || s.slice(0, 200)
  return firstLine
    .replace(/\b0x[0-9a-fA-F]+\b/g, '0x*')
    .replace(/\b\d{2,}\b/g, '*')
    .replace(/[A-F0-9]{8,}/g, '*')
    .replace(/\s+/g, ' ')
    .slice(0, 140)
}

function minutesSince(dateStr?: string): number | null {
  if (!dateStr) return null
  try {
    const t = new Date(dateStr).getTime()
    if (Number.isNaN(t)) return null
    return (Date.now() - t) / 60000
  } catch {
    return null
  }
}

function hourBucket(dateStr: string): string | null {
  try {
    const d = new Date(dateStr)
    if (Number.isNaN(d.getTime())) return null
    const yyyy = d.getFullYear()
    const mm = String(d.getMonth() + 1).padStart(2, '0')
    const dd = String(d.getDate()).padStart(2, '0')
    const hh = String(d.getHours()).padStart(2, '0')
    return `${yyyy}-${mm}-${dd} ${hh}:00`
  } catch {
    return null
  }
}

function buildSeriesFromCounts(labels: string[], data: number[], color: string) {
  return {
    labels,
    datasets: [
      {
        label: 'Runs',
        data,
        borderColor: color,
        backgroundColor: color.replace('1)', '0.2)').replace('rgb', 'rgba'),
        tension: 0.3,
        fill: true
      }
    ]
  }
}

const ChartCard: React.FC<{ title: string; subtitle?: string; height?: number; children: React.ReactNode }> = ({
  title,
  subtitle,
  height = 280,
  children
}) => (
  <Card sx={{ height: '100%' }}>
    <CardContent>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', mb: 1.5 }}>
        <Box>
          <Typography variant="h6" sx={{ fontWeight: 700 }}>
            {title}
          </Typography>
          {subtitle && (
            <Typography variant="caption" color="text.secondary">
              {subtitle}
            </Typography>
          )}
        </Box>
      </Box>
      <Box sx={{ height }}>
        {children}
      </Box>
    </CardContent>
  </Card>
)

export default function TasksDashboardPage() {
  const { id: ecosystemId, slug } = useEcosystem()
  const { user } = useSession()
  const navigate = useNavigate()

  const [tasks, setTasks] = useState<ScheduledTask[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [tab, setTab] = useState<'attention' | 'overview' | 'activity' | 'failures' | 'table'>('attention')
  const [viewMode, setViewMode] = useState<ViewMode>('current')

  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState<string>('all')
  const [typeFilter, setTypeFilter] = useState<string>('all')
  const [categoryFilter, setCategoryFilter] = useState<string>('all')
  const [errorFpFilter, setErrorFpFilter] = useState<string>('all')

  const [drawerOpen, setDrawerOpen] = useState(false)
  const [drawerTab, setDrawerTab] = useState<'summary' | 'error' | 'history' | 'payload'>('summary')
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null)
  const [taskDetail, setTaskDetail] = useState<TaskDetail | null>(null)
  const [taskDetailLoading, setTaskDetailLoading] = useState(false)
  const [taskActionLoading, setTaskActionLoading] = useState(false)

  const canViewAll = Boolean(ecosystemId === 1 && user?.is_superuser)

  useEffect(() => {
    if (!canViewAll && viewMode !== 'current') setViewMode('current')
  }, [canViewAll, viewMode])

  const load = useCallback(async () => {
    try {
      setLoading(true)
      setError(null)
      const url = viewMode === 'all' ? '/api/scheduler/tasks' : `/api/scheduler/tasks/ecosystem/${ecosystemId}`
      const res = await api.get(url)
      setTasks((res.data || []) as ScheduledTask[])
    } catch (e: any) {
      setError(e?.response?.data?.detail || e?.message || 'Failed to load tasks')
    } finally {
      setLoading(false)
    }
  }, [ecosystemId, viewMode])

  useEffect(() => {
    load()
  }, [load])

  const openTaskDrawer = useCallback((taskId: string) => {
    setSelectedTaskId(taskId)
    setDrawerTab('summary')
    setDrawerOpen(true)
  }, [])

  const closeTaskDrawer = useCallback(() => {
    setDrawerOpen(false)
    // keep selectedTaskId so reopening is instant; detail stays cached in memory.
  }, [])

  useEffect(() => {
    const run = async () => {
      if (!drawerOpen || !selectedTaskId) return
      try {
        setTaskDetailLoading(true)
        const res = await api.get(`/api/scheduler/tasks/${selectedTaskId}`)
        setTaskDetail(res.data as TaskDetail)
      } catch (e: any) {
        setError(e?.response?.data?.detail || e?.message || 'Failed to load task detail')
      } finally {
        setTaskDetailLoading(false)
      }
    }
    run()
  }, [drawerOpen, selectedTaskId])

  // Realtime updates: keep dashboard live while you stare at it.
  const onTaskUpdate = useCallback((taskId: string, updates: Partial<ScheduledTask>) => {
    setTasks(prev =>
      prev.map(t => (t.task_id === taskId ? { ...t, ...updates, updated_at: new Date().toISOString() } : t))
    )
  }, [])

  const { isConnected: wsConnected } = useTaskWebSocket({
    ecosystemId,
    enabled: true,
    onTaskUpdate
  })

  const filtered = useMemo(() => {
    const q = search.toLowerCase().trim()
    return tasks.filter(t => {
      const matchesSearch =
        !q ||
        (t.name || '').toLowerCase().includes(q) ||
        (t.task_id || '').toLowerCase().includes(q) ||
        (t.task_type || '').toLowerCase().includes(q) ||
        (t.category || '').toLowerCase().includes(q)
      const matchesStatus = statusFilter === 'all' || normalizeStatus(t) === statusFilter
      const matchesType = typeFilter === 'all' || safeLower(t.task_type) === typeFilter
      const matchesCategory = categoryFilter === 'all' || safeLower(t.category) === categoryFilter
      return matchesSearch && matchesStatus && matchesType && matchesCategory
    })
  }, [tasks, search, statusFilter, typeFilter, categoryFilter])

  const counts = useMemo(() => {
    const map = new Map<string, number>()
    for (const t of filtered) {
      const s = normalizeStatus(t)
      map.set(s, (map.get(s) || 0) + 1)
    }
    const overdue = filtered.filter(t => t.next_run && new Date(t.next_run).getTime() < Date.now()).length
    const scheduled = filtered.filter(t => Boolean(t.next_run)).length
    return {
      total: filtered.length,
      running: map.get('running') || 0,
      queued: map.get('queued') || 0,
      failed: map.get('failed') || 0,
      paused: map.get('paused') || 0,
      completed: map.get('completed') || 0,
      scheduled,
      overdue
    }
  }, [filtered])

  const attention = useMemo(() => {
    const RUNNING_STALE_MIN = 15
    const runningStale = filtered.filter(t => {
      if (normalizeStatus(t) !== 'running') return false
      const mins = minutesSince(t.updated_at || t.last_run || t.created_at)
      return mins != null && mins >= RUNNING_STALE_MIN
    })
    const overdue = filtered.filter(t => t.next_run && new Date(t.next_run).getTime() < Date.now())
    const failed = filtered.filter(t => normalizeStatus(t) === 'failed' || Boolean(t.last_error || t.error))
    const paused = filtered.filter(t => Boolean(t.is_paused))
    const retrying = filtered.filter(t => (t.retry_count || 0) > 0 && normalizeStatus(t) !== 'completed')
    return {
      runningStale,
      overdue,
      failed,
      paused,
      retrying
    }
  }, [filtered])

  const statusDoughnut = useMemo(() => {
    const order = ['running', 'queued', 'paused', 'failed', 'completed', 'other']
    const statusCounts: Array<{ label: string; value: number }> = []
    const map = new Map<string, number>()
    for (const t of filtered) {
      const k = normalizeStatus(t)
      map.set(k, (map.get(k) || 0) + 1)
    }
    for (const k of order) statusCounts.push({ label: k, value: map.get(k) || 0 })
    const labels = statusCounts.filter(x => x.value > 0).map(x => x.label)
    const data = statusCounts.filter(x => x.value > 0).map(x => x.value)
    const colors = [
      'rgba(33, 150, 243, 0.85)',   // running
      'rgba(255, 152, 0, 0.85)',    // queued
      'rgba(158, 158, 158, 0.75)',  // paused
      'rgba(244, 67, 54, 0.85)',    // failed
      'rgba(76, 175, 80, 0.75)',    // completed
      'rgba(156, 39, 176, 0.6)'     // other
    ].slice(0, labels.length)
    return {
      data: {
        labels,
        datasets: [
          {
            data,
            backgroundColor: colors,
            borderColor: colors.map(() => 'rgba(0,0,0,0)'),
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: '70%',
        plugins: {
          legend: { position: 'right' as const }
        }
      }
    }
  }, [filtered])

  const categoryBar = useMemo(() => {
    const m = new Map<string, number>()
    for (const t of filtered) {
      const k = (t.category || 'unknown').toLowerCase().trim() || 'unknown'
      m.set(k, (m.get(k) || 0) + 1)
    }
    const top = Array.from(m.entries())
      .sort((a, b) => b[1] - a[1])
      .slice(0, 10)
    const labels = top.map(([k]) => k)
    const data = top.map(([, v]) => v)
    return {
      data: {
        labels,
        datasets: [
          {
            label: 'Tasks',
            data,
            backgroundColor: 'rgba(156, 39, 176, 0.6)',
            borderColor: 'rgba(156, 39, 176, 1)',
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { y: { beginAtZero: true } }
      }
    }
  }, [filtered])

  const typeBar = useMemo(() => {
    const m = new Map<string, number>()
    for (const t of filtered) {
      const k = (t.task_type || 'unknown').toLowerCase().trim() || 'unknown'
      m.set(k, (m.get(k) || 0) + 1)
    }
    const top = Array.from(m.entries())
      .sort((a, b) => b[1] - a[1])
      .slice(0, 8)
    const labels = top.map(([k]) => k)
    const data = top.map(([, v]) => v)
    return {
      data: {
        labels,
        datasets: [
          {
            label: 'Tasks',
            data,
            backgroundColor: 'rgba(33, 150, 243, 0.45)',
            borderColor: 'rgba(33, 150, 243, 1)',
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { y: { beginAtZero: true } }
      }
    }
  }, [filtered])

  const activityLine = useMemo(() => {
    // last 24h, bucketed by hour
    const now = Date.now()
    const buckets: Record<string, number> = {}
    for (let i = 23; i >= 0; i--) {
      const d = new Date(now - i * 3600_000)
      const key = hourBucket(d.toISOString())
      if (key) buckets[key] = 0
    }
    for (const t of filtered) {
      if (!t.last_run) continue
      const b = hourBucket(t.last_run)
      if (!b) continue
      if (b in buckets) buckets[b] += 1
    }
    const labels = Object.keys(buckets)
    const data = labels.map(l => buckets[l] || 0)
    return {
      data: buildSeriesFromCounts(labels, data, 'rgba(76, 175, 80, 1)'),
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index' as const, intersect: false },
        plugins: { legend: { display: false } },
        scales: {
          y: { beginAtZero: true, ticks: { precision: 0 } }
        }
      }
    }
  }, [filtered])

  const failures = useMemo(() => {
    const rows = filtered
      .filter(t => normalizeStatus(t) === 'failed' || Boolean(t.last_error || t.error))
      .map(t => ({
        ...t,
        _error: (t.last_error || t.error || '').toString()
      }))
      .sort((a, b) => (b.last_run || '').localeCompare(a.last_run || ''))
    return rows
  }, [filtered])

  const errorFingerprints = useMemo(() => {
    const m = new Map<string, { fp: string; count: number }>()
    for (const t of failures) {
      const fp = normalizeErrorFingerprint(t._error)
      if (!m.has(fp)) m.set(fp, { fp, count: 0 })
      m.get(fp)!.count += 1
    }
    return Array.from(m.values()).sort((a, b) => b.count - a.count)
  }, [failures])

  const filteredFailures = useMemo(() => {
    if (errorFpFilter === 'all') return failures
    return failures.filter(t => normalizeErrorFingerprint(t._error) === errorFpFilter)
  }, [failures, errorFpFilter])

  const errorBar = useMemo(() => {
    const top = errorFingerprints.slice(0, 10)
    const labels = top.map(x => x.fp)
    const data = top.map(x => x.count)
    return {
      data: {
        labels,
        datasets: [
          {
            label: 'Failures',
            data,
            backgroundColor: 'rgba(244, 67, 54, 0.55)',
            borderColor: 'rgba(244, 67, 54, 1)',
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { y: { beginAtZero: true, ticks: { precision: 0 } } }
      }
    }
  }, [errorFingerprints])

  const retryDistribution = useMemo(() => {
    // Buckets: 0,1,2,3,4,5+
    const buckets = new Map<string, number>([['0', 0], ['1', 0], ['2', 0], ['3', 0], ['4', 0], ['5+', 0]])
    for (const t of filtered) {
      const c = t.retry_count || 0
      const key = c >= 5 ? '5+' : String(c)
      buckets.set(key, (buckets.get(key) || 0) + 1)
    }
    const labels = ['0', '1', '2', '3', '4', '5+']
    const data = labels.map(l => buckets.get(l) || 0)
    return {
      data: {
        labels,
        datasets: [
          {
            label: 'Tasks',
            data,
            backgroundColor: 'rgba(255, 152, 0, 0.55)',
            borderColor: 'rgba(255, 152, 0, 1)',
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { y: { beginAtZero: true, ticks: { precision: 0 } } }
      }
    }
  }, [filtered])

  const retryByCategory = useMemo(() => {
    const m = new Map<string, { sum: number; n: number }>()
    for (const t of filtered) {
      const cat = (t.category || 'unknown').toLowerCase().trim() || 'unknown'
      const cur = m.get(cat) || { sum: 0, n: 0 }
      cur.sum += (t.retry_count || 0)
      cur.n += 1
      m.set(cat, cur)
    }
    const top = Array.from(m.entries())
      .map(([k, v]) => ({ k, avg: v.n ? v.sum / v.n : 0, n: v.n }))
      .sort((a, b) => b.avg - a.avg)
      .slice(0, 10)
    const labels = top.map(x => x.k)
    const data = top.map(x => Number(x.avg.toFixed(2)))
    return {
      data: {
        labels,
        datasets: [
          {
            label: 'Avg retries',
            data,
            backgroundColor: 'rgba(33, 150, 243, 0.45)',
            borderColor: 'rgba(33, 150, 243, 1)',
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { y: { beginAtZero: true } }
      }
    }
  }, [filtered])

  const uniqueTypes = useMemo(() => {
    const s = new Set<string>()
    for (const t of tasks) s.add((t.task_type || 'unknown').toLowerCase().trim() || 'unknown')
    return Array.from(s).sort()
  }, [tasks])

  const uniqueCategories = useMemo(() => {
    const s = new Set<string>()
    for (const t of tasks) s.add((t.category || 'unknown').toLowerCase().trim() || 'unknown')
    return Array.from(s).sort()
  }, [tasks])

  return (
    <Box sx={{ p: 3 }}>
      <DiscoveryPageHeader
        title="Tasks Dashboard"
        description="Operational overview of scheduled and background work, including failures, retries, queue pressure, and drilldowns."
        actions={
          <Stack direction="row" spacing={1}>
            {canViewAll && (
              <GameChip
                clickable
                color={viewMode === 'all' ? 'primary' : 'default'}
                label={viewMode === 'all' ? 'All ecosystems' : 'Current ecosystem'}
                onClick={() => setViewMode(v => (v === 'all' ? 'current' : 'all'))}
              />
            )}
            <GameTooltip title={wsConnected ? 'Real-time updates active' : 'Reconnecting...'}>
              <Box sx={{ display: 'flex', alignItems: 'center', px: 1 }}>
                {wsConnected ? <CloudIcon color="success" /> : <CloudOffIcon color="disabled" />}
              </Box>
            </GameTooltip>
            <GameTooltip title="Refresh">
              <IconButton onClick={load} disabled={loading}>
                <RefreshIcon />
              </IconButton>
            </GameTooltip>
            <Button
              variant="outlined"
              startIcon={<TableIcon />}
              onClick={() => navigate(`/ecosystem/${slug}/tasks`)}
            >
              Task Management
            </Button>
          </Stack>
        }
      />

      {error && (
        <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError(null)}>
          {error}
        </Alert>
      )}

      <AuthenticatedSectionCard
        title="Filters"
        description="Search by task metadata and quickly narrow the dashboard focus by status, type, category, and error fingerprint."
        sx={{ mb: 2 }}
      >
        <Grid container spacing={2} alignItems="center">
          <Grid item xs={12} md={5}>
            <TextField
              fullWidth
              label="Search tasks"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              InputProps={{ startAdornment: <FilterIcon sx={{ mr: 1 }} /> }}
            />
          </Grid>
          <Grid item xs={12} md={7}>
            <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
              <GameChip clickable label={statusFilter === 'all' ? 'Status: all' : `Status: ${statusFilter}`} onClick={() => setStatusFilter('all')} />
              <GameChip clickable label={typeFilter === 'all' ? 'Type: all' : `Type: ${typeFilter}`} onClick={() => setTypeFilter('all')} />
              <GameChip clickable label={categoryFilter === 'all' ? 'Category: all' : `Category: ${categoryFilter}`} onClick={() => setCategoryFilter('all')} />
              {uniqueTypes.slice(0, 5).map(t => (
                <GameChip key={t} size="small" clickable label={t} onClick={() => setTypeFilter(t)} />
              ))}
              {uniqueCategories.slice(0, 5).map(c => (
                <GameChip key={c} size="small" clickable label={c} onClick={() => setCategoryFilter(c)} />
              ))}
            </Stack>
          </Grid>
        </Grid>
      </AuthenticatedSectionCard>

      <AuthenticatedSectionCard
        title="Status Summary"
        description="Current aggregate counts for the task set in view."
        sx={{ mb: 2 }}
      >
        <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
          <GameChip label={`Total: ${counts.total}`} />
          <GameChip label={`Running: ${counts.running}`} color="info" />
          <GameChip label={`Queued: ${counts.queued}`} color="warning" />
          <GameChip label={`Failed: ${counts.failed}`} color="error" icon={<ErrorIcon />} />
          <GameChip label={`Paused: ${counts.paused}`} />
          <GameChip label={`Completed: ${counts.completed}`} color="success" />
          <GameChip label={`Scheduled: ${counts.scheduled}`} />
          <GameChip label={`Overdue: ${counts.overdue}`} color={counts.overdue > 0 ? 'warning' : 'default'} />
        </Stack>
      </AuthenticatedSectionCard>

      <AuthenticatedSectionCard
        title="Dashboard Views"
        description="Switch between attention, overview, activity, failures, and table views."
        sx={{ mb: 2 }}
      >
        <Tabs
          value={tab}
          onChange={(_, v) => setTab(v)}
          variant="scrollable"
          scrollButtons="auto"
        >
          <Tab icon={<WarningIcon />} iconPosition="start" value="attention" label="Attention" />
          <Tab icon={<PieIcon />} iconPosition="start" value="overview" label="Overview" />
          <Tab icon={<TimelineIcon />} iconPosition="start" value="activity" label="Activity" />
          <Tab icon={<ErrorIcon />} iconPosition="start" value="failures" label={`Failures (${filteredFailures.length})`} />
          <Tab icon={<TableIcon />} iconPosition="start" value="table" label="Table" />
        </Tabs>
      </AuthenticatedSectionCard>

      {tab === 'attention' && (
        <Grid container spacing={2}>
          <Grid item xs={12} md={6}>
            <Card>
              <CardContent>
                <Typography variant="h6" sx={{ fontWeight: 800, mb: 1 }}>
                  Needs attention
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  These are the “quick wins” to look at first.
                </Typography>

                <Box sx={{ mt: 2, display: 'grid', gap: 1.25 }}>
                  <Paper variant="outlined" sx={{ p: 1.5 }}>
                    <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 2 }}>
                      <Box>
                        <Typography sx={{ fontWeight: 800 }}>Failed tasks</Typography>
                        <Typography variant="caption" color="text.secondary">
                          Grouped errors + drilldown into root causes
                        </Typography>
                      </Box>
                      <Stack direction="row" spacing={1} alignItems="center">
                        <GameChip label={attention.failed.length} color={attention.failed.length > 0 ? 'error' : 'default'} />
                        <Button
                          size="small"
                          variant="outlined"
                          onClick={() => {
                            setTab('failures')
                            setErrorFpFilter('all')
                          }}
                        >
                          Review
                        </Button>
                      </Stack>
                    </Box>
                  </Paper>

                  <Paper variant="outlined" sx={{ p: 1.5 }}>
                    <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 2 }}>
                      <Box>
                        <Typography sx={{ fontWeight: 800 }}>Overdue schedules</Typography>
                        <Typography variant="caption" color="text.secondary">
                          next_run is in the past
                        </Typography>
                      </Box>
                      <Stack direction="row" spacing={1} alignItems="center">
                        <GameChip label={attention.overdue.length} color={attention.overdue.length > 0 ? 'warning' : 'default'} />
                      </Stack>
                    </Box>
                    {attention.overdue.slice(0, 5).map(t => (
                      <Box key={t.task_id} sx={{ mt: 1 }}>
                        <Button
                          size="small"
                          variant="text"
                          onClick={() => openTaskDrawer(t.task_id)}
                          sx={{ textTransform: 'none', justifyContent: 'flex-start' }}
                          fullWidth
                        >
                          <Box sx={{ textAlign: 'left' }}>
                            <Typography sx={{ fontWeight: 700 }} noWrap>
                              {t.name || 'Unnamed Task'}
                            </Typography>
                            <Typography variant="caption" color="text.secondary" sx={{ fontFamily: 'monospace' }}>
                              {t.task_id}
                            </Typography>
                          </Box>
                        </Button>
                      </Box>
                    ))}
                  </Paper>

                  <Paper variant="outlined" sx={{ p: 1.5 }}>
                    <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 2 }}>
                      <Box>
                        <Typography sx={{ fontWeight: 800 }}>Running too long</Typography>
                        <Typography variant="caption" color="text.secondary">
                          Running and stale for 15+ minutes
                        </Typography>
                      </Box>
                      <GameChip label={attention.runningStale.length} color={attention.runningStale.length > 0 ? 'warning' : 'default'} />
                    </Box>
                    {attention.runningStale.slice(0, 5).map(t => (
                      <Box key={t.task_id} sx={{ mt: 1 }}>
                        <Button
                          size="small"
                          variant="text"
                          onClick={() => openTaskDrawer(t.task_id)}
                          sx={{ textTransform: 'none', justifyContent: 'flex-start' }}
                          fullWidth
                        >
                          <Box sx={{ textAlign: 'left' }}>
                            <Typography sx={{ fontWeight: 700 }} noWrap>
                              {t.name || 'Unnamed Task'}
                            </Typography>
                            <Typography variant="caption" color="text.secondary" sx={{ fontFamily: 'monospace' }}>
                              {t.task_id}
                            </Typography>
                          </Box>
                        </Button>
                      </Box>
                    ))}
                  </Paper>
                </Box>
              </CardContent>
            </Card>
          </Grid>

          <Grid item xs={12} md={6}>
            <Grid container spacing={2}>
              <Grid item xs={12}>
                <ChartCard title="Top failure fingerprints" subtitle="Most common failure signatures" height={280}>
                  <Bar data={errorBar.data as any} options={errorBar.options as any} />
                </ChartCard>
              </Grid>
              <Grid item xs={12}>
                <ChartCard title="Retry pressure" subtitle="How many retries tasks are carrying" height={280}>
                  <Bar data={retryDistribution.data as any} options={retryDistribution.options as any} />
                </ChartCard>
              </Grid>
            </Grid>
          </Grid>
        </Grid>
      )}

      {tab === 'overview' && (
        <Grid container spacing={2}>
          <Grid item xs={12} md={4}>
            <ChartCard title="Status distribution" subtitle="What’s happening right now" height={260}>
              <Box sx={{ position: 'relative', height: '100%' }}>
                <Doughnut data={statusDoughnut.data as any} options={statusDoughnut.options as any} />
                <Box sx={{ position: 'absolute', top: '50%', left: '50%', transform: 'translate(-50%, -50%)', textAlign: 'center', pointerEvents: 'none' }}>
                  <Typography variant="h4" sx={{ fontWeight: 800, lineHeight: 1 }}>
                    {counts.total}
                  </Typography>
                  <Typography variant="caption" color="text.secondary">Tasks</Typography>
                </Box>
              </Box>
            </ChartCard>
          </Grid>
          <Grid item xs={12} md={4}>
            <ChartCard title="Task types" subtitle="Top types in current view" height={260}>
              <Bar data={typeBar.data as any} options={typeBar.options as any} />
            </ChartCard>
          </Grid>
          <Grid item xs={12} md={4}>
            <ChartCard title="Task categories" subtitle="Top categories in current view" height={260}>
              <Bar data={categoryBar.data as any} options={categoryBar.options as any} />
            </ChartCard>
          </Grid>

          <Grid item xs={12} md={6}>
            <ChartCard title="Retry pressure by category" subtitle="Avg retries per task (top 10)" height={300}>
              <Bar data={retryByCategory.data as any} options={retryByCategory.options as any} />
            </ChartCard>
          </Grid>
          <Grid item xs={12} md={6}>
            <ChartCard title="Top failure fingerprints" subtitle="Click a fingerprint chip to drill down" height={300}>
              <Box sx={{ height: 220 }}>
                <Bar data={errorBar.data as any} options={errorBar.options as any} />
              </Box>
              <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap sx={{ mt: 1 }}>
                <GameChip
                  size="small"
                  clickable
                  label={errorFpFilter === 'all' ? 'All errors' : 'All errors'}
                  color={errorFpFilter === 'all' ? 'primary' : 'default'}
                  onClick={() => setErrorFpFilter('all')}
                />
                {errorFingerprints.slice(0, 6).map(fp => (
                  <GameChip
                    key={fp.fp}
                    size="small"
                    clickable
                    label={`${fp.count} · ${fp.fp}`}
                    onClick={() => {
                      setErrorFpFilter(fp.fp)
                      setTab('failures')
                    }}
                    sx={{ maxWidth: 360 }}
                  />
                ))}
              </Stack>
            </ChartCard>
          </Grid>
        </Grid>
      )}

      {tab === 'activity' && (
        <Grid container spacing={2}>
          <Grid item xs={12}>
            <ChartCard title="Runs over time" subtitle="Last 24 hours (hour buckets)" height={320}>
              <Line data={activityLine.data as any} options={activityLine.options as any} />
            </ChartCard>
          </Grid>
        </Grid>
      )}

      {tab === 'failures' && (
        <Grid container spacing={2}>
          <Grid item xs={12}>
            <Card>
              <CardContent>
                <Typography variant="h6" sx={{ fontWeight: 800, mb: 1 }}>
                  Failure explorer
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  Click a task to open detail (execution history + payloads).
                </Typography>

                <Box sx={{ mt: 1.5, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap' }}>
                  <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
                    <GameChip
                      size="small"
                      clickable
                      label={errorFpFilter === 'all' ? 'Fingerprint: all' : 'Fingerprint: filtered'}
                      color={errorFpFilter === 'all' ? 'default' : 'primary'}
                      onClick={() => setErrorFpFilter('all')}
                    />
                    {errorFpFilter !== 'all' && (
                      <GameChip
                        size="small"
                        color="primary"
                        label={errorFpFilter}
                        onDelete={() => setErrorFpFilter('all')}
                        sx={{ maxWidth: 520 }}
                      />
                    )}
                  </Stack>
                  <Typography variant="caption" color="text.secondary">
                    Showing {filteredFailures.length} of {failures.length}
                  </Typography>
                </Box>

                <Box sx={{ mt: 2, display: 'grid', gap: 1.5 }}>
                  {filteredFailures.slice(0, 40).map(t => (
                    <Paper
                      key={t.task_id}
                      variant="outlined"
                      sx={{ p: 1.5, cursor: 'pointer', '&:hover': { bgcolor: 'action.hover' } }}
                      onClick={() => openTaskDrawer(t.task_id)}
                    >
                      <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 2 }}>
                        <Box sx={{ minWidth: 0 }}>
                          <Typography sx={{ fontWeight: 700, lineHeight: 1.3 }}>
                            {t.name || 'Unnamed Task'}
                          </Typography>
                          <Typography variant="caption" sx={{ fontFamily: 'monospace', color: 'text.secondary' }}>
                            {t.task_id}
                          </Typography>
                          {t._error && (
                            <Typography variant="body2" sx={{ mt: 0.5, color: 'error.main' }}>
                              {t._error.slice(0, 220)}
                              {t._error.length > 220 ? '…' : ''}
                            </Typography>
                          )}
                        </Box>

                        <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
                          <GameChip size="small" label={normalizeStatus(t)} color="error" />
                          {t.category && <GameChip size="small" label={t.category} variant="outlined" />}
                          {t.task_type && <GameChip size="small" label={t.task_type} variant="outlined" />}
                          <GameChip size="small" label={`retries ${t.retry_count || 0}/${t.max_retries ?? '-'}`} />
                          <GameTooltip title="Open task detail">
                            <IconButton onClick={(e) => { e.stopPropagation(); navigate(`/ecosystem/${slug}/tasks/${t.task_id}`) }}>
                              <OpenInNewIcon fontSize="small" />
                            </IconButton>
                          </GameTooltip>
                        </Stack>
                      </Box>
                    </Paper>
                  ))}

                  {filteredFailures.length === 0 && (
                    <Alert severity="success">No failures in the current view.</Alert>
                  )}
                </Box>
              </CardContent>
            </Card>
          </Grid>
        </Grid>
      )}

      {tab === 'table' && (
        <Alert severity="info">
          Use the operational table on the Task Management page (actions, bulk ops, filters). This dashboard is focused on “understand + investigate”.
        </Alert>
      )}

      {/* Drilldown drawer (lazy fetch) */}
      <Drawer
        anchor="right"
        open={drawerOpen}
        onClose={closeTaskDrawer}
        PaperProps={{ sx: { width: { xs: '100%', sm: 520, md: 640 }, p: 2 } }}
      >
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 2 }}>
          <Box sx={{ minWidth: 0 }}>
            <Typography variant="h6" sx={{ fontWeight: 900 }} noWrap>
              {taskDetail?.name || selectedTaskId || 'Task'}
            </Typography>
            <Typography variant="caption" sx={{ fontFamily: 'monospace', color: 'text.secondary' }}>
              {selectedTaskId}
            </Typography>
          </Box>
          <IconButton onClick={closeTaskDrawer}>
            <CloseIcon />
          </IconButton>
        </Box>

        <Box sx={{ mt: 1.5, display: 'flex', gap: 1, flexWrap: 'wrap' }}>
          <Button
            size="small"
            variant="outlined"
            startIcon={<OpenInNewIcon />}
            onClick={() => selectedTaskId && navigate(`/ecosystem/${slug}/tasks/${selectedTaskId}`)}
            disabled={!selectedTaskId}
          >
            Open detail
          </Button>

          <Button
            size="small"
            variant="outlined"
            startIcon={<RunIcon />}
            disabled={!selectedTaskId || taskActionLoading}
            onClick={async () => {
              if (!selectedTaskId) return
              try {
                setTaskActionLoading(true)
                await api.post(`/api/scheduler/tasks/${selectedTaskId}/trigger`)
              } finally {
                setTaskActionLoading(false)
              }
            }}
          >
            Trigger
          </Button>

          {taskDetail?.is_paused ? (
            <Button
              size="small"
              variant="outlined"
              startIcon={<ResumeIcon />}
              disabled={!selectedTaskId || taskActionLoading}
              onClick={async () => {
                if (!selectedTaskId) return
                try {
                  setTaskActionLoading(true)
                  await api.post(`/api/scheduler/tasks/${selectedTaskId}/resume`)
                } finally {
                  setTaskActionLoading(false)
                }
              }}
            >
              Resume
            </Button>
          ) : (
            <Button
              size="small"
              variant="outlined"
              startIcon={<PauseIcon />}
              disabled={!selectedTaskId || taskActionLoading}
              onClick={async () => {
                if (!selectedTaskId) return
                try {
                  setTaskActionLoading(true)
                  await api.post(`/api/scheduler/tasks/${selectedTaskId}/pause`)
                } finally {
                  setTaskActionLoading(false)
                }
              }}
            >
              Pause
            </Button>
          )}
        </Box>

        <Divider sx={{ my: 2 }} />

        <Tabs
          value={drawerTab}
          onChange={(_, v) => setDrawerTab(v)}
          variant="scrollable"
          scrollButtons="auto"
        >
          <Tab value="summary" label="Summary" />
          <Tab value="error" label="Error" />
          <Tab value="history" label="History" />
          <Tab value="payload" label="Payload" />
        </Tabs>

        <Box sx={{ mt: 2 }}>
          {taskDetailLoading && <Alert severity="info">Loading task detail…</Alert>}

          {!taskDetailLoading && drawerTab === 'summary' && (
            <Box sx={{ display: 'grid', gap: 1 }}>
              <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
                <GameChip size="small" label={normalizeStatus(taskDetail || ({ task_id: '' } as any))} />
                {taskDetail?.task_type && <GameChip size="small" label={taskDetail.task_type} variant="outlined" />}
                {taskDetail?.category && <GameChip size="small" label={taskDetail.category} variant="outlined" />}
                {taskDetail?.priority && <GameChip size="small" label={`priority: ${taskDetail.priority}`} />}
                <GameChip size="small" label={`retries: ${taskDetail?.retry_count || 0}/${taskDetail?.max_retries ?? '-'}`} />
              </Stack>

              <Paper variant="outlined" sx={{ p: 1.5 }}>
                <Typography variant="caption" color="text.secondary">Scheduling</Typography>
                <Typography sx={{ fontWeight: 700 }}>
                  next_run: {taskDetail?.next_run || 'Not scheduled'}
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  last_run: {taskDetail?.last_run || 'Never'}
                </Typography>
              </Paper>

              {taskDetail?.description && (
                <Paper variant="outlined" sx={{ p: 1.5 }}>
                  <Typography variant="caption" color="text.secondary">Description</Typography>
                  <Typography sx={{ whiteSpace: 'pre-wrap' }}>{taskDetail.description}</Typography>
                </Paper>
              )}
            </Box>
          )}

          {!taskDetailLoading && drawerTab === 'error' && (
            <Paper variant="outlined" sx={{ p: 1.5 }}>
              <Typography variant="caption" color="text.secondary">
                Fingerprint: {normalizeErrorFingerprint(taskDetail?.last_error || taskDetail?.error || '')}
              </Typography>
              <Typography sx={{ mt: 1, whiteSpace: 'pre-wrap', fontFamily: 'monospace', fontSize: 12, color: 'error.main' }}>
                {(taskDetail?.last_error || taskDetail?.error || 'No error captured').toString()}
              </Typography>
            </Paper>
          )}

          {!taskDetailLoading && drawerTab === 'history' && (
            <Paper variant="outlined" sx={{ p: 1.5 }}>
              <Typography variant="caption" color="text.secondary">
                Execution history (raw)
              </Typography>
              <Box sx={{ mt: 1, maxHeight: 420, overflow: 'auto' }}>
                <pre style={{ margin: 0, fontSize: 12, whiteSpace: 'pre-wrap' }}>
                  {JSON.stringify(taskDetail?.execution_history || [], null, 2)}
                </pre>
              </Box>
            </Paper>
          )}

          {!taskDetailLoading && drawerTab === 'payload' && (
            <Paper variant="outlined" sx={{ p: 1.5 }}>
              <Typography variant="caption" color="text.secondary">
                Function payload
              </Typography>
              <Box sx={{ mt: 1, maxHeight: 420, overflow: 'auto' }}>
                <pre style={{ margin: 0, fontSize: 12, whiteSpace: 'pre-wrap' }}>
                  {JSON.stringify(
                    {
                      function_name: taskDetail?.function_name,
                      function_params: taskDetail?.function_params,
                      result: taskDetail?.result,
                      dependencies_json: taskDetail?.dependencies_json,
                      dependencies: taskDetail?.dependencies
                    },
                    null,
                    2
                  )}
                </pre>
              </Box>
            </Paper>
          )}
        </Box>
      </Drawer>
    </Box>
  )
}

