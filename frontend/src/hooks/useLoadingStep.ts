import { useEffect } from 'react'
import type { StepStatus } from '../stores/loadingLifecycleStore'
import { useLoadingLifecycleStore } from '../stores/loadingLifecycleStore'

export interface UseLoadingStepOptions {
  label: string
  subLabel?: string
  /** When set, drives subprocess status after parent pending clears. */
  subPending?: boolean
  order?: number
}

/**
 * Register a page-scoped lifecycle row while a full-screen loader is visible.
 * Cleans up on unmount.
 */
export function useLoadingStep(
  id: string,
  pending: boolean,
  options: UseLoadingStepOptions,
) {
  const upsertRow = useLoadingLifecycleStore((s) => s.upsertRow)
  const setRowStatus = useLoadingLifecycleStore((s) => s.setRowStatus)
  const removePageRow = useLoadingLifecycleStore((s) => s.removePageRow)

  const { label, subLabel, subPending, order = 100 } = options

  useEffect(() => {
    upsertRow({
      id,
      label,
      subLabel,
      scope: 'page',
      order,
      status: 'pending',
      subStatus: subLabel ? 'pending' : undefined,
    })
    return () => removePageRow(id)
  }, [id, label, subLabel, order, upsertRow, removePageRow])

  useEffect(() => {
    if (pending) {
      setRowStatus(id, 'active', { activate: true })
      if (subLabel) {
        setRowStatus(id, 'pending', { sub: true })
      }
      return
    }

    setRowStatus(id, 'done')
    if (subLabel) {
      const subStatus: StepStatus = subPending ? 'active' : 'done'
      setRowStatus(id, subStatus, { sub: true })
    }
  }, [id, label, pending, subLabel, subPending, setRowStatus])
}
