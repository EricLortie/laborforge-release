import React, { useMemo } from 'react'
import ScheduleIcon from '@mui/icons-material/Schedule'
import { Box, Typography } from '@mui/material'
import { GameChip, GameTooltip } from '../game'
import { formatLocalDateTime } from '../../utils/jobSchedules'

export type AgentJobStackItem = {
  job_display_name?: string
  job_slug?: string
  stack_order?: number
  scheduled_tasks_enabled_count?: number
  next_scheduled_run_at?: string | null
}

export interface AgentJobsSummaryProps {
  jobStack?: AgentJobStackItem[] | null
  maxJobs?: number
  showScheduleSummary?: boolean
}

export function AgentJobsSummary({
  jobStack,
  maxJobs = 3,
  showScheduleSummary = true,
}: AgentJobsSummaryProps) {
  const sorted = useMemo(() => {
    const items = Array.isArray(jobStack) ? jobStack : []
    return items.slice().sort((a, b) => (a.stack_order || 0) - (b.stack_order || 0))
  }, [jobStack])

  const jobs = sorted.map((j) => (j.job_display_name || j.job_slug || '').trim()).filter(Boolean)

  const scheduledEnabledCount = useMemo(() => {
    return sorted.reduce((acc, j) => acc + Number(j.scheduled_tasks_enabled_count || 0), 0)
  }, [sorted])

  const nextRun = useMemo(() => {
    const candidates = sorted
      .map((j) => (typeof j.next_scheduled_run_at === 'string' ? j.next_scheduled_run_at : null))
      .filter(Boolean) as string[]
    if (candidates.length === 0) return null
    candidates.sort()
    return candidates[0]
  }, [sorted])

  if (jobs.length === 0 && !showScheduleSummary) return null

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
      {jobs.length > 0 && (
        <Box sx={{ display: 'flex', gap: 0.75, flexWrap: 'wrap' }}>
          {jobs.slice(0, maxJobs).map((label) => (
            <GameChip key={label} label={label} size="small" variant="outlined" />
          ))}
          {jobs.length > maxJobs && (
            <GameChip label={`+${jobs.length - maxJobs}`} size="small" variant="outlined" />
          )}
        </Box>
      )}

      {showScheduleSummary && (
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <ScheduleIcon fontSize="small" />
          <Typography variant="caption" color="text.secondary">
            Scheduled work: <strong>{scheduledEnabledCount}</strong>
            {nextRun ? (
              <>
                {' '}— Next: <strong>{formatLocalDateTime(nextRun)}</strong>
              </>
            ) : null}
          </Typography>
          {nextRun && (
            <GameTooltip title="Times shown in your local time">
              <Typography variant="caption" color="text.secondary">
                (local)
              </Typography>
            </GameTooltip>
          )}
        </Box>
      )}
    </Box>
  )
}

