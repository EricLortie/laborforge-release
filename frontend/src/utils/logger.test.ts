import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { logger } from './logger'

/**
 * The shared logger should respect levels, prefix scopes, and stay quiet when
 * messages fall below the configured threshold.
 */

describe('logger', () => {
  let logSpy: ReturnType<typeof vi.spyOn>
  let debugSpy: ReturnType<typeof vi.spyOn>
  let infoSpy: ReturnType<typeof vi.spyOn>
  let warnSpy: ReturnType<typeof vi.spyOn>
  let errorSpy: ReturnType<typeof vi.spyOn>

  beforeEach(() => {
    logSpy = vi.spyOn(console, 'log').mockImplementation(() => {})
    debugSpy = vi.spyOn(console, 'debug').mockImplementation(() => {})
    infoSpy = vi.spyOn(console, 'info').mockImplementation(() => {})
    warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {})
    errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
  })

  afterEach(() => {
    logSpy.mockRestore()
    debugSpy.mockRestore()
    infoSpy.mockRestore()
    warnSpy.mockRestore()
    errorSpy.mockRestore()
  })

  it('routes warn and error through the matching console methods', () => {
    logger.warn('warn-msg')
    logger.error('err-msg')

    expect(warnSpy).toHaveBeenCalledWith('warn-msg')
    expect(errorSpy).toHaveBeenCalledWith('err-msg')
  })

  it('routes debug through console.debug so browsers hide it at the default level', () => {
    logger.debug('debug-msg')

    expect(debugSpy).toHaveBeenCalledWith('debug-msg')
    expect(logSpy).not.toHaveBeenCalled()
  })

  it('routes info through console.info', () => {
    logger.info('info-msg')

    expect(infoSpy).toHaveBeenCalledWith('info-msg')
    expect(logSpy).not.toHaveBeenCalled()
  })

  it('prefixes scoped loggers with [scope]', () => {
    const scoped = logger.scope('feature')
    scoped.error('boom')

    expect(errorSpy).toHaveBeenCalledWith('[feature]', 'boom')
  })

  it('chains nested scopes with colons', () => {
    const child = logger.scope('outer').scope('inner')
    child.error('hi')

    expect(errorSpy).toHaveBeenCalledWith('[outer:inner]', 'hi')
  })
})
