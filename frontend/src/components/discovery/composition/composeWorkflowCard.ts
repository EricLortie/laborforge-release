import type { DiscoverWorkflow } from '../../../api/discover'
import type { CatalogCardCompositionBase } from './catalogCardTypes'
import type { DiscoveryCardComposeContext } from './types'

export interface ComposeWorkflowCardInput extends DiscoveryCardComposeContext {
  workflow: DiscoverWorkflow
}

export interface WorkflowCardComposition extends CatalogCardCompositionBase {
  categoryLabel: string | null
  complexityValue: number | null
  tags: string[]
  showCapabilityChips: boolean
}

export function composeWorkflowCard(input: ComposeWorkflowCardInput): WorkflowCardComposition {
  const { workflow, layoutMode } = input
  const complexityValue = workflow.complexity_rating ? Number(workflow.complexity_rating) : null
  const tags = workflow.tags ?? []
  const showCapabilityChips = Boolean(
    workflow.can_be_called_as_subworkflow ||
      workflow.runtime_limits?.timeout_seconds ||
      workflow.uses_restricted_nodes
  )

  return {
    navigation: {
      mode: 'link',
      to: `/discover/workflows/${workflow.slug}`,
      ariaLabel: `View workflow ${workflow.name}`,
    },
    cardFlags: {
      isSystem: workflow.is_system,
      isTemplate: workflow.is_template,
    },
    sections: [
      { key: 'tags', visible: tags.length > 0 },
      {
        key: 'capabilities',
        visible: showCapabilityChips,
        placeholderInGrid: layoutMode === 'grid',
        emptyLabel: 'No capability flags',
      },
      { key: 'stats', visible: true },
    ],
    bodyStats: [],
    showEngagementFooter: false,
    categoryLabel: workflow.workflow_category ?? null,
    complexityValue: complexityValue !== null && !isNaN(complexityValue) ? complexityValue : null,
    tags,
    showCapabilityChips,
  }
}
