import React, { useEffect, useState } from 'react'
import BatteryIcon from '@mui/icons-material/BatteryChargingFull'
import CheckIcon from '@mui/icons-material/CheckCircle'
import ErrorIcon from '@mui/icons-material/Error'
import RefreshIcon from '@mui/icons-material/Refresh'
import ScheduleIcon from '@mui/icons-material/Schedule'
import TrendingDownIcon from '@mui/icons-material/TrendingDown'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Box,
  Card,
  CardContent,
  Divider,
  IconButton,
  LinearProgress,
  Skeleton,
  Stack,
  Typography,
  useTheme
} from '@mui/material'
import { api } from '../../api'
import { GameChip, GameTooltip } from '../game'

interface AgentQuota {
  agent_id: number;
  agent_name: string;
  current_action_points: number;
  max_action_points: number;
  regeneration_rate: number;
  usage_percent: number;
  estimated_actions_remaining: number;
  quota_exhausted: boolean;
  suspended: boolean;
  last_regeneration?: string;
  quota_profile?: string;
}

interface CapabilityHintsSummary {
  active: boolean;
  impact_level: 'none' | 'soft' | 'elevated' | 'hard';
  capability_hints: string[];
  display: {
    title: string;
    message: string;
  };
}

interface QuotaStatusWidgetProps {
  ecosystemId: number;
  agentId?: number; // If provided, show single agent. Otherwise aggregate.
  onQuotaWarning?: (agentId: number, usagePercent: number) => void;
}

export const QuotaStatusWidget: React.FC<QuotaStatusWidgetProps> = ({
  ecosystemId,
  agentId,
  onQuotaWarning
}) => {
  const theme = useTheme();
  const [quotas, setQuotas] = useState<AgentQuota[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [nextRefresh, setNextRefresh] = useState<number>(60); // Seconds
  const [capabilitySummary, setCapabilitySummary] = useState<CapabilityHintsSummary | null>(null);

  // Fetch quota data
  const fetchQuotas = async () => {
    try {
      setError(null);
      
      const endpoint = agentId 
        ? `/api/resource-management/quotas/${agentId}`
        : '/api/resource-management/quotas';
      
      const response = await api.get(endpoint, {
        headers: { 'X-Ecosystem-ID': ecosystemId.toString() }
      });
      const capabilityResponse = await api.get('/api/notices/capability-hints', {
        headers: { 'X-Ecosystem-ID': ecosystemId.toString() }
      });
      
      const data = agentId ? [response.data] : response.data;
      setQuotas(data);
      setCapabilitySummary(capabilityResponse.data);
      
      // Check for warnings
      data.forEach((quota: AgentQuota) => {
        if (quota.usage_percent > 80 && onQuotaWarning) {
          onQuotaWarning(quota.agent_id, quota.usage_percent);
        }
      });
    } catch (err) {
      setError('Failed to load quota data');
      console.error('QuotaStatusWidget error:', err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchQuotas();
    
    // Refresh every 60 seconds
    const interval = setInterval(fetchQuotas, 60000);
    
    // Countdown timer
    const countdown = setInterval(() => {
      setNextRefresh(prev => prev <= 1 ? 60 : prev - 1);
    }, 1000);
    
    return () => {
      clearInterval(interval);
      clearInterval(countdown);
    };
  }, [ecosystemId, agentId]);

  // Calculate aggregate stats
  const getAggregateStats = () => {
    if (quotas.length === 0) return null;

    const toFiniteNumber = (v: any): number => {
      const n = Number(v);
      return Number.isFinite(n) ? n : 0;
    };

    const totalPoints = quotas.reduce((sum, q) => sum + toFiniteNumber(q.current_action_points), 0);
    const maxPoints = quotas.reduce((sum, q) => sum + toFiniteNumber(q.max_action_points), 0);
    const usageValues = quotas.map((q) => Number(q.usage_percent)).filter((n) => Number.isFinite(n));
    const avgUsage = usageValues.length > 0 ? usageValues.reduce((sum, n) => sum + n, 0) / usageValues.length : 0;
    const exhaustedCount = quotas.filter(q => q.quota_exhausted).length;
    const suspendedCount = quotas.filter(q => q.suspended).length;
    const warningCount = quotas.filter(q => q.usage_percent > 80 && !q.quota_exhausted).length;
    
    return {
      totalPoints,
      maxPoints,
      avgUsage,
      exhaustedCount,
      suspendedCount,
      warningCount,
      healthyCount: quotas.length - exhaustedCount - suspendedCount - warningCount
    };
  };

  // Get status color and icon
  const getStatusInfo = (usagePercent: number, exhausted: boolean, suspended: boolean) => {
    if (suspended) {
      return {
        color: theme.palette.error.main,
        bgColor: 'var(--game-danger-glow)',
        icon: <ErrorIcon />,
        label: 'Suspended',
        severity: 'error' as const
      };
    }
    if (exhausted) {
      return {
        color: theme.palette.error.main,
        bgColor: 'var(--game-danger-glow)',
        icon: <ErrorIcon />,
        label: 'Exhausted',
        severity: 'error' as const
      };
    }
    if (usagePercent > 80) {
      return {
        color: theme.palette.warning.main,
        bgColor: 'var(--game-warning-glow)',
        icon: <WarningIcon />,
        label: 'Low',
        severity: 'warning' as const
      };
    }
    return {
      color: 'var(--game-success)',
      bgColor: 'var(--game-success-glow)',
      icon: <CheckIcon />,
      label: 'OK',
      severity: 'success' as const
    };
  };

  // Format time until regeneration
  const formatTimeUntilRegen = () => {
    const minutes = Math.ceil(nextRefresh / 60);
    return `${minutes}m`;
  };

  if (loading) {
    return (
      <Card sx={{ height: '100%' }}>
        <CardContent>
          <Skeleton variant="text" width="60%" height={24} />
          <Skeleton variant="rectangular" height={10} sx={{ mt: 2, borderRadius: 1 }} />
          <Box sx={{ display: 'flex', gap: 1, mt: 2 }}>
            <Skeleton variant="rounded" width={50} height={20} />
            <Skeleton variant="rounded" width={70} height={20} />
          </Box>
        </CardContent>
      </Card>
    );
  }

  if (error) {
    return (
      <Card sx={{ height: '100%' }}>
        <CardContent sx={{ py: 2 }}>
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <BatteryIcon sx={{ color: 'text.disabled', fontSize: 20 }} />
              <Typography variant="body2" color="text.secondary">Quota Status</Typography>
            </Box>
            <GameTooltip title="Retry">
              <IconButton size="small" onClick={fetchQuotas}>
                <RefreshIcon fontSize="small" />
              </IconButton>
            </GameTooltip>
          </Box>
          <Typography variant="caption" color="text.disabled" sx={{ mt: 1, display: 'block' }}>
            Unable to load
          </Typography>
        </CardContent>
      </Card>
    );
  }

  const stats = getAggregateStats();
  const showSingleAgent = agentId && quotas.length === 1;
  const singleQuota = showSingleAgent ? quotas[0] : null;

  return (
    <Card sx={{ height: '100%', minHeight: 280 }}>
      <CardContent>
        {/* Header */}
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <BatteryIcon sx={{ color: 'primary.main' }} />
            <Typography variant="h6" sx={{ fontWeight: 600 }}>
              {showSingleAgent ? 'Action Points' : 'Quota Status'}
            </Typography>
          </Box>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
            <GameTooltip title={`Auto-refresh in ${nextRefresh}s`}>
              <GameChip
                size="small"
                icon={<ScheduleIcon sx={{ fontSize: 14 }} />}
                label={formatTimeUntilRegen()}
                variant="outlined"
                sx={{ fontSize: 11 }}
              />
            </GameTooltip>
            <GameTooltip title="Refresh now">
              <IconButton size="small" onClick={fetchQuotas}>
                <RefreshIcon fontSize="small" />
              </IconButton>
            </GameTooltip>
          </Box>
        </Box>

        {capabilitySummary?.active && (
          <Box
            sx={{
              mb: 2,
              p: 1.5,
              borderRadius: 1,
              bgcolor: capabilitySummary.impact_level === 'hard' ? 'error.light' : 'warning.light',
              color: capabilitySummary.impact_level === 'hard' ? 'error.contrastText' : 'warning.contrastText'
            }}
          >
            <Typography variant="subtitle2" sx={{ fontWeight: 600 }}>
              {capabilitySummary.display.title}
            </Typography>
            <Typography variant="caption" sx={{ display: 'block', mt: 0.5 }}>
              {capabilitySummary.display.message}
            </Typography>
          </Box>
        )}

        {/* Single Agent View */}
        {showSingleAgent && singleQuota && (
          <>
            {/* Points Progress */}
            <Box sx={{ mb: 3 }}>
              <Box sx={{ display: 'flex', justifyContent: 'space-between', mb: 0.5 }}>
                <Typography variant="body2" color="text.secondary">
                  Available Points
                </Typography>
                <Typography variant="body2" fontWeight={600}>
                  {singleQuota.current_action_points} / {singleQuota.max_action_points}
                </Typography>
              </Box>
              <LinearProgress
                variant="determinate"
                value={100 - singleQuota.usage_percent}
                sx={{
                  height: 10,
                  borderRadius: 5,
                  bgcolor: 'var(--game-surface-light)',
                  '& .MuiLinearProgress-bar': {
                    borderRadius: 5,
                    bgcolor: getStatusInfo(
                      singleQuota.usage_percent,
                      singleQuota.quota_exhausted,
                      singleQuota.suspended
                    ).color
                  }
                }}
              />
            </Box>

            {/* Status Chip */}
            <Box sx={{ display: 'flex', gap: 1, mb: 2 }}>
              <GameChip
                size="small"
                icon={getStatusInfo(
                  singleQuota.usage_percent,
                  singleQuota.quota_exhausted,
                  singleQuota.suspended
                ).icon}
                label={getStatusInfo(
                  singleQuota.usage_percent,
                  singleQuota.quota_exhausted,
                  singleQuota.suspended
                ).label}
                color={getStatusInfo(
                  singleQuota.usage_percent,
                  singleQuota.quota_exhausted,
                  singleQuota.suspended
                ).severity}
                variant="outlined"
              />
              <GameChip
                size="small"
                icon={<TrendingDownIcon sx={{ fontSize: 14 }} />}
                label={`~${singleQuota.estimated_actions_remaining} actions left`}
                variant="outlined"
                sx={{ fontSize: 11 }}
              />
            </Box>

            {/* Regeneration Info */}
            <Typography variant="body2" color="text.secondary">
              Regenerates {singleQuota.regeneration_rate} points/hour
            </Typography>
          </>
        )}

        {/* Aggregate View */}
        {!showSingleAgent && stats && (
          <>
            {/* Overall Points */}
            <Box sx={{ mb: 3 }}>
              <Box sx={{ display: 'flex', justifyContent: 'space-between', mb: 0.5 }}>
                <Typography variant="body2" color="text.secondary">
                  Total Points ({quotas.length} agents)
                </Typography>
                <Typography variant="body2" fontWeight={600}>
                  {stats.totalPoints.toLocaleString()} / {stats.maxPoints.toLocaleString()}
                </Typography>
              </Box>
              <LinearProgress
                variant="determinate"
                value={(stats.totalPoints / Math.max(stats.maxPoints, 1)) * 100}
                sx={{
                  height: 10,
                  borderRadius: 5,
                  bgcolor: 'var(--game-surface-light)',
                  '& .MuiLinearProgress-bar': {
                    borderRadius: 5,
                    bgcolor: stats.exhaustedCount > 0 
                      ? theme.palette.error.main 
                      : stats.warningCount > 0 
                        ? theme.palette.warning.main 
                        : theme.palette.success.main
                  }
                }}
              />
            </Box>

            {/* Status Summary */}
            <Divider sx={{ my: 2 }} />
            <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
              {stats.healthyCount > 0 && (
                <GameTooltip title={`${stats.healthyCount} agents with sufficient quota`}>
                  <GameChip
                    size="small"
                    icon={<CheckIcon sx={{ fontSize: 14 }} />}
                    label={`${stats.healthyCount} OK`}
                    color="success"
                    variant="outlined"
                    sx={{ fontSize: 11 }}
                  />
                </GameTooltip>
              )}
              {stats.warningCount > 0 && (
                <GameTooltip title={`${stats.warningCount} agents running low (>80% used)`}>
                  <GameChip
                    size="small"
                    icon={<WarningIcon sx={{ fontSize: 14 }} />}
                    label={`${stats.warningCount} Low`}
                    color="warning"
                    variant="outlined"
                    sx={{ fontSize: 11 }}
                  />
                </GameTooltip>
              )}
              {stats.exhaustedCount > 0 && (
                <GameTooltip title={`${stats.exhaustedCount} agents with exhausted quota`}>
                  <GameChip
                    size="small"
                    icon={<ErrorIcon sx={{ fontSize: 14 }} />}
                    label={`${stats.exhaustedCount} Exhausted`}
                    color="error"
                    variant="outlined"
                    sx={{ fontSize: 11 }}
                  />
                </GameTooltip>
              )}
              {stats.suspendedCount > 0 && (
                <GameTooltip title={`${stats.suspendedCount} agents suspended`}>
                  <GameChip
                    size="small"
                    icon={<ErrorIcon sx={{ fontSize: 14 }} />}
                    label={`${stats.suspendedCount} Suspended`}
                    color="error"
                    variant="filled"
                    sx={{ fontSize: 11 }}
                  />
                </GameTooltip>
              )}
            </Stack>

            {/* Average Usage */}
            <Typography variant="body2" color="text.secondary" sx={{ mt: 2 }}>
              Average usage: {Math.round(stats.avgUsage)}%
            </Typography>
          </>
        )}

        {/* Empty State */}
        {quotas.length === 0 && !loading && (
          <Typography color="text.secondary" sx={{ textAlign: 'center', py: 4 }}>
            No agent quotas found
          </Typography>
        )}
      </CardContent>
    </Card>
  );
};

export default QuotaStatusWidget;

