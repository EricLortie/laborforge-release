
/**
 * Date/time helpers — legacy module.
 *
 * For NEW code prefer utils/dateTime.ts (the canonical date/time module).
 * This module still owns behaviors existing callers depend on; its
 * same-named exports produce DIFFERENT output than dateTime.ts and
 * formatters.ts, so do not swap them:
 *   - formatRelativeTime: prose relative time, 'Never' for null (differs
 *     from formatters.formatRelativeTime which returns '' and pluralizes).
 *   - formatCompactRelativeTime: dense "3d ago" style labels.
 *   - formatDate: full local date+time via toLocaleString (despite the name).
 *   - formatShortDate: date-only via toLocaleDateString.
 *   - formatTime: 12-hour hh:mm (dateTime.formatTime is 24h + seconds + TZ).
 *   - isRecent, entityAge re-exports.
 */

/**
 * Format date string to relative time (e.g., "2 hours ago")
 * @param dateString - Date string or null
 * @returns Formatted relative time string
 */
export const formatRelativeTime = (dateString: string | null | undefined): string => {
  if (!dateString) return 'Never';
  
  try {
    const date = new Date(dateString);
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffMins = Math.floor(diffMs / 60000);
    const diffHours = Math.floor(diffMs / 3600000);
    const diffDays = Math.floor(diffMs / 86400000);
    
    if (diffMins < 1) return 'Just now';
    if (diffMins < 60) return `${diffMins} minutes ago`;
    if (diffHours < 24) return `${diffHours} hours ago`;
    if (diffDays < 7) return `${diffDays} days ago`;
    return date.toLocaleDateString();
  } catch {
    return 'Unknown';
  }
};

/**
 * Compact activity-relative labels (e.g. "3d ago") for tight card/feed UI.
 * Distinct from formatRelativeTime (prose) and formatEntityAge (birthday-style).
 */
export function formatCompactRelativeTime(date: Date | string): string {
  const parsed = typeof date === 'string' ? new Date(date) : date
  if (Number.isNaN(parsed.getTime())) return 'Unknown'

  const now = new Date()
  const diffMs = now.getTime() - parsed.getTime()
  const diffSecs = Math.floor(diffMs / 1000)
  const diffMins = Math.floor(diffSecs / 60)
  const diffHours = Math.floor(diffMins / 60)
  const diffDays = Math.floor(diffHours / 24)
  const diffWeeks = Math.floor(diffDays / 7)
  const diffMonths = Math.floor(diffDays / 30)
  const diffYears = Math.floor(diffDays / 365)

  if (diffSecs < 60) return 'just now'
  if (diffMins < 60) return `${diffMins}m ago`
  if (diffHours < 24) return `${diffHours}h ago`
  if (diffDays < 7) return `${diffDays}d ago`
  if (diffWeeks < 4) return `${diffWeeks}w ago`
  if (diffMonths < 12) return `${diffMonths}mo ago`
  return `${diffYears}y ago`
}

/**
 * Format date string to locale string
 * @param dateString - Date string
 * @returns Formatted date string
 */
export const formatDate = (dateString: string): string => {
  try {
    return new Date(dateString).toLocaleString();
  } catch {
    return 'Invalid date';
  }
};

/**
 * Format date string to short date format
 * @param dateString - Date string
 * @returns Formatted short date string
 */
export const formatShortDate = (dateString: string): string => {
  try {
    return new Date(dateString).toLocaleDateString();
  } catch {
    return 'Invalid date';
  }
};

/**
 * Format time string from date
 * @param dateString - Date string
 * @returns Formatted time string
 */
export const formatTime = (dateString: string): string => {
  try {
    return new Date(dateString).toLocaleTimeString([], { 
      hour: '2-digit', 
      minute: '2-digit',
      hour12: true 
    });
  } catch {
    return 'Invalid time';
  }
};

export {
  formatEntityAge,
  formatEntityAgeFromOrigin,
  resolveEntityOrigin,
} from './entityAge';
export type {
  EntityAgeResult,
  EntityAgeTone,
  EntityOrigin,
  EntityOriginKind,
  FormatEntityAgeOptions,
  ResolveEntityOriginInput,
} from './entityAge';

/**
 * Check if date is recent (within specified hours)
 * @param dateString - Date string
 * @param hours - Number of hours to consider "recent"
 * @returns True if date is recent
 */
export const isRecent = (dateString: string, hours: number = 24): boolean => {
  try {
    const date = new Date(dateString);
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffHours = diffMs / 3600000;
    return diffHours < hours;
  } catch {
    return false;
  }
}; 