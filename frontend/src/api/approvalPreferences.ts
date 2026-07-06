import { api } from './index'

/**
 * Approval Preferences API Client
 *
 * API functions for managing user approval notification preferences.
 * Controls toast behavior, urgency thresholds, auto-dismiss timing, and sound alerts.
 */

// =============================================================================
// Types
// =============================================================================

export interface ApprovalPreferences {
  id: number
  user_id: number
  ecosystem_id: number
  toast_enabled: boolean
  toast_urgency_threshold: 'all' | 'high' | 'critical' | 'none'
  toast_max_visible: number
  toast_position: 'top-right' | 'top-left' | 'bottom-right' | 'bottom-left'
  auto_dismiss_low_seconds: number | null
  auto_dismiss_normal_seconds: number | null
  auto_dismiss_high_seconds: number | null
  auto_dismiss_critical_seconds: number | null
  sound_enabled: boolean
  sound_urgency_threshold: 'all' | 'high' | 'critical' | 'none'
  show_in_chat_artifact: boolean
  created_at?: string
  updated_at?: string
}

export interface ApprovalPreferencesInput {
  toast_enabled?: boolean
  toast_urgency_threshold?: 'all' | 'high' | 'critical' | 'none'
  toast_max_visible?: number
  toast_position?: 'top-right' | 'top-left' | 'bottom-right' | 'bottom-left'
  auto_dismiss_low_seconds?: number | null
  auto_dismiss_normal_seconds?: number | null
  auto_dismiss_high_seconds?: number | null
  auto_dismiss_critical_seconds?: number | null
  sound_enabled?: boolean
  sound_urgency_threshold?: 'all' | 'high' | 'critical' | 'none'
  show_in_chat_artifact?: boolean
}

// Default preferences (matches backend defaults)
export const DEFAULT_APPROVAL_PREFERENCES: Omit<ApprovalPreferences, 'id' | 'user_id' | 'ecosystem_id' | 'created_at' | 'updated_at'> = {
  toast_enabled: true,
  toast_urgency_threshold: 'high',
  toast_max_visible: 4,
  toast_position: 'top-right',
  auto_dismiss_low_seconds: 30,
  auto_dismiss_normal_seconds: 60,
  auto_dismiss_high_seconds: null,
  auto_dismiss_critical_seconds: null,
  sound_enabled: false,
  sound_urgency_threshold: 'critical',
  show_in_chat_artifact: true,
}

// =============================================================================
// API Functions
// =============================================================================

/**
 * Get the current user's approval preferences for an ecosystem.
 * Returns defaults if no preferences have been set.
 */
export const getApprovalPreferences = async (ecosystemId: number): Promise<ApprovalPreferences> => {
  const response = await api.get<ApprovalPreferences>('/api/notifications/approval-preferences', {
    params: { ecosystem_id: ecosystemId },
  })
  return response.data
}

/**
 * Update the current user's approval preferences.
 * Creates new preferences if none exist, otherwise updates existing.
 */
export const updateApprovalPreferences = async (
  ecosystemId: number,
  preferences: ApprovalPreferencesInput
): Promise<ApprovalPreferences> => {
  const response = await api.put<ApprovalPreferences>('/api/notifications/approval-preferences', preferences, {
    params: { ecosystem_id: ecosystemId },
  })
  return response.data
}

/**
 * Reset approval preferences to defaults.
 * Deletes the user's custom preferences.
 */
export const resetApprovalPreferences = async (ecosystemId: number): Promise<void> => {
  await api.post('/api/notifications/approval-preferences/reset', null, {
    params: { ecosystem_id: ecosystemId },
  })
}

// =============================================================================
// Utility Functions
// =============================================================================

/**
 * Check if a notification should show as a toast based on preferences and urgency.
 */
export function shouldShowToast(
  preferences: ApprovalPreferences,
  urgency: 'low' | 'normal' | 'high' | 'critical'
): boolean {
  if (!preferences.toast_enabled) return false

  const threshold = preferences.toast_urgency_threshold
  if (threshold === 'none') return false
  if (threshold === 'all') return true

  const urgencyOrder = ['low', 'normal', 'high', 'critical']
  const urgencyIndex = urgencyOrder.indexOf(urgency)
  const thresholdIndex = urgencyOrder.indexOf(threshold)

  return urgencyIndex >= thresholdIndex
}

/**
 * Get auto-dismiss duration for an urgency level.
 * Returns null if auto-dismiss is disabled for that urgency.
 */
export function getAutoDismissMs(
  preferences: ApprovalPreferences,
  urgency: 'low' | 'normal' | 'high' | 'critical'
): number | null {
  const key = `auto_dismiss_${urgency}_seconds` as keyof ApprovalPreferences
  const seconds = preferences[key] as number | null
  return seconds != null ? seconds * 1000 : null
}

/**
 * Check if sound should play for a notification based on preferences and urgency.
 */
export function shouldPlaySound(
  preferences: ApprovalPreferences,
  urgency: 'low' | 'normal' | 'high' | 'critical'
): boolean {
  if (!preferences.sound_enabled) return false

  const threshold = preferences.sound_urgency_threshold
  if (threshold === 'none') return false
  if (threshold === 'all') return true

  const urgencyOrder = ['low', 'normal', 'high', 'critical']
  const urgencyIndex = urgencyOrder.indexOf(urgency)
  const thresholdIndex = urgencyOrder.indexOf(threshold)

  return urgencyIndex >= thresholdIndex
}
