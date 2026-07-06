/**
 * Key-combo grammar + matching for the hotkey system.
 *
 * Grammar (matches the backend in modules/api/hotkeys.py):
 *   lowercased, '+'-joined, modifiers first in canonical order, single key last.
 *   `mod` is platform-neutral — Cmd (meta) on macOS, Ctrl elsewhere — resolved
 *   at match time so one binding works on every platform.
 */

const MODIFIER_ORDER = ['mod', 'ctrl', 'alt', 'shift', 'meta'] as const
const MODIFIERS = new Set<string>(MODIFIER_ORDER)

export const isMac: boolean =
  typeof navigator !== 'undefined' &&
  /mac|iphone|ipad|ipod/i.test(
    (navigator as Navigator & { userAgentData?: { platform?: string } }).userAgentData?.platform ||
      navigator.platform ||
      navigator.userAgent ||
      '',
  )

/** Normalize a combo string to canonical form (mirror of the backend). */
export function normalizeCombo(combo: string): string {
  if (!combo) return ''
  const parts = combo
    .split('+')
    .map((p) => p.trim().toLowerCase())
    .filter(Boolean)
  const mods = parts.filter((p) => MODIFIERS.has(p))
  const keys = parts.filter((p) => !MODIFIERS.has(p))
  const orderedMods = mods.sort(
    (a, b) => MODIFIER_ORDER.indexOf(a as never) - MODIFIER_ORDER.indexOf(b as never),
  )
  return [...orderedMods, ...keys].join('+')
}

interface ParsedCombo {
  ctrl: boolean
  alt: boolean
  shift: boolean
  meta: boolean
  mod: boolean
  key: string
}

function parseCombo(combo: string): ParsedCombo {
  const parts = normalizeCombo(combo).split('+').filter(Boolean)
  const parsed: ParsedCombo = { ctrl: false, alt: false, shift: false, meta: false, mod: false, key: '' }
  for (const p of parts) {
    if (p === 'ctrl') parsed.ctrl = true
    else if (p === 'alt') parsed.alt = true
    else if (p === 'shift') parsed.shift = true
    else if (p === 'meta') parsed.meta = true
    else if (p === 'mod') parsed.mod = true
    else parsed.key = p
  }
  return parsed
}

/** Map a KeyboardEvent.key to our grammar's key token. */
export function eventKey(e: KeyboardEvent): string {
  const k = (e.key || '').toLowerCase()
  if (k === ' ' || k === 'spacebar') return 'space'
  return k
}

/** The non-modifier key of a combo (e.g. "mod+shift+k" -> "k"). Used to detect key-up for holds. */
export function mainKeyOfCombo(combo: string): string {
  const parts = normalizeCombo(combo).split('+').filter(Boolean)
  for (let i = parts.length - 1; i >= 0; i--) {
    if (!MODIFIERS.has(parts[i])) return parts[i]
  }
  return ''
}

/** Whether a KeyboardEvent matches a stored combo string (resolving `mod`). */
export function eventMatchesCombo(e: KeyboardEvent, combo: string): boolean {
  const p = parseCombo(combo)
  if (!p.key) return false
  if (eventKey(e) !== p.key) return false
  // Resolve platform-neutral `mod` to the concrete modifier for this platform.
  const wantCtrl = p.ctrl || (p.mod && !isMac)
  const wantMeta = p.meta || (p.mod && isMac)
  return (
    e.ctrlKey === wantCtrl &&
    e.metaKey === wantMeta &&
    e.altKey === p.alt &&
    e.shiftKey === p.shift
  )
}

/** Human-readable label for a combo, platform-aware (e.g. "⌘K" / "Ctrl+K"). */
export function comboLabel(combo: string): string {
  const p = parseCombo(combo)
  const tokens: string[] = []
  if (p.mod) tokens.push(isMac ? '⌘' : 'Ctrl')
  if (p.ctrl) tokens.push('Ctrl')
  if (p.alt) tokens.push(isMac ? '⌥' : 'Alt')
  if (p.shift) tokens.push(isMac ? '⇧' : 'Shift')
  if (p.meta) tokens.push(isMac ? '⌘' : 'Meta')
  if (p.key) tokens.push(p.key === 'space' ? 'Space' : p.key.length === 1 ? p.key.toUpperCase() : capitalize(p.key))
  return tokens.join(isMac ? '' : '+')
}

function capitalize(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1)
}

/** Build a normalized combo string from a live KeyboardEvent (for key-capture UI). */
export function comboFromEvent(e: KeyboardEvent): string {
  const parts: string[] = []
  // Prefer the platform-neutral `mod` when the platform's primary modifier is held.
  if (isMac ? e.metaKey : e.ctrlKey) parts.push('mod')
  if (!isMac && e.metaKey) parts.push('meta')
  if (isMac && e.ctrlKey) parts.push('ctrl')
  if (e.altKey) parts.push('alt')
  if (e.shiftKey) parts.push('shift')
  const key = eventKey(e)
  if (key && !['control', 'shift', 'alt', 'meta', 'os'].includes(key)) parts.push(key)
  return normalizeCombo(parts.join('+'))
}
