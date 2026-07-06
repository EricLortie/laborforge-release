import React from 'react'
import EcosystemIcon from '@mui/icons-material/Business'
import InstalledIcon from '@mui/icons-material/CheckCircle'
import InstallIcon from '@mui/icons-material/Download'
import SystemIcon from '@mui/icons-material/Lock'
import PublishIcon from '@mui/icons-material/Publish'
import NotInstalledIcon from '@mui/icons-material/RadioButtonUnchecked'

import type { JobTemplateRead } from '../../types/jobs'
import { summarizeMcp, summarizeToolPolicy } from '../../utils/jobsDisplay'
import { ProviderCard } from '../card/ProviderCard'
import { GameTooltip } from '../game'

export interface JobCardProps {
  job: JobTemplateRead
  installed: boolean
  installId?: number
  onInstall?: () => void
  onConfigureTemplate?: () => void
  onConfigureInstall?: () => void
  onUninstall?: () => void
  onPublish?: () => void
  canPublish?: boolean
  canConfigureTemplate?: boolean
  canConfigureInstall?: boolean
  canUninstall?: boolean
  loading?: boolean
}

export default function JobCard({
  job,
  installed,
  installId,
  onInstall,
  onConfigureTemplate,
  onConfigureInstall,
  onUninstall,
  onPublish,
  canPublish = false,
  canConfigureTemplate = false,
  canConfigureInstall = false,
  canUninstall = false,
  loading = false,
}: JobCardProps) {
  const isSystemOwned = job.owner_ecosystem_id === null
  const mcp = summarizeMcp(job)
  const toolPolicy = summarizeToolPolicy(job)

  const mcpSummary =
    mcp.total === 0
      ? 'None'
      : mcp.labels.length <= 3
      ? mcp.labels.join(', ')
      : `${mcp.labels.slice(0, 3).join(', ')} +${mcp.labels.length - 3} more`

  const toolPolicySummaryParts = [
    `fallback: ${toolPolicy.fallbackToAll ? 'all' : 'strict'}`,
    `include: ${toolPolicy.includeCount}`,
    `exclude: ${toolPolicy.excludeCount}`,
    ...(toolPolicy.maxTools != null ? [`max: ${toolPolicy.maxTools}`] : []),
  ]
  const toolPolicySummary = toolPolicySummaryParts.join(' • ')

  const leftBadges = [
    {
      label: isSystemOwned ? 'Platform' : 'Ecosystem',
      color: isSystemOwned ? ('primary' as const) : ('default' as const),
      variant: 'outlined' as const,
      icon: isSystemOwned ? (
        <GameTooltip title="Platform-authored job template">
          <SystemIcon sx={{ fontSize: 16 }} />
        </GameTooltip>
      ) : (
        <GameTooltip title="Ecosystem-owned job template">
          <EcosystemIcon sx={{ fontSize: 16 }} />
        </GameTooltip>
      ),
    },
  ]

  const rightBadges = [
    {
      label: installed ? 'Installed' : 'Not installed',
      color: installed ? ('success' as const) : ('default' as const),
      variant: installed ? ('filled' as const) : ('outlined' as const),
      icon: installed ? <InstalledIcon sx={{ fontSize: 16 }} /> : <NotInstalledIcon sx={{ fontSize: 16 }} />,
    },
  ]

  const actions = []
  if (!installed && onInstall) {
    actions.push({
      label: 'Install',
      icon: <InstallIcon />,
      onClick: onInstall,
      color: 'primary' as const,
      variant: 'contained' as const,
      loading,
    })
  }
  if (canConfigureTemplate && onConfigureTemplate) {
    actions.push({
      label: 'Configure',
      onClick: onConfigureTemplate,
      color: 'primary' as const,
      variant: 'outlined' as const,
      loading,
    })
  }
  if (installed && installId && canConfigureInstall && onConfigureInstall) {
    actions.push({
      label: 'Install settings',
      onClick: onConfigureInstall,
      color: 'primary' as const,
      variant: 'outlined' as const,
      loading,
    })
  }
  if (installed && installId && canUninstall && onUninstall) {
    actions.push({
      label: 'Uninstall',
      onClick: onUninstall,
      color: 'error' as const,
      variant: 'outlined' as const,
      loading,
    })
  }
  if (canPublish && onPublish) {
    actions.push({
      label: 'Publish',
      icon: <PublishIcon />,
      onClick: onPublish,
      color: 'primary' as const,
      variant: 'outlined' as const,
      loading,
    })
  }

  return (
    <ProviderCard
      name={job.display_name}
      description={job.description || 'No description'}
      leftBadges={leftBadges}
      rightBadges={rightBadges}
      infoFields={[
        { label: 'Slug', value: job.slug, monospace: true },
        { label: 'Visibility', value: job.visibility, monospace: true },
        { label: 'Assignability', value: job.assignability, monospace: true },
        { label: 'MCP surfaces', value: mcpSummary, monospace: true },
        { label: 'Tool policy', value: toolPolicySummary, monospace: true },
        { label: 'Scheduled work', value: `${(job.scheduled_tasks || []).length}`, monospace: true },
        ...(job.latest_release?.version
          ? [{ label: 'Latest version', value: job.latest_release.version, monospace: true }]
          : []),
      ]}
      capabilities={
        [
          ...(job.category ? [{ label: job.category }] : []),
          ...(mcp.required > 0 ? [{ label: `mcp_required:${mcp.required}` }] : []),
          ...(toolPolicy.includeCount > 0 ? [{ label: `tools_include:${toolPolicy.includeCount}` }] : []),
          ...(toolPolicy.excludeCount > 0 ? [{ label: `tools_exclude:${toolPolicy.excludeCount}` }] : []),
        ] as Array<{ label: string }>
      }
      capabilitiesLabel="Tags & policy"
      actions={actions}
      outlined
      elevation={0}
    />
  )
}

