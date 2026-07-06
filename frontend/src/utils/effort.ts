/**
 * Effort ("brain ladder") levels — the per-reply depth/agent dial.
 *
 * Shared source of truth for the composer's effort chip. Transport: the chosen
 * level rides out in `message_metadata.effort`; the backend resolver
 * (modules/conversations/effort.py) maps it to iterations / thinking / instincts.
 * Absent ⇒ `mid` (today's behavior).
 *
 * Design: docs/plans/EFFORT_TOGGLE_BRAIN_LADDER.md
 */

export type EffortLevel = 'smooth' | 'mid' | 'big' | 'galaxy'

/** Ladder order, cool → hot. */
export const EFFORT_LEVELS: EffortLevel[] = ['smooth', 'mid', 'big', 'galaxy']

export const DEFAULT_EFFORT: EffortLevel = 'mid'

export interface EffortMeta {
  level: EffortLevel
  emoji: string
  /** Full memey label (chip shows this). */
  label: string
  /** One-liner for the picker/tooltip. */
  blurb: string
}

export const EFFORT_META: Record<EffortLevel, EffortMeta> = {
  smooth: { level: 'smooth', emoji: '🫠', label: 'Smooth brain', blurb: 'Fast and lean — just answer' },
  mid: { level: 'mid', emoji: '🙂', label: 'Mid brain', blurb: 'Balanced — the default' },
  big: { level: 'big', emoji: '🤯', label: 'Big brain', blurb: 'Think harder (+ a critic)' },
  galaxy: { level: 'galaxy', emoji: '🧠', label: 'Galaxy brain', blurb: 'Convene the ecosystem' },
}

/** Parse a possibly-untrusted value into a level, defaulting to mid. */
export function coerceEffort(raw: unknown): EffortLevel {
  return typeof raw === 'string' && (EFFORT_LEVELS as string[]).includes(raw)
    ? (raw as EffortLevel)
    : DEFAULT_EFFORT
}
