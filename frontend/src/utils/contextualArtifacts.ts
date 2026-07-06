/**
 * Pure helpers for the podcast-mode contextual-artifacts lifecycle.
 *
 * Shared by ChatPage and PublicChatPage so both surfaces accumulate, pin, and
 * cap contextual artifacts identically. Kept pure (no React) so the ordering /
 * eviction rules are unit-testable in isolation.
 *
 * Ordering + eviction rules:
 * - Dedupe by `artifact_id`; on conflict the incoming (newer) copy wins.
 * - Newest-first: freshly-analyzed artifacts sort ahead of older ones.
 * - Pinned artifacts are never evicted by the cap and always render first.
 */

/** Minimal shape these helpers need — any artifact with a stable id. */
export interface PinnableArtifact {
  artifact_id: string
}

/** Default number of contextual artifacts retained across a conversation. */
export const PODCAST_ARTIFACT_MAX = 12

/**
 * Merge a freshly-analyzed batch into the retained set (conversation memory).
 *
 * @param incoming  artifacts from the latest analyze call (newest)
 * @param existing  artifacts already retained from earlier turns
 * @param pinnedIds ids the user has pinned — never evicted
 * @param max       hard ceiling on retained artifacts (pinned excluded from it)
 * @returns pinned-first, then newest unpinned up to `max` slots
 */
export function accumulateArtifacts<T extends PinnableArtifact>(
  incoming: T[],
  existing: T[],
  pinnedIds: ReadonlySet<string>,
  max: number = PODCAST_ARTIFACT_MAX,
): T[] {
  const seen = new Set<string>()
  const merged: T[] = []
  // incoming first so the newest copy wins on id conflict and sorts ahead
  for (const a of [...(incoming || []), ...(existing || [])]) {
    const id = a?.artifact_id
    if (!id || seen.has(id)) continue
    seen.add(id)
    merged.push(a)
  }
  const pinned = merged.filter((a) => pinnedIds.has(a.artifact_id))
  const unpinned = merged.filter((a) => !pinnedIds.has(a.artifact_id))
  const room = Math.max(0, max - pinned.length)
  return [...pinned, ...unpinned.slice(0, room)]
}

/**
 * Re-order an existing list so pinned artifacts come first, preserving the
 * relative order within each group. Used for immediate feedback when a pin is
 * toggled (no re-fetch).
 */
export function reorderPinnedFirst<T extends PinnableArtifact>(
  artifacts: T[],
  pinnedIds: ReadonlySet<string>,
): T[] {
  if (!artifacts || artifacts.length === 0) return artifacts
  const pinned = artifacts.filter((a) => pinnedIds.has(a.artifact_id))
  const unpinned = artifacts.filter((a) => !pinnedIds.has(a.artifact_id))
  if (pinned.length === 0) return artifacts
  return [...pinned, ...unpinned]
}

/** Drop everything except pinned artifacts (the "Clear" action). */
export function clearUnpinned<T extends PinnableArtifact>(
  artifacts: T[],
  pinnedIds: ReadonlySet<string>,
): T[] {
  return (artifacts || []).filter((a) => pinnedIds.has(a.artifact_id))
}
