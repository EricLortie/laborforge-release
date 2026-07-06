import React from 'react'
import HealthyIcon from '@mui/icons-material/CheckCircle'
import ErrorIcon from '@mui/icons-material/Error'
import UnknownIcon from '@mui/icons-material/HelpOutline'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Box,
  Card,
  CardContent,
  Grid,
  Paper,
  Typography
} from '@mui/material'
import { Artifact } from '../../types/artifacts'
import { GameChip } from '../game'
/**
 * System Status Artifact Component
 * 
 * Renders system health and metrics dashboard.
 * Uses color-coded status indicators.
 */

interface SystemStatusArtifactProps {
  artifact: Artifact
}

export const SystemStatusArtifact: React.FC<SystemStatusArtifactProps> = ({ artifact }) => {
  const { title, description, data } = artifact
  const { metrics, timestamp } = data

  return (
    <Paper elevation={2} sx={{ mt: 2, overflow: 'hidden' }}>
      {/* Header */}
      <Box sx={{ p: 2, pb: 1 }}>
        <Typography variant="h6" component="div">
          {title}
        </Typography>
        {description && (
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
            {description}
          </Typography>
        )}
        {timestamp && (
          <Typography variant="caption" color="text.secondary">
            Last updated: {new Date(timestamp).toLocaleString()}
          </Typography>
        )}
      </Box>

      {/* Metrics Grid */}
      <Box sx={{ p: 2 }}>
        <Grid container spacing={2}>
          {Object.entries(metrics).map(([key, metric]: [string, any]) => (
            <Grid item xs={12} sm={6} md={4} key={key}>
              <MetricCard name={key} metric={metric} />
            </Grid>
          ))}
        </Grid>
      </Box>
    </Paper>
  )
}

const MetricCard: React.FC<{ name: string; metric: any }> = ({ name, metric }) => {
  const { status, value, unit, threshold } = metric

  const getStatusColor = (status: string) => {
    switch (status) {
      case 'healthy':
        return 'success'
      case 'warning':
        return 'warning'
      case 'error':
        return 'error'
      default:
        return 'default'
    }
  }

  const getStatusIcon = (status: string) => {
    switch (status) {
      case 'healthy':
        return <HealthyIcon />
      case 'warning':
        return <WarningIcon />
      case 'error':
        return <ErrorIcon />
      default:
        return <UnknownIcon />
    }
  }

  return (
    <Card variant="outlined" sx={{ height: '100%' }}>
      <CardContent>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', mb: 1 }}>
          <Typography variant="subtitle2" color="text.secondary" sx={{ textTransform: 'capitalize' }}>
            {name.replace(/_/g, ' ')}
          </Typography>
          <GameChip 
            label={status} 
            size="small" 
            color={getStatusColor(status) as any}
            icon={getStatusIcon(status)}
          />
        </Box>

        <Typography variant="h5" component="div">
          {value}
          {unit && (
            <Typography variant="caption" color="text.secondary" sx={{ ml: 0.5 }}>
              {unit}
            </Typography>
          )}
        </Typography>

        {threshold !== undefined && (
          <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5, display: 'block' }}>
            Threshold: {threshold}{unit}
          </Typography>
        )}
      </CardContent>
    </Card>
  )
}

export default SystemStatusArtifact

