
/**
 * Chat Error Message Utilities
 *
 * Transforms technical error messages into context-appropriate strings
 * based on user role, ecosystem settings, and error type.
 *
 * Error Detail Levels:
 * - minimal: Generic messages, no technical info (public users)
 * - standard: Category-specific messages (authenticated members)
 * - detailed: Include provider/model info (admins)
 * - verbose: Full technical details (superusers/developers)
 *
 * Ecosystem settings can override the default mapping via:
 * ecosystem.settings.error_verbosity: 'minimal' | 'standard' | 'detailed' | 'verbose'
 */

/** Error category for classification */
export type ChatErrorCategory =
  | 'quota_exceeded'      // Provider quota/credits exhausted
  | 'rate_limited'        // Too many requests
  | 'authentication'      // API key/auth issues
  | 'provider_unavailable'// Provider service down
  | 'model_unavailable'   // Specific model not available
  | 'context_length'      // Input too long for model
  | 'content_filtered'    // Content policy violation
  | 'network'             // Network connectivity issues
  | 'timeout'             // Request timeout
  | 'degraded'            // System in degraded state
  | 'disabled'            // Agent/ecosystem disabled
  | 'maintenance'         // Scheduled maintenance
  | 'configuration'       // Misconfiguration (missing model, etc.)
  | 'unknown'             // Catch-all

/** Error verbosity level */
export type ErrorVerbosity = 'minimal' | 'standard' | 'detailed' | 'verbose'

/** User role for error display */
export type UserErrorRole = 'public' | 'member' | 'admin' | 'superuser'

/** Context for determining error display */
export interface ErrorDisplayContext {
  /** User's role in the ecosystem */
  userRole: UserErrorRole
  /** Whether user is authenticated */
  isAuthenticated: boolean
  /** Ecosystem error verbosity setting (overrides role-based default) */
  ecosystemVerbosity?: ErrorVerbosity
  /** Whether this is a development environment */
  isDevelopment?: boolean
}

/** Classified error with tiered messages */
export interface ClassifiedChatError {
  /** Error category */
  category: ChatErrorCategory
  /** Minimal message for public users */
  minimalMessage: string
  /** Standard message for authenticated users */
  standardMessage: string
  /** Detailed message for admins (includes provider/model) */
  detailedMessage: string
  /** Verbose message for developers (full technical info) */
  verboseMessage: string
  /** Raw technical details */
  technicalDetails: string
  /** Whether the error is likely temporary */
  isTemporary: boolean
  /** Suggested retry delay in seconds, if applicable */
  retryAfterSeconds?: number
  /** Whether to show a "try again" button */
  showRetry: boolean
  /** Icon hint for the UI */
  iconHint: 'network' | 'clock' | 'warning' | 'error' | 'maintenance' | 'config'
  /** Suggested actions the user can take */
  suggestedActions: string[]
}

/** Patterns for detecting error categories from error messages */
const ERROR_PATTERNS: Array<{
  pattern: RegExp
  category: ChatErrorCategory
  retryable: boolean
  retryDelay?: number
}> = [
  // Quota/Credits exhausted
  {
    pattern: /insufficient\s*credits?|quota\s*exceed|out\s*of\s*credits?|billing|payment|402/i,
    category: 'quota_exceeded',
    retryable: false
  },
  // Rate limiting
  {
    pattern: /rate\s*limit|too\s*many\s*requests|429|throttl/i,
    category: 'rate_limited',
    retryable: true,
    retryDelay: 60
  },
  // Authentication errors
  {
    pattern: /auth|invalid\s*api\s*key|unauthorized|401|api\s*key\s*(?:invalid|missing|expired)|credential/i,
    category: 'authentication',
    retryable: false
  },
  // Content filtering
  {
    pattern: /content\s*(?:filter|policy|violation)|safety|moderation|blocked\s*by\s*(?:policy|filter)/i,
    category: 'content_filtered',
    retryable: false
  },
  // Context length exceeded
  {
    pattern: /context\s*(?:length|window)|too\s*(?:long|many\s*tokens)|max.*tokens?|token\s*limit/i,
    category: 'context_length',
    retryable: false
  },
  // Provider unavailable
  {
    pattern: /provider.*(?:fail|unavailable|down)|all\s*providers?\s*failed|service\s*unavailable|503|502/i,
    category: 'provider_unavailable',
    retryable: true,
    retryDelay: 30
  },
  // Model not found/available
  {
    pattern: /model.*(?:not\s*found|unavailable|does\s*not\s*exist)|invalid\s*model|no\s*such\s*model|404.*model/i,
    category: 'model_unavailable',
    retryable: false
  },
  // Configuration issues
  {
    pattern: /not\s*configured|missing\s*(?:config|setting)|configuration\s*error|setup\s*required/i,
    category: 'configuration',
    retryable: false
  },
  // Ecosystem / tenant context (e.g. missing X-Ecosystem-ID, wrong route)
  {
    pattern: /ecosystem\s*context|X-Ecosystem-ID|x-ecosystem-id\s*header|subdomain\s+routing|\/ecosystem\//i,
    category: 'configuration',
    retryable: false
  },
  // Incomplete or silent stream termination (normalized client-side)
  {
    pattern: /stream ended unexpectedly|no error details from server/i,
    category: 'network',
    retryable: true,
    retryDelay: 10
  },
  // Network issues
  {
    pattern: /network|connection|ECONNREFUSED|ETIMEDOUT|offline|fetch\s*failed|dns/i,
    category: 'network',
    retryable: true,
    retryDelay: 10
  },
  // Timeouts
  {
    pattern: /timeout|timed?\s*out|deadline|took\s*too\s*long/i,
    category: 'timeout',
    retryable: true,
    retryDelay: 5
  },
  // Degraded system
  {
    pattern: /degraded|limited\s*availability|reduced\s*capacity/i,
    category: 'degraded',
    retryable: true,
    retryDelay: 60
  },
  // Disabled
  {
    pattern: /disabled|deactivated|suspended|agent.*(?:inactive|disabled)/i,
    category: 'disabled',
    retryable: false
  },
  // Maintenance
  {
    pattern: /maintenance|scheduled\s*downtime/i,
    category: 'maintenance',
    retryable: true,
    retryDelay: 300
  },
  // Postgres / platform restarts (common right after docker rebuilds)
  {
    pattern: /recovery mode|database system is starting|database system is in recovery|the database system is in recovery/i,
    category: 'maintenance',
    retryable: true,
    retryDelay: 30
  },
  // Fetch layer surfaced HTTP 5xx without a numeric token in the message
  {
    pattern: /HTTP\s*5\d\d|status:\s*5\d\d\b/i,
    category: 'provider_unavailable',
    retryable: true,
    retryDelay: 20
  },
  // Server errors (catch-all for 500s)
  {
    pattern: /500|internal\s*server\s*error/i,
    category: 'provider_unavailable',
    retryable: true,
    retryDelay: 15
  },
]

/** Message templates by category with tiered detail levels */
const MESSAGE_TEMPLATES: Record<ChatErrorCategory, {
  minimal: string
  standard: string
  detailed: (details: ParsedErrorDetails) => string
  verbose: (details: ParsedErrorDetails) => string
  iconHint: ClassifiedChatError['iconHint']
  suggestedActions: string[]
}> = {
  quota_exceeded: {
    minimal: "The AI service is temporarily at capacity. Please try again later.",
    standard: "The AI provider has reached its usage quota. The platform team is aware.",
    detailed: (d) => `Quota exceeded for ${d.provider || 'AI provider'}. ${d.model ? `Model: ${d.model}` : ''} Daily limits may reset soon.`,
    verbose: (d) => `Quota/billing error: ${d.provider || 'provider'}${d.model ? ` (${d.model})` : ''}. Status: ${d.statusCode || 'N/A'}. ${d.rawMessage}`,
    iconHint: 'warning',
    suggestedActions: ['Try a different agent', 'Wait for quota reset', 'Contact admin'],
  },
  rate_limited: {
    minimal: "Too many requests. Please wait a moment and try again.",
    standard: "Rate limit reached. Please wait before sending another message.",
    detailed: (d) => `Rate limited by ${d.provider || 'provider'}. ${d.retryAfter ? `Retry after ${d.retryAfter}s.` : 'Wait ~60 seconds.'}`,
    verbose: (d) => `Rate limit (429): ${d.provider || 'provider'}${d.model ? ` / ${d.model}` : ''}. Retry-After: ${d.retryAfter || 'unspecified'}. ${d.rawMessage}`,
    iconHint: 'clock',
    suggestedActions: ['Wait 60 seconds', 'Reduce message frequency'],
  },
  authentication: {
    minimal: "There's a configuration issue. Please contact support.",
    standard: "API authentication failed. The platform team has been notified.",
    detailed: (d) => `Authentication failed for ${d.provider || 'provider'}. API key may be invalid or expired.`,
    verbose: (d) => `Auth error (${d.statusCode || '401/403'}): ${d.provider || 'provider'}. ${d.rawMessage}`,
    iconHint: 'error',
    suggestedActions: ['Contact ecosystem admin', 'Check provider settings'],
  },
  provider_unavailable: {
    minimal: "The AI service is temporarily unavailable. Please try again.",
    standard: "The AI provider is experiencing issues. Attempting fallback...",
    detailed: (d) => `${d.provider || 'AI provider'} is unavailable (${d.statusCode || 'service error'}). Fallback providers being tried.`,
    verbose: (d) => `Provider failure: ${d.provider || 'unknown'} - ${d.statusCode || 'N/A'}. ${d.rawMessage}`,
    iconHint: 'warning',
    suggestedActions: ['Try again in a few seconds', 'Use a different agent'],
  },
  model_unavailable: {
    minimal: "The AI model is currently unavailable. Please try again.",
    standard: "The requested AI model couldn't be loaded. Trying alternatives...",
    detailed: (d) => `Model "${d.model || 'requested model'}" is unavailable on ${d.provider || 'provider'}. May be deprecated or misconfigured.`,
    verbose: (d) => `Model not found: ${d.model || 'unknown'} on ${d.provider || 'unknown'}. ${d.rawMessage}`,
    iconHint: 'config',
    suggestedActions: ['Contact admin to update model', 'Try a different agent'],
  },
  context_length: {
    minimal: "The message was too long. Please try a shorter message.",
    standard: "The conversation exceeded the model's context limit. Try starting a new conversation.",
    detailed: (d) => `Context length exceeded for ${d.model || 'model'}. Max tokens: ${d.maxTokens || 'unknown'}. Consider summarizing or starting fresh.`,
    verbose: (d) => `Context overflow: ${d.model || 'model'} limit exceeded. ${d.rawMessage}`,
    iconHint: 'warning',
    suggestedActions: ['Start a new conversation', 'Send a shorter message', 'Summarize context'],
  },
  content_filtered: {
    minimal: "Your message couldn't be processed. Please rephrase and try again.",
    standard: "The content was flagged by the AI's safety filters. Please rephrase.",
    detailed: (d) => `Content filtered by ${d.provider || 'provider'} safety policy. Review message for policy compliance.`,
    verbose: (d) => `Content policy violation: ${d.provider || 'provider'}. ${d.rawMessage}`,
    iconHint: 'warning',
    suggestedActions: ['Rephrase your message', 'Remove flagged content'],
  },
  network: {
    minimal: "Connection issue. Please check your internet and try again.",
    standard: "Network error detected. Check your connection and retry.",
    detailed: (d) => `Network failure: ${d.networkError || 'connection refused/timeout'}. Backend may be unreachable.`,
    verbose: (d) => `Network error: ${d.networkError || 'unknown'}. ${d.rawMessage}`,
    iconHint: 'network',
    suggestedActions: ['Check internet connection', 'Try again'],
  },
  timeout: {
    minimal: "The request took too long. Please try again.",
    standard: "Request timed out. The AI may be processing something complex.",
    detailed: (d) => `Timeout after ${d.timeoutSeconds || '?'}s. ${d.provider || 'Provider'} didn't respond in time.`,
    verbose: (d) => `Timeout: ${d.timeoutSeconds || '?'}s. Provider: ${d.provider || 'unknown'}. ${d.rawMessage}`,
    iconHint: 'clock',
    suggestedActions: ['Try again', 'Send a simpler message'],
  },
  degraded: {
    minimal: "Service is running with limited capacity. Some features may be slower.",
    standard: "System is in degraded mode. Responses may be slower than usual.",
    detailed: (d) => `Degraded state: ${d.degradationReason || 'reduced capacity'}. Core functions available but limited.`,
    verbose: (d) => `Degradation active: ${d.degradationReason || 'unknown'}. ${d.rawMessage}`,
    iconHint: 'warning',
    suggestedActions: ['Continue with limited features', 'Check system status'],
  },
  disabled: {
    minimal: "This feature is currently unavailable.",
    standard: "This agent is disabled. Please try a different agent or contact support.",
    detailed: (d) => `Agent/ecosystem disabled: ${d.disableReason || 'integrity check failed or manually disabled'}.`,
    verbose: (d) => `Disabled state: ${d.disableReason || 'unknown'}. Check DegradationState table. ${d.rawMessage}`,
    iconHint: 'error',
    suggestedActions: ['Try a different agent', 'Contact admin', 'Check integrity dashboard'],
  },
  configuration: {
    minimal: "There's a setup issue. Please contact support.",
    standard: "Configuration error detected. The admin needs to update settings.",
    detailed: (d) => `Configuration issue: ${d.configError || 'missing or invalid settings'}. Check agent/ecosystem config.`,
    verbose: (d) => `Config error: ${d.configError || 'unknown'}. ${d.rawMessage}`,
    iconHint: 'config',
    suggestedActions: ['Contact admin', 'Check agent settings'],
  },
  maintenance: {
    minimal: "Scheduled maintenance in progress. Please try again later.",
    standard: "The service is undergoing scheduled maintenance.",
    detailed: (d) => `Maintenance window active. ${d.maintenanceEnd ? `Expected completion: ${d.maintenanceEnd}` : 'Check status page.'}`,
    verbose: (d) => `Maintenance: ${d.maintenanceEnd || 'ongoing'}. ${d.rawMessage}`,
    iconHint: 'maintenance',
    suggestedActions: ['Wait for maintenance to complete', 'Check status page'],
  },
  unknown: {
    minimal: "Something went wrong. Please try again.",
    standard: "An unexpected error occurred. Please try again or contact support.",
    detailed: (d) => `Unexpected error: ${d.errorType || 'unknown'}. ${d.provider ? `Provider: ${d.provider}` : ''}`,
    verbose: (d) => `Unclassified error: ${d.rawMessage}`,
    iconHint: 'error',
    suggestedActions: ['Try again', 'Contact support if issue persists'],
  },
}

/** Parsed details from error message */
interface ParsedErrorDetails {
  provider?: string
  model?: string
  statusCode?: string
  rawMessage: string
  retryAfter?: number
  maxTokens?: number
  timeoutSeconds?: number
  networkError?: string
  degradationReason?: string
  disableReason?: string
  configError?: string
  maintenanceEnd?: string
  errorType?: string
}

/**
 * Parse technical details from an error message.
 */
function parseErrorDetails(errorMessage: string): ParsedErrorDetails {
  const details: ParsedErrorDetails = { rawMessage: errorMessage }

  // Extract provider
  const providerMatch = errorMessage.match(/(?:openrouter|anthropic|openai|google|azure|ollama|groq|mistral|cohere|replicate|together|fireworks|perplexity|deepseek)/i)
  if (providerMatch) details.provider = providerMatch[0]

  // Extract model name
  const modelMatch = errorMessage.match(/(?:model[:\s]+)?([a-z0-9][-a-z0-9._/]+(?:claude|gpt|gemini|llama|mixtral|opus|sonnet|haiku|turbo)[a-z0-9._/-]*)/i)
    || errorMessage.match(/model[:\s]["']?([^"'\s,]+)/i)
  if (modelMatch) details.model = modelMatch[1]

  // Extract HTTP status code
  const statusMatch = errorMessage.match(/\b(4\d{2}|5\d{2})\b/)
  if (statusMatch) details.statusCode = statusMatch[1]

  // Extract retry-after
  const retryMatch = errorMessage.match(/retry[- ]?after[:\s]+(\d+)/i)
  if (retryMatch) details.retryAfter = parseInt(retryMatch[1], 10)

  // Extract error type
  const errorTypeMatch = errorMessage.match(/(?:APIError|Error|Exception)[:\s]+([^.{\n]+)/i)
  if (errorTypeMatch) details.errorType = errorTypeMatch[1].trim()

  // Extract network error
  const networkMatch = errorMessage.match(/(ECONNREFUSED|ETIMEDOUT|ENOTFOUND|connection\s+(?:refused|reset|timeout))/i)
  if (networkMatch) details.networkError = networkMatch[1]

  return details
}

/**
 * Determine the appropriate verbosity level based on context.
 */
function getEffectiveVerbosity(context: ErrorDisplayContext): ErrorVerbosity {
  // Ecosystem setting takes precedence if set
  if (context.ecosystemVerbosity) {
    return context.ecosystemVerbosity
  }

  // Development mode defaults to verbose
  if (context.isDevelopment) {
    return 'verbose'
  }

  // Role-based defaults
  switch (context.userRole) {
    case 'superuser':
      return 'verbose'
    case 'admin':
      return 'detailed'
    case 'member':
      return 'standard'
    case 'public':
    default:
      return 'minimal'
  }
}

/**
 * Map a known HTTP status code to an error category.
 *
 * The HTTP status is AUTHORITATIVE over the message-string heuristics: a
 * server-side status must never be classified as a client-side "network"
 * problem. Without this, a cut SSE stream (the GCP load balancer returning
 * 503 mid-turn) reaches the browser as a generic "fetch failed" string, the
 * broad /network|connection|fetch failed/ pattern matches before the 5xx
 * patterns, and the user is told to "check your internet" for what is plainly
 * a server error. Returns null for statuses we'd rather classify from the
 * message (most 4xx), so those still fall through to the pattern loop.
 */
function categoryFromStatus(
  statusCode?: string
): { category: ChatErrorCategory; retryable: boolean; retryDelay?: number } | null {
  if (!statusCode) return null
  const code = parseInt(statusCode, 10)
  if (Number.isNaN(code)) return null
  if (code === 402) return { category: 'quota_exceeded', retryable: false }
  if (code === 408) return { category: 'timeout', retryable: true, retryDelay: 5 }
  if (code === 429) return { category: 'rate_limited', retryable: true, retryDelay: 60 }
  if (code === 401 || code === 403) return { category: 'authentication', retryable: false }
  if (code === 504) return { category: 'timeout', retryable: true, retryDelay: 10 }
  if (code >= 500) return { category: 'provider_unavailable', retryable: true, retryDelay: 20 }
  return null // other 4xx: let the message heuristics decide
}

/**
 * Classify a chat error and return tiered messages.
 */
export function classifyChatError(
  error: string | Error,
  context?: Partial<ErrorDisplayContext>
): ClassifiedChatError {
  const errorMessage = typeof error === 'string' ? error : error.message
  const details = parseErrorDetails(errorMessage)

  // Find matching category
  let category: ChatErrorCategory = 'unknown'
  let retryable = true
  let retryDelay: number | undefined

  // A known HTTP status wins over message-string heuristics so a server 5xx
  // is never surfaced as a "check your internet" network error.
  const statusOverride = categoryFromStatus(details.statusCode)
  if (statusOverride) {
    category = statusOverride.category
    retryable = statusOverride.retryable
    retryDelay = statusOverride.retryDelay
  } else {
    for (const { pattern, category: cat, retryable: r, retryDelay: rd } of ERROR_PATTERNS) {
      if (pattern.test(errorMessage)) {
        category = cat
        retryable = r
        retryDelay = rd
        break
      }
    }
  }

  const template = MESSAGE_TEMPLATES[category]

  return {
    category,
    minimalMessage: template.minimal,
    standardMessage: template.standard,
    detailedMessage: template.detailed(details),
    verboseMessage: template.verbose(details),
    technicalDetails: details.rawMessage,
    isTemporary: retryable,
    retryAfterSeconds: details.retryAfter || retryDelay,
    showRetry: retryable,
    iconHint: template.iconHint,
    suggestedActions: template.suggestedActions,
  }
}

/**
 * Get the appropriate error message based on user context.
 * This is the primary function to use in components.
 */
export function getChatErrorMessage(
  error: string | Error,
  context: Partial<ErrorDisplayContext> = {}
): string {
  const fullContext: ErrorDisplayContext = {
    userRole: context.userRole || (context.isAuthenticated ? 'member' : 'public'),
    isAuthenticated: context.isAuthenticated ?? false,
    ecosystemVerbosity: context.ecosystemVerbosity,
    isDevelopment: context.isDevelopment ?? (typeof window !== 'undefined' && window.location.hostname === 'localhost'),
  }

  const classified = classifyChatError(error)
  const verbosity = getEffectiveVerbosity(fullContext)

  switch (verbosity) {
    case 'verbose':
      return classified.verboseMessage
    case 'detailed':
      return classified.detailedMessage
    case 'standard':
      return classified.standardMessage
    case 'minimal':
    default:
      return classified.minimalMessage
  }
}

/**
 * Get full error info for display including actions.
 */
export function getFullErrorInfo(
  error: string | Error,
  context: Partial<ErrorDisplayContext> = {}
): {
  message: string
  technicalDetails?: string
  suggestedActions: string[]
  showRetry: boolean
  retryAfterSeconds?: number
  iconHint: ClassifiedChatError['iconHint']
} {
  const fullContext: ErrorDisplayContext = {
    userRole: context.userRole || (context.isAuthenticated ? 'member' : 'public'),
    isAuthenticated: context.isAuthenticated ?? false,
    ecosystemVerbosity: context.ecosystemVerbosity,
    isDevelopment: context.isDevelopment,
  }

  const classified = classifyChatError(error)
  const verbosity = getEffectiveVerbosity(fullContext)

  let message: string
  let showTechnical = false

  switch (verbosity) {
    case 'verbose':
      message = classified.verboseMessage
      showTechnical = true
      break
    case 'detailed':
      message = classified.detailedMessage
      showTechnical = true
      break
    case 'standard':
      message = classified.standardMessage
      break
    case 'minimal':
    default:
      message = classified.minimalMessage
  }

  return {
    message,
    technicalDetails: showTechnical ? classified.technicalDetails : undefined,
    suggestedActions: classified.suggestedActions,
    showRetry: classified.showRetry,
    retryAfterSeconds: classified.retryAfterSeconds,
    iconHint: classified.iconHint,
  }
}

/**
 * Format degradation status for display in chat UI.
 */
export function formatDegradationMessage(
  status: 'degraded' | 'disabled' | 'maintenance',
  scope: 'agent' | 'ecosystem' | 'platform',
  reason?: string,
  context: Partial<ErrorDisplayContext> = {}
): string {
  const fullContext: ErrorDisplayContext = {
    userRole: context.userRole || 'public',
    isAuthenticated: context.isAuthenticated ?? false,
    ecosystemVerbosity: context.ecosystemVerbosity,
    isDevelopment: context.isDevelopment,
  }

  const verbosity = getEffectiveVerbosity(fullContext)
  const scopeLabel = scope === 'agent' ? 'This agent' : scope === 'ecosystem' ? 'This workspace' : 'The platform'

  if (verbosity === 'minimal') {
    return "Service is temporarily limited. Please try again later."
  }

  const reasonSuffix = reason && verbosity !== 'standard' ? ` Reason: ${reason}` : ''

  switch (status) {
    case 'degraded':
      return `${scopeLabel} is operating with reduced capacity.${reasonSuffix}`
    case 'disabled':
      return `${scopeLabel} is currently disabled.${reasonSuffix}`
    case 'maintenance':
      return `${scopeLabel} is undergoing maintenance.${reasonSuffix}`
    default:
      return `${scopeLabel} is experiencing issues.${reasonSuffix}`
  }
}

/**
 * Check if an error indicates the user should not retry.
 */
export function isNonRetryableError(error: string | Error): boolean {
  const classified = classifyChatError(error)
  return !classified.isTemporary
}

/**
 * Get suggested wait time before retrying.
 */
export function getRetryDelay(error: string | Error): number {
  const classified = classifyChatError(error)
  return classified.retryAfterSeconds || 5
}

// Legacy exports for backward compatibility
export { classifyChatError as classifyError }
export type { ClassifiedChatError as ClassifiedError }
