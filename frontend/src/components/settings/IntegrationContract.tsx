import React from 'react';
import {
  Alert,
  Box,
  Button,
  Paper,
  Stack,
  Typography
} from '@mui/material';
import { useNavigate } from 'react-router-dom';
import { GameChip } from '../game'

export type IntegrationReadiness =
  | 'cataloged'
  | 'configured'
  | 'connected'
  | 'verified'
  | 'bound'
  | 'degraded';

export interface IntegrationLifecycleSummary {
  catalogCount?: number;
  configuredCount?: number;
  connectedCount?: number;
  verifiedCount?: number;
  boundCount?: number;
  degradedCount?: number;
}

export interface IntegrationWatchSummary {
  total?: number;
  watching?: number;
  degraded?: number;
  paused?: number;
  push?: number;
  poll?: number;
  hybrid?: number;
}

export interface IntegrationSurfaceHeaderProps {
  title: string;
  description: string;
  readiness: IntegrationReadiness;
  lifecycle?: IntegrationLifecycleSummary;
  connectionModel: string;
  verificationModel: string;
  agentHandoff: string;
  warning?: string;
  note?: string;
  watchSummary?: IntegrationWatchSummary;
  hubPath?: string;
  agentsPath?: string;
}

export interface IntegrationProviderType {
  type?: string;
  provider_name?: string;
  name?: string;
  display_name?: string;
  description?: string;
  available?: boolean;
  oauth_required?: boolean;
  capabilities?: Record<string, any>;
}

export const INTEGRATION_READINESS_ORDER: IntegrationReadiness[] = [
  'cataloged',
  'configured',
  'connected',
  'verified',
  'bound',
  'degraded',
];

export function coerceAvailableProviderTypes(
  response: IntegrationProviderType[] | { providers?: IntegrationProviderType[] } | undefined,
): IntegrationProviderType[] {
  if (Array.isArray(response)) {
    return response;
  }
  return response?.providers ?? [];
}

export function getIntegrationReadiness({
  catalogCount = 0,
  configuredCount = 0,
  connectedCount = 0,
  verifiedCount = 0,
  boundCount = 0,
  degradedCount = 0,
}: IntegrationLifecycleSummary): IntegrationReadiness {
  if (degradedCount > 0) {
    return 'degraded';
  }
  if (boundCount > 0) {
    return 'bound';
  }
  if (verifiedCount > 0) {
    return 'verified';
  }
  if (connectedCount > 0) {
    return 'connected';
  }
  if (configuredCount > 0) {
    return 'configured';
  }
  if (catalogCount > 0) {
    return 'cataloged';
  }
  return 'cataloged';
}

export function getIntegrationReadinessColor(
  readiness: IntegrationReadiness,
): 'default' | 'primary' | 'success' | 'info' | 'warning' | 'error' {
  switch (readiness) {
    case 'bound':
      return 'success';
    case 'verified':
      return 'success';
    case 'connected':
      return 'primary';
    case 'configured':
      return 'info';
    case 'cataloged':
      return 'default';
    case 'degraded':
      return 'warning';
    default:
      return 'default';
  }
}

export function getIntegrationReadinessLabel(readiness: IntegrationReadiness) {
  switch (readiness) {
    case 'cataloged':
      return 'Cataloged';
    case 'configured':
      return 'Configured';
    case 'connected':
      return 'Connected';
    case 'verified':
      return 'Verified';
    case 'bound':
      return 'Bound';
    case 'degraded':
      return 'Degraded';
    default:
      return readiness;
  }
}

export function IntegrationReadinessChip({ readiness }: { readiness: IntegrationReadiness }) {
  return (
    <GameChip
      size="small"
      color={getIntegrationReadinessColor(readiness)}
      label={getIntegrationReadinessLabel(readiness)}
      variant={readiness === 'cataloged' ? 'outlined' : 'filled'}
    />
  );
}

export function IntegrationLifecycleLegend() {
  return (
    <Paper variant="outlined" sx={{ p: 2.5, mb: 3 }}>
      <Typography component="h3" variant="h6" sx={{ mb: 1 }}>
        Canonical Integration Lifecycle
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Every integration surface should map to the same operator mental model:
        catalog, configure, connect, verify, bind, and use.
      </Typography>
      <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
        {INTEGRATION_READINESS_ORDER.map((stage) => (
          <IntegrationReadinessChip key={stage} readiness={stage} />
        ))}
      </Stack>
    </Paper>
  );
}

function LifecycleMetricChip({ label, value }: { label: string; value?: number }) {
  if (value === undefined) {
    return null;
  }

  return (
    <GameChip
      size="small"
      variant="outlined"
      label={`${label}: ${value}`}
      sx={{ borderColor: 'divider' }}
    />
  );
}

function WatchMetricChip({ label, value }: { label: string; value?: number }) {
  if (value === undefined) {
    return null;
  }

  return (
    <GameChip
      size="small"
      variant="outlined"
      color={label === 'Degraded' ? 'warning' : label === 'Watching' ? 'success' : 'default'}
      label={`${label}: ${value}`}
      sx={{ borderColor: 'divider' }}
    />
  );
}

export function IntegrationSurfaceHeader({
  title,
  description,
  readiness,
  lifecycle,
  connectionModel,
  verificationModel,
  agentHandoff,
  warning,
  note,
  watchSummary,
  hubPath,
  agentsPath,
}: IntegrationSurfaceHeaderProps) {
  const navigate = useNavigate();

  return (
    <Paper variant="outlined" sx={{ p: 2.5, mb: 3 }}>
      <Stack
        direction={{ xs: 'column', md: 'row' }}
        spacing={2}
        justifyContent="space-between"
        alignItems={{ xs: 'flex-start', md: 'flex-start' }}
      >
        <Box sx={{ minWidth: 0 }}>
          <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1 }}>
            <Typography variant="h5">{title}</Typography>
            <IntegrationReadinessChip readiness={readiness} />
          </Stack>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
            {description}
          </Typography>
          <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" sx={{ mb: warning || note ? 1.5 : 0 }}>
            <LifecycleMetricChip label="Cataloged" value={lifecycle?.catalogCount} />
            <LifecycleMetricChip label="Configured" value={lifecycle?.configuredCount} />
            <LifecycleMetricChip label="Connected" value={lifecycle?.connectedCount} />
            <LifecycleMetricChip label="Verified" value={lifecycle?.verifiedCount} />
            <LifecycleMetricChip label="Bound" value={lifecycle?.boundCount} />
            <WatchMetricChip label="Watching" value={watchSummary?.watching} />
            <WatchMetricChip label="Degraded" value={watchSummary?.degraded} />
            <WatchMetricChip label="Paused" value={watchSummary?.paused} />
          </Stack>
        </Box>

        {(hubPath || agentsPath) && (
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1}>
            {hubPath && (
              <Button variant="outlined" onClick={() => navigate(hubPath)}>
                Integration Hub
              </Button>
            )}
            {agentsPath && (
              <Button variant="outlined" onClick={() => navigate(agentsPath)}>
                Agent Bindings
              </Button>
            )}
          </Stack>
        )}
      </Stack>

      <Box sx={{ mt: 2, display: 'grid', gap: 1 }}>
        <Typography variant="body2">
          <strong>Connection model:</strong> {connectionModel}
        </Typography>
        <Typography variant="body2">
          <strong>Verification contract:</strong> {verificationModel}
        </Typography>
        <Typography variant="body2">
          <strong>Agent handoff:</strong> {agentHandoff}
        </Typography>
        {watchSummary && (
          <Typography variant="body2">
            <strong>Watch model:</strong> {watchSummary.total ?? 0} total, {watchSummary.push ?? 0} push, {watchSummary.hybrid ?? 0} hybrid, {watchSummary.poll ?? 0} poll.
          </Typography>
        )}
      </Box>

      {warning && (
        <Alert severity="warning" sx={{ mt: 2 }}>
          {warning}
        </Alert>
      )}

      {note && (
        <Alert severity="info" sx={{ mt: 2 }}>
          {note}
        </Alert>
      )}
    </Paper>
  );
}
