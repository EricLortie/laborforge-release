
/**
 * Shared formatting utilities for consistent display across the application.
 *
 * This module is canonical for formatNumber and formatBytes.
 *
 * For date/time helpers in NEW code prefer utils/dateTime.ts (the canonical
 * date/time module). The formatDate/formatDateTime/formatRelativeTime here
 * predate that and produce DIFFERENT output (bare locale defaults, '' for
 * null/undefined instead of 'Never'); existing callers depend on those
 * strings, so do not swap them for the dateTime.ts or dateUtils.ts variants.
 */

/**
 * Format a number with K/M suffixes for compact display.
 *
 * @example
 * formatNumber(1234) // "1.2K"
 * formatNumber(1234567) // "1.2M"
 * formatNumber(500) // "500"
 */
export function formatNumber(num?: number | null): string {
  if (num === undefined || num === null) return '0';
  if (num >= 1000000) return `${(num / 1000000).toFixed(1)}M`;
  if (num >= 1000) return `${(num / 1000).toFixed(1)}K`;
  return num.toString();
}

/**
 * Format bytes into human-readable format.
 *
 * @example
 * formatBytes(1024) // "1 KB"
 * formatBytes(1536) // "1.5 KB"
 */
export function formatBytes(bytes?: number | null): string {
  if (bytes === undefined || bytes === null || !Number.isFinite(bytes) || bytes <= 0) {
    return '0 B';
  }
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  const k = 1024;
  const i = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(k)));
  const v = bytes / Math.pow(k, i);
  const rounded = v >= 10 || i === 0 ? v.toFixed(0) : v.toFixed(1);
  return `${rounded} ${units[i]}`;
}

/**
 * Format a date string to local date format.
 *
 * @example
 * formatDate("2024-01-15T10:30:00Z") // "1/15/2024" (depends on locale)
 */
export function formatDate(dateStr?: string | null): string {
  if (!dateStr) return '';
  try {
    return new Date(dateStr).toLocaleDateString();
  } catch {
    return dateStr;
  }
}

/**
 * Format a date string to local date+time format.
 *
 * @example
 * formatDateTime("2024-01-15T10:30:00Z") // "1/15/2024, 10:30:00 AM" (depends on locale)
 */
export function formatDateTime(dateStr?: string | null): string {
  if (!dateStr) return '';
  try {
    return new Date(dateStr).toLocaleString();
  } catch {
    return dateStr;
  }
}

/**
 * Format a relative time string (e.g., "2 hours ago").
 *
 * @example
 * formatRelativeTime("2024-01-15T10:30:00Z") // "2 hours ago"
 */
export function formatRelativeTime(dateStr?: string | null): string {
  if (!dateStr) return '';
  try {
    const date = new Date(dateStr);
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffSecs = Math.floor(diffMs / 1000);
    const diffMins = Math.floor(diffSecs / 60);
    const diffHours = Math.floor(diffMins / 60);
    const diffDays = Math.floor(diffHours / 24);

    if (diffSecs < 60) return 'just now';
    if (diffMins < 60) return `${diffMins} minute${diffMins === 1 ? '' : 's'} ago`;
    if (diffHours < 24) return `${diffHours} hour${diffHours === 1 ? '' : 's'} ago`;
    if (diffDays < 7) return `${diffDays} day${diffDays === 1 ? '' : 's'} ago`;
    return formatDate(dateStr);
  } catch {
    return dateStr;
  }
}
