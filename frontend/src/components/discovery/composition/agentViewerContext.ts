/**
 * Viewer ↔ agent ecosystem relationship copy for discover cards.
 * Kept small and testable; no tag vocabulary.
 */

const ECOSYSTEM_ROLE_COPY: Record<string, string> = {
  superuser: 'Platform access',
  owner: 'Ecosystem owner',
  admin: 'Ecosystem admin',
  member: 'Ecosystem member',
  viewer: 'Ecosystem viewer',
}

export function formatAgentViewerContextLine(
  input: {
    is_ecosystem_member?: boolean
    viewer_ecosystem_membership?: string | null
  },
  isAuthenticated: boolean
): string | null {
  if (!isAuthenticated) return null
  if (!input.is_ecosystem_member) return null
  const raw = input.viewer_ecosystem_membership
  if (!raw) return 'In this ecosystem'
  if (raw in ECOSYSTEM_ROLE_COPY) {
    return ECOSYSTEM_ROLE_COPY[raw]!
  }
  return `Ecosystem access: ${raw}`
}
