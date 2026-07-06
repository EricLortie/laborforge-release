import React, { useMemo } from 'react'
import {
  Box,
  Card,
  CardContent,
  Grid,
  Stack,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { ArcElement, Chart as ChartJS, Legend, Tooltip as ChartTooltip } from 'chart.js'
import { Doughnut } from 'react-chartjs-2'
import { GameChip } from '../game'

ChartJS.register(ArcElement, ChartTooltip, Legend)

export interface TaskLike {
  status?: string
  is_paused?: boolean
  task_type?: string
  priority?: string
  category?: string
  ecosystem_id?: number
}

export interface TaskDashboardProps {
  tasks: TaskLike[]
  title?: string
  subtitle?: string
}

type Bucket = {
  label: string
  value: number
}

function normalizeStatus(task: TaskLike): string {
  if (task.is_paused) return 'paused'
  const s = (task.status || '').toLowerCase().trim()
  if (!s) return 'other'
  if (s === 'pending' || s === 'queued') return 'queued'
  if (s === 'running') return 'running'
  if (s === 'failed' || s === 'error') return 'failed'
  if (s === 'completed' || s === 'done' || s === 'success') return 'completed'
  return s
}

function countBy<T extends string>(values: Array<T | undefined | null>, order?: T[]): Bucket[] {
  const map = new Map<string, number>()
  for (const v0 of values) {
    const v = (v0 || 'unknown').toString()
    map.set(v, (map.get(v) || 0) + 1)
  }

  const entries = Array.from(map.entries()).map(([label, value]) => ({ label, value }))

  if (order && order.length) {
    const orderIdx = new Map<string, number>(order.map((o, i) => [o, i]))
    return entries.sort((a, b) => (orderIdx.get(a.label) ?? 999) - (orderIdx.get(b.label) ?? 999))
  }

  // default: largest first
  return entries.sort((a, b) => b.value - a.value)
}

function buildDoughnutData(
  buckets: Bucket[],
  colors: string[],
  borderColors: string[]
) {
  return {
    labels: buckets.map(b => b.label),
    datasets: [
      {
        data: buckets.map(b => b.value),
        backgroundColor: colors,
        borderColor: borderColors,
        borderWidth: 2
      }
    ]
  }
}

export const TaskDashboard: React.FC<TaskDashboardProps> = ({
  tasks,
  title = 'Dashboard',
  subtitle
}) => {
  const theme = useTheme()
  const isDesktop = useMediaQuery(theme.breakpoints.up('md'))

  const normalized = useMemo(() => tasks || [], [tasks])

  const total = normalized.length

  const statusBuckets = useMemo(() => {
    const values = normalized.map(t => normalizeStatus(t))
    const b = countBy(values, ['running', 'queued', 'paused', 'failed', 'completed', 'other'] as any)
    // collapse rare statuses into "other"
    const known = new Set(['running', 'queued', 'paused', 'failed', 'completed', 'other'])
    const otherCount = b
      .filter(x => !known.has(x.label))
      .reduce((acc, x) => acc + x.value, 0)
    const core = b.filter(x => known.has(x.label) && x.label !== 'other')
    const existingOther = b.find(x => x.label === 'other')?.value || 0
    return [...core, { label: 'other', value: existingOther + otherCount }].filter(x => x.value > 0)
  }, [normalized])

  const typeBuckets = useMemo(() => {
    const values = normalized.map(t => (t.task_type || 'unknown').toLowerCase().trim() || 'unknown')
    const b = countBy(values as any)
    return b.slice(0, 6)
  }, [normalized])

  const priorityBuckets = useMemo(() => {
    const values = normalized.map(t => (t.priority || 'normal').toLowerCase().trim() || 'normal')
    return countBy(values as any, ['high', 'normal', 'low', 'unknown'] as any).filter(x => x.value > 0)
  }, [normalized])

  const statusCounts = useMemo(() => {
    const map = new Map<string, number>()
    for (const t of normalized) {
      const k = normalizeStatus(t)
      map.set(k, (map.get(k) || 0) + 1)
    }
    return {
      running: map.get('running') || 0,
      queued: map.get('queued') || 0,
      failed: map.get('failed') || 0,
      paused: map.get('paused') || 0,
      completed: map.get('completed') || 0
    }
  }, [normalized])

  const paletteColors = [
    theme.palette.primary.main,
    theme.palette.secondary.main,
    theme.palette.info.main,
    theme.palette.success.main,
    theme.palette.warning.main,
    theme.palette.error.main,
    theme.palette.grey[500]
  ]
  const borderColors = paletteColors.map(() => theme.palette.background.paper)

  const statusData = useMemo(
    () => buildDoughnutData(statusBuckets, paletteColors.slice(0, statusBuckets.length), borderColors.slice(0, statusBuckets.length)),
    [statusBuckets, paletteColors, borderColors]
  )
  const typeData = useMemo(
    () => buildDoughnutData(typeBuckets, paletteColors.slice(0, typeBuckets.length), borderColors.slice(0, typeBuckets.length)),
    [typeBuckets, paletteColors, borderColors]
  )
  const priorityData = useMemo(
    () => buildDoughnutData(priorityBuckets, paletteColors.slice(0, priorityBuckets.length), borderColors.slice(0, priorityBuckets.length)),
    [priorityBuckets, paletteColors, borderColors]
  )

  const commonOptions = useMemo(
    () => ({
      responsive: true,
      maintainAspectRatio: false,
      cutout: '70%',
      plugins: {
        legend: {
          position: (isDesktop ? 'right' : 'bottom') as const,
          labels: {
            usePointStyle: true,
            padding: 16
          }
        },
        tooltip: {
          callbacks: {
            label: (ctx: any) => {
              const label = ctx.label || ''
              const value = ctx.parsed || 0
              const pct = total > 0 ? ((value / total) * 100).toFixed(1) : '0.0'
              return `${label}: ${value} (${pct}%)`
            }
          }
        }
      }
    }),
    [isDesktop, total]
  )

  return (
    <Card sx={{ bgcolor: 'background.paper' }}>
      <CardContent>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 2, mb: 2 }}>
          <Box>
            <Typography variant="h6" sx={{ fontWeight: 700 }}>
              {title}
            </Typography>
            <Typography variant="caption" color="text.secondary">
              {subtitle || `${total} task${total === 1 ? '' : 's'} in current view`}
            </Typography>
          </Box>

          <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
            <GameChip size="small" label={`Running: ${statusCounts.running}`} color="info" />
            <GameChip size="small" label={`Queued: ${statusCounts.queued}`} color="warning" />
            <GameChip size="small" label={`Failed: ${statusCounts.failed}`} color="error" />
            <GameChip size="small" label={`Paused: ${statusCounts.paused}`} color="default" />
            <GameChip size="small" label={`Completed: ${statusCounts.completed}`} color="success" />
          </Stack>
        </Box>

        <Grid container spacing={2}>
          <Grid item xs={12} md={4}>
            <Card variant="outlined" sx={{ height: '100%' }}>
              <CardContent>
                <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 1 }}>
                  Status breakdown
                </Typography>
                <Box sx={{ height: 260, position: 'relative' }}>
                  <Doughnut data={statusData as any} options={commonOptions as any} />
                  <Box
                    sx={{
                      position: 'absolute',
                      top: '50%',
                      left: '50%',
                      transform: 'translate(-50%, -50%)',
                      textAlign: 'center',
                      pointerEvents: 'none'
                    }}
                  >
                    <Typography variant="h4" sx={{ fontWeight: 800, lineHeight: 1 }}>
                      {total}
                    </Typography>
                    <Typography variant="caption" color="text.secondary">
                      Total
                    </Typography>
                  </Box>
                </Box>
              </CardContent>
            </Card>
          </Grid>

          <Grid item xs={12} md={4}>
            <Card variant="outlined" sx={{ height: '100%' }}>
              <CardContent>
                <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 1 }}>
                  Type breakdown
                </Typography>
                <Box sx={{ height: 260 }}>
                  <Doughnut data={typeData as any} options={commonOptions as any} />
                </Box>
              </CardContent>
            </Card>
          </Grid>

          <Grid item xs={12} md={4}>
            <Card variant="outlined" sx={{ height: '100%' }}>
              <CardContent>
                <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 1 }}>
                  Priority breakdown
                </Typography>
                <Box sx={{ height: 260 }}>
                  <Doughnut data={priorityData as any} options={commonOptions as any} />
                </Box>
              </CardContent>
            </Card>
          </Grid>
        </Grid>
      </CardContent>
    </Card>
  )
}

