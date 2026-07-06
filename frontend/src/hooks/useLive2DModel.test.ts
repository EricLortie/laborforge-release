import { describe, expect, it } from 'vitest'
import type { AvatarConfig } from '../services/avatarApi'
import { ModelRegistry } from '../services/live2dModelRegistry'
import type { AgentAvatarPreferences, Live2DConfig } from '../types/live2d'
/**
 * useLive2DModel Hook Logic Tests
 *
 * Tests for the model selection and preference merging logic.
 * Note: These tests focus on the pure logic functions, not the React hook itself.
 * Run with: npm test or npx vitest
 */



// Helper to simulate the preference merging logic from useLive2DModel
function mergePreferences(
  inferredPreferences: AgentAvatarPreferences | null,
  apiPrefs: AgentAvatarPreferences | undefined,
  overrides: Partial<AgentAvatarPreferences> | undefined
): AgentAvatarPreferences | null {
  if (!inferredPreferences && !apiPrefs && !overrides) {
    return null
  }

  const merged: AgentAvatarPreferences = {
    ...inferredPreferences,
    ...apiPrefs,
    ...overrides,
  }

  // Combine arrays instead of replacing
  if (inferredPreferences?.preferredTraits && apiPrefs?.preferredTraits) {
    merged.preferredTraits = [
      ...new Set([
        ...inferredPreferences.preferredTraits,
        ...apiPrefs.preferredTraits,
      ]),
    ]
  }

  if (inferredPreferences?.preferredStyles && apiPrefs?.preferredStyles) {
    merged.preferredStyles = [
      ...new Set([
        ...inferredPreferences.preferredStyles,
        ...apiPrefs.preferredStyles,
      ]),
    ]
  }

  return merged
}

// Helper to build Live2D config like the hook does
function buildLive2DConfig(
  modelId: string,
  preferences: AgentAvatarPreferences | null,
  apiConfig?: Partial<Live2DConfig>
): Live2DConfig {
  return {
    modelId,
    preferences: preferences || undefined,
    scale: 0.3,
    position: { x: 0.5, y: 0.6 },
    lipSyncSensitivity: 1.0,
    lipSyncSmoothing: 0.5,
    idleMotion: { enabled: true },
    backgroundColor: '#1a1a2e',
    ...apiConfig,
  }
}

describe('useLive2DModel preference merging logic', () => {
  describe('mergePreferences', () => {
    it('should return null when all inputs are null/undefined', () => {
      const result = mergePreferences(null, undefined, undefined)
      expect(result).toBeNull()
    })

    it('should use inferred preferences when no API prefs', () => {
      const inferred: AgentAvatarPreferences = {
        preferredTraits: ['friendly'],
        preferredStyles: ['anime'],
      }
      const result = mergePreferences(inferred, undefined, undefined)
      expect(result?.preferredTraits).toContain('friendly')
      expect(result?.preferredStyles).toContain('anime')
    })

    it('should override with API preferences', () => {
      const inferred: AgentAvatarPreferences = {
        preferredTraits: ['friendly'],
      }
      const apiPrefs: AgentAvatarPreferences = {
        preferredTraits: ['professional'],
      }
      const result = mergePreferences(inferred, apiPrefs, undefined)
      // Should combine traits
      expect(result?.preferredTraits).toContain('friendly')
      expect(result?.preferredTraits).toContain('professional')
    })

    it('should apply overrides last', () => {
      const inferred: AgentAvatarPreferences = {
        preferredGenderPresentation: 'feminine',
      }
      const apiPrefs: AgentAvatarPreferences = {
        preferredGenderPresentation: 'masculine',
      }
      const overrides: Partial<AgentAvatarPreferences> = {
        preferredGenderPresentation: 'neutral',
      }
      const result = mergePreferences(inferred, apiPrefs, overrides)
      expect(result?.preferredGenderPresentation).toBe('neutral')
    })

    it('should deduplicate combined arrays', () => {
      const inferred: AgentAvatarPreferences = {
        preferredTraits: ['friendly', 'warm'],
      }
      const apiPrefs: AgentAvatarPreferences = {
        preferredTraits: ['friendly', 'professional'],
      }
      const result = mergePreferences(inferred, apiPrefs, undefined)
      expect(result?.preferredTraits).toEqual(['friendly', 'warm', 'professional'])
    })

    it('should handle specific model ID from API', () => {
      const inferred: AgentAvatarPreferences = {
        preferredTraits: ['friendly'],
      }
      const apiPrefs: AgentAvatarPreferences = {
        specificModelId: 'haru',
      }
      const result = mergePreferences(inferred, apiPrefs, undefined)
      expect(result?.specificModelId).toBe('haru')
    })
  })

  describe('buildLive2DConfig', () => {
    it('should use default values', () => {
      const config = buildLive2DConfig('haru', null)
      expect(config.modelId).toBe('haru')
      expect(config.scale).toBe(0.3)
      expect(config.position).toEqual({ x: 0.5, y: 0.6 })
      expect(config.lipSyncSensitivity).toBe(1.0)
      expect(config.lipSyncSmoothing).toBe(0.5)
      expect(config.idleMotion?.enabled).toBe(true)
      expect(config.backgroundColor).toBe('#1a1a2e')
    })

    it('should include preferences', () => {
      const prefs: AgentAvatarPreferences = {
        preferredTraits: ['friendly'],
      }
      const config = buildLive2DConfig('haru', prefs)
      expect(config.preferences).toEqual(prefs)
    })

    it('should override with API config', () => {
      const apiConfig: Partial<Live2DConfig> = {
        scale: 1.5,
        backgroundColor: '#000000',
        lipSyncSensitivity: 2.0,
      }
      const config = buildLive2DConfig('haru', null, apiConfig)
      expect(config.scale).toBe(1.5)
      expect(config.backgroundColor).toBe('#000000')
      expect(config.lipSyncSensitivity).toBe(2.0)
      // Defaults should still be present for non-overridden values
      expect(config.lipSyncSmoothing).toBe(0.5)
    })
  })
})

describe('useLive2DModel model selection integration', () => {
  describe('agent-based model selection', () => {
    it('should select appropriate model for professional agent', () => {
      const prefs = ModelRegistry.inferPreferences({
        name: 'Business Consultant',
        persona: 'A professional business expert who helps with strategy',
        description: 'Provides corporate consulting services',
      })

      const result = ModelRegistry.select(prefs)
      // Haru has professional trait
      expect(result.model.traits).toContain('professional')
    })

    it('should select appropriate model for friendly agent', () => {
      const prefs = ModelRegistry.inferPreferences({
        name: 'Friendly Helper',
        persona: 'A warm and friendly assistant who loves helping people',
      })

      const result = ModelRegistry.select(prefs)
      expect(result.model.traits).toContain('friendly')
    })

    it('should use specific model when configured', () => {
      const prefs: AgentAvatarPreferences = {
        specificModelId: 'haru',
      }

      const result = ModelRegistry.select(prefs)
      expect(result.model.id).toBe('haru')
      expect(result.selectionMethod).toBe('specific')
    })

    it('should fall back to default for no matching traits', () => {
      const prefs: AgentAvatarPreferences = {
        preferredTraits: [],
        preferredStyles: [],
      }

      const result = ModelRegistry.select(prefs)
      expect(result.model).toBeDefined()
      // Should still get a valid model
      expect(result.model.id).toBeTruthy()
    })
  })

  describe('end-to-end selection flow', () => {
    it('should work with full agent data', () => {
      // Simulate full agent data like useLive2DModel receives
      const agent = {
        id: 1,
        name: 'Test Agent',
        persona: 'A calm and professional assistant',
        description: 'Helps with various tasks',
        jobs: ['customer-support', 'data-analysis'],
      }

      // Step 1: Infer preferences
      const inferred = ModelRegistry.inferPreferences({
        name: agent.name,
        persona: agent.persona,
        description: agent.description,
        jobs: agent.jobs,
      })

      expect(inferred.preferredTraits).toBeDefined()
      expect(inferred.preferredTraits!.length).toBeGreaterThan(0)

      // Step 2: Select model
      const selection = ModelRegistry.select(inferred)

      expect(selection.model).toBeDefined()
      expect(selection.model.modelUrl).toBeTruthy()
      expect(selection.reason).toBeTruthy()

      // Step 3: Build config
      const config = buildLive2DConfig(
        selection.model.id,
        inferred
      )

      expect(config.modelId).toBe(selection.model.id)
      expect(config.preferences).toEqual(inferred)
    })

    it('should handle API config override', () => {
      const agent = {
        id: 1,
        name: 'Test Agent',
        persona: 'A friendly helper',
      }

      // Simulate API returning saved config
      const apiAvatarConfig: AvatarConfig = {
        avatar_type: 'live2d',
        live2d: {
          modelId: 'haru',
          scale: 1.2,
          backgroundColor: '#1a1a2e',
        },
      }

      // When API has specific modelId, use it directly
      const result = ModelRegistry.select({
        specificModelId: apiAvatarConfig.live2d?.modelId,
      })

      expect(result.model.id).toBe('haru')
      expect(result.selectionMethod).toBe('specific')
    })
  })
})

describe('Live2D model capabilities', () => {
  it('all models should support lip sync', () => {
    const models = ModelRegistry.getAll()
    const lipSyncModels = models.filter((m) => m.capabilities.lipSync)
    expect(lipSyncModels.length).toBe(models.length)
  })

  it('all models should have valid model URLs', () => {
    const models = ModelRegistry.getAll()
    models.forEach((m) => {
      expect(m.modelUrl).toMatch(/^https:\/\//)
      expect(m.modelUrl).toMatch(/\.model[3]?\.json$/)
    })
  })

  it('default model should have full capabilities', () => {
    const defaultModel = ModelRegistry.getDefault()
    expect(defaultModel.capabilities.lipSync).toBe(true)
    expect(defaultModel.capabilities.expressions).toBe(true)
    expect(defaultModel.capabilities.physics).toBe(true)
  })
})
