import { describe, expect, it } from 'vitest'
import {
  COMMON_SORT_OPTIONS,
  DEFAULT_PAGE_SIZES,
  DEFAULT_SORT_VALUES,
  DEFAULT_VIEW_MODE,
  ENTITY_SORT_OPTIONS,
  GRID_BREAKPOINTS,
  PAGE_SIZE_OPTIONS,
  QUICK_FILTER_PRESETS,
  VIEW_MODE_CONFIGS,
  getDefaultPageSize,
  getDefaultSort,
  getGridBreakpoints,
  getQuickFilterPresets,
  getSortOptions
} from '../discoveryConstants'
/**
 * Tests for discoveryConstants
 *
 * Tests the utility functions and constants for discovery pages.
 * Run with: npm test
 */



describe('discoveryConstants', () => {
  describe('Sort Options', () => {
    describe('COMMON_SORT_OPTIONS', () => {
      it('contains expected common sort options', () => {
        const keys = COMMON_SORT_OPTIONS.map((opt) => opt.value)
        expect(keys).toContain('popular')
        expect(keys).toContain('recent')
        expect(keys).toContain('alphabetical')
      })

      it('each option has value and label', () => {
        COMMON_SORT_OPTIONS.forEach((option) => {
          expect(option).toHaveProperty('value')
          expect(option).toHaveProperty('label')
          expect(typeof option.value).toBe('string')
          expect(typeof option.label).toBe('string')
        })
      })
    })

    describe('ENTITY_SORT_OPTIONS', () => {
      it('has options for multiple entity types', () => {
        expect(ENTITY_SORT_OPTIONS).toHaveProperty('agents')
        expect(ENTITY_SORT_OPTIONS).toHaveProperty('skills')
        expect(ENTITY_SORT_OPTIONS).toHaveProperty('workflows')
      })

      it('each entity type has sort options array', () => {
        Object.values(ENTITY_SORT_OPTIONS).forEach((options) => {
          expect(Array.isArray(options)).toBe(true)
          expect(options.length).toBeGreaterThan(0)
        })
      })
    })

    describe('getSortOptions', () => {
      it('returns entity-specific options when available', () => {
        const agentOptions = getSortOptions('agents')
        expect(agentOptions).toEqual(ENTITY_SORT_OPTIONS.agents)
      })

      it('returns common options for unknown entity types', () => {
        // @ts-expect-error Testing with unknown type
        const options = getSortOptions('unknown_entity')
        expect(options).toEqual(COMMON_SORT_OPTIONS)
      })
    })

    describe('getDefaultSort', () => {
      it('returns entity-specific default when available', () => {
        const defaultSort = getDefaultSort('agents')
        expect(defaultSort).toBe(DEFAULT_SORT_VALUES.agents)
      })

      it('returns popular for unknown entity types', () => {
        // @ts-expect-error Testing with unknown type
        const defaultSort = getDefaultSort('unknown_entity')
        expect(defaultSort).toBe('popular')
      })
    })
  })

  describe('Page Size Options', () => {
    describe('PAGE_SIZE_OPTIONS', () => {
      it('contains expected page size options', () => {
        const values = PAGE_SIZE_OPTIONS.map((opt) => opt.value)
        expect(values).toContain(12)
        expect(values).toContain(24)
        expect(values).toContain(48)
      })

      it('each option has value and label', () => {
        PAGE_SIZE_OPTIONS.forEach((option) => {
          expect(option).toHaveProperty('value')
          expect(option).toHaveProperty('label')
          expect(typeof option.value).toBe('number')
          expect(typeof option.label).toBe('string')
        })
      })
    })

    describe('getDefaultPageSize', () => {
      it('returns entity-specific default when available', () => {
        const defaultSize = getDefaultPageSize('agents')
        expect(defaultSize).toBe(DEFAULT_PAGE_SIZES.agents)
      })

      it('returns 20 for unknown entity types', () => {
        // @ts-expect-error Testing with unknown type
        const defaultSize = getDefaultPageSize('unknown_entity')
        expect(defaultSize).toBe(20)
      })
    })
  })

  describe('View Mode Configs', () => {
    describe('VIEW_MODE_CONFIGS', () => {
      it('has configurations for all view modes', () => {
        expect(VIEW_MODE_CONFIGS).toHaveProperty('grid')
        expect(VIEW_MODE_CONFIGS).toHaveProperty('list')
        expect(VIEW_MODE_CONFIGS).toHaveProperty('compact')
      })

      it('each config has required properties', () => {
        Object.values(VIEW_MODE_CONFIGS).forEach((config) => {
          expect(config).toHaveProperty('value')
          expect(config).toHaveProperty('label')
          expect(config).toHaveProperty('icon')
          expect(config).toHaveProperty('gridProps')
        })
      })
    })

    describe('DEFAULT_VIEW_MODE', () => {
      it('is a valid view mode', () => {
        expect(['grid', 'list', 'compact']).toContain(DEFAULT_VIEW_MODE)
      })
    })

    describe('getGridBreakpoints', () => {
      it('returns breakpoints for grid mode', () => {
        const breakpoints = getGridBreakpoints('grid')
        expect(breakpoints).toHaveProperty('xs')
        expect(breakpoints).toHaveProperty('sm')
        expect(breakpoints).toHaveProperty('md')
      })

      it('returns 12 columns for list mode', () => {
        const breakpoints = getGridBreakpoints('list')
        expect(breakpoints.xs).toBe(12)
        expect(breakpoints.sm).toBe(12)
        expect(breakpoints.md).toBe(12)
      })

      it('returns smaller columns for compact mode', () => {
        const breakpoints = getGridBreakpoints('compact')
        expect(breakpoints.xs).toBeLessThanOrEqual(6)
      })
    })
  })

  describe('Quick Filter Presets', () => {
    describe('QUICK_FILTER_PRESETS', () => {
      it('has presets for multiple entity types', () => {
        expect(Object.keys(QUICK_FILTER_PRESETS).length).toBeGreaterThan(0)
      })

      it('each preset has required properties', () => {
        Object.values(QUICK_FILTER_PRESETS).forEach((presets) => {
          presets.forEach((preset) => {
            expect(preset).toHaveProperty('key')
            expect(preset).toHaveProperty('label')
            expect(preset).toHaveProperty('params')
            expect(typeof preset.key).toBe('string')
            expect(typeof preset.label).toBe('string')
          })
        })
      })
    })

    describe('getQuickFilterPresets', () => {
      it('returns entity-specific presets when available', () => {
        const presets = getQuickFilterPresets('skills')
        expect(presets).toEqual(QUICK_FILTER_PRESETS.skills)
      })

      it('returns empty array for unknown entity types', () => {
        // @ts-expect-error Testing with unknown type
        const presets = getQuickFilterPresets('unknown_entity')
        expect(presets).toEqual([])
      })
    })
  })

  describe('Grid Breakpoints', () => {
    describe('GRID_BREAKPOINTS', () => {
      it('has breakpoints for common layouts', () => {
        expect(GRID_BREAKPOINTS).toHaveProperty('standard')
        expect(GRID_BREAKPOINTS).toHaveProperty('list')
        expect(GRID_BREAKPOINTS).toHaveProperty('compact')
      })

      it('each breakpoint set has responsive values', () => {
        Object.values(GRID_BREAKPOINTS).forEach((breakpoints) => {
          expect(breakpoints).toHaveProperty('xs')
          expect(breakpoints).toHaveProperty('sm')
          expect(breakpoints).toHaveProperty('md')
          expect(breakpoints).toHaveProperty('lg')
        })
      })

      it('breakpoint values are valid grid columns (1-12)', () => {
        Object.values(GRID_BREAKPOINTS).forEach((breakpoints) => {
          Object.values(breakpoints).forEach((value) => {
            expect(value).toBeGreaterThanOrEqual(1)
            expect(value).toBeLessThanOrEqual(12)
          })
        })
      })
    })
  })
})
