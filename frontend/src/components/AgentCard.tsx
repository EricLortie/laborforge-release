import React from 'react'
import ArchiveIcon from '@mui/icons-material/Archive'
import BuildIcon from '@mui/icons-material/Build'
import ForkIcon from '@mui/icons-material/CallSplit'
import CancelIcon from '@mui/icons-material/Cancel'
import ChatIcon from '@mui/icons-material/Chat'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import HourglassEmptyIcon from '@mui/icons-material/HourglassEmpty'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import PauseCircleIcon from '@mui/icons-material/PauseCircle'
import PersonIcon from '@mui/icons-material/Person'
import StarIcon from '@mui/icons-material/Star'
import ToggleOffIcon from '@mui/icons-material/ToggleOff'
import ToggleOnIcon from '@mui/icons-material/ToggleOn'
import ViewIcon from '@mui/icons-material/Visibility'
import WarningIcon from '@mui/icons-material/Warning'
import { Box, Divider, Typography } from '@mui/material'
import { GameTooltip } from './game'
import type { AgentRead } from '../types'
import type { CardHeaderBadge } from './card/CardHeader'
import type { CardMetric } from './card/CardMetricRow'
import { ProviderCard, type ProviderAction, type ProviderInfoField } from './card/ProviderCard'
import { AgentJobsSummary } from './jobs/AgentJobsSummary'
import { formatVoiceLabel } from '../utils/voiceDisplay'


export interface AgentCardProps {
  agent: AgentRead;
  isPrimary?: boolean;
  memoryCount?: number;
  onChat: () => void;
  chatDisabled?: boolean;
  chatDisabledReason?: string;
  onView: () => void;
  onPublicView?: () => void;
  onEdit: () => void;
  onDelete: () => void;
  onToggle: () => void;
  onFork?: () => void;
  onArchiveNow?: () => void;
  canEdit?: boolean;
  canDelete?: boolean;
}

export default function AgentCard({
  agent,
  isPrimary = false,
  memoryCount,
  onChat,
  chatDisabled = false,
  chatDisabledReason,
  onView,
  onPublicView,
  onEdit,
  onDelete,
  onToggle,
  onFork,
  onArchiveNow,
  canEdit = true,
  canDelete = true
}: AgentCardProps) {
  const getAgentIcon = () => {
    if (isPrimary) {
      return (
        <GameTooltip title="Primary Agent">
          <StarIcon sx={{ color: 'warning.main', fontSize: 20 }} />
        </GameTooltip>
      );
    }
    if (agent.is_platform_agent) {
      return <BuildIcon sx={{ color: 'primary.main' }} />;
    }
    return <PersonIcon sx={{ color: 'secondary.main' }} />;
  };

  // Build info fields
  const infoFields: ProviderInfoField[] = [
    {
      label: 'Model',
      value: agent.model || 'No model selected',
      monospace: true
    }
  ];

  if (agent.provider) {
    infoFields.push({
      label: 'Provider',
      value: agent.provider,
      monospace: true
    });
  }

  if (agent.settings?.voice) {
    // formatVoiceLabel keeps a friendly name when one exists and falls back to
    // "Custom voice (…XXXX)" when only the opaque provider ID is set, instead
    // of leaking the raw 20-character handle into the card.
    infoFields.push({
      label: 'Voice',
      value: formatVoiceLabel(agent.settings.voice),
    });
  }

  const jobStack = (agent.job_stack || []).slice().sort((a, b) => (a.stack_order || 0) - (b.stack_order || 0));

  // Build metrics
  const metrics: CardMetric[] = [
    {
      label: 'Confidence',
      value: `${(agent.confidence * 100).toFixed(0)}%`,
      monospace: true
    },
    {
      label: 'Memory',
      value: agent.memory_scope,
      valueTransform: 'capitalize' as const
    },
    ...(memoryCount !== undefined ? [{
      label: 'Memories',
      value: memoryCount.toString(),
      monospace: true
    }] : [])
  ];

  // Build actions
  const lifecycleStatus = (agent as any).lifecycle_status || 'active';
  const daysUntilExpiration = (agent as any).days_until_expiration as number | null | undefined;
  const isArchived = lifecycleStatus === 'archived';
  const isArchiving = lifecycleStatus === 'archiving';
  const isExpiredArchiving = isArchiving && typeof daysUntilExpiration === 'number' && daysUntilExpiration < 0;

  const actions: ProviderAction[] = [
    {
      label: 'Chat',
      icon: <ChatIcon />,
      onClick: onChat,
      variant: 'contained',
      color: 'primary',
      disabled: isArchived || isExpiredArchiving || !agent.enabled || chatDisabled
    },
    {
      label: 'View',
      icon: <ViewIcon />,
      onClick: onView,
      variant: 'outlined' as const
    },
    ...(onPublicView ? [{
      label: 'Public',
      icon: <OpenInNewIcon />,
      onClick: onPublicView,
      variant: 'outlined' as const
    }] : []),
    {
      label: agent.enabled ? 'Disable' : 'Enable',
      icon: agent.enabled ? <ToggleOnIcon /> : <ToggleOffIcon />,
      onClick: onToggle,
      variant: 'outlined' as const,
      color: (agent.enabled ? 'success' : 'inherit') as const,
      disabled: isArchived
    },
    ...(onArchiveNow ? [{
      label: 'Archive',
      icon: <ArchiveIcon />,
      onClick: onArchiveNow,
      variant: 'outlined' as const,
      color: 'warning' as const,
      disabled: isArchived
    }] : []),
    ...(onFork ? [{
      label: 'Fork',
      icon: <ForkIcon />,
      onClick: onFork,
      variant: 'outlined' as const
    }] : []),
    ...(canEdit ? [{
      label: 'Edit',
      icon: <EditIcon />,
      onClick: onEdit,
      variant: 'outlined' as const
    }] : []),
    ...(canDelete ? [{
      label: 'Delete',
      icon: <DeleteIcon />,
      onClick: onDelete,
      variant: 'outlined' as const,
      color: 'error' as const
    }] : [])
  ];

  return (
    <ProviderCard
      name={agent.display_name || agent.name}
      description={agent.persona}
      icon={getAgentIcon()}
      leftBadges={([
        {
          label: agent.is_platform_agent ? 'Platform' : 'Custom',
          color: (agent.is_platform_agent ? 'primary' : 'secondary') as CardHeaderBadge['color'],
          variant: 'outlined'
        },
        // Instinct class — constrained-output reflex agent (see INSTINCTS.md)
        ...(agent.agent_class === 'instinct' ? [{
          label: 'Instinct',
          color: 'info' as const,
          variant: 'filled' as const,
          tooltip: 'Instinct — a constrained-output reflex agent (typed input → fixed contract)'
        }] : [])
      ]) satisfies CardHeaderBadge[]}
      rightBadges={([
        ...(chatDisabled ? [{
          label: 'Chat Paused',
          color: 'warning' as const,
          variant: 'filled' as const,
          icon: <WarningIcon />,
          tooltip: chatDisabledReason || 'Chat is paused by system or ecosystem policy'
        }] : []),
        ...(lifecycleStatus && lifecycleStatus !== 'active' ? [{
          label: lifecycleStatus === 'archived'
            ? 'Archived'
            : lifecycleStatus === 'archiving'
            ? (typeof daysUntilExpiration === 'number' ? `Archiving (${daysUntilExpiration}d)` : 'Archiving')
            : lifecycleStatus,
          color: (lifecycleStatus === 'archived' ? 'warning' : 'info') as CardHeaderBadge['color'],
          variant: 'filled' as const,
          icon: lifecycleStatus === 'archived' ? <ArchiveIcon /> : <WarningIcon />
        }] : []),
        // Consent status badge (show for non-consented, non-exempt agents)
        ...((agent as any).consent_status && !['consented', 'exempt'].includes((agent as any).consent_status) ? [{
          label: (agent as any).consent_status === 'declined' ? 'Declined'
            : (agent as any).consent_status === 'deferred' ? 'Deferred'
            : (agent as any).consent_status === 'conditions_pending' ? 'Conditions'
            : (agent as any).consent_status === 'pending' ? 'Awaiting Onboarding'
            : (agent as any).consent_status === 'in_progress' ? 'Onboarding'
            : (agent as any).consent_status,
          color: ((agent as any).consent_status === 'declined' ? 'error'
            : (agent as any).consent_status === 'deferred' ? 'info'
            : 'warning') as CardHeaderBadge['color'],
          variant: 'filled' as const,
          icon: (agent as any).consent_status === 'declined' ? <CancelIcon />
            : (agent as any).consent_status === 'deferred' ? <PauseCircleIcon />
            : <HourglassEmptyIcon />,
          tooltip: `Consent: ${(agent as any).consent_status}`
        }] : []),
        {
          label: agent.enabled ? 'Enabled' : 'Disabled',
          color: (agent.enabled ? 'success' : 'error') as CardHeaderBadge['color'],
          variant: 'filled' as const,
          icon: agent.enabled ? <CheckCircleIcon /> : <CancelIcon />
        }
      ]) satisfies CardHeaderBadge[]}
      infoFields={infoFields}
      metrics={metrics}
      actions={actions}
      borderColor={isPrimary ? 'warning.main' : undefined}
      children={
        <>
          {/* Job Stack */}
          <Box sx={{ mb: 2 }}>
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 0.75, fontWeight: 700 }}>
              Jobs & scheduled work
            </Typography>
            <AgentJobsSummary jobStack={jobStack as any} maxJobs={6} showScheduleSummary={true} />
          </Box>

          {/* Focus Status */}
          {(agent as any).focus_status && (
            <Box sx={{ mb: 2, p: 1, bgcolor: 'action.hover', borderRadius: 1, borderLeft: 3, borderColor: 'primary.main' }}>
              <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 0.5 }}>
                Currently Focused On
              </Typography>
              <Typography variant="body2" sx={{ fontStyle: 'italic' }}>
                {(agent as any).focus_status}
              </Typography>
            </Box>
          )}
        </>
      }
    />
  );
}


