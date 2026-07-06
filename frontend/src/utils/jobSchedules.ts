
export type Cadence = {
  cron?: string
  interval_minutes?: number
}

export function formatLocalDateTime(isoUtc?: string | null): string {
  if (!isoUtc) return '—'
  try {
    return new Date(isoUtc).toLocaleString()
  } catch {
    return String(isoUtc)
  }
}

export function cadenceLabel(cadence?: Cadence | null): string {
  if (!cadence) return 'Schedule'
  const cron = (cadence.cron || '').trim()
  if (cron) return 'Cron schedule'
  const interval = cadence.interval_minutes
  if (typeof interval === 'number' && interval > 0) {
    return `Every ${interval} min`
  }
  return 'Schedule'
}


