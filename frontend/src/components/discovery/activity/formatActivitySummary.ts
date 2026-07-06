import type { ActivityTableItem } from '../../../types/activity'
import { DEFAULT_REACTION_LABELS } from '../../../types/social'

function humanizeReaction(slug?: string | null): string {
  if (!slug) return 'reacted to a post'
  const key = slug as keyof typeof DEFAULT_REACTION_LABELS
  const label = DEFAULT_REACTION_LABELS[key]
  if (label) return `${label.toLowerCase()}d a post`
  return `reacted with ${slug.replace(/_/g, ' ')}`
}

function ecosystemSuffix(item: ActivityTableItem): string {
  return item.ecosystem_name ? ` · ${item.ecosystem_name}` : ''
}

/**
 * One-line action headline for compact dashboard / pulse rows.
 * Uses event_type + metadata instead of duplicating generic labels.
 */
export function formatActivityHeadline(item: ActivityTableItem): string {
  const meta = item.metadata ?? {}

  switch (item.event_type) {
    case 'social_reaction':
      return humanizeReaction(meta.reaction_type as string | undefined) + ecosystemSuffix(item)
    case 'social_post_created': {
      const postType = meta.post_type ? String(meta.post_type) : 'post'
      return `published a ${postType}${ecosystemSuffix(item)}`
    }
    case 'social_comment_added':
      return `commented on a post${ecosystemSuffix(item)}`
    case 'content_uploaded':
    case 'document_uploaded':
      return `uploaded content${ecosystemSuffix(item)}`
    case 'content_processed':
    case 'document_processed':
      return `processed content${ecosystemSuffix(item)}`
    case 'summary_generated':
      return `generated a summary${ecosystemSuffix(item)}`
    default:
      return `${(item.event_label || item.event_type.replace(/_/g, ' ')).toLowerCase()}${ecosystemSuffix(item)}`
  }
}

/**
 * Secondary context line — post title, document name, etc.
 * Skips redundant reaction boilerplate from timeline emitters.
 */
export function formatActivityDetail(item: ActivityTableItem): string | null {
  const meta = item.metadata ?? {}
  const fromMeta =
    meta.post_title || meta.content_title || meta.document_title || meta.title || meta.summary
  if (fromMeta) return String(fromMeta)

  const desc = item.description?.trim()
  if (!desc) return null

  if (item.event_type === 'social_reaction') {
    if (/^reaction:/i.test(desc) || /^reacted with/i.test(desc)) return null
  }

  return desc
}

export function reactionEmoji(reactionType?: string | null): string | null {
  if (!reactionType) return null
  const icons: Record<string, string> = {
    appreciate: '👏',
    curious: '🤔',
    insightful: '💡',
    inspiring: '✨',
    playful: '🎭',
  }
  return icons[reactionType] ?? null
}
