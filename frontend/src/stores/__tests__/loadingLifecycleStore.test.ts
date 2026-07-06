import { describe, expect, it, beforeEach } from 'vitest'
import {
  resetLoadingLifecycleStore,
  selectVisibleRows,
  useLoadingLifecycleStore,
} from '../loadingLifecycleStore'

describe('loadingLifecycleStore', () => {
  beforeEach(() => {
    resetLoadingLifecycleStore()
  })

  it('initializes platform rows in order', () => {
    const rows = useLoadingLifecycleStore.getState().rows
    expect(rows.map((r) => r.id)).toEqual(['shell', 'access', 'route', 'session', 'data', 'page'])
    expect(rows.every((r) => r.status === 'pending')).toBe(true)
  })

  it('markShellReady completes shell and activates access', () => {
    useLoadingLifecycleStore.getState().markShellReady()
    const rows = useLoadingLifecycleStore.getState().rows
    expect(rows.find((r) => r.id === 'shell')?.status).toBe('done')
    expect(rows.find((r) => r.id === 'access')?.status).toBe('active')
  })

  it('completePlatformStep advances active row', () => {
    useLoadingLifecycleStore.getState().markShellReady()
    useLoadingLifecycleStore.getState().completePlatformStep('access')
    const rows = useLoadingLifecycleStore.getState().rows
    expect(rows.find((r) => r.id === 'access')?.status).toBe('done')
    expect(rows.find((r) => r.id === 'route')?.status).toBe('active')
  })

  it('setRowStatus supports parent and sub status', () => {
    useLoadingLifecycleStore.getState().upsertRow({
      id: 'stream',
      label: 'Data',
      subLabel: 'Stream',
      scope: 'page',
      order: 100,
      status: 'pending',
      subStatus: 'pending',
    })
    useLoadingLifecycleStore.getState().setRowStatus('stream', 'active', { activate: true })
    useLoadingLifecycleStore.getState().setRowStatus('stream', 'done', { sub: true })
    const row = useLoadingLifecycleStore.getState().rows.find((r) => r.id === 'stream')
    expect(row?.status).toBe('active')
    expect(row?.subStatus).toBe('done')
  })

  it('registerPageRows replaces page scope rows', () => {
    useLoadingLifecycleStore.getState().registerPageRows([
      { id: 'catalog', label: 'Catalog', order: 100, status: 'pending' },
    ])
    const pageRows = useLoadingLifecycleStore.getState().rows.filter((r) => r.scope === 'page')
    expect(pageRows).toHaveLength(1)
    expect(pageRows[0].label).toBe('Catalog')
  })

  it('resetForNavigation preserves platform and resets route rows', () => {
    useLoadingLifecycleStore.getState().markShellReady()
    useLoadingLifecycleStore.getState().completePlatformStep('access')
    useLoadingLifecycleStore.getState().completePlatformStep('route')
    useLoadingLifecycleStore.getState().resetForNavigation('Opening page...')
    const state = useLoadingLifecycleStore.getState()
    expect(state.headline).toBe('Opening page...')
    expect(state.phase).toBe('navigation')
    expect(state.rows.find((r) => r.id === 'access')?.status).toBe('done')
    expect(state.rows.find((r) => r.id === 'route')?.status).toBe('active')
    expect(state.rows.find((r) => r.id === 'data')?.status).toBe('pending')
  })

  it('selectVisibleRows caps at six with overflow count', () => {
    const rows = Array.from({ length: 8 }, (_, i) => ({
      id: `row-${i}`,
      label: `Row${i}`,
      status: 'pending' as const,
      scope: 'page' as const,
      order: i,
    }))
    const { visible, overflowCount } = selectVisibleRows(rows)
    expect(visible).toHaveLength(6)
    expect(overflowCount).toBe(2)
  })
})
