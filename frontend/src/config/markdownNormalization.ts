
/**
 * Markdown Normalization Configuration
 * 
 * Configurable rules for paragraph boundary detection in markdown rendering.
 * Allows swapping heuristics without redeploying frontend, user preferences,
 * and adaptiveness based on agent personality.
 */

export type MarkdownStyle = 'poetic' | 'blocky' | 'balanced';

export interface PunctuationBreaksConfig {
  enabled: boolean;
  punctuation: string[];  // ['.', '!', '?', ':', ';']
}

export interface SentenceBoundaryConfig {
  enabled: boolean;
  requireCapitalization: boolean;
}

export interface AgentPersonalityConfig {
  prefersCompact?: boolean;
  prefersSpacious?: boolean;
}

export interface MarkdownNormalizationConfig {
  // Rule 3: Punctuation-based breaks
  punctuationBreaks: PunctuationBreaksConfig;
  
  // Rule 5: Sentence boundary detection
  sentenceBoundary: SentenceBoundaryConfig;
  
  // User preferences
  style: MarkdownStyle;
  
  // Agent personality adaptation
  agentPersonality?: AgentPersonalityConfig;
}

/**
 * Default configuration (balanced style)
 */
export const defaultMarkdownNormalizationConfig: MarkdownNormalizationConfig = {
  punctuationBreaks: {
    enabled: true,
    punctuation: ['.', '!', '?', ':', ';']
  },
  sentenceBoundary: {
    enabled: true,
    requireCapitalization: true
  },
  style: 'balanced',
  agentPersonality: undefined
};

/**
 * Style presets
 */
export const markdownStylePresets: Record<MarkdownStyle, Partial<MarkdownNormalizationConfig>> = {
  poetic: {
    style: 'poetic',
    punctuationBreaks: {
      enabled: false,  // Don't break on punctuation (preserve line breaks)
      punctuation: []
    },
    sentenceBoundary: {
      enabled: false,  // Don't break on sentence boundaries
      requireCapitalization: false
    }
  },
  blocky: {
    style: 'blocky',
    punctuationBreaks: {
      enabled: true,
      punctuation: ['.', '!', '?', ':', ';', ',']  // More aggressive
    },
    sentenceBoundary: {
      enabled: true,
      requireCapitalization: false  // Break even without capitalization
    }
  },
  balanced: {
    style: 'balanced',
    punctuationBreaks: {
      enabled: true,
      punctuation: ['.', '!', '?', ':', ';']
    },
    sentenceBoundary: {
      enabled: true,
      requireCapitalization: true
    }
  }
};

/**
 * Get configuration with style preset applied
 */
export function getMarkdownNormalizationConfig(
  style?: MarkdownStyle,
  agentPersonality?: AgentPersonalityConfig
): MarkdownNormalizationConfig {
  const preset = style ? markdownStylePresets[style] : markdownStylePresets.balanced;
  
  return {
    ...defaultMarkdownNormalizationConfig,
    ...preset,
    style: style || 'balanced',
    agentPersonality: agentPersonality || undefined
  };
}

/**
 * Apply agent personality adjustments to config
 */
export function applyAgentPersonality(
  config: MarkdownNormalizationConfig,
  personality?: AgentPersonalityConfig
): MarkdownNormalizationConfig {
  if (!personality) {
    return config;
  }
  
  const adjusted = { ...config };
  
  if (personality.prefersCompact) {
    // More aggressive paragraph breaks for compact style
    adjusted.punctuationBreaks = {
      ...adjusted.punctuationBreaks,
      punctuation: [...adjusted.punctuationBreaks.punctuation, ',']
    };
    adjusted.sentenceBoundary = {
      ...adjusted.sentenceBoundary,
      requireCapitalization: false
    };
  }
  
  if (personality.prefersSpacious) {
    // Less aggressive, preserve more line breaks
    adjusted.punctuationBreaks = {
      ...adjusted.punctuationBreaks,
      punctuation: adjusted.punctuationBreaks.punctuation.filter(p => p !== ',')
    };
    adjusted.sentenceBoundary = {
      ...adjusted.sentenceBoundary,
      requireCapitalization: true
    };
  }
  
  return adjusted;
}

