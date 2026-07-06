/**
 * Paths that use PublicLayout and the unified Report Issue drawer.
 * GlobalDebugOverlay bottom bar is hidden on these routes to avoid duplicate entry points.
 */

export function isPublicShellPath(pathname: string): boolean {
  if (!pathname) return false
  if (pathname === '/' || pathname === '/dashboard') return true
  if (pathname.startsWith('/discover')) return true
  if (pathname.startsWith('/share/')) return true
  if (pathname === '/login' || pathname === '/register' || pathname === '/forgot-password') return true
  if (pathname.startsWith('/status')) return true
  if (pathname.startsWith('/stats')) return true
  if (pathname.startsWith('/insert-tokens')) return true
  if (pathname === '/my/ecosystems') return true
  return false
}
