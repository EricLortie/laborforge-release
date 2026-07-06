import type { NavigateFunction, NavigateOptions, To } from 'react-router-dom'

/**
 * MUI `SwipeableDrawer` / `Modal` backdrops keep pointer-events during the close
 * transition. If we navigate to a full-page chat in the same tick as `onClose`,
 * the new page can render *under* an exiting backdrop and block the composer.
 * Deferring navigation one frame is not always enough; a short delay lets the
 * modal begin unmounting first.
 */
export const PUBLIC_CHAT_LAUNCH_DEFER_MS = 120

export function emitNavigationIntent() {
  if (typeof window === 'undefined') {
    return
  }
  window.dispatchEvent(new Event('laborforge:navigation-intent'))
}

export function navigateWithIntent(
  navigate: NavigateFunction,
  to: To | number,
  options?: NavigateOptions,
) {
  emitNavigationIntent()
  if (typeof to === 'number') {
    navigate(to)
    return
  }
  navigate(to, options)
}

export function assignLocationWithIntent(url: string) {
  if (typeof window === 'undefined') {
    return
  }
  emitNavigationIntent()
  window.location.href = url
}

/**
 * Close a fly-up shell (drawer/launcher) first, then navigate after a short delay.
 * Use when leaving `ChatLauncherFlyUp` or the public chat launcher for full routes.
 */
export function closeThenNavigateWithIntent(
  runClose: () => void,
  navigate: NavigateFunction,
  to: To | number,
  options?: NavigateOptions,
  delayMs: number = PUBLIC_CHAT_LAUNCH_DEFER_MS
) {
  runClose()
  if (typeof window === 'undefined') {
    if (typeof to === 'number') {
      navigate(to)
    } else {
      navigateWithIntent(navigate, to, options)
    }
    return
  }
  window.setTimeout(() => {
    navigateWithIntent(navigate, to, options)
  }, delayMs)
}
