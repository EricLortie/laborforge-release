import { useEffect } from 'react'
import { api } from '../../api'
import { useDebugOverlay } from '../../contexts/DebugOverlayContext'


/**
 * Registers a global Axios response interceptor to capture failing requests into the Debug Overlay.
 *
 * Important:
 * - Does NOT change behavior (only observes and records).
 * - Keeps logic separate from SessionManager's refresh-cookie flow.
 */
export function DebugOverlayInterceptor() {
  const { captureAxiosError } = useDebugOverlay()

  useEffect(() => {
    const id = api.interceptors.response.use(
      (resp) => resp,
      (error) => {
        // Avoid capturing cancellation noise
        const isCancel = error?.code === 'ERR_CANCELED' || error?.message === 'canceled'
        // Callers can opt out of overlay capture for fire-and-forget / best-effort
        // requests (e.g. the public-status warmup on app startup) by setting
        // `(config as any).skipDebugCapture = true`. The .catch() handler still runs.
        const skipFlag = (error?.config as any)?.skipDebugCapture === true
        if (!isCancel && !skipFlag) {
          captureAxiosError(error)
        }
        return Promise.reject(error)
      }
    )

    return () => {
      api.interceptors.response.eject(id)
    }
  }, [captureAxiosError])

  return null
}


