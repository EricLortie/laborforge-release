import type { DiscoverJob } from '../../../api/discover'
import type { JobSummary, PublicJobInstall, PublicJobTemplate } from '../../../types/jobs'
import type { CatalogCardCompositionBase } from './catalogCardTypes'
import type { DiscoveryCardComposeContext } from './types'

export type JobCardVariant = 'catalog' | 'ecosystem' | 'agent'

export interface ComposeJobCardInput extends DiscoveryCardComposeContext {
  job: PublicJobTemplate | PublicJobInstall | DiscoverJob
  variant?: JobCardVariant
  showEcosystem?: boolean
  ecosystemName?: string
  showEmptySummaryInsight?: boolean
}

export interface JobCardComposition extends CatalogCardCompositionBase {
  category: string
  isSystemJob: boolean
  displayTitle: string
  displayDescription?: string | null
  showEcosystemEyebrow: boolean
  ecosystemName?: string
  hasSummaryInsight: boolean
  expandable: boolean
  detailUrl: string | null
}

function isJobInstall(job: PublicJobTemplate | PublicJobInstall | DiscoverJob): job is PublicJobInstall {
  return 'template' in job && 'release' in job
}

export function composeJobCard(input: ComposeJobCardInput): JobCardComposition {
  const { job, variant = 'catalog', showEcosystem = false, ecosystemName, layoutMode } = input
  const template = isJobInstall(job) ? job.template : job
  const category = template.category || 'core'
  const isSystemJob = category === 'system'
  const summary: Partial<JobSummary> | null | undefined = template.summary
  const displayTitle = template.display_name ?? ''
  const summaryBody = summary?.summary?.trim() || ''
  const keyPoints = summary?.key_points || []
  const summaryTitleLine = summary?.title?.trim() || ''
  const displayTitleNorm = displayTitle.trim().toLowerCase()
  const summaryDek =
    summaryTitleLine && summaryTitleLine.toLowerCase() !== displayTitleNorm ? summaryTitleLine : ''
  const hasSummaryInsight =
    summaryBody.length > 0 || keyPoints.filter(Boolean).length > 0 || Boolean(summaryDek)

  const detailUrl = variant === 'catalog' && template.slug ? `/discover/jobs/${template.slug}` : null
  const expandable = variant !== 'catalog'

  return {
    navigation: detailUrl
      ? { mode: 'link', to: detailUrl, ariaLabel: `View job ${displayTitle}` }
      : { mode: 'click' },
    cardFlags: { isSystem: isSystemJob },
    sections: [
      {
        key: 'summary',
        visible: hasSummaryInsight || Boolean(input.showEmptySummaryInsight && layoutMode === 'grid'),
        placeholderInGrid: Boolean(input.showEmptySummaryInsight),
        emptyLabel: 'No summary yet',
      },
    ],
    category,
    isSystemJob,
    displayTitle,
    displayDescription: template.description,
    showEcosystemEyebrow: showEcosystem && Boolean(ecosystemName),
    ecosystemName,
    hasSummaryInsight,
    expandable,
    detailUrl,
  }
}
