import React from 'react'
import { useLocation } from 'react-router-dom'
import { useSession } from '../SessionManager'
import { isPublicShellPath } from '../../utils/publicShellPaths'
import { BugReportOverlay } from './BugReportOverlay'
import { SuperuserDebugOverlay } from './SuperuserDebugOverlay'
/**
 * GlobalDebugOverlay - Routes between debug overlay and bug report form
 *
 * - Superusers: See the debug overlay with API error history and system diagnostics
 * - Everyone else: See a polished bug reporting form with screenshot capture
 * - Public/discover shell: hidden (ReportBugButton + ReportIssueDrawer own intake there)
 */



export function GlobalDebugOverlay() {
  const { user } = useSession()
  const location = useLocation()
  const isSuperuser = Boolean(user?.is_superuser)

  if (isPublicShellPath(location.pathname)) {
    return null
  }

  if (isSuperuser) {
    return <SuperuserDebugOverlay />
  }

  return <BugReportOverlay />
}
