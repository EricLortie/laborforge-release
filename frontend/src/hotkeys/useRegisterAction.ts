import { useEffect } from 'react'

import { actionRegistry, type ActionDefinition } from './ActionRegistry'

/**
 * Register an action while the calling component is mounted; unregister on unmount.
 *
 * Because the hotkey dispatcher only fires actions that are currently registered,
 * this is how page-scoped shortcuts become active exactly when their page is on
 * screen. Pass `deps` to control when the action is re-registered (e.g. when the
 * handler closure changes); keep them stable to avoid churn.
 */
export function useRegisterAction(
  def: ActionDefinition | null | undefined,
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  deps: ReadonlyArray<any> = [],
): void {
  useEffect(() => {
    if (!def) return
    return actionRegistry.register(def)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
}
