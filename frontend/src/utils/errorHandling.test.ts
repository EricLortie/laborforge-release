import { describe, expect, it } from 'vitest'
import type { StreamErrorCategory } from '../types/streaming'
import { classifyStreamError, formatStreamErrorForDisplay, type StreamErrorClassification } from './errorHandling'
/**
 * Tests for streaming error classification utilities.
 *
 * Run with: npm test or npx vitest
 */



describe('classifyStreamError', () => {
  describe('with backend metadata', () => {
    it('should use backend category when provided', () => {
      const result = classifyStreamError('Some error', {
        category: 'rate_limit',
        error_type: 'agent',
        retryable: true,
        retry_after: 30,
        user_action: 'Wait 30 seconds',
      })

      expect(result.category).toBe('rate_limit')
      expect(result.errorType).toBe('agent')
      expect(result.retryable).toBe(true)
      expect(result.retryAfter).toBe(30)
      expect(result.userAction).toBe('Wait 30 seconds')
    })

    it('should determine auto-retry for network errors', () => {
      const result = classifyStreamError('Network error', {
        category: 'network',
        retryable: true,
      })

      expect(result.autoRetry).toBe(true)
      expect(result.maxAutoRetries).toBe(2)
    })

    it('should determine auto-retry for timeout errors', () => {
      const result = classifyStreamError('Timeout error', {
        category: 'timeout',
        retryable: true,
      })

      expect(result.autoRetry).toBe(true)
      expect(result.maxAutoRetries).toBe(2)
    })

    it('should determine auto-retry for provider errors', () => {
      const result = classifyStreamError('Provider error', {
        category: 'provider',
        retryable: true,
      })

      expect(result.autoRetry).toBe(true)
      expect(result.maxAutoRetries).toBe(1)
    })

    it('should not auto-retry authentication errors', () => {
      const result = classifyStreamError('Auth error', {
        category: 'authentication',
        retryable: false,
      })

      expect(result.autoRetry).toBe(false)
      expect(result.maxAutoRetries).toBe(0)
    })

    it('should not auto-retry quota exceeded errors', () => {
      const result = classifyStreamError('Quota error', {
        category: 'quota_exceeded',
        retryable: false,
      })

      expect(result.autoRetry).toBe(false)
      expect(result.retryable).toBe(false)
    })
  })

  describe('category inference from message', () => {
    it('should infer rate_limit from message', () => {
      const result = classifyStreamError('Rate limit exceeded: 429 Too Many Requests')
      expect(result.category).toBe('rate_limit')
    })

    it('should infer timeout from message', () => {
      const result = classifyStreamError('Request timed out after 30 seconds')
      expect(result.category).toBe('timeout')
    })

    it('should infer network from connection error', () => {
      const result = classifyStreamError('Failed to connect to server')
      expect(result.category).toBe('network')
    })

    it('should infer authentication from 401 error', () => {
      const result = classifyStreamError('401 Unauthorized: Invalid API key')
      expect(result.category).toBe('authentication')
    })

    it('should infer provider from 503 error', () => {
      const result = classifyStreamError('503 Service Unavailable')
      expect(result.category).toBe('provider')
    })

    it('should infer quota_exceeded from quota message', () => {
      const result = classifyStreamError('Quota exceeded: limit reached')
      expect(result.category).toBe('quota_exceeded')
    })

    it('should default to unknown for unrecognized errors', () => {
      const result = classifyStreamError('Something went wrong')
      expect(result.category).toBe('unknown')
    })
  })

  describe('display mode determination', () => {
    it('should use inline for rate_limit errors', () => {
      const result = classifyStreamError('', { category: 'rate_limit' })
      expect(result.displayMode).toBe('inline')
    })

    it('should use inline for quota_exceeded errors', () => {
      const result = classifyStreamError('', { category: 'quota_exceeded' })
      expect(result.displayMode).toBe('inline')
    })

    it('should use inline for provider errors', () => {
      const result = classifyStreamError('', { category: 'provider' })
      expect(result.displayMode).toBe('inline')
    })

    it('should use toast for authentication errors', () => {
      const result = classifyStreamError('', { category: 'authentication' })
      expect(result.displayMode).toBe('toast')
    })

    it('should use toast for validation errors', () => {
      const result = classifyStreamError('', { category: 'validation' })
      expect(result.displayMode).toBe('toast')
    })
  })

  describe('toast severity', () => {
    it('should be warning for retryable non-user-action errors', () => {
      const result = classifyStreamError('', {
        category: 'network',
        retryable: true,
      })
      expect(result.toastSeverity).toBe('warning')
    })

    it('should be error for non-retryable errors', () => {
      const result = classifyStreamError('', {
        category: 'authentication',
        retryable: false,
      })
      expect(result.toastSeverity).toBe('error')
    })
  })

  describe('user action messages', () => {
    const categoryActions: Array<[StreamErrorCategory, string[]]> = [
      ['network', ['connection', 'internet']],
      ['rate_limit', ['wait']],
      ['timeout', ['try again', 'faster']],
      ['provider', ['try again', 'switch']],
      ['authentication', ['credentials', 'settings']],
      ['quota_exceeded', ['quota', 'upgrade']],
      ['model_not_found', ['model', 'settings']],
    ]

    categoryActions.forEach(([category, keywords]) => {
      it(`should provide appropriate action for ${category}`, () => {
        const result = classifyStreamError('', { category })
        const actionLower = result.userAction.toLowerCase()
        const hasKeyword = keywords.some((kw) => actionLower.includes(kw))
        expect(hasKeyword).toBe(true)
      })
    })
  })
})

describe('formatStreamErrorForDisplay', () => {
  it('should return user action for inline display', () => {
    const classification: StreamErrorClassification = {
      message: 'Original error message',
      category: 'rate_limit',
      errorType: 'agent',
      retryable: true,
      userAction: 'Please wait a moment',
      displayMode: 'inline',
      toastSeverity: 'warning',
      autoRetry: false,
      maxAutoRetries: 0,
    }

    const result = formatStreamErrorForDisplay(classification)
    expect(result).toBe('Please wait a moment')
  })

  it('should include category label for toast display', () => {
    const classification: StreamErrorClassification = {
      message: 'Original error message',
      category: 'authentication',
      errorType: 'system',
      retryable: false,
      userAction: 'Check your credentials',
      displayMode: 'toast',
      toastSeverity: 'error',
      autoRetry: false,
      maxAutoRetries: 0,
    }

    const result = formatStreamErrorForDisplay(classification)
    expect(result).toContain('Authentication')
    expect(result).toContain('Check your credentials')
  })
})
