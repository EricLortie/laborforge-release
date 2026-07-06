import React from 'react'
import HealthyIcon from '@mui/icons-material/CheckCircle'
import UnhealthyIcon from '@mui/icons-material/Error'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import RefreshIcon from '@mui/icons-material/Refresh'
import DegradedIcon from '@mui/icons-material/Warning'
import {
  Alert,
  AlertTitle,
  Box,
  Card,
  CardContent,
  Collapse,
  IconButton,
  LinearProgress,
  Skeleton,
  Stack,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import { GameChip, GameTooltip } from '../game'
/**
 * LLM Health Panel
 *
 * Displays the health status of LLM providers, including circuit breaker states
 * and health scores. Shows warnings when providers are degraded or unavailable.
 */

interface CircuitBreakerStatus {
  provider: string;
  model: string | null;
  state: string;
  failure_count: number;
  consecutive_failures: number;
  last_failure_at: string | null;
  opened_at: string | null;
  last_error_type: string | null;
  last_error_message: string | null;
  recovery_timeout_seconds: number;
  can_attempt_recovery: boolean;
}

interface ProviderHealthScore {
  provider: string;
  model: string | null;
  score: number;
  success_rate: number;
  error_rate: number;
  avg_latency_ms: number | null;
  circuit_state: string;
  is_healthy: boolean;
  total_calls_in_window: number;
}

interface LLMHealthSummary {
  overall_status: 'healthy' | 'degraded' | 'unhealthy';
  total_providers_tracked: number;
  healthy_count: number;
  degraded_count: number;
  unhealthy_count: number;
  open_circuits: CircuitBreakerStatus[];
  health_scores: ProviderHealthScore[];
  last_checked: string;
}

interface LLMHealthPanelProps {
  /** Compact mode for sidebar/widget display */
  compact?: boolean;
  /** Polling interval in ms (default: 30000) */
  pollInterval?: number;
}

function getStatusIcon(status: string) {
  switch (status) {
    case 'healthy':
      return <HealthyIcon sx={{ color: 'success.main' }} />;
    case 'degraded':
      return <DegradedIcon sx={{ color: 'warning.main' }} />;
    case 'unhealthy':
      return <UnhealthyIcon sx={{ color: 'error.main' }} />;
    default:
      return <HealthyIcon sx={{ color: 'grey.500' }} />;
  }
}

function getStatusColor(status: string): 'success' | 'warning' | 'error' | 'default' {
  switch (status) {
    case 'healthy':
      return 'success';
    case 'degraded':
      return 'warning';
    case 'unhealthy':
      return 'error';
    default:
      return 'default';
  }
}

function formatTimeAgo(isoString: string | null): string {
  if (!isoString) return 'N/A';
  const date = new Date(isoString);
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffSec = Math.floor(diffMs / 1000);

  if (diffSec < 60) return `${diffSec}s ago`;
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  return `${Math.floor(diffHr / 24)}d ago`;
}

export const LLMHealthPanel: React.FC<LLMHealthPanelProps> = ({
  compact = false,
  pollInterval = 30000
}) => {
  const [expanded, setExpanded] = React.useState(!compact);
  const queryClient = useQueryClient();

  const { data, isLoading, error, refetch } = useQuery<LLMHealthSummary>({
    queryKey: ['llm-health'],
    queryFn: async () => {
      const response = await api.get('/api/monitoring/llm-health');
      return response.data;
    },
    refetchInterval: pollInterval,
    staleTime: 10000,
  });

  const resetCircuitMutation = useMutation({
    mutationFn: async ({ provider, model }: { provider: string; model?: string }) => {
      const response = await api.post(`/api/monitoring/llm-health/circuits/${provider}/reset`, null, {
        params: model ? { model } : undefined
      });
      return response.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['llm-health'] });
    }
  });

  if (isLoading) {
    return (
      <Card sx={{ height: '100%', minHeight: compact ? 100 : 200 }}>
        <CardContent>
          <Skeleton variant="text" width="60%" />
          <Skeleton variant="rectangular" height={compact ? 40 : 80} sx={{ mt: 1 }} />
        </CardContent>
      </Card>
    );
  }

  if (error) {
    return (
      <Card sx={{ height: '100%' }}>
        <CardContent>
          <Typography color="error">Failed to load LLM health</Typography>
        </CardContent>
      </Card>
    );
  }

  if (!data) {
    return null;
  }

  const hasIssues = data.overall_status !== 'healthy';

  return (
    <Card
      sx={{
        height: '100%',
        borderLeft: hasIssues ? 4 : 0,
        borderColor: hasIssues
          ? (data.overall_status === 'unhealthy' ? 'error.main' : 'warning.main')
          : undefined
      }}
    >
      <CardContent sx={{ pb: compact ? 1 : 2, '&:last-child': { pb: compact ? 1 : 2 } }}>
        {/* Header */}
        <Box display="flex" alignItems="center" justifyContent="space-between" mb={1}>
          <Box display="flex" alignItems="center" gap={1}>
            {getStatusIcon(data.overall_status)}
            <Typography variant={compact ? 'subtitle2' : 'h6'} fontWeight={600}>
              LLM Providers
            </Typography>
            <GameChip
              label={data.overall_status.toUpperCase()}
              color={getStatusColor(data.overall_status)}
              size="small"
              sx={{ fontWeight: 600 }}
            />
          </Box>
          <Box display="flex" alignItems="center" gap={0.5}>
            <GameTooltip title="Refresh">
              <IconButton size="small" onClick={() => refetch()}>
                <RefreshIcon fontSize="small" />
              </IconButton>
            </GameTooltip>
            {!compact && data.open_circuits.length > 0 && (
              <IconButton size="small" onClick={() => setExpanded(!expanded)}>
                {expanded ? <ExpandLessIcon /> : <ExpandMoreIcon />}
              </IconButton>
            )}
          </Box>
        </Box>

        {/* Summary Stats */}
        {!compact && (
          <Stack direction="row" spacing={2} mb={2}>
            <Box>
              <Typography variant="caption" color="text.secondary">Tracked</Typography>
              <Typography variant="body2" fontWeight={600}>
                {data.total_providers_tracked}
              </Typography>
            </Box>
            <Box>
              <Typography variant="caption" color="text.secondary">Healthy</Typography>
              <Typography variant="body2" fontWeight={600} color="success.main">
                {data.healthy_count}
              </Typography>
            </Box>
            {data.degraded_count > 0 && (
              <Box>
                <Typography variant="caption" color="text.secondary">Degraded</Typography>
                <Typography variant="body2" fontWeight={600} color="warning.main">
                  {data.degraded_count}
                </Typography>
              </Box>
            )}
            {data.unhealthy_count > 0 && (
              <Box>
                <Typography variant="caption" color="text.secondary">Unhealthy</Typography>
                <Typography variant="body2" fontWeight={600} color="error.main">
                  {data.unhealthy_count}
                </Typography>
              </Box>
            )}
          </Stack>
        )}

        {/* Open Circuits Alert */}
        {data.open_circuits.length > 0 && (
          <Alert
            severity={data.overall_status === 'unhealthy' ? 'error' : 'warning'}
            sx={{ mb: compact ? 1 : 2 }}
          >
            <AlertTitle sx={{ fontWeight: 600, mb: 0 }}>
              {data.open_circuits.length} Circuit{data.open_circuits.length > 1 ? 's' : ''} Open
            </AlertTitle>
            {!compact && (
              <Typography variant="body2">
                Background tasks using these providers will fail until recovery.
              </Typography>
            )}
          </Alert>
        )}

        {/* Circuit Details (expandable) */}
        {!compact && (
          <Collapse in={expanded && data.open_circuits.length > 0}>
            <Stack spacing={1}>
              {data.open_circuits.map((circuit, idx) => (
                <Box
                  key={`${circuit.provider}-${circuit.model}-${idx}`}
                  sx={{
                    p: 1.5,
                    bgcolor: 'action.hover',
                    borderRadius: 1,
                    border: '1px solid',
                    borderColor: 'divider'
                  }}
                >
                  <Box display="flex" justifyContent="space-between" alignItems="center" mb={1}>
                    <Box>
                      <Typography variant="subtitle2" fontWeight={600}>
                        {circuit.provider}
                        {circuit.model && (
                          <Typography component="span" variant="body2" color="text.secondary" ml={1}>
                            / {circuit.model}
                          </Typography>
                        )}
                      </Typography>
                    </Box>
                    <GameChip
                      label={circuit.state.toUpperCase()}
                      color={circuit.state === 'open' ? 'error' : 'warning'}
                      size="small"
                    />
                  </Box>

                  <Stack direction="row" spacing={2} flexWrap="wrap">
                    <Box>
                      <Typography variant="caption" color="text.secondary">Failures</Typography>
                      <Typography variant="body2">{circuit.failure_count}</Typography>
                    </Box>
                    <Box>
                      <Typography variant="caption" color="text.secondary">Last Error</Typography>
                      <Typography variant="body2">
                        {circuit.last_error_type || 'Unknown'}
                      </Typography>
                    </Box>
                    <Box>
                      <Typography variant="caption" color="text.secondary">Opened</Typography>
                      <Typography variant="body2">
                        {formatTimeAgo(circuit.opened_at)}
                      </Typography>
                    </Box>
                  </Stack>

                  {circuit.last_error_message && (
                    <Typography
                      variant="caption"
                      color="error.main"
                      sx={{
                        display: 'block',
                        mt: 1,
                        fontFamily: 'monospace',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap'
                      }}
                    >
                      {circuit.last_error_message}
                    </Typography>
                  )}
                </Box>
              ))}
            </Stack>
          </Collapse>
        )}

        {/* Health Scores Summary */}
        {!compact && data.health_scores.length > 0 && data.open_circuits.length === 0 && (
          <Box mt={2}>
            <Typography variant="caption" color="text.secondary" sx={{ mb: 1, display: 'block' }}>
              Provider Health (last 60 min)
            </Typography>
            <Stack spacing={1}>
              {data.health_scores.slice(0, 5).map((score, idx) => (
                <Box key={`${score.provider}-${score.model}-${idx}`}>
                  <Box display="flex" justifyContent="space-between" alignItems="center">
                    <Typography variant="body2">
                      {score.provider}
                      {score.model && <span style={{ opacity: 0.7 }}> / {score.model}</span>}
                    </Typography>
                    <Typography variant="body2" fontWeight={600}>
                      {Math.round(score.score * 100)}%
                    </Typography>
                  </Box>
                  <LinearProgress
                    variant="determinate"
                    value={score.score * 100}
                    color={score.score >= 0.9 ? 'success' : score.score >= 0.7 ? 'warning' : 'error'}
                    sx={{ height: 4, borderRadius: 2 }}
                  />
                </Box>
              ))}
            </Stack>
          </Box>
        )}

        {/* Last Updated */}
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1, textAlign: 'right' }}>
          Updated {formatTimeAgo(data.last_checked)}
        </Typography>
      </CardContent>
    </Card>
  );
};

export default LLMHealthPanel;
