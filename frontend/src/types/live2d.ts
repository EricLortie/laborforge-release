
/**
 * Live2D Avatar Type Definitions
 *
 * Types for Live2D model management, registry, and agent auto-matching.
 * Designed for agential control - the system selects appropriate models
 * based on agent persona characteristics.
 */

/**
 * Personality traits used for model matching.
 * Agents specify their traits, models declare compatible traits.
 */
export type PersonalityTrait =
  | 'friendly'
  | 'professional'
  | 'playful'
  | 'serious'
  | 'calm'
  | 'energetic'
  | 'mysterious'
  | 'warm'
  | 'analytical'
  | 'creative'

/**
 * Visual style categories for models.
 */
export type AvatarStyle =
  | 'anime'
  | 'realistic'
  | 'chibi'
  | 'stylized'
  | 'abstract'
  | 'professional'
  | 'fantasy'
  | 'sci-fi'

/**
 * Gender presentation (not identity - purely visual categorization).
 */
export type GenderPresentation = 'feminine' | 'masculine' | 'androgynous' | 'neutral'

/**
 * Age range for visual matching.
 */
export type AgeRange = 'young' | 'adult' | 'mature' | 'ageless'

/**
 * Live2D model metadata for the registry.
 * Used for auto-matching agents to appropriate models.
 */
export interface Live2DModelMetadata {
  /** Unique identifier for the model */
  id: string
  /** Human-readable name */
  name: string
  /** Brief description */
  description?: string
  /** Thumbnail URL for previews */
  thumbnailUrl?: string
  /** Model source (bundled, cdn, custom) */
  source: 'bundled' | 'cdn' | 'custom'
  /** URL to the .model3.json file */
  modelUrl: string
  /** Model file size in bytes (for loading indicators) */
  fileSize?: number

  /** Matching criteria */
  traits: PersonalityTrait[]
  style: AvatarStyle
  genderPresentation: GenderPresentation
  ageRange: AgeRange

  /** Tags for additional filtering */
  tags?: string[]

  /** Model capabilities */
  capabilities: {
    /** Has lip sync motions/parameters */
    lipSync: boolean
    /** Has expression motions */
    expressions: boolean
    /** Has idle animations */
    idleMotions: boolean
    /** Has physics simulation */
    physics: boolean
    /** Available expression names */
    availableExpressions?: string[]
  }

  /** License information */
  license?: {
    type: 'free' | 'commercial' | 'attribution' | 'custom'
    attribution?: string
    url?: string
  }
}

/**
 * Agent avatar preferences for auto-matching.
 * Agents declare these, the system finds the best matching model.
 */
export interface AgentAvatarPreferences {
  /** Preferred personality traits (matched against model traits) */
  preferredTraits?: PersonalityTrait[]
  /** Preferred visual styles */
  preferredStyles?: AvatarStyle[]
  /** Preferred gender presentation */
  preferredGenderPresentation?: GenderPresentation
  /** Preferred age range */
  preferredAgeRange?: AgeRange
  /** Specific model ID to use (overrides auto-matching) */
  specificModelId?: string
  /** Tags to prefer/require */
  preferredTags?: string[]
  /** Tags to exclude */
  excludeTags?: string[]
}

/**
 * Live2D-specific avatar configuration.
 * Extends the base AvatarConfig with Live2D settings.
 */
export interface Live2DConfig {
  /** Model ID from registry (or custom URL) */
  modelId?: string
  /** Direct model URL (overrides registry lookup) */
  customModelUrl?: string
  /** Auto-matching preferences */
  preferences?: AgentAvatarPreferences
  /** Scale multiplier for the model */
  scale?: number
  /** Position offset within canvas */
  position?: { x: number; y: number }
  /** Lip sync sensitivity (0-1) */
  lipSyncSensitivity?: number
  /** Lip sync smoothing (0-1, higher = smoother) */
  lipSyncSmoothing?: number
  /** Idle motion settings */
  idleMotion?: {
    enabled: boolean
    /** Motion group name (e.g., "Idle", "TapBody") */
    motionGroup?: string
  }
  /** Expression mapping from semantic names to model expressions */
  expressionMap?: Record<string, string>
  /** Background color for the canvas */
  backgroundColor?: string
}

/**
 * Match score result from model matching algorithm.
 */
export interface ModelMatchScore {
  modelId: string
  score: number
  matchedTraits: PersonalityTrait[]
  matchedStyle: boolean
  matchedGender: boolean
  matchedAge: boolean
}

/**
 * Result of model selection process.
 */
export interface ModelSelectionResult {
  /** Selected model metadata */
  model: Live2DModelMetadata
  /** How the model was selected */
  selectionMethod: 'specific' | 'auto-matched' | 'default'
  /** Match scores for all considered models */
  matchScores?: ModelMatchScore[]
  /** Explanation of selection */
  reason: string
}

/**
 * Live2D model loading state.
 */
export type Live2DLoadingState =
  | { status: 'idle' }
  | { status: 'loading'; progress?: number }
  | { status: 'loaded'; model: any }
  | { status: 'error'; error: Error }

/**
 * Live2D lip sync parameters.
 * Maps to Cubism model parameters.
 */
export interface Live2DLipSyncParams {
  /** Mouth openness (ParamMouthOpenY) */
  mouthOpen: number
  /** Mouth width (ParamMouthForm) */
  mouthForm: number
  /** Volume level for intensity */
  volume: number
}

/**
 * Expression state for Live2D models.
 */
export interface Live2DExpressionState {
  /** Current expression name */
  current: string
  /** Target expression name (for transitions) */
  target: string
  /** Transition progress (0-1) */
  transitionProgress: number
}
