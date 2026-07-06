import { create } from 'zustand'

/**
 * Loading lifecycle checklist — drives LoadingShell row display.
 *
 * Separate from routeLoadingStore (overlay visibility). Writers flip row status
 * when real lifecycle events occur; UI reads visible rows only.
 */

export type StepStatus = 'pending' | 'active' | 'done' | 'failed' | 'skipped'

export type LoadingLifecycleScope = 'platform' | 'route' | 'page'

export type LoadingPhase = 'bootstrap' | 'navigation' | 'page' | 'idle'

export interface LoadingLifecycleRow {
  id: string
  label: string
  subLabel?: string
  status: StepStatus
  subStatus?: StepStatus
  scope: LoadingLifecycleScope
  order: number
}

export const PLATFORM_ROW_DEFS: Omit<LoadingLifecycleRow, 'status' | 'subStatus'>[] = [
  { id: 'shell', label: 'Shell', scope: 'platform', order: 10 },
  { id: 'access', label: 'Access', scope: 'platform', order: 20 },
  { id: 'route', label: 'Route', scope: 'platform', order: 30 },
  { id: 'session', label: 'Session', scope: 'platform', order: 40 },
  { id: 'data', label: 'Data', scope: 'route', order: 50 },
  { id: 'page', label: 'Page', scope: 'route', order: 60 },
]

const MAX_VISIBLE_ROWS = 6

function defaultPlatformRows(): LoadingLifecycleRow[] {
  return PLATFORM_ROW_DEFS.map((row) => ({
    ...row,
    status: 'pending' as StepStatus,
    subStatus: row.subLabel ? ('pending' as StepStatus) : undefined,
  }))
}

function mergeRows(
  existing: LoadingLifecycleRow[],
  incoming: LoadingLifecycleRow[],
): LoadingLifecycleRow[] {
  const map = new Map(existing.map((r) => [r.id, r]))
  for (const row of incoming) {
    map.set(row.id, { ...map.get(row.id), ...row })
  }
  return Array.from(map.values()).sort((a, b) => a.order - b.order)
}

function clearActiveExcept(rows: LoadingLifecycleRow[], keepId?: string): LoadingLifecycleRow[] {
  return rows.map((row) => {
    if (row.id === keepId) return row
    if (row.status === 'active') {
      return { ...row, status: 'pending' }
    }
    if (row.subStatus === 'active') {
      return { ...row, subStatus: 'pending' }
    }
    return row
  })
}

interface LoadingLifecycleState {
  phase: LoadingPhase
  headline: string
  rows: LoadingLifecycleRow[]
  shellBootstrapped: boolean
  beginPhase: (phase: LoadingPhase, headline?: string) => void
  resetForNavigation: (headline?: string) => void
  upsertRow: (row: Partial<LoadingLifecycleRow> & Pick<LoadingLifecycleRow, 'id'>) => void
  setRowStatus: (
    id: string,
    status: StepStatus,
    options?: { sub?: boolean; activate?: boolean },
  ) => void
  completePlatformStep: (id: string, status?: Exclude<StepStatus, 'active'>) => void
  registerPageRows: (rows: Array<Omit<LoadingLifecycleRow, 'scope'>>) => void
  removePageRow: (id: string) => void
  initBootstrap: (headline?: string) => void
  markShellReady: () => void
}

export const useLoadingLifecycleStore = create<LoadingLifecycleState>((set, get) => ({
  phase: 'idle',
  headline: 'Loading...',
  rows: defaultPlatformRows(),
  shellBootstrapped: false,

  beginPhase: (phase, headline) => {
    set((state) => ({
      phase,
      headline: headline ?? state.headline,
    }))
  },

  resetForNavigation: (headline = 'Opening page...') => {
    set((state) => {
      const platformRows = state.rows.filter((r) => r.scope === 'platform')
      const resetRouteRows = PLATFORM_ROW_DEFS.filter((r) => r.scope === 'route').map((row) => ({
        ...row,
        status: 'pending' as StepStatus,
        subStatus: row.subLabel ? ('pending' as StepStatus) : undefined,
      }))
      const preservedPlatform = platformRows.map((row) => {
        if (row.id === 'route') {
          return { ...row, status: 'active' as StepStatus }
        }
        return row
      })
      return {
        phase: 'navigation',
        headline,
        rows: mergeRows(preservedPlatform, resetRouteRows),
      }
    })
  },

  upsertRow: (row) => {
    set((state) => ({
      rows: mergeRows(state.rows, [
        {
          status: 'pending',
          scope: 'page',
          order: 100,
          ...row,
        } as LoadingLifecycleRow,
      ]),
    }))
  },

  setRowStatus: (id, status, options) => {
    set((state) => {
      let rows = state.rows.map((row) => {
        if (row.id !== id) return row
        if (options?.sub) {
          return { ...row, subStatus: status }
        }
        return { ...row, status }
      })
      if (options?.activate && status === 'active') {
        rows = clearActiveExcept(rows, id)
      }
      return { rows }
    })
  },

  completePlatformStep: (id, status = 'done') => {
    const { setRowStatus } = get()
    setRowStatus(id, status)
    const next = PLATFORM_ROW_DEFS.find((r) => r.order > (PLATFORM_ROW_DEFS.find((d) => d.id === id)?.order ?? 0))
    if (next && status === 'done') {
      const current = get().rows.find((r) => r.id === next.id)
      if (current?.status === 'pending') {
        setRowStatus(next.id, 'active', { activate: true })
      }
    }
  },

  registerPageRows: (rows) => {
    set((state) => {
      const withoutPage = state.rows.filter((r) => r.scope !== 'page')
      const pageRows: LoadingLifecycleRow[] = rows.map((row, index) => ({
        status: 'pending',
        scope: 'page',
        order: 100 + index,
        subStatus: row.subLabel ? 'pending' : undefined,
        ...row,
      }))
      return { rows: mergeRows(withoutPage, pageRows) }
    })
  },

  removePageRow: (id) => {
    set((state) => ({
      rows: state.rows.filter((r) => r.id !== id),
    }))
  },

  initBootstrap: (headline = 'Checking access...') => {
    set((state) => {
      if (state.shellBootstrapped) {
        const rows = state.rows.map((row) => {
          if (row.id === 'access') return { ...row, status: 'active' as StepStatus }
          return row
        })
        return { phase: 'bootstrap', headline, rows }
      }
      return {
        phase: 'bootstrap',
        headline,
        rows: defaultPlatformRows().map((row, index) => ({
          ...row,
          status: index === 0 ? ('active' as StepStatus) : ('pending' as StepStatus),
        })),
        shellBootstrapped: false,
      }
    })
  },

  markShellReady: () => {
    set((state) => {
      if (state.shellBootstrapped) return state
      const rows = state.rows.map((row) => {
        if (row.id === 'shell') return { ...row, status: 'done' as StepStatus }
        if (row.id === 'access') return { ...row, status: 'active' as StepStatus }
        return row
      })
      return { shellBootstrapped: true, rows }
    })
  },
}))

export function selectVisibleRows(rows: LoadingLifecycleRow[]): {
  visible: LoadingLifecycleRow[]
  overflowCount: number
} {
  const sorted = [...rows].sort((a, b) => a.order - b.order)
  if (sorted.length <= MAX_VISIBLE_ROWS) {
    return { visible: sorted, overflowCount: 0 }
  }
  return {
    visible: sorted.slice(0, MAX_VISIBLE_ROWS),
    overflowCount: sorted.length - MAX_VISIBLE_ROWS,
  }
}

export function selectHeadline(state: LoadingLifecycleState): string {
  return state.headline
}

/** Reset store for tests. */
export function resetLoadingLifecycleStore() {
  useLoadingLifecycleStore.setState({
    phase: 'idle',
    headline: 'Loading...',
    rows: defaultPlatformRows(),
    shellBootstrapped: false,
  })
}
