import type { DiscoveryStatusTone } from './types'

/**
 * Single-line status for ecosystem discovery cards.
 * `healthSources` comes from the API (`health_sources`): which scopes contributed
 * to the merged platform + ecosystem degradation signal.
 */
export function ecosystemHealthOperationalLabel(
  healthStatus?: string,
  healthSources?: string[] | null,
): string {
  const sources = healthSources ?? []
  const hasPlatform = sources.includes('platform')
  const hasEcosystem = sources.includes('ecosystem')

  if (healthStatus === 'disabled') {
    if (hasPlatform && hasEcosystem) return 'Unavailable (platform + ecosystem)'
    if (hasPlatform) return 'Platform temporarily unavailable'
    return 'Temporarily unavailable'
  }
  if (healthStatus === 'degraded') {
    if (hasPlatform && hasEcosystem) return 'Limited (platform + ecosystem)'
    if (hasPlatform) return 'Platform-wide limitations'
    return 'This ecosystem is limited'
  }
  return 'Operational'
}

export function ecosystemHealthStatusTone(healthStatus?: string): DiscoveryStatusTone {
  if (healthStatus === 'disabled') return 'danger'
  if (healthStatus === 'degraded') return 'warning'
  return 'success'
}
