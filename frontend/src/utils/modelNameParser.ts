
/**
 * Model Name Parser Utility (Frontend)
 * 
 * Centralized TypeScript utility for parsing and normalizing provider:model strings.
 * Mirrors the backend ModelNameParser service for consistency.
 * 
 * Formats Supported:
 * - Colon format: "provider:model" or "provider:model:tag" (e.g., "ollama:gemma3:latest")
 * - Slash format: "provider/model" (LiteLLM format, e.g., "openrouter/google/gemini-2.5")
 * - Nested models: "openrouter:google/gemini-2.5-flash-image" (colon + slash)
 * - Display format: "provider model-name" (space-separated, UI display only)
 * - Tags: Preserves tags like ":latest", ":free", etc.
 */

export interface ParsedModel {
  provider: string;
  model: string;
}

export class ModelNameParser {
  /**
   * Known provider names for validation
   */
  private static readonly KNOWN_PROVIDERS = new Set([
    'openai', 'anthropic', 'gemini', 'google', 'huggingface', 'openrouter',
    'ollama', 'mistral', 'azure', 'bedrock', 'elevenlabs', 'deepgram',
    'heygen', 'runway', 'tavily', 'sendgrid', 'mailgun', 'postmark'
  ]);

  /**
   * Check if we're in development mode
   */
  private static isDevMode(): boolean {
    return import.meta.env.DEV || import.meta.env.MODE === 'development';
  }

  /**
   * Parse provider:model string, handling all formats.
   * 
   * @param value - Model string in any supported format
   * @returns Object with provider and model properties
   * 
   * @example
   * ModelNameParser.parseProviderModel("openrouter:google/gemini-2.5-flash-image")
   * // { provider: "openrouter", model: "google/gemini-2.5-flash-image" }
   * 
   * @example
   * ModelNameParser.parseProviderModel("ollama:gemma3:12b-it-qat:latest")
   * // { provider: "ollama", model: "gemma3:12b-it-qat:latest" }
   */
  static parseProviderModel(value: string | null | undefined): ParsedModel {
    if (!value || typeof value !== 'string') {
      return { provider: '', model: '' };
    }

    const trimmed = value.trim();
    if (!trimmed) {
      return { provider: '', model: '' };
    }

    // Handle display format: "provider model-name" (space-separated)
    // This is used in UI display but should be normalized to colon format
    if (trimmed.includes(' ') && !trimmed.includes(':') && !trimmed.includes('/')) {
      const parts = trimmed.split(' ', 2);
      const provider = parts[0]?.trim() || '';
      const model = parts[1]?.trim() || '';
      if (provider && model) {
        if (this.isDevMode()) {
          console.debug(`[ModelNameParser] Parsed display format: '${trimmed}' -> provider='${provider}', model='${model}'`);
        }
        return { provider, model };
      }
    }

    // Handle colon format: "provider:model" or "provider:model:tag"
    // CRITICAL: Use split(':', 1) equivalent to preserve tags like ":latest"
    if (trimmed.includes(':')) {
      const colonIndex = trimmed.indexOf(':');
      const provider = trimmed.substring(0, colonIndex).trim();
      const model = trimmed.substring(colonIndex + 1).trim();

      // Validate provider name (should not contain slashes or spaces)
      if (provider && (provider.includes('/') || provider.includes(' '))) {
        console.warn(`[ModelNameParser] Invalid provider name '${provider}' in value '${trimmed}', treating as model-only`);
        return { provider: '', model: trimmed };
      }

      if (provider && model) {
        if (this.isDevMode()) {
          console.debug(`[ModelNameParser] Parsed colon format: '${trimmed}' -> provider='${provider}', model='${model}'`);
        }
        return { provider, model };
      }
    }

    // Handle slash format: "provider/model" (LiteLLM format)
    // CRITICAL: Use split('/', 1) equivalent to preserve nested models like "google/gemini-2.5"
    if (trimmed.includes('/')) {
      const slashIndex = trimmed.indexOf('/');
      const provider = trimmed.substring(0, slashIndex).trim();
      const model = trimmed.substring(slashIndex + 1).trim();

      // Validate provider name
      if (provider && provider.includes(' ')) {
        console.warn(`[ModelNameParser] Invalid provider name '${provider}' in value '${trimmed}', treating as model-only`);
        return { provider: '', model: trimmed };
      }

      if (provider && model) {
        if (this.isDevMode()) {
          console.debug(`[ModelNameParser] Parsed slash format: '${trimmed}' -> provider='${provider}', model='${model}'`);
        }
        return { provider, model };
      }
    }

    // No separator found - assume it's just a model name
    if (this.isDevMode()) {
      console.debug(`[ModelNameParser] No provider prefix found in '${trimmed}', treating as model-only`);
    }
    return { provider: '', model: trimmed };
  }

  /**
   * Compose provider and model into a standardized string format.
   * 
   * @param provider - Provider name (e.g., "openrouter", "ollama")
   * @param model - Model name (e.g., "google/gemini-2.5-flash-image", "gemma3:latest")
   * @param format - Output format: 'colon' (default), 'slash' (LiteLLM), or 'display'
   * @returns Composed string in requested format
   * 
   * @example
   * ModelNameParser.composeProviderModel("openrouter", "google/gemini-2.5-flash-image", "colon")
   * // "openrouter:google/gemini-2.5-flash-image"
   */
  static composeProviderModel(
    provider: string,
    model: string,
    format: 'colon' | 'slash' | 'display' = 'colon'
  ): string {
    if (!provider) {
      return model || '';
    }
    if (!model) {
      return provider;
    }

    switch (format) {
      case 'slash':
        // LiteLLM format: "provider/model"
        return `${provider}/${model}`;
      case 'display':
        // Display format: "provider model-name" (space-separated)
        return `${provider} ${model}`;
      default:
        // Default: colon format: "provider:model"
        return `${provider}:${model}`;
    }
  }

  /**
   * Normalize provider + model to LiteLLM format: "provider/model"
   * 
   * @param provider - Provider name
   * @param model - Model name (may contain slashes for nested models)
   * @returns LiteLLM-compatible model string
   */
  static normalizeForLiteLLM(provider: string, model: string): string {
    return this.composeProviderModel(provider, model, 'slash');
  }

  /**
   * Normalize provider + model to storage format: "provider:model"
   * 
   * @param provider - Provider name
   * @param model - Model name (may contain slashes or colons for tags)
   * @returns Storage-compatible string
   */
  static normalizeForStorage(provider: string, model: string): string {
    return this.composeProviderModel(provider, model, 'colon');
  }

  /**
   * Normalize provider + model to display format: "provider model-name"
   * 
   * @param provider - Provider name
   * @param model - Model name
   * @returns Display-compatible string
   */
  static normalizeForDisplay(provider: string, model: string): string {
    return this.composeProviderModel(provider, model, 'display');
  }

  /**
   * Extract provider from a capability_models entry, handling both formats.
   * 
   * @param capabilityModel - Model string from capability_models
   * @returns Provider name if found, null otherwise
   */
  static extractProviderFromCapabilityModel(capabilityModel: string | null | undefined): string | null {
    if (!capabilityModel || typeof capabilityModel !== 'string') {
      return null;
    }

    const parsed = this.parseProviderModel(capabilityModel);
    return parsed.provider || null;
  }

  /**
   * Validate that a provider name is valid.
   *
   * @param provider - Provider name to validate
   * @returns True if valid, False otherwise
   */
  static validateProviderName(provider: string): boolean {
    if (!provider || typeof provider !== 'string') {
      return false;
    }

    const normalized = provider.trim().toLowerCase();

    // Check against known providers (case-insensitive)
    if (this.KNOWN_PROVIDERS.has(normalized)) {
      return true;
    }

    // Allow custom providers (alphanumeric + underscore, no spaces or special chars)
    const customProviderPattern = /^[a-z0-9_]+$/;
    if (customProviderPattern.test(normalized)) {
      return true;
    }

    return false;
  }
}

// Convenience functions for backward compatibility
export function parseProviderModel(value: string | null | undefined): ParsedModel {
  return ModelNameParser.parseProviderModel(value);
}

export function normalizeForStorage(provider: string, model: string): string {
  return ModelNameParser.normalizeForStorage(provider, model);
}

export function normalizeForLiteLLM(provider: string, model: string): string {
  return ModelNameParser.normalizeForLiteLLM(provider, model);
}

