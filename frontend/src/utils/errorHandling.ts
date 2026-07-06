import type { StreamErrorCategory, StreamErrorType } from '../types/streaming'
/**
 * Enhanced Error Handling Utilities for Frontend
 * 
 * This module provides comprehensive error handling capabilities:
 * - Error categorization (500 vs 200 vs other status codes)
 * - User-friendly error messages
 * - Error logging and reporting
 * - Retry logic for different error types
 */

export interface ErrorInfo {
  message: string
  category: ErrorCategory
  statusCode?: number
  isRetryable: boolean
  userFriendlyMessage: string
  technicalDetails?: string
}

export enum ErrorCategory {
  NETWORK_ERROR = 'network_error',
  TIMEOUT_ERROR = 'timeout_error',
  CLIENT_ERROR = 'client_error',
  SERVER_ERROR = 'server_error',
  AUTH_ERROR = 'auth_error',
  PERMISSION_ERROR = 'permission_error',
  VALIDATION_ERROR = 'validation_error',
  RESOURCE_ERROR = 'resource_error',
  UNKNOWN_ERROR = 'unknown_error'
}

export interface ApiError {
  message: string
  status?: number
  code?: string
  isTimeout?: boolean
  response?: any
}

/**
 * Categorize error based on type and status code
 */
export function categorizeError(error: any): ErrorCategory {
  // Handle axios errors
  if (error.response) {
    const status = error.response.status
    
    if (status >= 500) {
      return ErrorCategory.SERVER_ERROR
    } else if (status >= 400) {
      if (status === 401) return ErrorCategory.AUTH_ERROR
      if (status === 403) return ErrorCategory.PERMISSION_ERROR
      if (status === 404) return ErrorCategory.RESOURCE_ERROR
      if (status === 422) return ErrorCategory.VALIDATION_ERROR
      return ErrorCategory.CLIENT_ERROR
    }
  }
  
  // Handle network errors
  if (error.code === 'ECONNABORTED' || error.isTimeout) {
    return ErrorCategory.TIMEOUT_ERROR
  }
  
  if (error.code === 'NETWORK_ERROR' || !error.response) {
    return ErrorCategory.NETWORK_ERROR
  }
  
  return ErrorCategory.UNKNOWN_ERROR
}

/**
 * Determine if an error is retryable
 */
export function isRetryableError(error: any): boolean {
  const category = categorizeError(error)
  
  // Retryable errors
  const retryableCategories = [
    ErrorCategory.NETWORK_ERROR,
    ErrorCategory.TIMEOUT_ERROR,
    ErrorCategory.SERVER_ERROR
  ]
  
  return retryableCategories.includes(category)
}

/**
 * Get user-friendly error message
 */
export function getUserFriendlyMessage(error: any): string {
  const category = categorizeError(error)
  
  switch (category) {
    case ErrorCategory.NETWORK_ERROR:
      return 'Network connection issue. Please check your internet connection and try again.'
    
    case ErrorCategory.TIMEOUT_ERROR:
      return 'Request timed out. The server is taking longer than expected to respond.'
    
    case ErrorCategory.SERVER_ERROR:
      return 'Server error occurred. Please try again later or contact support if the problem persists.'
    
    case ErrorCategory.AUTH_ERROR:
      return 'Authentication required. Please log in again.'
    
    case ErrorCategory.PERMISSION_ERROR:
      return 'You do not have permission to perform this action.'
    
    case ErrorCategory.VALIDATION_ERROR:
      return 'Invalid data provided. Please check your input and try again.'
    
    case ErrorCategory.RESOURCE_ERROR:
      return 'The requested resource was not found.'
    
    case ErrorCategory.CLIENT_ERROR:
      return 'Invalid request. Please check your input and try again.'
    
    default:
      return 'An unexpected error occurred. Please try again or contact support.'
  }
}

/**
 * Extract error information for logging and display
 */
export function extractErrorInfo(error: any): ErrorInfo {
  const category = categorizeError(error)
  const statusCode = error.response?.status || error.status
  
  return {
    message: error.message || 'Unknown error',
    category,
    statusCode,
    isRetryable: isRetryableError(error),
    userFriendlyMessage: getUserFriendlyMessage(error),
    technicalDetails: error.response?.data?.error || error.response?.data?.detail || error.message
  }
}

/**
 * Log error with structured information
 */
export function logError(error: any, context?: Record<string, any>) {
  const errorInfo = extractErrorInfo(error)
  
  console.error('Error occurred:', {
    ...errorInfo,
    context,
    timestamp: new Date().toISOString(),
    stack: error.stack
  })
  
  // In a production app, you might want to send this to an error reporting service
  // like Sentry, LogRocket, etc.
}

/**
 * Enhanced error handler for async operations
 */
export async function handleAsyncError<T>(
  operation: () => Promise<T>,
  context?: Record<string, any>
): Promise<{ data: T | null; error: ErrorInfo | null }> {
  try {
    const data = await operation()
    return { data, error: null }
  } catch (error: any) {
    const errorInfo = extractErrorInfo(error)
    logError(error, context)
    return { data: null, error: errorInfo }
  }
}

/**
 * Retry logic for retryable errors
 */
export async function retryOperation<T>(
  operation: () => Promise<T>,
  maxRetries: number = 3,
  delayMs: number = 1000,
  context?: Record<string, any>
): Promise<T> {
  let lastError: any
  
  for (let attempt = 1; attempt <= maxRetries; attempt++) {
    try {
      return await operation()
    } catch (error: any) {
      lastError = error
      
      if (!isRetryableError(error) || attempt === maxRetries) {
        throw error
      }
      
      // Log retry attempt
      console.warn(`Retry attempt ${attempt}/${maxRetries} failed:`, {
        error: extractErrorInfo(error),
        context,
        attempt
      })
      
      // Wait before retrying
      await new Promise(resolve => setTimeout(resolve, delayMs * attempt))
    }
  }
  
  throw lastError
}

/**
 * Create a standardized error response for API calls
 */
export function createErrorResponse(error: any, context?: Record<string, any>) {
  const errorInfo = extractErrorInfo(error)
  
  return {
    success: false,
    error: errorInfo,
    context
  }
}

/**
 * Enhanced fetch wrapper with error handling
 */
export async function enhancedFetch(
  url: string,
  options: RequestInit = {},
  context?: Record<string, any>
): Promise<Response> {
  try {
    const response = await fetch(url, {
      ...options,
      headers: {
        'Content-Type': 'application/json',
        ...options.headers
      },
      credentials: 'include',
    })

    if (!response.ok) {
      const error = new Error(`HTTP ${response.status}: ${response.statusText}`)
      ;(error as any).response = response
      ;(error as any).status = response.status
      throw error
    }

    return response
  } catch (error: any) {
    logError(error, { url, ...context })
    throw error
  }
}

// =============================================================================
// STREAMING ERROR CLASSIFICATION
// =============================================================================



/**
 * Streaming error classification for UX decisions.
 */
export interface StreamErrorClassification {
  /** The original error message */
  message: string
  /** Error category from backend */
  category: StreamErrorCategory
  /** System vs agent error */
  errorType: StreamErrorType
  /** Whether this error is retryable */
  retryable: boolean
  /** Suggested retry delay in seconds */
  retryAfter?: number
  /** User-friendly action suggestion */
  userAction: string
  /** UX display mode */
  displayMode: 'inline' | 'toast' | 'banner'
  /** Toast severity if displayMode is 'toast' */
  toastSeverity: 'error' | 'warning' | 'info'
  /** Whether to auto-retry silently (without user interaction) */
  autoRetry: boolean
  /** Maximum auto-retry attempts */
  maxAutoRetries: number
}

/**
 * Error categories that should auto-retry silently.
 * These are transient issues that often resolve on their own.
 */
const AUTO_RETRY_CATEGORIES: StreamErrorCategory[] = [
  'network',
  'timeout',
  'provider',
]

/**
 * Error categories that should show inline in the chat (not toast).
 * These provide context-specific feedback.
 */
const INLINE_DISPLAY_CATEGORIES: StreamErrorCategory[] = [
  'rate_limit',
  'quota_exceeded',
  'provider',
  'timeout',
  'network',
]

/**
 * Error categories that require user action (cannot auto-retry).
 */
const USER_ACTION_REQUIRED_CATEGORIES: StreamErrorCategory[] = [
  'authentication',
  'quota_exceeded',
  'model_not_found',
  'validation',
  'invalid_request',
]

/**
 * Classify a streaming error for UX decisions.
 * Uses enriched metadata from backend when available, with sensible fallbacks.
 */
export function classifyStreamError(
  error: string,
  metadata?: {
    category?: StreamErrorCategory
    error_type?: StreamErrorType
    retryable?: boolean
    retry_after?: number
    user_action?: string
  }
): StreamErrorClassification {
  // Use backend metadata if available, otherwise infer from error message
  const category = metadata?.category ?? inferCategoryFromMessage(error)
  const errorType = metadata?.error_type ?? 'system'
  const retryable = metadata?.retryable ?? !USER_ACTION_REQUIRED_CATEGORIES.includes(category)
  const retryAfter = metadata?.retry_after
  const userAction = metadata?.user_action ?? getDefaultUserAction(category)

  // Determine if we should auto-retry silently
  const autoRetry = retryable && AUTO_RETRY_CATEGORIES.includes(category)

  // Determine display mode
  let displayMode: 'inline' | 'toast' | 'banner' = 'toast'
  if (INLINE_DISPLAY_CATEGORIES.includes(category)) {
    displayMode = 'inline'
  }

  // Determine toast severity
  let toastSeverity: 'error' | 'warning' | 'info' = 'error'
  if (retryable && !USER_ACTION_REQUIRED_CATEGORIES.includes(category)) {
    toastSeverity = 'warning'
  }

  // Determine max auto-retries based on category
  let maxAutoRetries = 0
  if (autoRetry) {
    if (category === 'network' || category === 'timeout') {
      maxAutoRetries = 2
    } else if (category === 'provider') {
      maxAutoRetries = 1
    }
  }

  return {
    message: error,
    category,
    errorType,
    retryable,
    retryAfter,
    userAction,
    displayMode,
    toastSeverity,
    autoRetry,
    maxAutoRetries,
  }
}

/**
 * Infer error category from error message when backend metadata is unavailable.
 * Used as a fallback for older backend responses.
 */
function inferCategoryFromMessage(error: string): StreamErrorCategory {
  const lower = error.toLowerCase()

  if (lower.includes('rate limit') || lower.includes('429') || lower.includes('too many requests')) {
    return 'rate_limit'
  }
  if (lower.includes('timeout') || lower.includes('timed out')) {
    return 'timeout'
  }
  if (lower.includes('network') || lower.includes('connect') || lower.includes('unreachable')) {
    return 'network'
  }
  if (lower.includes('authentication') || lower.includes('401') || lower.includes('api key')) {
    return 'authentication'
  }
  if (lower.includes('quota') || lower.includes('exceeded') || lower.includes('limit reached')) {
    return 'quota_exceeded'
  }
  if (lower.includes('model not found') || lower.includes('404') && lower.includes('model')) {
    return 'model_not_found'
  }
  if (lower.includes('502') || lower.includes('503') || lower.includes('504') || lower.includes('unavailable')) {
    return 'provider'
  }
  if (lower.includes('invalid') || lower.includes('validation') || lower.includes('400')) {
    return 'validation'
  }

  return 'unknown'
}

/**
 * Get default user action message for a category.
 */
function getDefaultUserAction(category: StreamErrorCategory): string {
  const actions: Record<StreamErrorCategory, string> = {
    network: 'Check your internet connection and try again.',
    rate_limit: 'Please wait a moment, then try again.',
    timeout: 'The request took too long. Try again or use a faster model.',
    provider: 'The AI provider is having issues. Try again or switch models.',
    authentication: 'Check your API credentials in Settings.',
    quota_exceeded: 'Your quota has been exceeded. Upgrade your plan or wait for reset.',
    model_not_found: 'This model is not available. Select a different model in Settings.',
    validation: 'There was an issue with the request. Try rephrasing your message.',
    parsing: 'There was an issue processing the response. Try again.',
    invalid_request: 'The request was invalid. Try rephrasing your message.',
    unknown: 'An unexpected error occurred. Try again.',
  }
  return actions[category]
}

/**
 * Format a user-friendly error message for display.
 * Uses classification to provide helpful context.
 */
export function formatStreamErrorForDisplay(classification: StreamErrorClassification): string {
  const { category, message, userAction } = classification

  // For inline display, use a shorter format
  if (classification.displayMode === 'inline') {
    return userAction
  }

  // For toast/banner, include more context
  const categoryLabel = formatCategoryLabel(category)
  return `${categoryLabel}: ${userAction}`
}

/**
 * Format category as a user-friendly label.
 */
function formatCategoryLabel(category: StreamErrorCategory): string {
  const labels: Record<StreamErrorCategory, string> = {
    network: 'Connection Issue',
    rate_limit: 'Rate Limited',
    timeout: 'Request Timeout',
    provider: 'Service Unavailable',
    authentication: 'Authentication Error',
    quota_exceeded: 'Quota Exceeded',
    model_not_found: 'Model Not Found',
    validation: 'Invalid Request',
    parsing: 'Processing Error',
    invalid_request: 'Invalid Request',
    unknown: 'Error',
  }
  return labels[category]
} 