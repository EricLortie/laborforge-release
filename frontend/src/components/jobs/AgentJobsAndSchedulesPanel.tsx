import React, { useMemo, useState } from 'react'
import ScheduleIcon from '@mui/icons-material/Schedule'
import {
  Box,
  Divider,
  Paper,
  Typography
} from '@mui/material'
import { formatLocalDateTime } from '../../utils/jobSchedules'
import { GameChip } from '../game'

export type ScheduledTaskSummary = {
  key: string
  display_name?: string
  description?: string
  enabled?: boolean
  cadence?: { cron?: string; interval_minutes?: number }
  next_run_at?: string | null
}

export type AgentJobDetail = {
  job_install_id: number
  job_slug: string
  display_name: string
  description?: string
  category?: string
  version?: string | null
  scheduled_tasks?: ScheduledTaskSummary[]
}

export interface AgentJobsAndSchedulesPanelProps {
  jobs?: AgentJobDetail[] | null
  title?: string
}

export function AgentJobsAndSchedulesPanel({ jobs, title = 'Jobs & Scheduled Work' }: AgentJobsAndSchedulesPanelProps) {
  const [expanded, setExpanded] = useState(false)

  const normalized = useMemo(() => {
    return (Array.isArray(jobs) ? jobs : []).filter((j) => j && j.job_slug)
  }, [jobs])

  const scheduledCount = useMemo(() => {
    return normalized.reduce((acc, j) => {
      const items = Array.isArray(j.scheduled_tasks) ? j.scheduled_tasks : []
      return acc + items.filter((s) => s && s.enabled !== false).length
    }, 0)
  }, [normalized])

  if (normalized.length === 0) return null

  return (
    <Paper sx={{ p: 2, border: 1, borderColor: 'divider' }} variant="outlined">
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 2 }}>
        <Box sx={{ minWidth: 0 }}>
          <Typography variant="h6" sx={{ fontWeight: 800 }}>
            {title}
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Jobs define what this agent can do. Scheduled work describes recurring responsibilities. Times shown in your local time.
          </Typography>
        </Box>
        <GameChip
          icon={<ScheduleIcon />}
          label={`${scheduledCount} scheduled`}
          variant="outlined"
          onClick={() => setExpanded((v) => !v)}
        />
      </Box>

      <Divider sx={{ my: 2 }} />

      <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
        {normalized.slice(0, expanded ? normalized.length : 3).map((job) => {
          const sched = (Array.isArray(job.scheduled_tasks) ? job.scheduled_tasks : []).filter((s) => s && s.enabled !== false)
          const nextRun = sched
            .map((s) => (typeof s.next_run_at === 'string' ? s.next_run_at : null))
            .filter(Boolean)
            .sort()[0] as string | undefined

          return (
            <Box key={`${job.job_install_id}:${job.job_slug}`}>
              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 2 }}>
                <Box sx={{ minWidth: 0 }}>
                  <Typography variant="subtitle1" sx={{ fontWeight: 800 }}>
                    {job.display_name || job.job_slug}
                  </Typography>
                  {job.description ? (
                    <Typography variant="body2" color="text.secondary" sx={{ mt: 0.25 }}>
                      {job.description}
                    </Typography>
                  ) : null}
                  <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mt: 1 }}>
                    {job.category ? <GameChip size="small" label={job.category} variant="outlined" /> : null}
                    {job.version ? <GameChip size="small" label={`v${job.version}`} variant="outlined" /> : null}
                    <GameChip size="small" label={`${sched.length} scheduled`} variant="outlined" />
                    {nextRun ? <GameChip size="small" label={`Next: ${formatLocalDateTime(nextRun)}`} variant="outlined" /> : null}
                  </Box>
                </Box>
              </Box>

              {sched.length > 0 && (
                <Box sx={{ mt: 1.5, display: 'flex', flexDirection: 'column', gap: 1 }}>
                  {sched.slice(0, expanded ? sched.length : 3).map((s) => (
                    <Box
                      key={s.key}
                      sx={{
                        p: 1.25,
                        border: 1,
                        borderColor: 'divider',
                        borderRadius: 2,
                        bgcolor: 'background.paper',
                      }}
                    >
                      <Typography variant="body2" sx={{ fontWeight: 700 }}>
                        {s.display_name || s.key}
                      </Typography>
                      {s.description ? (
                        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.25 }}>
                          {s.description}
                        </Typography>
                      ) : null}
                      <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mt: 0.75 }}>
                        {typeof s.next_run_at === 'string' ? (
                          <GameChip size="small" label={`Next: ${formatLocalDateTime(s.next_run_at)}`} variant="outlined" />
                        ) : null}
                        {s.cadence?.cron ? (
                          <GameChip size="small" label="Cron" variant="outlined" />
                        ) : null}
                        {typeof s.cadence?.interval_minutes === 'number' ? (
                          <GameChip size="small" label={`Every ${s.cadence.interval_minutes}m`} variant="outlined" />
                        ) : null}
                      </Box>
                    </Box>
                  ))}
                </Box>
              )}

              <Divider sx={{ mt: 2 }} />
            </Box>
          )
        })}

        {normalized.length > 3 && (
          <Typography
            variant="body2"
            color="primary"
            sx={{ cursor: 'pointer', fontWeight: 700, alignSelf: 'flex-start' }}
            onClick={() => setExpanded((v) => !v)}
          >
            {expanded ? 'Show less' : `Show all jobs (${normalized.length})`}
          </Typography>
        )}
      </Box>
    </Paper>
  )
}

