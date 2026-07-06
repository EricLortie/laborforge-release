import type { CatalogCardCompositionBase } from './catalogCardTypes'
import type { DiscoveryCardComposeContext } from './types'

export interface ComposeProjectCardProject {
  id: number
  slug: string
  name: string
  description?: string | null
  featured?: boolean
  is_system?: boolean
  progress_percent?: number | null
  open_issue_count?: number
  closed_issue_count?: number
  ecosystem?: { name: string; slug: string }
}

export interface ComposeProjectCardInput extends DiscoveryCardComposeContext {
  project: ComposeProjectCardProject
}

export interface ProjectCardComposition extends CatalogCardCompositionBase {
  showProgress: boolean
  showEcosystemEyebrow: boolean
  ecosystemName?: string
}

export function composeProjectCard(input: ComposeProjectCardInput): ProjectCardComposition {
  const { project, layoutMode } = input
  const progress = project.progress_percent
  const showProgress = progress != null && !Number.isNaN(Number(progress))
  const ecosystemName = project.ecosystem?.name

  return {
    navigation: {
      mode: 'link',
      to: `/discover/projects/${project.slug}`,
      ariaLabel: `View project ${project.name}`,
    },
    cardFlags: {
      featured: project.featured,
      isSystem: project.is_system,
    },
    sections: [
      { key: 'progress', visible: showProgress, placeholderInGrid: layoutMode === 'grid' },
      { key: 'issues', visible: true },
    ],
    showEcosystemEyebrow: Boolean(ecosystemName),
    ecosystemName,
    showProgress,
  }
}
