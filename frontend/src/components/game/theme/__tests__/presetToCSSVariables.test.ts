import { describe, expect, it } from 'vitest'
import { forgePreset } from '../presets/forge'
import { minimalPreset } from '../presets/minimal'
import { neonPreset } from '../presets/neon'
import { presetToCSSVariables } from '../utils'

/**
 * Tests for presetToCSSVariables — Phase 6.6 severity tokens.
 *
 * Pins that every preset emits the new lifecycle severity vars (--game-degraded,
 * --game-disabled, --game-unknown plus -dim / -glow variants). Presets that
 * define their own lifecycle colors use those; presets that omit them fall
 * back to the closest existing tone (degraded → warning, disabled → text muted,
 * unknown → info) without throwing.
 */

const LIFECYCLE_VARS = [
  '--game-degraded',
  '--game-degraded-dim',
  '--game-degraded-glow',
  '--game-disabled',
  '--game-disabled-dim',
  '--game-disabled-glow',
  '--game-unknown',
  '--game-unknown-dim',
  '--game-unknown-glow',
] as const

describe('presetToCSSVariables — lifecycle severity tokens', () => {
  it('emits all lifecycle vars for the forge preset', () => {
    const vars = presetToCSSVariables(forgePreset) as Record<string, string>
    LIFECYCLE_VARS.forEach((k) => {
      expect(vars[k]).toBeDefined()
      expect(vars[k]).not.toBe('')
    })
  })

  it('forge preset emits its declared degraded color (not the warning fallback)', () => {
    const vars = presetToCSSVariables(forgePreset) as Record<string, string>
    expect(vars['--game-degraded']).toBe(forgePreset.colors.degraded!.base)
    expect(vars['--game-degraded']).not.toBe(forgePreset.colors.warning.base)
  })

  it('forge preset disabled color differs from danger', () => {
    const vars = presetToCSSVariables(forgePreset) as Record<string, string>
    expect(vars['--game-disabled']).not.toBe(vars['--game-danger'])
  })

  it('forge preset unknown color differs from info', () => {
    const vars = presetToCSSVariables(forgePreset) as Record<string, string>
    expect(vars['--game-unknown']).not.toBe(vars['--game-info'])
  })

  it('emits all lifecycle vars for the minimal preset (declared colors)', () => {
    const vars = presetToCSSVariables(minimalPreset) as Record<string, string>
    LIFECYCLE_VARS.forEach((k) => {
      expect(vars[k]).toBeDefined()
      expect(vars[k]).not.toBe('')
    })
    expect(vars['--game-degraded']).toBe(minimalPreset.colors.degraded!.base)
  })

  it('falls back gracefully when a preset has no lifecycle colors defined', () => {
    const vars = presetToCSSVariables(neonPreset) as Record<string, string>
    // Variables still emitted (no exception), and fall back to the closest
    // existing tone — degraded should fall back to warning.base.
    expect(vars['--game-degraded']).toBe(neonPreset.colors.warning.base)
    // Disabled falls back to text.muted (some legacy presets use this slot).
    expect(vars['--game-disabled']).toBe(neonPreset.text.muted)
    // Unknown falls back to info.base.
    expect(vars['--game-unknown']).toBe(neonPreset.colors.info.base)
  })
})
