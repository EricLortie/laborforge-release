import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { LoadingIndicator } from '../components/loading'
import { useConsoleBridge } from '../hooks/useConsoleBridge'
import { useSession } from '../components/SessionManager'
import { startLocalSuperadminSession } from '../utils/localAuth'

/**
 * ConsoleLaunchPage — the entry route the desktop Console navigates to for
 * one-click actions. Today: `?as=superadmin` → open the platform signed in as
 * superadmin.
 *
 * Security: this route has NO authority of its own. It only triggers the
 * existing, gated local dev-bypass (startLocalSuperadminSession →
 * POST /api/auth/local/start, behind the backend's fail-closed gates), and ONLY
 * when useConsoleBridge has VERIFIED we're inside a real local Console (the
 * `?lfconsole=` marker AND a live /console/info response). In a plain browser or
 * on prod, `inConsole` never becomes true and the backend gates fail anyway, so
 * this is inert two ways over — it simply forwards to /login.
 */
export default function ConsoleLaunchPage() {
  const navigate = useNavigate()
  const { inConsole } = useConsoleBridge()
  const { refreshSession } = useSession()
  const ranRef = useRef(false)
  // Capture the requested action at mount, before useConsoleBridge strips the
  // console marker from the URL.
  const actionRef = useRef<string | null>(
    new URLSearchParams(window.location.search).get('as'),
  )
  // Optional post-auth redirect. Validated as an internal path (must start with
  // "/" and not "//") so it can never redirect to an external origin.
  const thenRef = useRef<string | null>((() => {
    const raw = new URLSearchParams(window.location.search).get('then')
    return raw && raw.startsWith('/') && !raw.startsWith('//') ? raw : null
  })())
  const [phase, setPhase] = useState<'verifying' | 'signing-in'>('verifying')

  useEffect(() => {
    if (ranRef.current) return

    // `inConsole` resolves asynchronously (the bridge pings /console/info). Act
    // the moment it verifies; if it never does (plain browser / prod), fall back.
    if (inConsole && actionRef.current === 'superadmin') {
      ranRef.current = true
      setPhase('signing-in')
      void (async () => {
        try {
          await startLocalSuperadminSession()
          await refreshSession()
          navigate(thenRef.current ?? '/my/ecosystems', { replace: true })
        } catch {
          // Dev-bypass gates not satisfied (not a dev stack) → normal login.
          navigate('/login', { replace: true })
        }
      })()
      return
    }

    // Not (yet) verified in-console — give the bridge a brief window, then fall
    // back to the normal login page.
    const timer = window.setTimeout(() => {
      if (!ranRef.current) {
        ranRef.current = true
        navigate('/login', { replace: true })
      }
    }, 2500)
    return () => window.clearTimeout(timer)
  }, [inConsole, navigate, refreshSession])

  return (
    <LoadingIndicator
      variant="page"
      message={phase === 'signing-in' ? 'Signing in as superadmin…' : 'Opening LaborForge…'}
    />
  )
}
