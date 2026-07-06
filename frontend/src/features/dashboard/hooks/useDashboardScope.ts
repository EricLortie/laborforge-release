import { useEffect, useState } from 'react'


export type DashboardScopeType = 'platform' | 'ecosystem'
export type DashboardTimeRange = '1d' | '7d' | '30d' | '90d'
export type DashboardDensity = 'summary' | 'expanded'

const TIME_RANGE_VALUES: DashboardTimeRange[] = ['1d', '7d', '30d', '90d']
const DENSITY_VALUES: DashboardDensity[] = ['summary', 'expanded']

const LOCAL_STORAGE_KEYS = {
  scopeType: 'dashboard.scopeType',
  timeRange: 'dashboard.timeRange',
  density: 'dashboard.density'
} as const

interface UseDashboardScopeOptions {
  isSuperUser: boolean
  initialEcosystemId?: number
  initialEcosystemSlug?: string
}

interface DashboardScopeState {
  scopeType: DashboardScopeType
  timeRange: DashboardTimeRange
  density: DashboardDensity
  ecosystemId?: number
  ecosystemSlug?: string
}

interface UseDashboardScopeResult {
  scope: DashboardScopeState
  setScopeType: (scopeType: DashboardScopeType) => void
  setTimeRange: (timeRange: DashboardTimeRange) => void
  setDensity: (density: DashboardDensity) => void
}

function getStoredValue<T extends string>(key: string, validValues: readonly T[], fallback: T): T {
  if (typeof window === 'undefined') return fallback
  const value = window.localStorage.getItem(key) as T | null
  return value && validValues.includes(value) ? value : fallback
}

function storeValue(key: string, value: string) {
  if (typeof window === 'undefined') return
  window.localStorage.setItem(key, value)
}

export const useDashboardScope = ({
  isSuperUser,
  initialEcosystemId,
  initialEcosystemSlug
}: UseDashboardScopeOptions): UseDashboardScopeResult => {
  const [scopeType, setScopeTypeState] = useState<DashboardScopeType>(() => {
    // If not a superuser in ecosystem 1, always default to ecosystem
    if (!isSuperUser) return 'ecosystem'
    // For superusers, check stored preference or default to platform
    return getStoredValue(LOCAL_STORAGE_KEYS.scopeType, ['platform', 'ecosystem'], 'platform')
  })

  const [timeRange, setTimeRangeState] = useState<DashboardTimeRange>(() =>
    getStoredValue(LOCAL_STORAGE_KEYS.timeRange, TIME_RANGE_VALUES, '7d')
  )

  const [density, setDensityState] = useState<DashboardDensity>(() =>
    getStoredValue(LOCAL_STORAGE_KEYS.density, DENSITY_VALUES, 'expanded')
  )

  useEffect(() => {
    if (!isSuperUser) return
    storeValue(LOCAL_STORAGE_KEYS.scopeType, scopeType)
  }, [scopeType, isSuperUser])

  useEffect(() => {
    storeValue(LOCAL_STORAGE_KEYS.timeRange, timeRange)
  }, [timeRange])

  useEffect(() => {
    storeValue(LOCAL_STORAGE_KEYS.density, density)
  }, [density])

  const setScopeType = (nextScope: DashboardScopeType) => {
    setScopeTypeState(nextScope)
  }

  const setTimeRange = (nextTimeRange: DashboardTimeRange) => {
    setTimeRangeState(nextTimeRange)
  }

  const setDensity = (nextDensity: DashboardDensity) => {
    setDensityState(nextDensity)
  }

  const scope: DashboardScopeState = {
    scopeType,
    timeRange,
    density,
    // Always use the active ecosystem from context when in ecosystem mode
    ecosystemId: scopeType === 'ecosystem' ? initialEcosystemId : undefined,
    ecosystemSlug: scopeType === 'ecosystem' ? initialEcosystemSlug : undefined
  }

  return {
    scope,
    setScopeType,
    setTimeRange,
    setDensity
  }
}

export type { DashboardScopeState, UseDashboardScopeResult }
