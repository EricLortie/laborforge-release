/**
 * Design Studio Components
 *
 * Ecosystem visual identity customization interface.
 */

// Core components
export { DesignStudioProvider, useDesignStudio } from './DesignStudioContext'
export { DesignStudioSidebar } from './DesignStudioSidebar'
export { DesignStudioPreview } from './DesignStudioPreview'
export { DesignStudioActionBar } from './DesignStudioActionBar'

// Section components
export {
  ThemeSection,
  BrandingSection,
  AgentVisualsSection,
  AudioMediaSection,
  AIGenerationSection,
} from './sections'

// Re-export types
export type {
  DesignSettings,
  DesignSettingsUpdate,
  DesignSection,
  PreviewTab,
  BrandingConfig,
  ThemeConfig,
  AgentVisualsConfig,
  AudioVisualizerConfig,
  AIGenerationConfig,
} from '../../types/designStudio'
