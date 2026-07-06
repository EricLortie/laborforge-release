/**
 * Lightweight namespaced logger.
 *
 * Levels respect a Vite-time env flag so production builds drop debug/info noise
 * but always surface warnings and errors. Use `logger.scope('namespace')` to
 * produce a child logger that prefixes every message with `[namespace]`.
 */

type LogLevel = 'debug' | 'info' | 'warn' | 'error'

const LEVEL_RANK: Record<LogLevel, number> = {
  debug: 10,
  info: 20,
  warn: 30,
  error: 40,
}

function readMinLevel(): LogLevel {
  const env = (import.meta as any)?.env ?? {}
  const raw = (env.VITE_LOG_LEVEL as string | undefined)?.toLowerCase()
  if (raw && raw in LEVEL_RANK) return raw as LogLevel
  return env.PROD ? 'warn' : 'debug'
}

const minRank = LEVEL_RANK[readMinLevel()]

function emit(level: LogLevel, scope: string | null, args: unknown[]): void {
  if (LEVEL_RANK[level] < minRank) return
  const tag = scope ? `[${scope}]` : ''
  // Map level → console method:
  //   debug → console.debug (hidden at default browser log level; opt-in via Verbose filter)
  //   info  → console.info  (visible at default)
  //   warn  → console.warn
  //   error → console.error
  // Previously both debug and info dropped to console.log, which defeated the
  // browser's level filter and made dev consoles unreadable on every navigation.
  const sink = level === 'debug' ? console.debug : level === 'info' ? console.info : console[level]
  if (tag) sink(tag, ...args)
  else sink(...args)
}

export interface Logger {
  debug: (...args: unknown[]) => void
  info: (...args: unknown[]) => void
  warn: (...args: unknown[]) => void
  error: (...args: unknown[]) => void
  scope: (name: string) => Logger
}

function build(scope: string | null): Logger {
  return {
    debug: (...args) => emit('debug', scope, args),
    info: (...args) => emit('info', scope, args),
    warn: (...args) => emit('warn', scope, args),
    error: (...args) => emit('error', scope, args),
    scope: (name) => build(scope ? `${scope}:${name}` : name),
  }
}

export const logger: Logger = build(null)
