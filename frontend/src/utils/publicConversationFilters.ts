const ONBOARDING_TITLE_RE = /^onboarding:\s/i

/** Drop operator onboarding threads from public stream strips. */
export function isVisitorVisibleSharedConversation(title: string | null | undefined): boolean {
  const normalized = (title || '').trim()
  if (!normalized) return true
  return !ONBOARDING_TITLE_RE.test(normalized)
}
