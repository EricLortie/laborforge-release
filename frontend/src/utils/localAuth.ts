import axios from 'axios'

/**
 * Start the gated LOCAL dev superadmin session.
 *
 * This is the single authority call shared by the `/login` "Continue as
 * Superadmin" button and the desktop Console's one-click launch. It POSTs the
 * dev-bypass endpoint, which sets the dev session cookie — but ONLY if the
 * backend's fail-closed gates are satisfied (ENVIRONMENT=development, the
 * explicit LABORFORGE_LOCAL_AUTH_BYPASS env var, the marker file, a local host,
 * and `modules/dev/` being shipped at all — it is not, in prod images). If any
 * gate fails the endpoint 404s and this throws.
 *
 * Uses raw axios (not the `api` instance) deliberately: there is no ecosystem
 * context at login time, so the X-Ecosystem-ID interceptor must not run. The
 * call is same-origin, so the Set-Cookie is honoured without `withCredentials`.
 *
 * Callers are responsible for refreshing the session and navigating afterward.
 */
export async function startLocalSuperadminSession(): Promise<void> {
  await axios.post('/api/auth/local/start', { mode: 'superadmin' })
}
