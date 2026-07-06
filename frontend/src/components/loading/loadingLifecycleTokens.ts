import type { StepStatus } from '../../stores/loadingLifecycleStore'

export interface LifecycleGlyphStyle {
  glyph: string
  color: string
  pulse?: boolean
}

export function getLifecycleGlyph(status: StepStatus): LifecycleGlyphStyle {
  switch (status) {
    case 'done':
      return { glyph: '✓', color: 'var(--game-success, #4ade80)' }
    case 'failed':
      return { glyph: '✗', color: 'var(--game-warning, #fbbf24)' }
    case 'skipped':
      return { glyph: '—', color: 'rgba(255, 255, 255, 0.35)' }
    case 'active':
      return { glyph: '◌', color: 'var(--game-primary, #00f0ff)', pulse: true }
    case 'pending':
    default:
      return { glyph: '·', color: 'rgba(255, 255, 255, 0.35)' }
  }
}
