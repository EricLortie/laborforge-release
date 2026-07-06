import type { CatalogCardCompositionBase } from './catalogCardTypes'
import type { DiscoveryCardComposeContext } from './types'

export type ContentCardMediaMode = 'hero' | 'typographic'

export interface ComposeContentCardContent {
  id: number
  slug: string
  title: string
  excerpt?: string | null
  summary?: string | null
  featured?: boolean
  content_type?: string
  category?: string
  hero_image_url?: string | null
  author_name?: string | null
  ecosystem?: { name: string; slug: string }
}

export interface ComposeContentCardInput extends DiscoveryCardComposeContext {
  content: ComposeContentCardContent
}

export interface ContentCardComposition extends CatalogCardCompositionBase {
  mediaMode: ContentCardMediaMode
  metaLine: string | null
  authorLine: string | null
  readUrl: string
}

export function composeContentCard(input: ComposeContentCardInput): ContentCardComposition {
  const { content } = input
  const readUrl = `/discover/content/${content.slug}`
  const mediaMode: ContentCardMediaMode = content.hero_image_url ? 'hero' : 'typographic'
  const metaParts: string[] = []
  if (content.content_type) metaParts.push(content.content_type)
  if (content.category) metaParts.push(content.category)
  if (content.ecosystem?.name) metaParts.push(content.ecosystem.name)

  return {
    navigation: {
      mode: 'link',
      to: readUrl,
      ariaLabel: `Read ${content.title}`,
    },
    cardFlags: { featured: content.featured },
    sections: [{ key: 'author', visible: Boolean(content.author_name?.trim()) }],
    actions: [{ kind: 'read', label: 'Read', agentId: `read-content-${content.id}`, agentAction: 'read' }],
    mediaMode,
    metaLine: metaParts.length ? metaParts.join(' · ') : null,
    authorLine: content.author_name?.trim() || null,
    readUrl,
  }
}
