/**
 * Human-readable entity age labels for discovery cards (birthday-style rounding).
 *
 * Distinct from activity-relative time ("3d ago") — see dateUtils.formatRelativeTime.
 */

export type EntityAgeTone = 'entity' | 'editorial'

export type EntityOriginKind = 'created' | 'published' | 'uploaded'

export interface EntityOrigin {
  iso: string
  kind: EntityOriginKind
}

export interface ResolveEntityOriginInput {
  createdAt?: string | Date | null
  publicationDate?: string | Date | null
  uploadedAt?: string | Date | null
}

export interface FormatEntityAgeOptions {
  tone?: EntityAgeTone
  /** Override clock for tests; defaults to Date.now(). */
  now?: number
}

export interface EntityAgeResult {
  label: string
  absoluteTooltip: string
  isNew: boolean
}

const MS_MINUTE = 60_000
const MS_HOUR = 3_600_000
const MS_DAY = 86_400_000
const MS_WEEK = 7 * MS_DAY
const MS_MONTH = 30 * MS_DAY
const MS_YEAR = 365 * MS_DAY

function toDate(value: string | Date | null | undefined): Date | null {
  if (value == null || value === '') return null
  const d = value instanceof Date ? value : new Date(value)
  return Number.isNaN(d.getTime()) ? null : d
}

function toIso(value: string | Date | null | undefined): string | null {
  const d = toDate(value)
  return d ? d.toISOString() : null
}

/**
 * Pick the canonical origin timestamp for age display.
 *
 * Content: publication_date wins over uploaded_at (matches discover API sort).
 * Agents/ecosystems: created_at only.
 */
export function resolveEntityOrigin(input: ResolveEntityOriginInput): EntityOrigin | null {
  const publication = toIso(input.publicationDate)
  if (publication) {
    return { iso: publication, kind: 'published' }
  }
  const uploaded = toIso(input.uploadedAt)
  if (uploaded) {
    return { iso: uploaded, kind: 'uploaded' }
  }
  const created = toIso(input.createdAt)
  if (created) {
    return { iso: created, kind: 'created' }
  }
  return null
}

function formatAbsoluteTooltip(date: Date): string {
  return date.toLocaleDateString('en-US', {
    month: 'long',
    day: 'numeric',
    year: 'numeric',
  })
}

function pluralize(count: number, singular: string, plural?: string): string {
  return count === 1 ? singular : (plural ?? `${singular}s`)
}

function entityHoursLabel(hours: number): string {
  if (hours <= 1) return 'Less than an hour old'
  return `About ${hours} ${pluralize(hours, 'hour')} old`
}

function entityDaysLabel(days: number): string {
  return `${days} ${pluralize(days, 'day')} old`
}

function entityWeeksLabel(weeks: number): string {
  return `About ${weeks} ${pluralize(weeks, 'week')} old`
}

function entityMonthsLabel(months: number): string {
  return `About ${months} ${pluralize(months, 'month')} old`
}

function entityYearsLabel(years: number, over: boolean): string {
  const unit = pluralize(years, 'year')
  return over ? `Over ${years} ${unit} old` : `${years} ${unit} old`
}

function editorialHoursLabel(hours: number): string {
  if (hours < 1) return 'Published today'
  if (hours <= 1) return 'Published about an hour ago'
  return `Published about ${hours} ${pluralize(hours, 'hour')} ago`
}

function editorialDaysLabel(days: number): string {
  if (days === 0) return 'Published today'
  if (days === 1) return 'Published yesterday'
  return `Published ${days} ${pluralize(days, 'day')} ago`
}

function editorialWeeksLabel(weeks: number): string {
  return `Published about ${weeks} ${pluralize(weeks, 'week')} ago`
}

function editorialMonthsLabel(months: number): string {
  return `Published about ${months} ${pluralize(months, 'month')} ago`
}

function editorialYearsLabel(years: number, over: boolean): string {
  const unit = pluralize(years, 'year')
  return over ? `Published over ${years} ${unit} ago` : `Published ${years} ${unit} ago`
}

function buildLabel(elapsedMs: number, tone: EntityAgeTone): { label: string; isNew: boolean } {
  if (elapsedMs < 0) {
    return { label: tone === 'editorial' ? 'Published today' : 'Brand new', isNew: true }
  }

  if (elapsedMs < MS_MINUTE) {
    return { label: tone === 'editorial' ? 'Published today' : 'Brand new', isNew: true }
  }

  const hours = Math.max(1, Math.round(elapsedMs / MS_HOUR))
  const days = Math.floor(elapsedMs / MS_DAY)
  const weeks = Math.max(1, Math.round(elapsedMs / MS_WEEK))
  const months = Math.max(1, Math.round(elapsedMs / MS_MONTH))
  const yearsFloat = elapsedMs / MS_YEAR
  const years = Math.max(1, Math.floor(yearsFloat))
  const overYear = yearsFloat - years > 0.1

  if (elapsedMs < MS_HOUR) {
    return {
      label: tone === 'editorial' ? 'Published today' : 'Less than an hour old',
      isNew: tone !== 'editorial',
    }
  }

  if (elapsedMs < MS_DAY) {
    return {
      label: tone === 'editorial' ? editorialHoursLabel(hours) : entityHoursLabel(hours),
      isNew: false,
    }
  }

  if (elapsedMs < MS_WEEK) {
    return {
      label: tone === 'editorial' ? editorialDaysLabel(days) : entityDaysLabel(days),
      isNew: false,
    }
  }

  if (elapsedMs < 5 * MS_WEEK) {
    return {
      label: tone === 'editorial' ? editorialWeeksLabel(weeks) : entityWeeksLabel(weeks),
      isNew: false,
    }
  }

  if (elapsedMs < 12 * MS_MONTH) {
    return {
      label: tone === 'editorial' ? editorialMonthsLabel(months) : entityMonthsLabel(months),
      isNew: false,
    }
  }

  return {
    label: tone === 'editorial' ? editorialYearsLabel(years, overYear) : entityYearsLabel(years, overYear),
    isNew: false,
  }
}

/**
 * Format a single ISO timestamp as a human-readable age label.
 */
export function formatEntityAge(
  iso: string | null | undefined,
  options: FormatEntityAgeOptions = {},
): EntityAgeResult | null {
  const date = toDate(iso ?? null)
  if (!date) return null

  const now = options.now ?? Date.now()
  const tone = options.tone ?? 'entity'
  const elapsedMs = now - date.getTime()
  const { label, isNew } = buildLabel(elapsedMs, tone)

  return {
    label,
    absoluteTooltip: formatAbsoluteTooltip(date),
    isNew,
  }
}

/**
 * Resolve origin + format in one call (convenience for cards).
 */
export function formatEntityAgeFromOrigin(
  input: ResolveEntityOriginInput,
  options: FormatEntityAgeOptions & { tone?: EntityAgeTone } = {},
): (EntityAgeResult & { origin: EntityOrigin }) | null {
  const origin = resolveEntityOrigin(input)
  if (!origin) return null

  const tone =
    options.tone ??
    (origin.kind === 'published' ? 'editorial' : 'entity')

  const formatted = formatEntityAge(origin.iso, { ...options, tone })
  if (!formatted) return null

  return { ...formatted, origin }
}
