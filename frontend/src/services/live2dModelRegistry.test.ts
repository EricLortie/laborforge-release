import { beforeEach, describe, expect, it } from 'vitest'
import type { AgentAvatarPreferences, Live2DModelMetadata } from '../types/live2d'
import {
  ModelRegistry,
  filterModels,
  getAllModels,
  getDefaultModel,
  getModelById,
  inferPreferencesFromAgent,
  registerModel,
  selectModelForAgent,
  unregisterModel
} from './live2dModelRegistry'
/**
 * Live2D Model Registry Tests
 *
 * Tests for model registry, auto-matching, and preference inference.
 * Run with: npm test or npx vitest
 */



describe('Live2D Model Registry', () => {
  describe('getAllModels', () => {
    it('should return bundled models', () => {
      const models = getAllModels()
      expect(models.length).toBeGreaterThan(0)
    })

    it('should include haru model', () => {
      const models = getAllModels()
      const haru = models.find((m) => m.id === 'haru')
      expect(haru).toBeDefined()
      expect(haru?.name).toBe('Haru')
    })

    // Note: shizuku model removed - requires Cubism 2 runtime which is deprecated
    it('should only include Cubism 3/4 compatible models', () => {
      const models = getAllModels()
      // Shizuku was removed because it requires Cubism 2 runtime
      const shizuku = models.find((m) => m.id === 'shizuku')
      expect(shizuku).toBeUndefined()
    })
  })

  describe('getModelById', () => {
    it('should return model by id', () => {
      const haru = getModelById('haru')
      expect(haru).toBeDefined()
      expect(haru?.id).toBe('haru')
    })

    it('should return undefined for unknown id', () => {
      const unknown = getModelById('nonexistent-model')
      expect(unknown).toBeUndefined()
    })
  })

  describe('getDefaultModel', () => {
    it('should return haru as default', () => {
      const defaultModel = getDefaultModel()
      expect(defaultModel.id).toBe('haru')
    })

    it('should have valid model URL', () => {
      const defaultModel = getDefaultModel()
      expect(defaultModel.modelUrl).toContain('.model3.json')
    })
  })

  describe('registerModel / unregisterModel', () => {
    const customModel: Live2DModelMetadata = {
      id: 'test-custom',
      name: 'Test Custom Model',
      description: 'A test model',
      source: 'custom',
      modelUrl: 'https://example.com/test.model3.json',
      traits: ['friendly', 'playful'],
      style: 'anime',
      genderPresentation: 'neutral',
      ageRange: 'adult',
      capabilities: {
        lipSync: true,
        expressions: true,
        idleMotions: false,
        physics: false,
      },
    }

    it('should register a custom model', () => {
      registerModel(customModel)
      const retrieved = getModelById('test-custom')
      expect(retrieved).toBeDefined()
      expect(retrieved?.name).toBe('Test Custom Model')
    })

    it('should unregister a model', () => {
      registerModel(customModel)
      const result = unregisterModel('test-custom')
      expect(result).toBe(true)

      const retrieved = getModelById('test-custom')
      expect(retrieved).toBeUndefined()
    })

    it('should return false when unregistering nonexistent model', () => {
      const result = unregisterModel('does-not-exist')
      expect(result).toBe(false)
    })
  })

  describe('selectModelForAgent', () => {
    it('should return default when no preferences', () => {
      const result = selectModelForAgent()
      expect(result.selectionMethod).toBe('default')
      expect(result.model.id).toBe('haru')
    })

    it('should return default for empty preferences', () => {
      const result = selectModelForAgent({})
      expect(result.selectionMethod).toBe('default')
    })

    it('should use specific model when requested', () => {
      const result = selectModelForAgent({ specificModelId: 'haru' })
      expect(result.selectionMethod).toBe('specific')
      expect(result.model.id).toBe('haru')
      expect(result.reason).toContain('specifically requested')
    })

    it('should fall back to auto-match if specific model not found', () => {
      const result = selectModelForAgent({
        specificModelId: 'nonexistent',
        preferredTraits: ['friendly'],
      })
      // Should fall through to auto-match, not fail
      expect(result.model).toBeDefined()
    })

    it('should auto-match based on traits', () => {
      const result = selectModelForAgent({
        preferredTraits: ['professional', 'calm'],
      })
      expect(result.selectionMethod).toBe('auto-matched')
      // Haru has 'professional' and 'calm' traits
      expect(result.model.id).toBe('haru')
    })

    it('should auto-match haru for warm/friendly traits', () => {
      const result = selectModelForAgent({
        preferredTraits: ['warm', 'friendly'],
      })
      expect(result.selectionMethod).toBe('auto-matched')
      // Haru has 'professional', 'calm', 'warm', 'friendly' traits
      expect(result.model.id).toBe('haru')
    })

    it('should consider style preference', () => {
      const result = selectModelForAgent({
        preferredStyles: ['anime'],
      })
      // Both models are anime style
      expect(result.model.style).toBe('anime')
    })

    it('should include match scores in result', () => {
      const result = selectModelForAgent({
        preferredTraits: ['friendly'],
      })
      expect(result.matchScores).toBeDefined()
      expect(result.matchScores!.length).toBeGreaterThan(0)
    })

    it('should explain selection reason', () => {
      const result = selectModelForAgent({
        preferredTraits: ['professional'],
      })
      expect(result.reason).toBeTruthy()
      expect(result.reason.length).toBeGreaterThan(0)
    })
  })

  describe('inferPreferencesFromAgent', () => {
    it('should infer friendly trait from persona', () => {
      const prefs = inferPreferencesFromAgent({
        persona: 'A friendly and helpful assistant',
      })
      expect(prefs.preferredTraits).toContain('friendly')
    })

    it('should infer professional trait from description', () => {
      const prefs = inferPreferencesFromAgent({
        description: 'A professional business consultant',
      })
      expect(prefs.preferredTraits).toContain('professional')
    })

    it('should infer creative trait from jobs', () => {
      const prefs = inferPreferencesFromAgent({
        jobs: ['creative-writer', 'design-assistant'],
      })
      expect(prefs.preferredTraits).toContain('creative')
    })

    it('should infer calm trait from relaxed persona', () => {
      const prefs = inferPreferencesFromAgent({
        persona: 'A calm and composed meditation guide',
      })
      expect(prefs.preferredTraits).toContain('calm')
    })

    it('should infer energetic trait from enthusiastic persona', () => {
      const prefs = inferPreferencesFromAgent({
        persona: 'An energetic and dynamic motivational coach',
      })
      expect(prefs.preferredTraits).toContain('energetic')
    })

    it('should infer analytical trait from data-focused description', () => {
      const prefs = inferPreferencesFromAgent({
        description: 'An analytical data scientist who uses systematic methods',
      })
      expect(prefs.preferredTraits).toContain('analytical')
    })

    it('should infer anime style by default', () => {
      const prefs = inferPreferencesFromAgent({
        persona: 'A simple assistant',
      })
      expect(prefs.preferredStyles).toContain('anime')
    })

    it('should infer sci-fi style from futuristic description', () => {
      const prefs = inferPreferencesFromAgent({
        description: 'A futuristic cyber assistant from the year 3000',
      })
      expect(prefs.preferredStyles).toContain('sci-fi')
    })

    it('should infer fantasy style from magical persona', () => {
      const prefs = inferPreferencesFromAgent({
        persona: 'A magical wizard from an ancient fantasy realm',
      })
      expect(prefs.preferredStyles).toContain('fantasy')
    })

    it('should combine traits from multiple sources', () => {
      const prefs = inferPreferencesFromAgent({
        name: 'Business Bot',
        persona: 'A professional consultant',
        description: 'Helps with business strategy',
        jobs: ['expert-advisor', 'data-analyst'],
      })
      expect(prefs.preferredTraits).toContain('professional')
    })

    it('should handle empty agent data', () => {
      const prefs = inferPreferencesFromAgent({})
      expect(prefs.preferredTraits).toEqual([])
      expect(prefs.preferredStyles).toContain('anime') // Default
    })
  })

  describe('filterModels', () => {
    it('should filter by traits', () => {
      const models = filterModels({ traits: ['professional'] })
      expect(models.length).toBeGreaterThan(0)
      models.forEach((m) => {
        expect(m.traits).toContain('professional')
      })
    })

    it('should filter by style', () => {
      const models = filterModels({ styles: ['anime'] })
      expect(models.length).toBeGreaterThan(0)
      models.forEach((m) => {
        expect(m.style).toBe('anime')
      })
    })

    it('should filter by lip sync capability', () => {
      const models = filterModels({ hasLipSync: true })
      expect(models.length).toBeGreaterThan(0)
      models.forEach((m) => {
        expect(m.capabilities.lipSync).toBe(true)
      })
    })

    it('should combine multiple filters', () => {
      const models = filterModels({
        traits: ['friendly'],
        hasLipSync: true,
      })
      models.forEach((m) => {
        expect(m.traits).toContain('friendly')
        expect(m.capabilities.lipSync).toBe(true)
      })
    })

    it('should return empty array for impossible filter', () => {
      const models = filterModels({ styles: ['nonexistent-style' as any] })
      expect(models).toEqual([])
    })
  })

  describe('ModelRegistry object', () => {
    it('should expose all functions', () => {
      expect(ModelRegistry.getAll).toBe(getAllModels)
      expect(ModelRegistry.getById).toBe(getModelById)
      expect(ModelRegistry.getDefault).toBe(getDefaultModel)
      expect(ModelRegistry.register).toBe(registerModel)
      expect(ModelRegistry.unregister).toBe(unregisterModel)
      expect(ModelRegistry.select).toBe(selectModelForAgent)
      expect(ModelRegistry.inferPreferences).toBe(inferPreferencesFromAgent)
      expect(ModelRegistry.filter).toBe(filterModels)
    })
  })

  describe('Model metadata integrity', () => {
    it('all models should have valid CDN URLs', () => {
      const models = getAllModels()
      models.forEach((m) => {
        expect(m.modelUrl).toMatch(/^https:\/\/cdn\.jsdelivr\.net/)
        expect(m.modelUrl).toMatch(/\.model[3]?\.json$/)
      })
    })

    it('all models should have required capabilities defined', () => {
      const models = getAllModels()
      models.forEach((m) => {
        expect(m.capabilities).toBeDefined()
        expect(typeof m.capabilities.lipSync).toBe('boolean')
        expect(typeof m.capabilities.expressions).toBe('boolean')
        expect(typeof m.capabilities.idleMotions).toBe('boolean')
        expect(typeof m.capabilities.physics).toBe('boolean')
      })
    })

    it('all models should have non-empty traits', () => {
      const models = getAllModels()
      models.forEach((m) => {
        expect(m.traits.length).toBeGreaterThan(0)
      })
    })

    it('all models should have license information', () => {
      const models = getAllModels()
      models.forEach((m) => {
        expect(m.license).toBeDefined()
        expect(m.license?.type).toBeDefined()
      })
    })
  })
})
