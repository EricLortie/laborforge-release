import type { AgentAvatarPreferences, AvatarStyle, Live2DModelMetadata, ModelMatchScore, ModelSelectionResult, PersonalityTrait } from '../types/live2d'
/**
 * Live2D Model Registry
 *
 * Centralized registry of available Live2D models with metadata.
 * Provides auto-matching logic to select appropriate models for agents
 * based on their persona characteristics.
 *
 * VERIFIED WORKING MODELS:
 * - Uses guansss/pixi-live2d-display test assets (CORS-enabled CDN)
 * - Models are Cubism 3/4 format (.model3.json)
 */



/**
 * CDN base URL for verified working Live2D models.
 * Using guansss/pixi-live2d-display test assets which are CORS-enabled.
 */
const MODEL_CDN_BASE = 'https://cdn.jsdelivr.net/gh/guansss/pixi-live2d-display/test/assets'

/**
 * Bundled/default models available in the system.
 * These are verified working models from the pixi-live2d-display test suite.
 */
const BUNDLED_MODELS: Live2DModelMetadata[] = [
  {
    id: 'haru',
    name: 'Haru',
    description: 'Professional young woman with elegant demeanor - official Cubism 4 sample',
    source: 'cdn',
    modelUrl: `${MODEL_CDN_BASE}/haru/haru_greeter_t03.model3.json`,
    thumbnailUrl: `${MODEL_CDN_BASE}/haru/haru_greeter_t03.png`,
    traits: ['professional', 'calm', 'warm', 'friendly'],
    style: 'anime',
    genderPresentation: 'feminine',
    ageRange: 'adult',
    tags: ['official', 'cubism4', 'full-featured', 'verified'],
    capabilities: {
      lipSync: true,
      expressions: true,
      idleMotions: true,
      physics: true,
      availableExpressions: ['f01', 'f02', 'f03', 'f04', 'f05', 'f06', 'f07'],
    },
    license: {
      type: 'free',
      attribution: 'Live2D Inc. - Cubism SDK Sample',
      url: 'https://www.live2d.com/eula/live2d-free-material-license-agreement_en.html',
    },
  },
  // Note: Shizuku model removed - requires Cubism 2 runtime (live2d.min.js)
  // which is deprecated and not included. Only Cubism 3/4 models are supported.
]

/**
 * Default model ID when no match is found.
 */
const DEFAULT_MODEL_ID = 'haru'

/**
 * Runtime model registry (starts with bundled models).
 */
let modelRegistry: Map<string, Live2DModelMetadata> = new Map(
  BUNDLED_MODELS.map((model) => [model.id, model])
)

/**
 * Get all registered models.
 */
export function getAllModels(): Live2DModelMetadata[] {
  return Array.from(modelRegistry.values())
}

/**
 * Get a specific model by ID.
 */
export function getModelById(modelId: string): Live2DModelMetadata | undefined {
  return modelRegistry.get(modelId)
}

/**
 * Get the default model.
 */
export function getDefaultModel(): Live2DModelMetadata {
  return modelRegistry.get(DEFAULT_MODEL_ID) || BUNDLED_MODELS[0]
}

/**
 * Register a custom model at runtime.
 */
export function registerModel(model: Live2DModelMetadata): void {
  modelRegistry.set(model.id, model)
}

/**
 * Unregister a model.
 */
export function unregisterModel(modelId: string): boolean {
  return modelRegistry.delete(modelId)
}

/**
 * Calculate match score between agent preferences and a model.
 * Higher score = better match.
 */
function calculateMatchScore(
  model: Live2DModelMetadata,
  preferences: AgentAvatarPreferences
): ModelMatchScore {
  let score = 0
  const matchedTraits: PersonalityTrait[] = []

  // Trait matching (weighted heavily - 10 points per match)
  if (preferences.preferredTraits) {
    for (const trait of preferences.preferredTraits) {
      if (model.traits.includes(trait)) {
        score += 10
        matchedTraits.push(trait)
      }
    }
  }

  // Style matching (5 points)
  const matchedStyle =
    preferences.preferredStyles?.includes(model.style) ?? false
  if (matchedStyle) {
    score += 5
  }

  // Gender presentation matching (3 points)
  const matchedGender =
    !preferences.preferredGenderPresentation ||
    preferences.preferredGenderPresentation === model.genderPresentation ||
    model.genderPresentation === 'neutral'
  if (matchedGender) {
    score += 3
  }

  // Age range matching (2 points)
  const matchedAge =
    !preferences.preferredAgeRange ||
    preferences.preferredAgeRange === model.ageRange ||
    model.ageRange === 'ageless'
  if (matchedAge) {
    score += 2
  }

  // Tag matching (1 point per tag)
  if (preferences.preferredTags && model.tags) {
    for (const tag of preferences.preferredTags) {
      if (model.tags.includes(tag)) {
        score += 1
      }
    }
  }

  // Tag exclusion (penalty of -20 per excluded tag found)
  if (preferences.excludeTags && model.tags) {
    for (const tag of preferences.excludeTags) {
      if (model.tags.includes(tag)) {
        score -= 20
      }
    }
  }

  // Capability bonus (prefer full-featured models)
  if (model.capabilities.lipSync) score += 1
  if (model.capabilities.expressions) score += 1
  if (model.capabilities.physics) score += 1

  return {
    modelId: model.id,
    score,
    matchedTraits,
    matchedStyle,
    matchedGender,
    matchedAge,
  }
}

/**
 * Select the best model for an agent based on preferences.
 * This is the main auto-matching function.
 */
export function selectModelForAgent(
  preferences?: AgentAvatarPreferences
): ModelSelectionResult {
  // If specific model requested, use it
  if (preferences?.specificModelId) {
    const specificModel = getModelById(preferences.specificModelId)
    if (specificModel) {
      return {
        model: specificModel,
        selectionMethod: 'specific',
        reason: `Using specifically requested model: ${specificModel.name}`,
      }
    }
    // Fall through to auto-match if specific model not found
  }

  // If no preferences, use default
  if (!preferences || Object.keys(preferences).length === 0) {
    return {
      model: getDefaultModel(),
      selectionMethod: 'default',
      reason: 'No preferences specified, using default model',
    }
  }

  // Calculate scores for all models
  const allModels = getAllModels()
  const matchScores = allModels.map((model) =>
    calculateMatchScore(model, preferences)
  )

  // Sort by score (highest first)
  matchScores.sort((a, b) => b.score - a.score)

  // Get the best match
  const bestMatch = matchScores[0]
  const bestModel = getModelById(bestMatch.modelId)!

  // If best score is very low, use default with explanation
  if (bestMatch.score <= 0) {
    return {
      model: getDefaultModel(),
      selectionMethod: 'default',
      matchScores,
      reason: 'No good matches found, using default model',
    }
  }

  // Build reason string
  const matchReasons: string[] = []
  if (bestMatch.matchedTraits.length > 0) {
    matchReasons.push(`traits: ${bestMatch.matchedTraits.join(', ')}`)
  }
  if (bestMatch.matchedStyle) {
    matchReasons.push(`style: ${bestModel.style}`)
  }
  if (bestMatch.matchedGender) {
    matchReasons.push(`presentation: ${bestModel.genderPresentation}`)
  }

  return {
    model: bestModel,
    selectionMethod: 'auto-matched',
    matchScores,
    reason: `Best match (score: ${bestMatch.score}) - ${matchReasons.join('; ')}`,
  }
}

/**
 * Infer agent preferences from agent data.
 * This analyzes agent persona/description to extract matching traits.
 */
export function inferPreferencesFromAgent(agent: {
  name?: string
  persona?: string
  description?: string
  jobs?: string[]
}): AgentAvatarPreferences {
  const preferences: AgentAvatarPreferences = {
    preferredTraits: [],
    preferredStyles: [],
  }

  // Combine all text for analysis
  const textToAnalyze = [
    agent.persona || '',
    agent.description || '',
    ...(agent.jobs || []),
  ]
    .join(' ')
    .toLowerCase()

  // Trait inference from keywords
  const traitKeywords: Record<PersonalityTrait, string[]> = {
    friendly: ['friendly', 'helpful', 'welcoming', 'approachable', 'kind'],
    professional: ['professional', 'business', 'corporate', 'formal', 'expert'],
    playful: ['playful', 'fun', 'creative', 'imaginative', 'whimsical'],
    serious: ['serious', 'focused', 'dedicated', 'committed', 'earnest'],
    calm: ['calm', 'peaceful', 'relaxed', 'serene', 'composed'],
    energetic: ['energetic', 'dynamic', 'enthusiastic', 'active', 'vibrant'],
    mysterious: ['mysterious', 'enigmatic', 'secretive', 'cryptic'],
    warm: ['warm', 'caring', 'empathetic', 'nurturing', 'supportive'],
    analytical: ['analytical', 'logical', 'systematic', 'methodical', 'data'],
    creative: ['creative', 'artistic', 'innovative', 'designer', 'visionary'],
  }

  for (const [trait, keywords] of Object.entries(traitKeywords)) {
    if (keywords.some((keyword) => textToAnalyze.includes(keyword))) {
      preferences.preferredTraits!.push(trait as PersonalityTrait)
    }
  }

  // Style inference
  const styleKeywords: Record<AvatarStyle, string[]> = {
    anime: ['anime', 'manga', 'japanese'],
    realistic: ['realistic', 'photorealistic', 'lifelike'],
    chibi: ['chibi', 'cute', 'kawaii', 'small'],
    stylized: ['stylized', 'artistic', 'unique'],
    abstract: ['abstract', 'conceptual'],
    professional: ['professional', 'business', 'corporate', 'enterprise'],
    fantasy: ['fantasy', 'magical', 'mythical', 'wizard'],
    'sci-fi': ['sci-fi', 'futuristic', 'cyber', 'tech', 'robot'],
  }

  for (const [style, keywords] of Object.entries(styleKeywords)) {
    if (keywords.some((keyword) => textToAnalyze.includes(keyword))) {
      preferences.preferredStyles!.push(style as AvatarStyle)
    }
  }

  // Default to anime if no style inferred
  if (preferences.preferredStyles!.length === 0) {
    preferences.preferredStyles!.push('anime')
  }

  return preferences
}

/**
 * Get models filtered by criteria.
 */
export function filterModels(criteria: {
  traits?: PersonalityTrait[]
  styles?: AvatarStyle[]
  hasLipSync?: boolean
}): Live2DModelMetadata[] {
  return getAllModels().filter((model) => {
    if (criteria.traits && !criteria.traits.some((t) => model.traits.includes(t))) {
      return false
    }
    if (criteria.styles && !criteria.styles.includes(model.style)) {
      return false
    }
    if (criteria.hasLipSync && !model.capabilities.lipSync) {
      return false
    }
    return true
  })
}

/**
 * Model registry exports for external configuration.
 */
export const ModelRegistry = {
  getAll: getAllModels,
  getById: getModelById,
  getDefault: getDefaultModel,
  register: registerModel,
  unregister: unregisterModel,
  select: selectModelForAgent,
  inferPreferences: inferPreferencesFromAgent,
  filter: filterModels,
}

export default ModelRegistry
