
/**
 * Utility functions for consistent datetime formatting across the application
 *
 * CANONICAL DATE/TIME MODULE — prefer this module for new code.
 *
 * Three utils modules export similarly-named date helpers with DIFFERENT
 * signatures and output; they are intentionally not merged because callers
 * depend on their exact strings. Do not swap one for another:
 *   - utils/dateTime.ts (this file, canonical): 'Never'/'Invalid Date'
 *     fallbacks, en-CA locale, formatMessageTime for chat surfaces.
 *   - utils/dateUtils.ts: prose/compact relative times ("2 hours ago",
 *     "3d ago"), formatDate = full toLocaleString, 12-hour formatTime,
 *     isRecent, entityAge re-exports.
 *   - utils/formatters.ts: bare-locale formatters that return '' for
 *     null/undefined (plus formatNumber/formatBytes).
 */

/**
 * Format a datetime string to local timezone with consistent formatting
 * @param dateString - ISO datetime string from backend
 * @returns Formatted datetime string in local timezone
 */
export const formatDateTime = (dateString: string | null): string => {
  if (!dateString) return 'Never'
  
  try {
    // Parse the ISO string and convert to local time
    const date = new Date(dateString)
    
    // Check if the date is valid
    if (isNaN(date.getTime())) {
      return 'Invalid Date'
    }
    
    // Format with timezone information
    return date.toLocaleString('en-CA', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      timeZoneName: 'short'
    })
  } catch (error) {
    console.error('Error formatting date:', dateString, error)
    return 'Invalid Date'
  }
}

/**
 * Shorter local datetime for dense UI (chips, small viewports). Use tooltips for full precision when needed.
 */
export const formatDateTimeCompact = (dateString: string | null): string => {
  if (!dateString) return 'Never'

  try {
    const date = new Date(dateString)
    if (isNaN(date.getTime())) {
      return 'Invalid Date'
    }
    return date.toLocaleString(undefined, {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
    })
  } catch (error) {
    console.error('Error formatting date:', dateString, error)
    return 'Invalid Date'
  }
}

/**
 * Format a datetime string to local timezone (date only)
 * @param dateString - ISO datetime string from backend
 * @returns Formatted date string in local timezone
 */
export const formatDate = (dateString: string | null): string => {
  if (!dateString) return 'Never'
  
  try {
    const date = new Date(dateString)
    
    if (isNaN(date.getTime())) {
      return 'Invalid Date'
    }
    
    return date.toLocaleDateString('en-CA', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit'
    })
  } catch (error) {
    console.error('Error formatting date:', dateString, error)
    return 'Invalid Date'
  }
}

/**
 * Format a datetime string to local timezone (time only)
 * @param dateString - ISO datetime string from backend
 * @returns Formatted time string in local timezone
 */
export const formatTime = (dateString: string | null): string => {
  if (!dateString) return 'Never'
  
  try {
    const date = new Date(dateString)
    
    if (isNaN(date.getTime())) {
      return 'Invalid Date'
    }
    
    return date.toLocaleTimeString('en-CA', {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      timeZoneName: 'short'
    })
  } catch (error) {
    console.error('Error formatting time:', dateString, error)
    return 'Invalid Date'
  }
}

/**
 * Canonical formatter for message timestamps across every chat surface.
 *
 * The conversation system has historically rendered the same `created_at`
 * value six different ways depending on the page. This helper consolidates
 * them into three modes; new surfaces should always pick one of these.
 *
 * Modes:
 *   - "chat":       short HH:MM in browser locale — for live chat bubbles
 *                    where the date context is implicit.
 *   - "transcript": full local datetime — for read-only viewers, share
 *                    pages, and anywhere the date context isn't obvious.
 *   - "relative":   "Just now", "5m", "3h", "2d", or locale date — for
 *                    sidebars / lists where dense relative ages are
 *                    most readable. Pair with `formatMessageTimeTooltip`
 *                    for a full-precision tooltip.
 *
 * Accepts either an ISO string, a Date, null, or undefined — null/undefined
 * yields an empty string in chat/relative modes and "Never" in transcript
 * mode (matches existing `formatDateTime` shape).
 */
export type MessageTimeMode = 'chat' | 'transcript' | 'relative'

export const formatMessageTime = (
  value: string | Date | null | undefined,
  mode: MessageTimeMode = 'chat',
): string => {
  if (value === null || value === undefined || value === '') {
    return mode === 'transcript' ? 'Never' : ''
  }

  const date = value instanceof Date ? value : new Date(value)
  if (isNaN(date.getTime())) {
    return mode === 'transcript' ? 'Invalid Date' : ''
  }

  if (mode === 'chat') {
    return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  }

  if (mode === 'transcript') {
    return formatDateTime(date.toISOString())
  }

  // relative
  const diffMs = Date.now() - date.getTime()
  const diffMins = Math.floor(diffMs / 60000)
  const diffHours = Math.floor(diffMins / 60)
  const diffDays = Math.floor(diffHours / 24)
  if (diffMins < 1) return 'Just now'
  if (diffMins < 60) return `${diffMins}m`
  if (diffHours < 24) return `${diffHours}h`
  if (diffDays < 7) return `${diffDays}d`
  return date.toLocaleDateString()
}

/**
 * Full-precision tooltip text to pair with `formatMessageTime(_, 'relative')`.
 * Returns the same shape as `formatDateTime` so list views with relative-mode
 * times can show the absolute datetime on hover without each surface
 * inventing its own tooltip format.
 */
export const formatMessageTimeTooltip = (
  value: string | Date | null | undefined,
): string => {
  if (value === null || value === undefined || value === '') return ''
  const date = value instanceof Date ? value : new Date(value)
  if (isNaN(date.getTime())) return ''
  return formatDateTime(date.toISOString())
}


/**
 * Get relative time (e.g., "2 hours ago", "3 days ago")
 * @param dateString - ISO datetime string from backend
 * @returns Relative time string
 *
 * @deprecated Prefer `formatMessageTime(value, 'relative')` for new surfaces.
 * This formatter uses verbose strings ("2 hours ago"); the new helper uses
 * dense ones ("2h") which match the platform's chat surfaces. Kept for
 * compatibility with existing non-chat callers.
 */
export const getRelativeTime = (dateString: string | null): string => {
  if (!dateString) return 'Never'
  
  try {
    const date = new Date(dateString)
    
    if (isNaN(date.getTime())) {
      return 'Invalid Date'
    }
    
    const now = new Date()
    const diffInSeconds = Math.floor((now.getTime() - date.getTime()) / 1000)
    
    if (diffInSeconds < 60) {
      return 'Just now'
    } else if (diffInSeconds < 3600) {
      const minutes = Math.floor(diffInSeconds / 60)
      return `${minutes} minute${minutes > 1 ? 's' : ''} ago`
    } else if (diffInSeconds < 86400) {
      const hours = Math.floor(diffInSeconds / 3600)
      return `${hours} hour${hours > 1 ? 's' : ''} ago`
    } else {
      const days = Math.floor(diffInSeconds / 86400)
      return `${days} day${days > 1 ? 's' : ''} ago`
    }
  } catch (error) {
    console.error('Error getting relative time:', dateString, error)
    return 'Invalid Date'
  }
} 