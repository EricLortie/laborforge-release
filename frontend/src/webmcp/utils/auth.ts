
/**
 * Auth utilities for WebMCP tools
 *
 * SEC-008: Auth is now handled via httpOnly cookies.
 * The api instance has withCredentials: true, so cookies are sent automatically.
 * These utilities are kept for backwards compatibility but no longer rely on localStorage.
 */

// Global auth state cache, updated by SessionManager when auth status changes
let cachedAuthState: { isAuthenticated: boolean } = { isAuthenticated: false }

/**
 * Update the cached auth state (called by SessionManager)
 */
export function updateAuthCache(isAuthenticated: boolean): void {
  cachedAuthState = { isAuthenticated }
}

/**
 * Check if the current user is authenticated
 * Returns cached state from SessionManager - actual auth is handled via httpOnly cookies
 */
export function isAuthenticated(): boolean {
  return cachedAuthState.isAuthenticated
}

/**
 * Get the current access token if available
 * @deprecated Tokens are now in httpOnly cookies and not accessible via JS
 */
export function getAccessToken(): string | null {
  // Tokens are in httpOnly cookies - return null
  // API calls include credentials automatically via withCredentials: true
  return null
}

/**
 * Auth state interface for WebMCP tools
 */
export interface AuthState {
  isAuthenticated: boolean
  token: string | null
}

/**
 * Get full auth state
 * Note: token will always be null as it's now in httpOnly cookies
 */
export function getAuthState(): AuthState {
  return {
    isAuthenticated: cachedAuthState.isAuthenticated,
    token: null
  }
}
