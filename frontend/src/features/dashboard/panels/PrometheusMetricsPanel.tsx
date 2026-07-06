import React from 'react'
import {
  Box,
  Card,
  CardContent,
  Grid,
  Typography
} from '@mui/material'
import { PanelProps } from '../orchestrator/types'
import { formatNumber } from '../utils/formatters'
import { GameChip } from '../../../components/game'
/**
 * Prometheus Metrics Panel
 * 
 * Shows real-time operational metrics from Prometheus.
 * Platform scope only (superusers).
 */

/**
 * PrometheusMetricsPanel
 * 
 * Displays real-time metrics for LLM requests, tool calls, and agent runs
 * collected by Prometheus.
 */
export const PrometheusMetricsPanel: React.FC<PanelProps> = ({ data }) => {
  const metrics = data.prometheusMetrics?.data
  
  if (!metrics) {
    return null
  }
  
  return (
    <Card>
      <CardContent>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
          <Typography variant="h6">
            Real-time Metrics
          </Typography>
          <GameChip label="Live" color="success" size="small" />
        </Box>
        
        <Grid container spacing={2}>
          {/* LLM Metrics */}
          {metrics.llm_requests && (
            <Grid item xs={12} md={4}>
              <Box sx={{ p: 2, bgcolor: 'action.hover', borderRadius: 1 }}>
                <Typography variant="body2" color="text.secondary">
                  LLM Requests
                </Typography>
                <Typography variant="h6" sx={{ mt: 0.5 }}>
                  {formatNumber(metrics.llm_requests.total ?? 0)}
                </Typography>
                {metrics.llm_latency && (
                  <Typography variant="caption" color="text.secondary">
                    Avg: {Math.round(metrics.llm_latency.mean ?? 0)}ms
                  </Typography>
                )}
              </Box>
            </Grid>
          )}
          
          {/* Tool Call Metrics */}
          {metrics.tool_calls && (
            <Grid item xs={12} md={4}>
              <Box sx={{ p: 2, bgcolor: 'action.hover', borderRadius: 1 }}>
                <Typography variant="body2" color="text.secondary">
                  Tool Calls
                </Typography>
                <Typography variant="h6" sx={{ mt: 0.5 }}>
                  {formatNumber(metrics.tool_calls.total ?? 0)}
                </Typography>
                {metrics.tool_latency && (
                  <Typography variant="caption" color="text.secondary">
                    Avg: {Math.round(metrics.tool_latency.mean ?? 0)}ms
                  </Typography>
                )}
              </Box>
            </Grid>
          )}
          
          {/* Agent Run Metrics */}
          {metrics.agent_runs && (
            <Grid item xs={12} md={4}>
              <Box sx={{ p: 2, bgcolor: 'action.hover', borderRadius: 1 }}>
                <Typography variant="body2" color="text.secondary">
                  Agent Runs
                </Typography>
                <Typography variant="h6" sx={{ mt: 0.5 }}>
                  {formatNumber(metrics.agent_runs.total ?? 0)}
                </Typography>
                {metrics.agent_latency && (
                  <Typography variant="caption" color="text.secondary">
                    Avg: {Math.round(metrics.agent_latency.mean ?? 0)}ms
                  </Typography>
                )}
              </Box>
            </Grid>
          )}
        </Grid>
      </CardContent>
    </Card>
  )
}

